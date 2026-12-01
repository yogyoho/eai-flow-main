"""AI 可用性服务（详细设计 §7.6）。

- 依赖产物：dataset_fingerprint 必须匹配该数据集某个已登记版本指纹（不匹配 → 422 MEV-AIU-42201）；
  每类 kind 由独立归一化器提取 summary；（dataset_id, kind, source_system, external_ref）唯一，
  重复上报按 409 幂等返回已有行。
- 评分不建第二套结果表：POST /aiu/scores 只创建 scope=["AIU"] 的评价任务（转调评价引擎）。
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common import audit
from app.common.errors import MODULE_AIU, biz, not_found
from app.models.aiu import MevAiuDependency
from app.models.eval import MevEvalTask, MevIndicatorResult
from app.models.lineage import MevDataset, MevDatasetVersion
from app.modules.aiu.schemas import DEPENDENCY_KINDS, DependencyCreate, ScoreCreate

logger = logging.getLogger("mateval.aiu")


def _uuid_or_none(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError):
        return None


async def _set_rls(session: AsyncSession, ctx: RequestContext) -> None:
    from app.db.engine import set_scope

    await set_scope(session, is_admin=ctx.is_admin, node_ids=[], can_high_value=ctx.can("mateval:highvalue"))


async def dataset_node_filter(session: AsyncSession, request: Any, ctx: RequestContext) -> list[str] | None:
    """None=不过滤；[]=全拒；否则节点标识白名单（"*dept*" 按部门映射展开）。"""
    from app.auth.deps import dataset_scope
    from app.models.lineage import MevNodeRegistry

    node_ids = await dataset_scope(request, ctx)
    if node_ids is None:
        return None
    if not node_ids or node_ids != ["*dept*"]:
        return list(node_ids)
    dept_ids = {u for u in (_uuid_or_none(d) for d in (ctx.identity.get("dept_ids") or [])) if u}
    own = _uuid_or_none(ctx.identity.get("dept_id"))
    if own:
        dept_ids.add(own)
    if not dept_ids:
        return []
    rows = (
        (await session.execute(select(MevNodeRegistry.node_id).where(MevNodeRegistry.owner_dept_id.in_(dept_ids))))
        .scalars()
        .all()
    )
    return list(rows)


def normalize_summary(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """每类 kind 的归一化器：把来源载荷提取成 summary；取不到的指标列入 missing。"""
    summary: dict[str, Any] = {}
    missing: list[str] = []

    def take_number(*names: str) -> float | None:
        for n in names:
            v = payload.get(n)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return float(v)
        return None

    if kind == "template_validation":
        checked, passed = take_number("checked_instances", "total_instances"), take_number("passed_instances")
        if checked and passed is not None:
            summary["pass_rate"] = round(passed / checked, 4)
            summary["checked_instances"], summary["passed_instances"] = checked, passed
        elif isinstance(payload.get("pass_rate"), (int, float)):
            summary["pass_rate"] = round(float(payload["pass_rate"]), 4)
        else:
            missing.append("pass_rate")
    elif kind == "contamination_check":
        for key in ("duplicate_ratio", "sensitive_hits"):
            v = take_number(key)
            if v is not None:
                summary[key] = v
            else:
                missing.append(key)
    elif kind == "annotation_audit":
        # 指标卡 AIU-03 的公式是「一致样本 ÷ 抽检样本」，来源也可能直接给准确率/F1：
        # 有计数就落计数并推导一致率，缺什么就列进 missing，不替来源编数字。
        sampled, agreed = take_number("sampled_items"), take_number("agreed_samples")
        if sampled is not None and sampled > 0 and agreed is not None:
            summary["sampled_items"] = int(sampled) if sampled.is_integer() else sampled
            summary["agreed_samples"] = int(agreed) if agreed.is_integer() else agreed
            summary["agreement_rate"] = round(agreed / sampled, 4)
        accuracy = take_number("accuracy")
        if accuracy is not None:
            summary["accuracy"] = accuracy
        elif "agreement_rate" in summary:
            summary["accuracy"] = summary["agreement_rate"]
        else:
            missing.append("accuracy")
        f1 = take_number("f1")
        if f1 is not None:
            summary["f1"] = f1
        else:
            missing.append("f1")
    elif kind == "modality_alignment":
        pair_total, paired = take_number("pair_total", "total_pairs"), take_number("paired")
        ratio = take_number("pair_ratio")
        if ratio is None and pair_total and paired is not None:
            ratio = round(paired / pair_total, 4)
        pair_correct = take_number("pair_correct")
        if ratio is not None:
            summary["pair_ratio"] = ratio
        else:
            missing.append("pair_ratio")
        if pair_correct is not None:
            summary["pair_correct"] = pair_correct
        else:
            missing.append("pair_correct")
    return {"summary": summary, "missing": missing, "payload_keys": sorted(payload.keys())}


def dependency_summary(row: MevAiuDependency) -> dict[str, Any]:
    """依赖摘要的读取口径：兼容归一化包装与平铺两种落库形态。

    `receive_dependency` 落的是 `normalize_summary` 的完整结果
    （`{"summary": {...}, "missing": [...]}`），而早期/外部直写可能是平铺 dict。
    读摘要一律走这里，避免算子层各自 `.get(...)` 时对不上包装层。
    """
    raw = row.summary or {}
    inner = raw.get("summary")
    return dict(inner) if isinstance(inner, dict) else dict(raw)


def _dep_dict(row: MevAiuDependency) -> dict[str, Any]:
    return {
        "id": row.id,
        "dataset_id": row.dataset_id,
        "dataset_fingerprint": row.dataset_fingerprint,
        "kind": row.kind,
        "source_system": row.source_system,
        "source_version": row.source_version,
        "external_ref": row.external_ref,
        "payload": row.payload,
        "summary": row.summary,
        "evidence_uri": row.evidence_uri,
        "received_by": row.received_by,
        "received_at": row.received_at,
    }


async def receive_dependency(
    session: AsyncSession, *, ctx: RequestContext, body: DependencyCreate
) -> tuple[dict[str, Any], bool]:
    """登记依赖产物；返回 (行字典, 是否重复上报)。"""
    if body.kind not in DEPENDENCY_KINDS:
        raise biz(
            MODULE_AIU,
            400,
            1,
            "依赖类型不支持",
            [{"field": "kind", "value": body.kind, "allowed": list(DEPENDENCY_KINDS)}],
        )
    ds = await session.get(MevDataset, body.dataset_id)
    if ds is None:
        raise not_found(MODULE_AIU, "数据集")

    existing = (
        await session.execute(
            select(MevAiuDependency).where(
                MevAiuDependency.dataset_id == body.dataset_id,
                MevAiuDependency.kind == body.kind,
                MevAiuDependency.source_system == body.source_system,
                MevAiuDependency.external_ref == body.external_ref,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return _dep_dict(existing), True  # 幂等：路由层按 409 返回已有行

    matched = ds.current_fingerprint == body.dataset_fingerprint
    if not matched:
        ver = (
            await session.execute(
                select(MevDatasetVersion).where(
                    MevDatasetVersion.dataset_id == body.dataset_id,
                    MevDatasetVersion.fingerprint == body.dataset_fingerprint,
                )
            )
        ).scalar_one_or_none()
        matched = ver is not None
    if not matched:
        raise biz(
            MODULE_AIU,
            422,
            1,
            "dataset_fingerprint 与该数据集任何已登记版本指纹不匹配",
            [{"field": "dataset_fingerprint", "value": body.dataset_fingerprint}],
        )

    normalized = normalize_summary(body.kind, body.payload)
    row = MevAiuDependency(
        dataset_id=body.dataset_id,
        dataset_fingerprint=body.dataset_fingerprint,
        kind=body.kind,
        source_system=body.source_system,
        source_version=body.source_version,
        external_ref=body.external_ref,
        payload=body.payload,
        summary=normalized,
        evidence_uri=body.evidence_uri,
        received_by=_uuid_or_none(ctx.user_id),
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        action="aiu.dependency.receive",
        target_type="aiu_dependency",
        target_id=str(row.id),
        detail={
            "kind": body.kind,
            "source_system": body.source_system,
            "external_ref": body.external_ref,
            "missing": normalized["missing"],
        },
    )
    await session.commit()
    return _dep_dict(row), False


async def list_dependencies(
    session: AsyncSession,
    *,
    request: Any,
    ctx: RequestContext,
    page: int,
    page_size: int,
    dataset_id: str | None,
    kind: str | None,
) -> tuple[list[dict[str, Any]], int]:
    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        return [], 0
    await _set_rls(session, ctx)
    stmt = select(MevAiuDependency).join(MevDataset, MevDataset.dataset_id == MevAiuDependency.dataset_id)
    count_stmt = (
        select(func.count())
        .select_from(MevAiuDependency)
        .join(MevDataset, MevDataset.dataset_id == MevAiuDependency.dataset_id)
    )
    if node_filter is not None:
        stmt = stmt.where(MevDataset.node_id.in_(node_filter))
        count_stmt = count_stmt.where(MevDataset.node_id.in_(node_filter))
    for col, val in ((MevAiuDependency.dataset_id, dataset_id), (MevAiuDependency.kind, kind)):
        if val:
            stmt = stmt.where(col == val)
            count_stmt = count_stmt.where(col == val)
    total = (await session.execute(count_stmt)).scalar() or 0
    rows = (
        (
            await session.execute(
                stmt.order_by(MevAiuDependency.received_at.desc(), MevAiuDependency.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_dep_dict(r) for r in rows], int(total)


async def create_score(
    session: AsyncSession, *, ctx: RequestContext, body: ScoreCreate, idempotency_key: str | None = None
) -> dict[str, Any]:
    """创建 scope=["AIU"] 的评价任务：转调评价引擎（兄弟模块，运行时导入）。"""
    await _set_rls(session, ctx)
    if await session.get(MevDataset, body.dataset_id) is None:
        raise not_found(MODULE_AIU, "数据集")
    from app.modules.engine import create_task as engine_create_task

    # 签名假设：async create_task(session, *, dataset_id, scope, trigger_type, requested_by=None,
    #           idempotency_key=None, callback_url=None) -> dict；只增行不提交，由本事务统一 commit。
    task = await engine_create_task(
        session,
        dataset_id=body.dataset_id,
        scope=["AIU"],
        trigger_type="manual",
        requested_by=ctx.user_id or None,
        idempotency_key=idempotency_key,
    )
    await audit.record(
        session,
        action="aiu.score.create",
        target_type="eval_task",
        target_id=str((task or {}).get("task_id")),
        detail={"scope": ["AIU"], "dataset_id": body.dataset_id},
    )
    await session.commit()
    return task or {}


async def get_score(session: AsyncSession, *, request: Any, ctx: RequestContext, task_id: str) -> dict[str, Any]:
    """评价任务详情的 AIU 视图：任务行 + scope=[AIU] 的指标结果（不建第二套结果表）。"""
    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        raise not_found(MODULE_AIU, "评价任务")
    stmt = (
        select(MevEvalTask)
        .join(MevDataset, MevDataset.dataset_id == MevEvalTask.dataset_id)
        .where(MevEvalTask.task_id == task_id)
    )
    if node_filter is not None:
        stmt = stmt.where(MevDataset.node_id.in_(node_filter))
    task = (await session.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise not_found(MODULE_AIU, "评价任务")
    results = (
        (
            await session.execute(
                select(MevIndicatorResult)
                .where(MevIndicatorResult.task_id == task_id, MevIndicatorResult.indicator_id.like("AIU-%"))
                .order_by(MevIndicatorResult.indicator_id)
            )
        )
        .scalars()
        .all()
    )
    result_items = [
        {
            "result_id": r.result_id,
            "indicator_id": r.indicator_id,
            "indicator_version": r.indicator_version,
            "operator_id": r.operator_id,
            "operator_version": r.operator_version,
            "score": None if r.score is None else float(r.score),
            "verdict": r.verdict,
            "na_flag": r.na_flag,
            "na_reason": r.na_reason,
            "raw_value": r.raw_value,
            "rule_hits": r.rule_hits,
            "evidence_uri": r.evidence_uri,
            "chain_complete": r.chain_complete,
            "computed_at": r.computed_at,
        }
        for r in results
    ]
    return {
        "task": {
            "task_id": task.task_id,
            "dataset_id": task.dataset_id,
            "dataset_fingerprint": task.dataset_fingerprint,
            "scope": task.scope,
            "trigger_type": task.trigger_type,
            "status": task.status,
            "stage": task.stage,
            "progress": None if task.progress is None else float(task.progress),
            "created_at": task.created_at,
            "finished_at": task.finished_at,
        },
        "results": result_items,
    }


async def readiness(session: AsyncSession, *, request: Any, ctx: RequestContext, dataset_id: str) -> dict[str, Any]:
    """P2 占位：按四类依赖的最新到货给布尔。"""
    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        raise not_found(MODULE_AIU, "数据集")
    if await session.get(MevDataset, dataset_id) is None:
        raise not_found(MODULE_AIU, "数据集")
    kinds: dict[str, Any] = {}
    for kind in DEPENDENCY_KINDS:
        latest = (
            await session.execute(
                select(MevAiuDependency)
                .where(MevAiuDependency.dataset_id == dataset_id, MevAiuDependency.kind == kind)
                .order_by(MevAiuDependency.received_at.desc(), MevAiuDependency.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        kinds[kind] = {
            "ready": latest is not None,
            "latest_id": latest.id if latest else None,
            "received_at": latest.received_at if latest else None,
            "summary": dependency_summary(latest) if latest else None,
        }
    return {
        "dataset_id": dataset_id,
        "kinds": kinds,
        "all_ready": all(v["ready"] for v in kinds.values()),
        "note": "P2 占位：布尔基于最新依赖，权重化评分见评价任务 AIU 维度",
    }
