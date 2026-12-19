"""评价引擎业务层（详细设计 §7.3 / §9.3 评价路由）。

分层：routers（薄）→ 本模块（收 AsyncSession 与 RequestContext，负责事务提交）
→ app/models/*。进程内流水线驱动器在 pipeline.py；本模块负责任务的创建、查询、
取消，报告的查询、发布、复算与抽检。

数据范围：凡查询经数据集关联的行，先 ``dataset_scope(request, ctx)``：
None 不过滤、[] 全拒（直接空页）、``*dept*`` 按节点归属部门 ∈ 用户部门过滤；
高值数据集的报告与结果额外要求 ``mateval:highvalue``。
"""

from __future__ import annotations

import math
import random
import uuid as _uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Text, case, func, or_, select
from sqlalchemy import false as sa_false
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common import audit, idempotency, outbox, proof
from app.common.errors import MODULE_EVL, biz, not_found
from app.common.hashing import canonical_json
from app.common.objectstore import get_object_store
from app.db.engine import set_scope
from app.models.eval import (
    MevEvalReport,
    MevEvalTask,
    MevEvalTaskStage,
    MevIndicatorResult,
    MevRecordResult,
    MevReportLlmSection,
)
from app.models.lineage import MevDataset, MevLineageEdge, MevNodeRegistry
from app.models.meta import MevConfigProfile, MevDictRelease, MevIndicatorCard, MevSamplingPlan
from app.models.ops import MevDispute, MevNotification
from app.modules.engine.schemas import (
    EvalTaskCreate,
    RecomputeCreate,
    RecordResultBatchIn,
    ReportVerdictsIn,
    report_to_dict,
    result_to_dict,
    stage_to_dict,
    task_to_dict,
)

DIMENSIONS = ("TRU", "GEN", "REL", "REP", "AIU")
ACTIVE_TASK_STATUSES = ("pending", "running", "waiting_review", "suspended")
OPEN_DISPUTE_STATUSES = ("open", "evidence_review", "arbitrating")
STAGES = ("prepare", "collect", "compute", "gate", "aggregate", "explain", "review", "publish")
TRIGGER_TYPES = ("manual", "ingest", "periodic", "appeal", "repro", "recompute")
PRIORITIES = ("low", "normal", "high")

DEFAULT_WEIGHT_PROFILE_ID = "mev.weight.general"
REPORT_NS = "mev.evaltask"
REPORT_ID_NS = "mev.evalreport"
OPERATOR_SET_VERSION = "1.0.0"

# 通知角色 code（部署时按 EAI 角色字典校正；只作投递目标，不做权限判断）
ROLE_CODE_REVIEW = "mateval_reviewer"
ROLE_CODE_OPS = "mateval_operator"


# ── 通知 ──


def _uuid_or_none(value: Any) -> _uuid.UUID | None:
    try:
        return _uuid.UUID(str(value)) if value else None
    except (ValueError, TypeError, AttributeError):
        return None


async def notify(
    session: AsyncSession,
    *,
    kind: str,
    title: str,
    body: str | None = None,
    link: str | None = None,
    recipient_id: Any = None,
    role_code: str | None = None,
    severity: str = "info",
    target_type: str | None = None,
    target_id: str | None = None,
) -> None:
    """站内通知：recipient（精确）或 role_code（角色广播）至少其一（CHECK 强制）。"""
    recipient = _uuid_or_none(recipient_id)
    session.add(
        MevNotification(
            recipient_id=recipient,
            role_code=None if recipient else (role_code or ROLE_CODE_OPS),
            kind=kind,
            title=title,
            body=body,
            link=link,
            target_type=target_type,
            target_id=target_id,
            severity=severity,
        )
    )


# ── 数据范围 ──


async def _scope_node_ids(request: Any, ctx: RequestContext) -> list[str] | None:
    from app.auth.deps import dataset_scope

    return await dataset_scope(request, ctx)


def _dept_ids(ctx: RequestContext) -> list[_uuid.UUID]:
    ident = ctx.identity or {}
    values = list(ident.get("dept_ids") or [])
    if ident.get("dept_id"):
        values.append(ident["dept_id"])
    ids = []
    for v in values:
        parsed = _uuid_or_none(v)
        if parsed:
            ids.append(parsed)
    return ids


def _scoped_query(query, join_condition, node_ids: list[str] | None, ctx: RequestContext):
    """给经数据集关联的查询加节点范围与高值可见性过滤。"""
    query = query.join(MevDataset, join_condition)
    if node_ids == ["*dept*"]:
        depts = _dept_ids(ctx)
        query = query.join(MevNodeRegistry, MevDataset.node_id == MevNodeRegistry.node_id)
        query = query.filter(MevNodeRegistry.owner_dept_id.in_(depts)) if depts else query.filter(sa_false())
    elif node_ids is not None:
        query = query.filter(MevDataset.node_id.in_(node_ids))
    if not ctx.can("mateval:highvalue"):
        query = query.filter(MevDataset.data_class != "high_value")
    return query


async def _authorize_scope(session: AsyncSession, ctx: RequestContext, node_ids: list[str] | None) -> None:
    """行级安全会话变量（PG 生效；SQLite 空操作）。"""
    await set_scope(
        session,
        is_admin=ctx.is_admin or node_ids is None,
        node_ids=(node_ids or []) if node_ids != ["*dept*"] else [],
        can_high_value=ctx.can("mateval:highvalue"),
    )


# ── 任务创建（create / recompute / sample 共用的装配） ──


def _num(value: Any) -> float | None:
    """Numeric/Decimal → float；None 透传。报告版本链与统计条共用。"""
    return float(value) if value is not None else None


def _iso(value: datetime | None) -> str | None:
    """时间统一 ISO 8601 字符串，便于前端直接展示。"""
    return value.isoformat() if value is not None else None


def _task_id() -> str:
    return f"{REPORT_NS}.{_uuid.uuid4()}"


async def _insert_task(
    session: AsyncSession,
    *,
    dataset: MevDataset,
    scope: list[str],
    trigger_type: str,
    weight_profile_id: str,
    weight_profile_version: str,
    dict_ver: str,
    sampling_plan_id: str | None = None,
    sampling_plan_version: str | None = None,
    priority: str = "normal",
    callback_url: str | None = None,
    idempotency_key: str | None = None,
    requested_by: _uuid.UUID | None = None,
    carried_from_task_id: str | None = None,
    targeted_indicators: list[str] | None = None,
) -> MevEvalTask:
    """建任务 + 8 阶段行 + 锁数据集；不 commit（调用方统一提交）。"""
    task = MevEvalTask(
        task_id=_task_id(),
        dataset_id=dataset.dataset_id,
        dataset_fingerprint=dataset.current_fingerprint,
        scope=list(scope),
        targeted_indicators=targeted_indicators,
        carried_from_task_id=carried_from_task_id,
        trigger_type=trigger_type,
        weight_profile_id=weight_profile_id,
        weight_profile_version=weight_profile_version,
        dict_ver=dict_ver,
        sampling_plan_id=sampling_plan_id,
        sampling_plan_version=sampling_plan_version,
        priority=priority,
        status="pending",
        stage=None,
        progress=0,
        gate_hits=[],
        callback_url=callback_url,
        idempotency_key=idempotency_key,
        requested_by=requested_by,
    )
    session.add(task)
    session.add_all(
        [MevEvalTaskStage(task_id=task.task_id, stage=name, status="pending", detail={}) for name in STAGES]
    )
    dataset.eval_lock = "evaluating"
    return task


async def _start_driver(task_id: str) -> dict:
    """按 MATEVAL_TEMPORAL_ENABLED 启动流水线（进程内驱动器为缺省路径）。"""
    from app.modules.engine import pipeline

    return await pipeline.start(task_id)


