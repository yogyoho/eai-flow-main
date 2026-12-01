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
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import false as sa_false
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common import audit, idempotency, outbox, proof
from app.common.errors import MODULE_EVL, biz, not_found
from app.common.hashing import canonical_json
from app.common.objectstore import get_object_store
from app.db.engine import set_scope
from app.models.eval import MevEvalReport, MevEvalTask, MevEvalTaskStage, MevIndicatorResult
from app.models.lineage import MevDataset, MevLineageEdge, MevNodeRegistry
from app.models.meta import MevConfigProfile, MevDictRelease, MevIndicatorCard
from app.models.ops import MevDispute, MevNotification
from app.modules.engine.schemas import (
    EvalTaskCreate,
    RecomputeCreate,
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

    task = await _insert_task(
        session,
        dataset=dataset,
        scope=scope,
        trigger_type=trigger_type,
        weight_profile_id=weight_profile.profile_id,
        weight_profile_version=weight_profile.version,
        dict_ver=release.dict_ver,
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
    for item in items:
        item.update(meta.get(item["dataset_id"], {}))
        item["trigger_type"] = triggers.get(item["task_id"])
    return items, int(total)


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
    triggers = await _trigger_map(session, {report.task_id})
    report_data["trigger_type"] = triggers.get(report.task_id)
    return {
        "report": report_data,
        "results": [result_to_dict(r) for r in results],
        "versions": [
            {
                "report_id": r.report_id,
                "version": r.report_id.split("@v")[-1],
                "status": r.status,
                "grade": r.grade,
                "published_at": r.published_at.isoformat() if r.published_at else None,
                "superseded_by": r.superseded_by,
            }
            for r in versions
        ],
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