async def create_task(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    payload: EvalTaskCreate,
    idem_key: str | None,
) -> dict:
    """POST /tasks：校验 → 建任务与阶段行 → 锁数据集 → 审计/出箱 → 启动驱动器。"""
    body = payload.model_dump()
    scope = list(body.get("scope") or list(DIMENSIONS))
    if not scope or set(scope) - set(DIMENSIONS):
        raise biz(
            MODULE_EVL, 400, 1, "scope 非法：须为 TRU/GEN/REL/REP/AIU 的非空子集", [{"field": "scope", "value": scope}]
        )
    trigger_type = body.get("trigger_type") or "manual"
    if trigger_type not in TRIGGER_TYPES:
        raise biz(MODULE_EVL, 400, 1, "trigger_type 非法", [{"field": "trigger_type", "value": trigger_type}])
    priority = body.get("priority") or "normal"
    if priority not in PRIORITIES:
        raise biz(MODULE_EVL, 400, 1, "priority 非法", [{"field": "priority", "value": priority}])

    if idem_key:
        key = f"eval:create:{idem_key}"
        req_hash = idempotency.request_hash(body)
        cached = await idempotency.check(session, key, req_hash)
        if cached:
            return dict(cached["data"] or {})

    dataset = await session.get(MevDataset, body["dataset_id"])
    if dataset is None:
        raise not_found(MODULE_EVL, "数据集")
    if dataset.status != "active":
        raise biz(
            MODULE_EVL,
            422,
            3,
            "数据集非 active 状态，不能发起评价",
            [{"field": "dataset_id", "value": body["dataset_id"]}],
        )

    active = await session.execute(
        select(func.count())
        .select_from(MevEvalTask)
        .where(MevEvalTask.dataset_id == dataset.dataset_id, MevEvalTask.status.in_(ACTIVE_TASK_STATUSES))
    )
    if (active.scalar() or 0) > 0:
        raise biz(
            MODULE_EVL, 409, 1, "同数据集已有进行中的评价任务", [{"field": "dataset_id", "value": dataset.dataset_id}]
        )

    weight_profile_id = body.get("weight_profile_id")
    weight_profile_version = body.get("weight_profile_version")
    if weight_profile_id and weight_profile_version:
        row = await session.execute(
            select(MevConfigProfile).where(
                MevConfigProfile.profile_type == "weight",
                MevConfigProfile.profile_id == weight_profile_id,
                MevConfigProfile.version == weight_profile_version,
            )
        )
        weight_profile = row.scalar_one_or_none()
    elif weight_profile_id:
        row = await session.execute(
            select(MevConfigProfile)
            .where(
                MevConfigProfile.profile_type == "weight",
                MevConfigProfile.profile_id == weight_profile_id,
                MevConfigProfile.status == "published",
            )
            .order_by(MevConfigProfile.created_at.desc())
            .limit(1)
        )
        weight_profile = row.scalar_one_or_none()
    else:
        row = await session.execute(
            select(MevConfigProfile)
            .where(
                MevConfigProfile.profile_type == "weight",
                MevConfigProfile.profile_id == DEFAULT_WEIGHT_PROFILE_ID,
                MevConfigProfile.status == "published",
            )
            .order_by(MevConfigProfile.created_at.desc())
            .limit(1)
        )
        weight_profile = row.scalar_one_or_none()
    if weight_profile is None or weight_profile.status != "published":
        raise biz(
            MODULE_EVL,
            422,
            2,
            "权重配置不存在或未发布",
            [{"field": "weight_profile_id", "value": weight_profile_id or DEFAULT_WEIGHT_PROFILE_ID}],
        )

    dict_ver = body.get("dict_ver")
    if dict_ver:
        release = await session.get(MevDictRelease, dict_ver)
        if release is None or release.status != "published":
            raise biz(MODULE_EVL, 422, 2, "指标字典版本不存在或未发布", [{"field": "dict_ver", "value": dict_ver}])
    else:
        row = await session.execute(
            select(MevDictRelease)
            .where(MevDictRelease.status == "published")
            .order_by(MevDictRelease.published_at.desc())
            .limit(1)
        )
        release = row.scalar_one_or_none()
        if release is None:
            raise biz(MODULE_EVL, 422, 2, "缺少已发布的指标字典版本", [{"field": "dict_ver", "value": None}])

    sampling_plan_id = body.get("sampling_plan_id")
    sampling_plan_version = body.get("sampling_plan_version")
    if bool(sampling_plan_id) != bool(sampling_plan_version):
        raise biz(
            MODULE_EVL,
            422,
            32,
            "抽样方案标识与版本必须同时提供",
            [{"field": "sampling_plan_id", "value": sampling_plan_id}],
        )
    if sampling_plan_id and sampling_plan_version:
        sampling_plan = await session.get(
            MevSamplingPlan, {"plan_id": sampling_plan_id, "version": sampling_plan_version}
        )
        if sampling_plan is None or sampling_plan.status != "published":
            raise biz(
                MODULE_EVL,
                422,
                32,
                "抽样方案不存在或未发布，不能绑定任务",
                [{"field": "sampling_plan_id", "value": sampling_plan_id}],
            )
        if sampling_plan.dataset_id and sampling_plan.dataset_id != dataset.dataset_id:
            raise biz(
                MODULE_EVL,
                422,
                32,
                "抽样方案绑定的数据集与评价任务不一致",
                [{"field": "sampling_plan_id", "value": sampling_plan_id}],
            )

    task = await _insert_task(
        session,
        dataset=dataset,
        scope=scope,
        trigger_type=trigger_type,
        weight_profile_id=weight_profile.profile_id,
        weight_profile_version=weight_profile.version,
        dict_ver=release.dict_ver,
        sampling_plan_id=sampling_plan_id,
        sampling_plan_version=sampling_plan_version,
        priority=priority,
        callback_url=body.get("callback_url"),
        idempotency_key=idem_key,
        requested_by=_uuid_or_none(ctx.user_id),
    )
    await audit.record(
        session,
        action="eval.task.create",
        target_type="eval_task",
        target_id=task.task_id,
        detail={"dataset_id": dataset.dataset_id, "scope": scope, "trigger_type": trigger_type},
    )
    await outbox.enqueue(
        session,
        event_type="eval.task.created",
        aggregate_type="eval_task",
        aggregate_id=task.task_id,
        payload={
            "task_id": task.task_id,
            "dataset_id": dataset.dataset_id,
            "dataset_fingerprint": task.dataset_fingerprint,
            "status": "pending",
        },
        destination=body.get("callback_url") or "platform",
    )
    if idem_key:
        await idempotency.save(
            session,
            idem_key=f"eval:create:{idem_key}",
            req_hash=req_hash,
            status_code=202,
            response={"task_id": task.task_id, "status": "pending", "status_url": f"/api/v1/eval/tasks/{task.task_id}"},
        )
    await session.commit()

    driver = await _start_driver(task.task_id)
    return {
        "task_id": task.task_id,
        "status": task.status,
        "status_url": f"/api/v1/eval/tasks/{task.task_id}",
        "driver": driver,
    }


async def _dataset_meta(session: AsyncSession, dataset_ids: set[str]) -> dict[str, dict]:
    """批量取列表展示用的数据集元数据：标题、节点名/标识、数据分级。

    任务与报告列表/详情都只存 dataset_id；原型列表要显示数据集名称与节点，
    因此在这里一次 join 取回，避免前端逐行反查。
    """
    if not dataset_ids:
        return {}
    rows = (
        await session.execute(
            select(
                MevDataset.dataset_id,
                MevDataset.title,
                MevDataset.node_id,
                MevDataset.data_class,
                MevNodeRegistry.name,
            )
            .join(MevNodeRegistry, MevNodeRegistry.node_id == MevDataset.node_id, isouter=True)
            .where(MevDataset.dataset_id.in_(dataset_ids))
        )
    ).all()
    meta: dict[str, dict] = {}
    for dataset_id, title, node_id, data_class, node_name in rows:
        meta[dataset_id] = {
            "dataset_title": title,
            "node_id": node_id,
            "node_name": node_name,
            "data_class": data_class,
        }
    return meta


async def _trigger_map(session: AsyncSession, task_ids: set[str]) -> dict[str, str | None]:
    """report → task 的触发方式（报告表不存 trigger_type，列表展示需要）。"""
    if not task_ids:
        return {}
    rows = (
        await session.execute(
            select(MevEvalTask.task_id, MevEvalTask.trigger_type).where(MevEvalTask.task_id.in_(task_ids))
        )
    ).all()
    return {task_id: trigger_type for task_id, trigger_type in rows}


async def list_tasks(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    *,
    page: int,
    page_size: int,
    status: str | None,
    dataset_id: str | None,
    trigger_type: str | None,
    keyword: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
) -> tuple[list[dict], int]:
    node_ids = await _scope_node_ids(request, ctx)
    if node_ids == []:
        return [], 0
    await _authorize_scope(session, ctx, node_ids)
    query = _scoped_query(select(MevEvalTask), MevEvalTask.dataset_id == MevDataset.dataset_id, node_ids, ctx)
    count_query = _scoped_query(
        select(func.count()).select_from(MevEvalTask), MevEvalTask.dataset_id == MevDataset.dataset_id, node_ids, ctx
    )
    if status:
        query = query.filter(MevEvalTask.status == status)
        count_query = count_query.filter(MevEvalTask.status == status)
    if dataset_id:
        query = query.filter(MevEvalTask.dataset_id == dataset_id)
        count_query = count_query.filter(MevEvalTask.dataset_id == dataset_id)
    if trigger_type:
        query = query.filter(MevEvalTask.trigger_type == trigger_type)
        count_query = count_query.filter(MevEvalTask.trigger_type == trigger_type)
    if keyword:
        like = f"%{keyword}%"
        kw = or_(
            MevEvalTask.task_id.ilike(like),
            MevEvalTask.dataset_id.ilike(like),
            MevDataset.title.ilike(like),
        )
        query = query.filter(kw)
        count_query = count_query.filter(kw)
    if created_from is not None:
        query = query.filter(MevEvalTask.created_at >= created_from)
        count_query = count_query.filter(MevEvalTask.created_at >= created_from)
    if created_to is not None:
        query = query.filter(MevEvalTask.created_at <= created_to)
        count_query = count_query.filter(MevEvalTask.created_at <= created_to)
    total = (await session.execute(count_query)).scalar() or 0
    rows = (
        (
            await session.execute(
                query.order_by(MevEvalTask.created_at.desc()).offset(max(0, page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    items = [task_to_dict(t) for t in rows]
    meta = await _dataset_meta(session, {t.dataset_id for t in rows})
    for item in items:
        item.update(meta.get(item["dataset_id"], {}))
    return items, int(total)


async def _get_scoped_task(ctx: RequestContext, request: Any, session: AsyncSession, task_id: str) -> MevEvalTask:
    node_ids = await _scope_node_ids(request, ctx)
    if node_ids == []:
        raise not_found(MODULE_EVL, "评价任务")
    await _authorize_scope(session, ctx, node_ids)
    query = _scoped_query(
        select(MevEvalTask).where(MevEvalTask.task_id == task_id),
        MevEvalTask.dataset_id == MevDataset.dataset_id,
        node_ids,
        ctx,
    )
    task = (await session.execute(query)).scalar_one_or_none()
    if task is None:
        raise not_found(MODULE_EVL, "评价任务")
    return task


async def get_task(ctx: RequestContext, request: Any, session: AsyncSession, task_id: str) -> dict:
    task = await _get_scoped_task(ctx, request, session, task_id)
    stages = (
        (
            await session.execute(
                select(MevEvalTaskStage)
                .where(MevEvalTaskStage.task_id == task_id)
                .order_by(MevEvalTaskStage.started_at.asc().nulls_last(), MevEvalTaskStage.stage.asc())
            )
        )
        .scalars()
        .all()
    )
    report = (await session.execute(select(MevEvalReport).where(MevEvalReport.task_id == task_id))).scalar_one_or_none()
    results = (
        (
            await session.execute(
                select(MevIndicatorResult)
                .where(
                    MevIndicatorResult.task_id == task_id,
                    MevIndicatorResult.dataset_id == task.dataset_id,
                )
                .order_by(MevIndicatorResult.indicator_id.asc())
            )
        )
        .scalars()
        .all()
    )
    task_data = task_to_dict(task)
    meta = await _dataset_meta(session, {task.dataset_id})
    task_data.update(meta.get(task.dataset_id, {}))
    return {
        "task": task_data,
        "stages": [stage_to_dict(s) for s in stages],
        "report_id": report.report_id if report else None,
        "results": [result_to_dict(r) for r in results],
    }


def _record_result_dict(row: MevRecordResult) -> dict:
    return {
        "record_result_id": row.record_result_id,
        "record_key": row.record_key,
        "field_path": row.field_path or "",
        "exception_type": None if row.verdict == "pass" else row.verdict,
        "verdict": row.verdict,
        "rule_id": row.rule_id,
        "rule_version": row.rule_version,
        "score": _num(row.score),
        "observed": row.observed,
        "expected": row.expected,
        "include_in_denominator": bool(row.include_in_denominator),
        "key_downgrade": bool(row.key_downgrade),
        "evidence_uri": row.evidence_uri,
        "evidence_fingerprint": row.evidence_fingerprint,
        "source": row.source,
        "computed_at": _iso(row.computed_at),
        "created_at": _iso(row.created_at),
    }


async def _distinct_record_count(session: AsyncSession, *conds: Any) -> int:
    value = (
        await session.execute(select(func.count(func.distinct(MevRecordResult.record_key))).where(*conds))
    ).scalar_one()
    return int(value or 0)


async def record_result_summary(
    ctx: RequestContext, request: Any, session: AsyncSession, task_id: str, indicator_id: str
) -> dict:
    task = await _get_scoped_task(ctx, request, session, task_id)
    base = (MevRecordResult.task_id == task_id, MevRecordResult.indicator_id == indicator_id)
    total = await _distinct_record_count(session, *base)
    insufficient = await _distinct_record_count(session, *base, MevRecordResult.verdict == "insufficient")
    abnormal = await _distinct_record_count(session, *base, MevRecordResult.verdict == "abnormal")
    key_missing = await _distinct_record_count(session, *base, MevRecordResult.verdict == "key_missing")
    pass_keys = (
        select(MevRecordResult.record_key)
        .where(*base)
        .group_by(MevRecordResult.record_key)
        .having(func.sum(case((MevRecordResult.verdict != "pass", 1), else_=0)) == 0)
    )
    numerator = int((await session.execute(select(func.count()).select_from(pass_keys.subquery()))).scalar_one() or 0)
    denominator = total - insufficient
    version = (
        await session.execute(
            select(MevRecordResult.indicator_version).where(*base).order_by(MevRecordResult.computed_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    return {
        "task_id": task_id,
        "dataset_id": task.dataset_id,
        "indicator_id": indicator_id,
        "indicator_version": version,
        "counts": {
            "total_records": total,
            "denominator_records": denominator,
            "numerator_records": numerator,
            "pass_rate": round(numerator / denominator, 6) if denominator > 0 else None,
            "abnormal_records": abnormal,
            "key_missing_records": key_missing,
            "insufficient_records": insufficient,
        },
        "key_downgrade": key_missing > 0,
    }


async def list_record_results(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    task_id: str,
    *,
    indicator_id: str,
    exception_type: str | None = None,
    record_key: str | None = None,
    rule_id: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict:
    data = await record_result_summary(ctx, request, session, task_id, indicator_id)
    conds: list[Any] = [
        MevRecordResult.task_id == task_id,
        MevRecordResult.indicator_id == indicator_id,
    ]
    if exception_type:
        conds.append(MevRecordResult.verdict == exception_type)
    else:
        conds.append(MevRecordResult.verdict != "pass")
    if record_key:
        conds.append(MevRecordResult.record_key == record_key)
    if rule_id:
        conds.append(MevRecordResult.rule_id == rule_id)
    total = int(
        (await session.execute(select(func.count()).select_from(MevRecordResult).where(*conds))).scalar_one() or 0
    )
    page = max(1, page)
    page_size = min(max(1, page_size), 500)
    rows = (
        (
            await session.execute(
                select(MevRecordResult)
                .where(*conds)
                .order_by(
                    MevRecordResult.record_key.asc(),
                    MevRecordResult.field_path.asc(),
                    MevRecordResult.computed_at.desc(),
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    data.update(
        {
            "items": [_record_result_dict(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }
    )
    return data


async def get_record_result(
    ctx: RequestContext, request: Any, session: AsyncSession, task_id: str, indicator_id: str, record_key: str
) -> dict:
    await _get_scoped_task(ctx, request, session, task_id)
    rows = (
        (
            await session.execute(
                select(MevRecordResult)
                .where(
                    MevRecordResult.task_id == task_id,
                    MevRecordResult.indicator_id == indicator_id,
                    MevRecordResult.record_key == record_key,
                )
                .order_by(MevRecordResult.field_path.asc())
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        raise not_found(MODULE_EVL, "记录级结果")
    return {
        "task_id": task_id,
        "indicator_id": indicator_id,
        "record_key": record_key,
        "record_pass": all(row.verdict == "pass" for row in rows),
        "excluded_from_denominator": any(row.verdict == "insufficient" for row in rows),
        "items": [_record_result_dict(r) for r in rows],
    }


async def ingest_record_results(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    task_id: str,
    payload: RecordResultBatchIn,
    idem: tuple[str, str] | None = None,
) -> dict:
    task = await _get_scoped_task(ctx, request, session, task_id)
    keys = {item.record_key for item in payload.records}
    existing = {
        (record_key, field_path)
        for record_key, field_path in (
            await session.execute(
                select(MevRecordResult.record_key, MevRecordResult.field_path).where(
                    MevRecordResult.task_id == task_id,
                    MevRecordResult.indicator_id == payload.indicator_id,
                    MevRecordResult.record_key.in_(keys),
                )
            )
        ).all()
    }
    duplicates = [
        {"record_key": item.record_key, "field_path": item.field_path}
        for item in payload.records
        if (item.record_key, item.field_path) in existing
    ]
    if duplicates:
        raise biz(
            MODULE_EVL,
            409,
            2,
            "记录级结果已存在；纠错请新建评价任务",
            duplicates[:20],
        )

    now = datetime.now(UTC)
    rows = [
        MevRecordResult(
            record_result_id=f"rr-{_uuid.uuid4()}",
            task_id=task_id,
            dataset_id=task.dataset_id,
            indicator_id=payload.indicator_id,
            indicator_version=payload.indicator_version,
            record_key=item.record_key,
            field_path=item.field_path,
            observed=item.observed,
            expected=item.expected,
            score=item.score,
            verdict=item.verdict,
            rule_id=item.rule_id,
            rule_version=item.rule_version,
            evidence_uri=item.evidence_uri,
            evidence_fingerprint=item.evidence_fingerprint,
            include_in_denominator=item.verdict != "insufficient",
            key_downgrade=item.verdict == "key_missing",
            source=payload.source,
            computed_at=now,
            created_at=now,
        )
        for item in payload.records
    ]
    session.add_all(rows)
    await session.flush()
    result = {
        "task_id": task_id,
        "indicator_id": payload.indicator_id,
        "inserted": len(rows),
        "record_keys": sorted(keys),
    }
    await audit.record(
        session,
        action="eval.records.ingest",
        target_type="eval_task",
        target_id=task_id,
        detail={
            "indicator_id": payload.indicator_id,
            "inserted": len(rows),
            "verdicts": {
                verdict: sum(1 for item in payload.records if item.verdict == verdict)
                for verdict in ("pass", "abnormal", "key_missing", "insufficient")
            },
        },
    )
    await outbox.enqueue(
        session,
        event_type="eval.records.ingested",
        aggregate_type="eval_task",
        aggregate_id=task_id,
        payload={
            "task_id": task_id,
            "indicator_id": payload.indicator_id,
            "inserted": len(rows),
        },
    )
    if idem:
        await idempotency.save(session, idem_key=idem[0], req_hash=idem[1], status_code=201, response=result)
    await session.commit()
    return result


async def cancel_task(ctx: RequestContext, session: AsyncSession, task_id: str) -> dict:
    task = await session.get(MevEvalTask, task_id)
    if task is None:
        raise not_found(MODULE_EVL, "评价任务")
    if task.status not in ACTIVE_TASK_STATUSES:
        raise biz(MODULE_EVL, 400, 1, "任务已结束，不能取消", [{"field": "status", "value": task.status}])
    task.status = "cancelled"
    task.finished_at = datetime.now(UTC)
    dataset = await session.get(MevDataset, task.dataset_id)
    if dataset is not None and dataset.eval_lock == "evaluating":
        dataset.eval_lock = "none"  # 补偿只打标：释放评价锁
    from app.modules.engine import pipeline

    cancelled = await pipeline.cancel(task_id)
    await audit.record(
        session,
        action="eval.task.cancel",
        target_type="eval_task",
        target_id=task_id,
        detail={"driver_cancelled": cancelled},
    )
    await outbox.enqueue(
        session,
        event_type="eval.task.cancelled",
        aggregate_type="eval_task",
        aggregate_id=task_id,
        payload={"task_id": task_id, "status": "cancelled"},
        destination=task.callback_url or "platform",
    )
    await session.commit()
    return {"task_id": task_id, "status": "cancelled"}


async def list_results(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    task_id: str,
    *,
    page: int,
    page_size: int,
    dim: str | None,
) -> tuple[list[dict], int]:
    await _get_scoped_task(ctx, request, session, task_id)
    query = select(MevIndicatorResult).where(MevIndicatorResult.task_id == task_id)
    count_query = select(func.count()).select_from(MevIndicatorResult).where(MevIndicatorResult.task_id == task_id)
    if dim:
        query = query.join(
            MevIndicatorCard,
            (MevIndicatorCard.indicator_id == MevIndicatorResult.indicator_id)
            & (MevIndicatorCard.version == MevIndicatorResult.indicator_version),
        )
        count_query = count_query.join(
            MevIndicatorCard,
            (MevIndicatorCard.indicator_id == MevIndicatorResult.indicator_id)
            & (MevIndicatorCard.version == MevIndicatorResult.indicator_version),
        )
        query = query.filter(MevIndicatorCard.dim_l1 == dim)
        count_query = count_query.filter(MevIndicatorCard.dim_l1 == dim)
    total = (await session.execute(count_query)).scalar() or 0
    rows = (
        (
            await session.execute(
                query.order_by(MevIndicatorResult.result_id.asc()).offset(max(0, page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [result_to_dict(r) for r in rows], int(total)


# ── 报告 ──


async def _get_scoped_report(ctx: RequestContext, request: Any, session: AsyncSession, report_id: str) -> MevEvalReport:
    node_ids = await _scope_node_ids(request, ctx)
    if node_ids == []:
        raise not_found(MODULE_EVL, "评价报告")
    await _authorize_scope(session, ctx, node_ids)
    query = _scoped_query(
        select(MevEvalReport).where(MevEvalReport.report_id == report_id),
        MevEvalReport.dataset_id == MevDataset.dataset_id,
        node_ids,
        ctx,
    )
    report = (await session.execute(query)).scalar_one_or_none()
    if report is None:
        raise not_found(MODULE_EVL, "评价报告")
    return report


async def update_report_verdicts(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    report_id: str,
    payload: ReportVerdictsIn,
) -> dict:
    """PATCH P0：写报告双层判定与条款/特征字段（仅未发布报告；只写新增列）。

    硬约束：完整性判定不为 pass 时真实性强制为 na；显式传其它值按 422 拒绝，
    不静默改写调用方输入。历史报告这些列为 NULL，读取仍正常。
    """
    report = await _get_scoped_report(ctx, request, session, report_id)
    if report.status in ("published", "superseded"):
        raise biz(
            MODULE_EVL,
            409,
            2,
            "已发布或已替代报告不可修改判定字段（纠错走新版本）",
            [{"field": "status", "value": report.status}],
        )

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise biz(MODULE_EVL, 422, 1, "至少提供一个判定字段", [{"field": "body"}])

    integrity = updates.get("integrity_verdict", report.integrity_verdict)
    if integrity is not None and integrity != "pass":
        if "authenticity_verdict" in updates and updates["authenticity_verdict"] != "na":
            raise biz(
                MODULE_EVL,
                422,
                6,
                "完整性判定不通过时真实性必须为 na",
                [
                    {"field": "integrity_verdict", "value": integrity},
                    {"field": "authenticity_verdict", "value": updates["authenticity_verdict"]},
                ],
            )
        updates["authenticity_verdict"] = "na"

    for field, value in updates.items():
        setattr(report, field, value)
    await session.flush()
    await audit.record(
        session,
        action="eval.report.verdicts",
        target_type="eval_report",
        target_id=report_id,
        detail={k: v for k, v in updates.items()},
    )
    await session.commit()
    return report_to_dict(report)


async def list_reports(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    *,
    page: int,
    page_size: int,
    grade: str | None,
    dataset_id: str | None,
    status: str | None,
    keyword: str | None = None,
    node_id: str | None = None,
    gate: str | None = None,
    published_from: datetime | None = None,
    published_to: datetime | None = None,
) -> tuple[list[dict], int]:
    node_ids = await _scope_node_ids(request, ctx)
    if node_ids == []:
        return [], 0
    await _authorize_scope(session, ctx, node_ids)
    query = _scoped_query(select(MevEvalReport), MevEvalReport.dataset_id == MevDataset.dataset_id, node_ids, ctx)
    count_query = _scoped_query(
        select(func.count()).select_from(MevEvalReport),
        MevEvalReport.dataset_id == MevDataset.dataset_id,
        node_ids,
        ctx,
    )
    for column, value in (
        (MevEvalReport.grade, grade),
        (MevEvalReport.dataset_id, dataset_id),
        (MevEvalReport.status, status),
    ):
        if value:
            query = query.filter(column == value)
            count_query = count_query.filter(column == value)
    if keyword:
        like = f"%{keyword}%"
        kw = or_(
            MevEvalReport.report_id.ilike(like),
            MevEvalReport.task_id.ilike(like),
            MevEvalReport.dataset_id.ilike(like),
            MevDataset.title.ilike(like),
        )
        query = query.filter(kw)
        count_query = count_query.filter(kw)
    if node_id:
        query = query.filter(MevDataset.node_id == node_id)
        count_query = count_query.filter(MevDataset.node_id == node_id)
    if gate:
        # gate_hits 为门控编码列表（G1..G5）；JSON 包含判断在 PG 用 @>，SQLite 退化为文本匹配
        cond = MevEvalReport.gate_hits.cast(Text).ilike(f"%{gate}%")
        query = query.filter(cond)
        count_query = count_query.filter(cond)
    if published_from is not None:
        query = query.filter(MevEvalReport.published_at >= published_from)
        count_query = count_query.filter(MevEvalReport.published_at >= published_from)
    if published_to is not None:
        query = query.filter(MevEvalReport.published_at <= published_to)
        count_query = count_query.filter(MevEvalReport.published_at <= published_to)
    total = (await session.execute(count_query)).scalar() or 0
    rows = (
        (
            await session.execute(
                query.order_by(MevEvalReport.created_at.desc()).offset(max(0, page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    items = [report_to_dict(r) for r in rows]
    meta = await _dataset_meta(session, {r.dataset_id for r in rows})
    triggers = await _trigger_map(session, {r.task_id for r in rows})
    evidence = await _evidence_counts(session, {r.task_id for r in rows})
    versions = await _dataset_versions(session, {r.dataset_id for r in rows})
    for item in items:
        item.update(meta.get(item["dataset_id"], {}))
        item["trigger_type"] = triggers.get(item["task_id"])
        item["dataset_version"] = versions.get(item["dataset_id"])
        ev = evidence.get(item["task_id"], (0, 0))
        item["evidence_total"] = ev[0]
        item["evidence_complete"] = ev[1]
    return items, int(total)


async def _evidence_counts(session: AsyncSession, task_ids: set[str]) -> dict[str, tuple[int, int]]:
    """每个任务的指标总数与证据链完整条数（列表“证据链 x/y”列）。"""
    if not task_ids:
        return {}
    rows = (
        await session.execute(
            select(
                MevIndicatorResult.task_id,
                func.count(),
                # PG 的 sum(boolean) 不存在，用 CASE 归一到整数，SQLite/PG 均可。
                func.sum(case((MevIndicatorResult.chain_complete.is_(True), 1), else_=0)),
            )
            .where(MevIndicatorResult.task_id.in_(task_ids))
            .group_by(MevIndicatorResult.task_id)
        )
    ).all()
    return {task_id: (int(total), int(ok or 0)) for task_id, total, ok in rows}


async def _dataset_versions(session: AsyncSession, dataset_ids: set[str]) -> dict[str, int]:
    if not dataset_ids:
        return {}
    rows = (
        await session.execute(
            select(MevDataset.dataset_id, MevDataset.current_version_no).where(MevDataset.dataset_id.in_(dataset_ids))
        )
    ).all()
    return {dataset_id: int(version or 1) for dataset_id, version in rows}


async def get_report(ctx: RequestContext, request: Any, session: AsyncSession, report_id: str) -> dict:
    report = await _get_scoped_report(ctx, request, session, report_id)
    results = (
        (
            await session.execute(
                select(MevIndicatorResult)
                .where(MevIndicatorResult.task_id == report.task_id)
                .order_by(MevIndicatorResult.result_id.asc())
            )
        )
        .scalars()
        .all()
    )
    versions = (
        (
            await session.execute(
                select(MevEvalReport)
                .where(MevEvalReport.dataset_id == report.dataset_id)
                .order_by(MevEvalReport.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    report_data = report_to_dict(report)
    meta = await _dataset_meta(session, {report.dataset_id})
    report_data.update(meta.get(report.dataset_id, {}))
    triggers = await _trigger_map(session, {report.task_id} | {r.task_id for r in versions})
    report_data["trigger_type"] = triggers.get(report.task_id)
    evidence = await _evidence_counts(session, {report.task_id})
    ev = evidence.get(report.task_id, (0, 0))
    report_data["evidence_total"] = ev[0]
    report_data["evidence_complete_count"] = ev[1]
    version_chain = [
        {
            "report_id": r.report_id,
            "version": r.report_id.split("@v")[-1] if "@v" in r.report_id else None,
            "status": r.status,
            "grade": r.grade,
            "total_score": _num(r.total_score),
            "trigger_type": triggers.get(r.task_id),
            "limited": bool(r.limited),
            "key_downgrade": bool(r.key_downgrade),
            "note": r.review_override_note,
            "published_at": _iso(r.published_at),
            "created_at": _iso(r.created_at),
            "superseded_by": r.superseded_by,
        }
        for r in versions
    ]
    # 门控全量状态（G1..G5）：命中即 blocked，未命中记 pass；报告未落 gate 明细时按命中列表推导
    # 命中项可能是 {"gate": "G1", ...} dict（流水线落库形态）或裸字符串（历史形态），两者都认。
    hit_codes = {
        str(item.get("gate")) if isinstance(item, dict) else str(item) for item in (report_data.get("gate_hits") or [])
    }
    gates = [
        {"code": code, "status": "hit" if code in hit_codes else "pass"} for code in ("G1", "G2", "G3", "G4", "G5")
    ]
    return {
        "report": report_data,
        "results": [result_to_dict(r) for r in results],
        "versions": version_chain,
        "version_chain": version_chain,
        "gates": gates,
    }


def _build_report_bundle(report: MevEvalReport, results: list[MevIndicatorResult]) -> dict:
    """证据包 JSON：报告核心字段 + 结果 + 指纹，可离线核验。"""
    return {
        "report": report_to_dict(report),
        "results": [result_to_dict(r) for r in results],
        "report_hash": report.report_hash,
        "proof_seq": report.proof_seq,
        "generated_at": datetime.now(UTC).isoformat(),
    }


async def report_file(ctx: RequestContext, request: Any, session: AsyncSession, report_id: str) -> tuple[bytes, str]:
    report = await _get_scoped_report(ctx, request, session, report_id)
    store = get_object_store()
    if report.report_file_uri and store.exists(report.report_file_uri):
        return store.read(report.report_file_uri), f"{report_id}.json"
    results = (
        (
            await session.execute(
                select(MevIndicatorResult)
                .where(MevIndicatorResult.task_id == report.task_id)
                .order_by(MevIndicatorResult.result_id.asc())
            )
        )
        .scalars()
        .all()
    )
    bundle = _build_report_bundle(report, list(results))
    return canonical_json(bundle).encode("utf-8"), f"{report_id}.json"


async def report_print_html(
    ctx: RequestContext, request: Any, session: AsyncSession, report_id: str
) -> tuple[bytes, str]:
    """报告打印视图（HTML）：浏览器“打印 → 另存为 PDF”即为导出 PDF。

    服务端不引入 PDF 依赖，避免中文字体嵌入与容器体积；打印样式按 A4 排版。
    """
    from html import escape

    data = await get_report(ctx, request, session, report_id)
    report = data["report"]
    results = data.get("results") or []

    def e(value: object) -> str:
        return escape("" if value is None else str(value))

    rows = []
    for r in results:
        score = "—" if r.get("score") is None or r.get("na_flag") else f"{float(r['score']):.3f}"
        rows.append(
            "<tr>"
            f"<td>{e(r.get('dim'))}</td>"
            f"<td>{e(r.get('indicator_id'))}</td>"
            f"<td class='num'>{e(score)}</td>"
            f"<td>{e('不可评' if r.get('na_flag') else r.get('verdict'))}</td>"
            f"<td>{e('、'.join(r.get('rule_hits') or []))}</td>"
            "</tr>"
        )
    dims = report.get("dim_scores") or {}
    dim_rows = []
    if isinstance(dims, dict):
        for dim, value in dims.items():
            score = value.get("score") if isinstance(value, dict) else value
            cov = value.get("coverage") if isinstance(value, dict) else None
            w = value.get("weight") if isinstance(value, dict) else None
            dim_rows.append(
                f"<tr><td>{e(dim)}</td><td class='num'>{e(score)}</td>"
                f"<td class='num'>{e(cov)}</td><td class='num'>{e(w)}</td></tr>"
            )
    doc_score = report.get("doc_score")
    doc_rows = []
    if doc_score is not None:
        doc_rows.append(f"<tr><td>DOC 文档门槛维度分</td><td class='num'>{e(doc_score)}</td></tr>")
    plan = report.get("improvement_plan") or []
    plan_rows = []
    for p in plan:
        if not isinstance(p, dict):
            continue
        ptype = p.get("type") or ""
        type_cls = {"missing_input": "plan-missing", "rectify": "plan-rectify"}.get(ptype, "plan-doc")
        type_label = {"missing_input": "补齐", "rectify": "整改"}.get(ptype, ptype)
        plan_rows.append(
            f"<div class='plan-item'>"
            f"<span class='plan-type {type_cls}'>{e(type_label)}</span>"
            f"<b>{e(p.get('indicator_id'))}</b> — {e(p.get('action'))}"
            f"<br><span style='color:#888;font-size:11px;'>{e(p.get('detail'))}</span>"
            f"</div>"
        )
    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>评价报告 {e(report.get("report_id"))}</title>
<style>
  @page {{ size: A4; margin: 20mm 16mm; }}
  body {{ font-family: "Microsoft YaHei", "PingFang SC", sans-serif; color: #111; font-size: 12px; line-height: 1.6; }}
  /* 封面页 */
  .cover {{ page-break-after: always; text-align: center; padding-top: 120px; }}
  .cover .org {{ font-size: 14px; color: #555; margin-bottom: 40px; }}
  .cover h1 {{ font-size: 28px; margin: 20px 0 30px; letter-spacing: 4px; }}
  .cover .report-no {{ font-size: 14px; color: #333; margin-bottom: 60px; }}
  .cover .grade {{ font-size: 64px; font-weight: bold; margin: 30px 0; }}
  .cover .grade-A {{ color: #16a34a; }} .cover .grade-B {{ color: #2563eb; }}
  .cover .grade-C {{ color: #f59e0b; }} .cover .grade-D {{ color: #dc2626; }}
  .cover .limited {{ display: inline-block; border: 2px solid #dc2626; color: #dc2626;
    padding: 4px 16px; font-size: 13px; margin-top: 12px; }}
  .cover .date {{ margin-top: 80px; color: #555; }}
  .cover table {{ width: 70%; margin: 30px auto; border-collapse: collapse; }}
  .cover table td {{ padding: 6px 12px; border-bottom: 1px solid #eee; text-align: left; }}
  .cover table td:first-child {{ color: #888; width: 35%; }}
  /* 正文 */
  h2 {{ font-size: 14px; margin: 18px 0 8px; border-bottom: 1px solid #ddd; padding-bottom: 4px;
    page-break-after: avoid; }}
  h3 {{ font-size: 13px; margin: 14px 0 6px; page-break-after: avoid; }}
  .meta {{ color: #555; line-height: 1.7; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 6px; page-break-inside: auto; }}
  tr {{ page-break-inside: avoid; }}
  th, td {{ border: 1px solid #ddd; padding: 5px 6px; text-align: left; vertical-align: top; }}
  th {{ background: #f5f7fa; font-weight: 600; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .cards {{ display: flex; gap: 12px; flex-wrap: wrap; margin-top: 8px; }}
  .card {{ border: 1px solid #ddd; border-radius: 6px; padding: 8px 12px; min-width: 120px; }}
  .card b {{ display: block; font-size: 18px; margin-top: 2px; }}
  .na {{ color: #9ca3af; }}
  .fail {{ color: #dc2626; }}
  .pass {{ color: #16a34a; }}
  .warn {{ color: #f59e0b; }}
  .gate-hit {{ background: #fef2f2; border: 1px solid #fecaca; padding: 8px 12px; margin: 8px 0; }}
  .plan-item {{ padding: 6px 0; border-bottom: 1px solid #f3f4f6; }}
  .plan-type {{ display: inline-block; padding: 1px 8px; border-radius: 4px; font-size: 11px; margin-right: 6px; }}
  .plan-missing {{ background: #fff7ed; color: #c2410c; }}
  .plan-rectify {{ background: #fef2f2; color: #dc2626; }}
  .plan-doc {{ background: #eff6ff; color: #1d4ed8; }}
  .footer {{ margin-top: 18px; color: #777; font-size: 10px; border-top: 1px solid #eee; padding-top: 8px;
    page-break-inside: avoid; }}
  .page-header {{ position: fixed; top: -14mm; left: 0; right: 0; font-size: 9px; color: #aaa;
    display: flex; justify-content: space-between; }}
  @media print {{
    .page-header {{ position: fixed; }}
  }}
</style></head><body>
<!-- 封面页 -->
<div class="cover">
  <div class="org">材料数据可信度评价子系统 · MatEval</div>
  <h1>可信度评价报告</h1>
  <div class="report-no">{e(report.get("report_id"))}</div>
  <div class="grade grade-{e(report.get("grade"))}">{e(report.get("grade"))}</div>
  {'<div class="limited">⚠ 受限报告 · 仅限内部审阅</div>' if report.get("limited") else ""}
  <table>
    <tr><td>数据集</td><td>{e(report.get("dataset_title") or report.get("dataset_id"))}</td></tr>
    <tr><td>数据指纹</td><td style="font-family:monospace;font-size:10px;">{
        e(report.get("dataset_fingerprint"))
    }</td></tr>
    <tr><td>所属节点</td><td>{e(report.get("node_name"))}</td></tr>
    <tr><td>字典版本</td><td>{e(report.get("dict_ver"))}</td></tr>
    <tr><td>权重配置</td><td>{e(report.get("weight_profile_id"))}@{e(report.get("weight_profile_version"))}</td></tr>
    <tr><td>签发日期</td><td>{e(report.get("published_at") or report.get("created_at"))}</td></tr>
  </table>
  <div class="date">生成时间：{e(report.get("created_at"))}</div>
</div>
<!-- 正文 -->
<div class="page-header"><span>{e(report.get("report_id"))}</span><span>MatEval 可信度评价报告</span></div>
<h2>评价概要</h2>
<div class="meta">
  状态：{e(report.get("status"))} · 发布时间：{e(report.get("published_at"))} ·
  签署人：{e(report.get("signed_by_name"))}<br>
  完整性判定：{e(report.get("integrity_verdict") or "—")} ·
  真实性判定：{e(report.get("authenticity_verdict") or "—")} ·
  证据链：{e("完整" if report.get("evidence_complete") else "不完整")} ·
  关键项降级：{e("是" if report.get("key_downgrade") else "否")}<br>
  doc_score（文档门槛）：{e(report.get("doc_score") if report.get("doc_score") is not None else "不可评")} ·
  抽样方案：{e(report.get("sampling_plan_id") or "未绑定")}
</div>
<div class="cards">
  <div class="card">总分<b>{e(report.get("total_score"))}</b></div>
  <div class="card">等级<b>{e(report.get("grade"))}</b></div>
  <div class="card">置信度<b>{e(report.get("confidence"))}</b></div>
  <div class="card">权重覆盖率<b>{e(report.get("coverage"))}</b></div>
  <div class="card">证据链<b>{e("完整" if report.get("evidence_complete") else "不完整")}</b></div>
</div>
<h2>维度得分</h2>
<table><thead><tr><th>维度</th><th>得分</th><th>覆盖率</th><th>权重</th></tr></thead>
<tbody>{"".join(dim_rows) or '<tr><td colspan="4">—</td></tr>'}</tbody></table>
{
        "<h2>doc_score（文档门槛）</h2><table><thead><tr><th>指标</th><th>得分</th></tr></thead><tbody>"
        + "".join(doc_rows)
        + "</tbody></table>"
        if doc_rows
        else ""
    }
<h2>指标明细</h2>
<table><thead><tr><th>维度</th><th>指标</th><th>得分</th><th>判定</th><th>命中规则</th></tr></thead>
<tbody>{"".join(rows) or '<tr><td colspan="5">—</td></tr>'}</tbody></table>
<h2>门控判定</h2>
{
        "".join(
            f'<div class="gate-hit">✗ 命中 {e(str(g.get("gate") or g))} {e(g.get("name") or "")}</div>'
            for g in (report.get("gate_hits") or [])
        )
        or "<div>G1–G5 未命中</div>"
    }
<h2>整改计划</h2>
{"".join(plan_rows) or "<div>无整改项</div>"}
<div class="footer">
  本报告由 MatEval 可信度评价子系统自动生成；打印本页可另存为 PDF。<br>
  报告锁定字典版本 {e(report.get("dict_ver"))} 与权重配置 {e(report.get("weight_profile_id"))}@{
        e(report.get("weight_profile_version"))
    }；
  历史版本可按锁定口径复算，纠错生成新版本替代，不覆盖旧结论。
</div>
</body></html>"""
    return html.encode("utf-8"), f"{report_id}.html"


async def publish_report(ctx: RequestContext, session: AsyncSession, report_id: str) -> dict:
    """发布：校验 → 置 published 并签署 → 旧报告替代 → 血缘 evaluate 事件 → 出箱/存证/审计。"""
    report = await session.get(MevEvalReport, report_id)
    if report is None:
        raise not_found(MODULE_EVL, "评价报告")
    dataset = await session.get(MevDataset, report.dataset_id)
    if dataset is None:
        raise not_found(MODULE_EVL, "数据集")
    if report.status != "publishable":
        raise biz(MODULE_EVL, 422, 4, "报告状态不可发布", [{"field": "status", "value": report.status}])
    if report.limited:
        raise biz(
            MODULE_EVL,
            422,
            7,
            "评价受限（覆盖率不足），不得发布",
            [{"field": "coverage", "value": str(report.coverage)}],
        )
    if report.blocked:
        raise biz(MODULE_EVL, 422, 5, "报告命中门控，禁止发布", [{"field": "gate_hits", "value": report.gate_hits}])
    if not report.evidence_complete:
        raise biz(MODULE_EVL, 422, 4, "证据链不完整，禁止发布")
    if (
        report.integrity_verdict is not None
        and report.integrity_verdict != "pass"
        and report.authenticity_verdict != "na"
    ):
        raise biz(
            MODULE_EVL,
            422,
            6,
            "完整性判定未通过时真实性必须为 na，禁止发布",
            [
                {"field": "integrity_verdict", "value": report.integrity_verdict},
                {"field": "authenticity_verdict", "value": report.authenticity_verdict},
            ],
        )
    if report.llm_report_uri and not report.explanation_confirmed_by:
        raise biz(
            MODULE_EVL,
            422,
            6,
            "AI 生成报告须先人工确认解释内容，禁止发布",
            [{"field": "llm_report_uri"}],
        )
    sections = (
        (
            await session.execute(
                select(MevReportLlmSection)
                .where(MevReportLlmSection.report_id == report_id)
                .order_by(MevReportLlmSection.section_no.asc(), MevReportLlmSection.version_no.desc())
            )
        )
        .scalars()
        .all()
    )
    latest_sections: dict[int, MevReportLlmSection] = {}
    for section in sections:
        latest_sections.setdefault(int(section.section_no), section)
    unanchored = [no for no, section in latest_sections.items() if not section.has_anchor]
    if unanchored:
        raise biz(
            MODULE_EVL,
            422,
            71,
            "LLM 报告存在无锚点段落，禁止发布",
            [{"field": "llm_sections", "value": sorted(unanchored)}],
        )
    open_dispute = (
        await session.execute(
            select(func.count())
            .select_from(MevDispute)
            .where(MevDispute.report_id == report_id, MevDispute.status.in_(OPEN_DISPUTE_STATUSES))
        )
    ).scalar() or 0
    if open_dispute:
        raise biz(MODULE_EVL, 423, 1, "报告存在未结申诉，禁止发布")
    if dataset.eval_lock == "arbitrating":
        raise biz(MODULE_EVL, 423, 1, "数据集处于仲裁锁定，禁止发布")
    if dataset.eval_lock == "evaluating":
        raise biz(MODULE_EVL, 423, 1, "数据集正在评价中，禁止发布")

    signed_by = _uuid_or_none(ctx.user_id)
    if signed_by is None:
        raise biz(MODULE_EVL, 403, 1, "发布需要用户会话：签署人取当前登录用户，服务通道不能代签")
    now = datetime.now(UTC)
    report.status = "published"
    report.signed_by = signed_by
    report.signed_by_name = ctx.username
    report.published_at = now

    superseded = (
        (
            await session.execute(
                select(MevEvalReport).where(
                    MevEvalReport.dataset_id == report.dataset_id,
                    MevEvalReport.status == "published",
                    MevEvalReport.superseded_by.is_(None),
                    MevEvalReport.report_id != report_id,
                )
            )
        )
        .scalars()
        .all()
    )
    for old in superseded:
        old.status = "superseded"
        old.superseded_by = report_id

    payload_hash = proof.event_payload_hash(
        {
            "report_id": report_id,
            "dataset_id": report.dataset_id,
            "dataset_fingerprint": report.dataset_fingerprint,
            "total_score": str(report.total_score),
            "grade": report.grade,
            "report_hash": report.report_hash,
        }
    )
    seq = await proof.append(
        session, event_type="report.publish", target_type="eval_report", target_id=report_id, payload_hash=payload_hash
    )
    report.proof_seq = seq
    await _trace_evaluate_event(session, report, dataset, payload_hash)
    await outbox.enqueue(
        session,
        event_type="eval.report.published",
        aggregate_type="eval_report",
        aggregate_id=report_id,
        payload={
            "report_id": report_id,
            "dataset_id": report.dataset_id,
            "grade": report.grade,
            "total_score": str(report.total_score),
            "published_at": now.isoformat(),
        },
        destination="platform",
    )
    task = await session.get(MevEvalTask, report.task_id)
    await notify(
        session,
        kind="report.published",
        severity="info",
        title=f"报告 {report_id} 已发布（{report.grade} 级）",
        link=f"#/eval/reports/{report_id}",
        recipient_id=task.requested_by if task else None,
        role_code=None if task and task.requested_by else ROLE_CODE_OPS,
        target_type="eval_report",
        target_id=report_id,
    )
    await audit.record(
        session,
        action="eval.publish",
        target_type="eval_report",
        target_id=report_id,
        detail={
            "dataset_id": report.dataset_id,
            "grade": report.grade,
            "superseded": [r.report_id for r in superseded],
            "proof_seq": seq,
        },
    )
    await session.commit()
    return {
        "report_id": report_id,
        "status": "published",
        "signed_by": str(signed_by) if signed_by else None,
        "published_at": now.isoformat(),
        "superseded": [r.report_id for r in superseded],
    }


async def _trace_evaluate_event(
    session: AsyncSession, report: MevEvalReport, dataset: MevDataset, payload_hash: str
) -> None:
    """发布后写血缘 evaluate 事件：优先 trace.service 提供的函数，缺失时直接落边（一期降级）。"""
    try:
        from app.modules.trace.service import record_evaluate_event

        await record_evaluate_event(
            session,
            dataset_id=dataset.dataset_id,
            dataset_fingerprint=report.dataset_fingerprint,
            target_type="eval_report",
            target_id=report.report_id,
            payload_hash=payload_hash,
        )
        return
    except ImportError:
        pass
    session.add(
        MevLineageEdge(
            edge_seq=int(datetime.now(UTC).timestamp() * 1000),
            edge_id=f"evaluate:{report.report_id}",
            dataset_id=dataset.dataset_id,
            event_type="evaluate",
            from_ref=f"dataset:{dataset.dataset_id}",
            to_ref=f"report:{report.report_id}",
            operator="mateval-engine",
            operator_version=OPERATOR_SET_VERSION,
            actor="system",
            source="pipeline",
            input_fingerprint=dataset.current_fingerprint,
            output_fingerprint=report.dataset_fingerprint,
            payload_hash=payload_hash,
            proof_seq=report.proof_seq,
            occurred_at=datetime.now(UTC),
        )
    )


async def recompute(
    ctx: RequestContext,
    session: AsyncSession,
    report_id: str,
    payload: RecomputeCreate,
) -> dict:
    """定向复算：新建 trigger_type=recompute 任务，沿用原报告锁定的四元组。"""
    report = await session.get(MevEvalReport, report_id)
    if report is None:
        raise not_found(MODULE_EVL, "评价报告")
    old_task = await session.get(MevEvalTask, report.task_id)
    if old_task is None:
        raise not_found(MODULE_EVL, "评价任务")
    dataset = await session.get(MevDataset, report.dataset_id)
    if dataset is None:
        raise not_found(MODULE_EVL, "数据集")
    if dataset.eval_lock == "arbitrating":
        raise biz(MODULE_EVL, 423, 1, "数据集处于仲裁锁定，禁止复算")
    active = (
        await session.execute(
            select(func.count())
            .select_from(MevEvalTask)
            .where(MevEvalTask.dataset_id == dataset.dataset_id, MevEvalTask.status.in_(ACTIVE_TASK_STATUSES))
        )
    ).scalar() or 0
    if active:
        raise biz(MODULE_EVL, 409, 1, "同数据集已有进行中的评价任务")
    indicators = payload.indicators or None
    if indicators is not None and (not indicators or any(not isinstance(i, str) for i in indicators)):
        raise biz(
            MODULE_EVL,
            400,
            1,
            "indicators 非法：须为指标 ID 列表或缺省",
            [{"field": "indicators", "value": indicators}],
        )
    task = await _insert_task(
        session,
        dataset=dataset,
        scope=list(old_task.scope or DIMENSIONS),
        trigger_type="recompute",
        weight_profile_id=old_task.weight_profile_id,
        weight_profile_version=old_task.weight_profile_version,
        dict_ver=old_task.dict_ver,
        sampling_plan_id=old_task.sampling_plan_id,
        sampling_plan_version=old_task.sampling_plan_version,
        priority=old_task.priority,
        requested_by=_uuid_or_none(ctx.user_id),
        carried_from_task_id=old_task.task_id,
        targeted_indicators=indicators,
    )
    await audit.record(
        session,
        action="eval.recompute",
        target_type="eval_report",
        target_id=report_id,
        detail={"task_id": task.task_id, "indicators": indicators, "reason": payload.reason or ""},
    )
    await outbox.enqueue(
        session,
        event_type="eval.task.created",
        aggregate_type="eval_task",
        aggregate_id=task.task_id,
        payload={
            "task_id": task.task_id,
            "dataset_id": dataset.dataset_id,
            "carried_from_task_id": old_task.task_id,
            "trigger_type": "recompute",
        },
        destination="platform",
    )
    await session.commit()
    driver = await _start_driver(task.task_id)
    return {
        "task_id": task.task_id,
        "status": task.status,
        "status_url": f"/api/v1/eval/tasks/{task.task_id}",
        "carried_from_task_id": old_task.task_id,
        "driver": driver,
    }


def _report_explanation_base(report: MevEvalReport) -> dict:
    """由报告字段构造确定性解释骨架（不依赖流水线内存态）。"""
    total = float(report.total_score) if report.total_score is not None else None
    parts = []
    if total is not None:
        parts.append(f"总分 {total:.4f}，等级 {report.grade}")
    parts.append(f"覆盖率 {float(report.coverage or 0):.2f}，置信度 {float(report.confidence or 0):.2f}")
    weak: list[str] = []
    for dim, info in (report.dim_scores or {}).items():
        if not isinstance(info, dict):
            continue
        score = info.get("score")
        cov = info.get("coverage", 0)
        if score is None:
            weak.append(f"{dim} 维度无可评指标（覆盖率 {float(cov or 0):.2f}）")
        elif float(score) < 0.60:
            weak.append(f"{dim} 维度得分 {float(score):.4f} 低于合格线")
    if weak:
        parts.append("扣分归因：" + "；".join(weak))
    if report.gate_hits:
        parts.append("命中门控，已阻断发布")
    suggestions = [p.get("action") for p in (report.improvement_plan or []) if isinstance(p, dict) and p.get("action")]
    return {
        "source": "builtin",
        "summary": "。".join(parts) + "。",
        "attribution": weak,
        "gate_notes": report.gate_hits or [],
        "missing_inputs": [],
        "suggestions": suggestions[:10],
        "generated_at": datetime.now(UTC).isoformat(),
    }


async def explain_report(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    report_id: str,
    *,
    with_citations: bool = False,
) -> dict:
    """生成/刷新报告解释（二期 §6.2）：LLM 可用则润色，不可用保留确定性文本。

    `with_citations=true` 时检索 RAGFlow 前 5 条，返回 `citations` 与 `citations_status`；
    未配置时引用为空且状态为 disabled，解释正文照常返回。
    """
    report = await _get_scoped_report(ctx, request, session, report_id)
    base = _report_explanation_base(report)
    channel_used = "builtin"
    summary = base["summary"]
    try:
        from app.common.llm import chat as llm_chat

        entry = await llm_chat(
            [
                {
                    "role": "system",
                    "content": "你是材料数据可信度评价助手。基于给定要点写一段不超过 300 字的解释，不加新事实。",
                },
                {"role": "user", "content": base["summary"]},
            ],
            max_tokens=400,
            timeout=60.0,
        )
        content = (entry.get("content") or "").strip()
        if content:
            summary = content
            base["source"] = "llm"
            channel_used = str(entry.get("channel") or "llm")
    except Exception as exc:  # noqa: BLE001 —— LLM 不可用按降级，不阻断解释生成
        channel_used = f"builtin ({type(exc).__name__})"

    citations: list[dict] = []
    citations_status = "disabled"
    if with_citations:
        from app.common import ragflow

        citations, citations_status = await ragflow.retrieve(summary[:500], limit=5)

    explanation = {
        **base,
        "summary": summary,
        "citations": citations,
        "citations_status": citations_status,
        "channel_used": channel_used,
    }
    report.explanation = explanation
    await audit.record(
        session,
        action="eval.explanation.generate",
        target_type="eval_report",
        target_id=report_id,
        detail={
            "with_citations": with_citations,
            "citations": len(citations),
            "citations_status": citations_status,
            "channel_used": channel_used,
        },
    )
    await session.commit()
    return {"report_id": report_id, "explanation": explanation}


async def confirm_explanation(ctx: RequestContext, session: AsyncSession, report_id: str) -> dict:
    report = await session.get(MevEvalReport, report_id)
    if report is None:
        raise not_found(MODULE_EVL, "评价报告")
    report.explanation_confirmed_by = _uuid_or_none(ctx.user_id)
    await audit.record(
        session,
        action="eval.explanation.confirm",
        target_type="eval_report",
        target_id=report_id,
        detail={"confirmed_by": ctx.user_id},
    )
    await session.commit()
    return {"report_id": report_id, "explanation_confirmed_by": ctx.user_id}


async def sample_recompute(ctx: RequestContext, session: AsyncSession, ratio: float) -> dict:
    """复算抽检：随机抽 N 份已发布报告建复算任务；只记录偏差比较，不自动发布。"""
    if not (0 < ratio <= 1):
        raise biz(MODULE_EVL, 400, 1, "ratio 非法：须在 (0, 1] 区间", [{"field": "ratio", "value": ratio}])
    rows = (
        (
            await session.execute(
                select(MevEvalReport)
                .where(MevEvalReport.status == "published")
                .order_by(MevEvalReport.published_at.desc())
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return {"created": [], "sampled": 0, "total_published": 0}
    count = max(1, math.ceil(len(rows) * ratio))
    picked = random.sample(list(rows), min(count, len(rows)))
    created: list[dict] = []
    for report in picked:
        dataset = await session.get(MevDataset, report.dataset_id)
        old_task = await session.get(MevEvalTask, report.task_id)
        if dataset is None or old_task is None or dataset.eval_lock != "none":
            continue
        active = (
            await session.execute(
                select(func.count())
                .select_from(MevEvalTask)
                .where(MevEvalTask.dataset_id == dataset.dataset_id, MevEvalTask.status.in_(ACTIVE_TASK_STATUSES))
            )
        ).scalar() or 0
        if active:
            continue
        task = await _insert_task(
            session,
            dataset=dataset,
            scope=list(old_task.scope or DIMENSIONS),
            trigger_type="recompute",
            weight_profile_id=old_task.weight_profile_id,
            weight_profile_version=old_task.weight_profile_version,
            dict_ver=old_task.dict_ver,
            sampling_plan_id=old_task.sampling_plan_id,
            sampling_plan_version=old_task.sampling_plan_version,
            priority="low",
            requested_by=_uuid_or_none(ctx.user_id),
            carried_from_task_id=old_task.task_id,
        )
        created.append({"task_id": task.task_id, "report_id": report.report_id})
    await audit.record(
        session,
        action="eval.sample",
        target_type="eval_report",
        target_id=",".join(c["report_id"] for c in created) or None,
        detail={"ratio": ratio, "created": created},
    )
    if created:
        await notify(
            session,
            kind="recompute.sample",
            role_code=ROLE_CODE_OPS,
            severity="info",
            title=f"复算抽检已创建 {len(created)} 个任务",
            body="抽检复算只比较偏差并记录，不自动发布",
            target_type="eval_task",
            target_id=created[0]["task_id"],
        )
    await session.commit()
    for item in created:
        await _start_driver(item["task_id"])
    return {"created": created, "sampled": len(created), "total_published": len(rows)}


async def create_task_internal(
    session: AsyncSession,
    *,
    dataset_id: str,
    scope: list[str] | None = None,
    trigger_type: str = "manual",
    priority: str = "normal",
    requested_by: str | None = None,
    targeted_indicators: list[str] | None = None,
    callback_url: str | None = None,
    idempotency_key: str | None = None,
) -> dict:
    """兄弟模块（复现回填 / 申诉复评 / AIU 评分）的内部创建入口。

    与 HTTP 入口 create_task 同一校验与落库路径；用服务身份构造上下文，
    不走幂等缓存（调用方自带幂等键时透传）。targeted_indicators 一期由
    scope 收窄表达（调用方传 scope=["REP"] 等），此处仅透传不落列。
    """
    from app.auth.core import RequestContext

    ctx = RequestContext(
        user_id=requested_by or "",
        username="service",
        actor_type="service",
        permissions=["*"],
        pages=[],
        nav=[],
        is_admin=True,
        identity={},
        token="",
        auth_mode="service",
    )
    payload = EvalTaskCreate(
        dataset_id=dataset_id,
        scope=list(scope) if scope else ["TRU", "GEN", "REL", "REP", "AIU"],
        trigger_type=trigger_type,
        priority=priority,
        callback_url=callback_url,
        idempotency_key=idempotency_key,
    )
    return await create_task(ctx, None, session, payload, idempotency_key)


# —— 列表统计：任务与报告的原型 eval-tasks / eval-reports 统计条（不分页）。


async def task_stats(ctx: RequestContext, request: Any, session: AsyncSession) -> dict:
    """任务统计：总数、执行中/待执行/已挂起/今日成功/今日失败 + 按天分组。

    口径与列表一致，均为当前数据范围；今日按 UTC 自然日切分。
    """
    node_ids = await _scope_node_ids(request, ctx)
    if node_ids == []:
        return {
            "total": 0,
            "running": 0,
            "pending": 0,
            "waiting_review": 0,
            "suspended": 0,
            "today_succeeded": 0,
            "today_failed": 0,
        }
    await _authorize_scope(session, ctx, node_ids)
    base = _scoped_query(
        select(MevEvalTask.status, func.count()).select_from(MevEvalTask),
        MevEvalTask.dataset_id == MevDataset.dataset_id,
        node_ids,
        ctx,
    ).group_by(MevEvalTask.status)
    counts = {status: int(n) for status, n in (await session.execute(base)).all()}
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    today_rows = (
        _scoped_query(
            select(MevEvalTask.status, func.count()).select_from(MevEvalTask),
            MevEvalTask.dataset_id == MevDataset.dataset_id,
            node_ids,
            ctx,
        )
        .where(MevEvalTask.finished_at >= today)
        .group_by(MevEvalTask.status)
    )
    today_counts = {status: int(n) for status, n in (await session.execute(today_rows)).all()}
    return {
        "total": sum(counts.values()),
        "pending": counts.get("pending", 0),
        "running": counts.get("running", 0),
        "waiting_review": counts.get("waiting_review", 0),
        "suspended": counts.get("suspended", 0),
        "today_succeeded": today_counts.get("succeeded", 0),
        "today_failed": today_counts.get("failed", 0) + today_counts.get("timeout", 0),
    }


async def report_stats(ctx: RequestContext, request: Any, session: AsyncSession) -> dict:
    """报告统计：总量、已生效/审批中/草稿、近 30 天门控命中与平均可信度。"""
    node_ids = await _scope_node_ids(request, ctx)
    if node_ids == []:
        return {
            "total": 0,
            "published": 0,
            "in_review": 0,
            "draft": 0,
            "gate_hits_30d": 0,
            "avg_confidence": None,
        }
    await _authorize_scope(session, ctx, node_ids)
    grouped = _scoped_query(
        select(MevEvalReport.status, func.count()).select_from(MevEvalReport),
        MevEvalReport.dataset_id == MevDataset.dataset_id,
        node_ids,
        ctx,
    ).group_by(MevEvalReport.status)
    counts = {status: int(n) for status, n in (await session.execute(grouped)).all()}
    since = datetime.now(UTC) - timedelta(days=30)
    hit_rows = _scoped_query(
        select(func.count()).select_from(MevEvalReport),
        MevEvalReport.dataset_id == MevDataset.dataset_id,
        node_ids,
        ctx,
    ).where(MevEvalReport.created_at >= since, MevEvalReport.blocked.is_(True))
    hits = int((await session.execute(hit_rows)).scalar() or 0)
    avg_row = _scoped_query(
        select(func.avg(MevEvalReport.confidence)).select_from(MevEvalReport),
        MevEvalReport.dataset_id == MevDataset.dataset_id,
        node_ids,
        ctx,
    ).where(MevEvalReport.status == "published")
    avg = (await session.execute(avg_row)).scalar()
    return {
        "total": sum(counts.values()),
        "published": counts.get("published", 0),
        "in_review": counts.get("in_review", 0) + counts.get("publishable", 0),
        "draft": counts.get("draft", 0),
        "gate_hits_30d": hits,
        "avg_confidence": float(avg) if avg is not None else None,
    }


async def task_operators(ctx: RequestContext, request: Any, session: AsyncSession, task_id: str) -> dict:
    """算子执行报告：按算子@版本聚合指标数、平均耗时与加入/剔除状态。"""
    from app.models.meta import MevOperator

    task = await _get_scoped_task(ctx, request, session, task_id)
    rows = (
        await session.execute(
            select(
                MevIndicatorResult.operator_id,
                MevIndicatorResult.operator_version,
                func.count(),
                func.avg(MevIndicatorResult.duration_ms),
                func.sum(case((MevIndicatorResult.na_flag.is_(True), 1), else_=0)),
            )
            .where(MevIndicatorResult.task_id == task_id, MevIndicatorResult.dataset_id == task.dataset_id)
            .group_by(MevIndicatorResult.operator_id, MevIndicatorResult.operator_version)
        )
    ).all()
    operator_ids = {r[0] for r in rows}
    ops = {}
    if operator_ids:
        ops = {
            (o.operator_id, o.version): o
            for o in (await session.execute(select(MevOperator).where(MevOperator.operator_id.in_(operator_ids))))
            .scalars()
            .all()
        }
    items = []
    for operator_id, version, count, avg_ms, na_count in rows:
        op = ops.get((operator_id, version))
        items.append(
            {
                "operator_id": operator_id,
                "operator_version": version,
                "name": op.name if op else operator_id,
                "resource_class": op.resource_class if op else "cpu",
                "needs_gpu": bool(op.needs_gpu) if op else False,
                "duration_ms": round(float(avg_ms), 1) if avg_ms is not None else None,
                "output_count": int(count),
                "na_count": int(na_count or 0),
                "status": "succeeded" if task.status in ("succeeded", "waiting_review") else task.status,
            }
        )
    return {
        "task_id": task_id,
        "operator_set_version": OPERATOR_SET_VERSION,
        "workflow_id": task.temporal_workflow_id,
        "run_id": task.temporal_run_id,
        "operators": items,
    }


async def task_logs(ctx: RequestContext, request: Any, session: AsyncSession, task_id: str) -> dict:
    """任务日志：由阶段流转与任务字段合成的日志行（含任务 ID、阶段名与错误）。"""
    task = await _get_scoped_task(ctx, request, session, task_id)
    stages = (
        (
            await session.execute(
                select(MevEvalTaskStage)
                .where(MevEvalTaskStage.task_id == task_id)
                .order_by(MevEvalTaskStage.started_at.asc().nulls_last(), MevEvalTaskStage.stage.asc())
            )
        )
        .scalars()
        .all()
    )
    lines: list[dict] = [
        {
            "ts": _iso(task.created_at),
            "level": "INFO",
            "stage": "prepare",
            "message": f"任务创建 trigger={task.trigger_type} priority={task.priority} status={task.status}",
        }
    ]
    for stage in stages:
        level = "ERROR" if stage.status == "failed" else "INFO"
        msg = f"阶段 {stage.stage} {stage.status}"
        detail = stage.detail or {}
        note = detail.get("note") if isinstance(detail, dict) else None
        if note:
            msg += f"：{note}"
        if stage.error_code:
            msg += f"（{stage.error_code}）"
        lines.append(
            {
                "ts": _iso(stage.started_at or stage.finished_at),
                "level": level,
                "stage": stage.stage,
                "message": msg,
            }
        )
    if task.error_code:
        lines.append(
            {
                "ts": _iso(task.finished_at),
                "level": "ERROR",
                "stage": task.stage,
                "message": f"{task.error_code}：{task.error_message or ''}".strip(),
            }
        )
    text = "\n".join(f"[{ln['ts'] or '-'}] {ln['level']} {ln['stage'] or '-'} {ln['message']}" for ln in lines)
    return {
        "task_id": task_id,
        "workflow_id": task.temporal_workflow_id,
        "run_id": task.temporal_run_id,
        "lines": lines,
        "text": text,
    }


async def retry_task(ctx: RequestContext, request: Any, session: AsyncSession, task_id: str) -> dict:
    """失败/超时/取消的任务按原数据集再发起一次评价（沿用原任务的触发方式）。"""
    task = await _get_scoped_task(ctx, request, session, task_id)
    if task.status not in ("failed", "timeout", "cancelled"):
        raise biz(MODULE_EVL, 400, 1, "仅失败/超时/取消的任务可重试")
    payload = EvalTaskCreate(
        dataset_id=task.dataset_id,
        scope=list(task.scope or DIMENSIONS),
        trigger_type=task.trigger_type if task.trigger_type in TRIGGER_TYPES else "manual",
        priority=task.priority,
        weight_profile_id=task.weight_profile_id,
        weight_profile_version=task.weight_profile_version,
        sampling_plan_id=task.sampling_plan_id,
        sampling_plan_version=task.sampling_plan_version,
    )
    return await create_task(ctx, request, session, payload, None)


async def batch_create_tasks(ctx: RequestContext, request: Any, session: AsyncSession, payload: Any) -> dict[str, Any]:
    """批量发起评价：逐数据集复用 create_task，单条失败不影响其余（返回成功/失败清单）。"""
    created_items: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for dataset_id in payload.dataset_ids:
        body = EvalTaskCreate(
            dataset_id=dataset_id,
            scope=list(payload.scope),
            trigger_type=payload.trigger_type,
            priority=payload.priority,
            weight_profile_id=payload.weight_profile_id,
            weight_profile_version=payload.weight_profile_version,
        )
        try:
            data = await create_task(ctx, request, session, body, None)
            created_items.append(
                {"dataset_id": dataset_id, "task_id": data.get("task_id"), "status": data.get("status")}
            )
        except Exception as exc:  # noqa: BLE001 —— 逐条失败原因回传，不中断整批
            failed.append({"dataset_id": dataset_id, "reason": str(exc)})
    return {
        "requested": len(payload.dataset_ids),
        "created": len(created_items),
        "failed_count": len(failed),
        "items": created_items,
        "failed": failed,
    }


def export_tasks_csv(items: list[dict]) -> bytes:
    """任务清单 CSV（带 UTF-8 BOM，便于 Excel 直接打开）。"""
    import csv
    import io

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["任务号", "数据集", "数据集标题", "节点", "触发方式", "状态", "阶段", "进度", "创建时间", "完成时间", "错误码"]
    )
    for it in items:
        writer.writerow(
            [
                it.get("task_id"),
                it.get("dataset_id"),
                it.get("dataset_title") or "",
                it.get("node_name") or it.get("node_id") or "",
                it.get("trigger_type") or "",
                it.get("status") or "",
                it.get("stage") or "",
                it.get("progress"),
                it.get("created_at") or "",
                it.get("finished_at") or "",
                it.get("error_code") or "",
            ]
        )
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def export_reports_csv(items: list[dict]) -> bytes:
    """报告清单 CSV（UTF-8 BOM）。"""
    import csv
    import io

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "报告号",
            "数据集",
            "数据集名称",
            "节点",
            "等级",
            "总分",
            "置信度",
            "覆盖率",
            "状态",
            "受限",
            "发布时间",
            "签署人",
        ]
    )
    for it in items:
        writer.writerow(
            [
                it.get("report_id"),
                it.get("dataset_id"),
                it.get("dataset_title") or "",
                it.get("node_name") or "",
                it.get("grade") or "",
                it.get("total_score"),
                it.get("confidence"),
                it.get("coverage"),
                it.get("status") or "",
                "是" if it.get("limited") else "否",
                it.get("published_at") or "",
                it.get("signed_by_name") or "",
            ]
        )
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")
