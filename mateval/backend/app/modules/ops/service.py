"""运营后台服务（详细设计 §7.8）。

争议仲裁：内置状态机 `open → evidence_review → arbitrating → resolved | rejected`，
申请人可 withdraw（MATEVAL_DISPUTE_FLOW_MODE=builtin，缺省）。workflow 模式留桩二期。
受理即把数据集 eval_lock 置为 arbitrating（禁止发布与复算），结论/撤回时解锁为 none。

复核记录存审计（action=dispute.evidence_review，target=dispute），详情接口从 mev_audit_log 回放。
upheld 仲裁经兄弟模块评价引擎创建 trigger_type="appeal" 的定向复评任务（运行时导入）。
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common import audit
from app.common.errors import MODULE_OPS, biz, not_found
from app.common.outbox import enqueue as outbox_enqueue
from app.config import get_settings
from app.models.audit import MevAuditLog, MevEventOutbox
from app.models.eval import MevEvalReport, MevEvalTask, MevReviewTask
from app.models.lineage import MevDataset, MevNodeRegistry
from app.models.meta import MevConfigProfile
from app.models.ops import (
    MevBatchSchedule,
    MevContribution,
    MevDispute,
    MevReevalPolicy,
)
from app.models.rel import MevReproTask
from app.models.value import MevEnablementFeedback, MevUsageEvent
from app.modules.notify.service import emit as notify_emit

ARBITER_ROLE = "arbitrator"  # 通知仲裁角色的 role_code（EAI 角色注册表中的仲裁员）
DISPUTE_SLA_HOURS = 120
OPEN_STATUSES = ("open", "evidence_review", "arbitrating")
SYSTEM_ACTOR = uuid.UUID(int=0)  # 服务通道无用户身份时 created_by 等 NOT NULL 列的系统占位
REVIEW_KINDS = ("eval_sample", "gate_hit", "low_confidence", "gen_assay", "publish_approval", "recompute_check")
BATCH_RUN_LIMIT = 200
GATE_WINDOW_DAYS = 90


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid(value: Any) -> uuid.UUID | None:
    if value in (None, ""):
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def dump(obj: Any, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out = {attr.key: _jsonable(getattr(obj, attr.key)) for attr in sa.inspect(obj).mapper.column_attrs}
    if extra:
        out.update(extra)
    return out


async def scoped_node_ids(session: AsyncSession, request: Any, ctx: RequestContext) -> list[str] | None:
    """数据范围（公约）：None=不过滤；[]=全拒；"*dept*" 按节点归属部门 ∈ 用户部门解析。"""
    from app.auth.deps import dataset_scope

    raw = await dataset_scope(request, ctx)
    if raw is None or not raw:
        return raw
    if raw == ["*dept*"]:
        dept_ids: set[uuid.UUID] = set()
        for d in ctx.identity.get("dept_ids") or []:
            u = _uuid(d)
            if u:
                dept_ids.add(u)
        u = _uuid(ctx.identity.get("dept_id"))
        if u:
            dept_ids.add(u)
        if not dept_ids:
            return []
        rows = await session.execute(
            select(MevNodeRegistry.node_id).where(MevNodeRegistry.owner_dept_id.in_(sorted(dept_ids)))
        )
        return [r[0] for r in rows.all()]
    return raw


async def _require_dataset_node_scope(
    session: AsyncSession, request: Any, ctx: RequestContext, node_id: str | None
) -> None:
    """节点详情类接口的范围校验：非管理员且节点不在范围内 → 403。"""
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == [] or (node_ids is not None and (node_id is None or node_id not in node_ids)):
        raise biz(MODULE_OPS, 403, 2, "无该节点的数据范围")


# ── 评价引擎桥（兄弟模块：运行时导入，签名假设见模块注释与交付报告） ──


async def engine_create_task(
    session: AsyncSession,
    *,
    dataset_id: str,
    scope: list[str],
    trigger_type: str,
    priority: str = "normal",
    requested_by: Any = None,
    targeted_indicators: list[str] | None = None,
) -> Any:
    """假设的评价引擎签名：

    create_task(session, *, dataset_id, scope, trigger_type, priority="normal",
                requested_by=None, targeted_indicators=None, callback_url=None,
                idempotency_key=None) -> MevEvalTask
    （与公约一致：不 commit，由本模块统一提交。）
    """
    from app.modules.engine import create_task  # 兄弟模块内部创建入口（运行时导入）

    return await create_task(
        session,
        dataset_id=dataset_id,
        scope=scope,
        trigger_type=trigger_type,
        priority=priority,
        requested_by=_uuid(requested_by),
        targeted_indicators=targeted_indicators,
    )


def _task_id_of(task: Any) -> str | None:
    """引擎返回值兼容：模型对象（.task_id）或 dict（["task_id"]）。"""
    if task is None:
        return None
    tid = getattr(task, "task_id", None)
    if tid is None and isinstance(task, dict):
        tid = task.get("task_id")
    return str(tid) if tid is not None else None


def _actor_uuid(ctx: RequestContext) -> uuid.UUID:
    return _uuid(ctx.user_id) or SYSTEM_ACTOR


# ── 申诉仲裁 ──


def _flow_mode() -> str:
    mode = get_settings().dispute_flow_mode
    if mode not in ("builtin", "workflow"):
        raise biz(
            MODULE_OPS,
            500,
            1,
            "MATEVAL_DISPUTE_FLOW_MODE 仅支持 builtin 或 workflow",
            [{"field": "MATEVAL_DISPUTE_FLOW_MODE", "value": mode}],
        )
    return mode


async def _dispute_dataset(session: AsyncSession, dispute: MevDispute) -> MevDataset | None:
    row = await session.execute(
        select(MevDataset)
        .join(MevEvalReport, MevEvalReport.dataset_id == MevDataset.dataset_id)
        .where(MevEvalReport.report_id == dispute.report_id)
    )
    return row.scalar_one_or_none()


def _unlock_dataset(dataset: MevDataset | None) -> None:
    if dataset is not None and dataset.eval_lock == "arbitrating":
        dataset.eval_lock = "none"


async def create_dispute(session: AsyncSession, ctx: RequestContext, req: Any) -> dict[str, Any]:
    """受理申诉：SLA=now+120h、锁定数据集、出箱 dispute.opened、通知仲裁角色。

    builtin 直接进入 evidence_review；workflow 模式另建 EAI Workflow 实例并记录
    instance_id，工作流不可达时申诉仍受理、状态标 unreachable 并出箱告警。
    """
    mode = _flow_mode()
    report = (
        await session.execute(select(MevEvalReport).where(MevEvalReport.report_id == req.report_id))
    ).scalar_one_or_none()
    if report is None:
        raise not_found(MODULE_OPS, "评价报告")
    if req.scope == "indicator" and not (req.indicator_id or "").strip():
        raise biz(MODULE_OPS, 400, 1, "指标级申诉必须提供 indicator_id")
    applicant_id = _uuid(ctx.user_id)
    if applicant_id is None:
        raise biz(MODULE_OPS, 400, 2, "缺少申诉人标识（服务通道需 X-On-Behalf-Of-User-Id）")
    dup = (
        await session.execute(
            select(MevDispute.dispute_id)
            .where(MevDispute.report_id == req.report_id, MevDispute.status.in_(OPEN_STATUSES))
            .limit(1)
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise biz(MODULE_OPS, 409, 1, "同报告已有未结申诉", [{"field": "dispute_id", "value": dup}])

    dataset = (
        await session.execute(select(MevDataset).where(MevDataset.dataset_id == report.dataset_id))
    ).scalar_one_or_none()
    now = _now()
    dispute = MevDispute(
        dispute_id=f"mev.dispute.{uuid.uuid4()}",
        report_id=report.report_id,
        indicator_id=(req.indicator_id or None) if req.scope == "indicator" else None,
        scope=req.scope,
        applicant_id=applicant_id,
        applicant_node_id=dataset.node_id if dataset is not None else None,
        reason=req.reason,
        requested_action=req.requested_action,
        evidence_uris=req.evidence_uris,
        status="evidence_review",
        sla_hours=DISPUTE_SLA_HOURS,
        sla_due_at=now + timedelta(hours=DISPUTE_SLA_HOURS),
        created_at=now,
    )
    session.add(dispute)
    if dataset is not None:
        dataset.eval_lock = "arbitrating"  # 受理即锁定：禁止发布与复算
    await session.flush()

    await outbox_enqueue(
        session,
        event_type="dispute.opened",
        aggregate_type="dispute",
        aggregate_id=dispute.dispute_id,
        payload={
            "dispute_id": dispute.dispute_id,
            "report_id": report.report_id,
            "scope": req.scope,
            "applicant_id": str(applicant_id),
            "status": dispute.status,
        },
    )
    await notify_emit(
        session,
        kind="arbitration",
        title=f"新申诉待处理：{report.report_id}",
        role_code=ARBITER_ROLE,
        body=req.reason[:200],
        target_type="dispute",
        target_id=dispute.dispute_id,
        severity="warning",
        link=f"#/ops/disputes/{dispute.dispute_id}",
    )
    await audit.record(
        session,
        action="dispute.open",
        target_type="dispute",
        target_id=dispute.dispute_id,
        detail={"report_id": report.report_id, "scope": req.scope, "requested_action": req.requested_action},
        node_id=dataset.node_id if dataset is not None else None,
    )

    if mode == "workflow":
        from app.common import workflow as workflow_client

        try:
            instance = await workflow_client.create_instance(
                {
                    "flow": "mateval.dispute.arbitration",
                    "business_key": dispute.dispute_id,
                    "payload": {
                        "dispute_id": dispute.dispute_id,
                        "report_id": report.report_id,
                        "dataset_id": report.dataset_id,
                        "scope": req.scope,
                        "indicator_id": dispute.indicator_id,
                        "requested_action": req.requested_action,
                        "applicant_id": str(applicant_id),
                        "sla_due_at": dispute.sla_due_at.isoformat(),
                    },
                }
            )
            dispute.workflow_instance_id = instance["instance_id"]
            dispute.workflow_status = instance.get("status") or "running"
        except workflow_client.WorkflowUnavailable as exc:
            dispute.workflow_status = "unreachable"
            await outbox_enqueue(
                session,
                event_type="dispute.workflow.unreachable",
                aggregate_type="dispute",
                aggregate_id=dispute.dispute_id,
                payload={"dispute_id": dispute.dispute_id, "reason": str(exc)[:300]},
            )
            await notify_emit(
                session,
                kind="arbitration",
                title=f"申诉工作流不可达：{dispute.dispute_id}",
                role_code=ARBITER_ROLE,
                body="申诉已本地受理，工作流恢复后可继续；请检查 WORKFLOW_BASE_URL / 服务令牌。",
                target_type="dispute",
                target_id=dispute.dispute_id,
                severity="warning",
                link=f"#/ops/disputes/{dispute.dispute_id}",
            )
            await session.commit()
            return dump(dispute)

    await session.commit()
    return dump(dispute)


async def list_disputes(
    session: AsyncSession,
    request: Any,
    ctx: RequestContext,
    *,
    status: str | None = None,
    node_id: str | None = None,
    requested_action: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return [], 0
    conds = []
    if status:
        conds.append(MevDispute.status == status)
    if node_id:
        conds.append(MevDataset.node_id == node_id)
    if requested_action:
        conds.append(MevDispute.requested_action == requested_action)
    if keyword:
        like = f"%{keyword}%"
        conds.append(
            or_(
                MevDispute.dispute_id.ilike(like),
                MevDispute.report_id.ilike(like),
                MevDispute.reason.ilike(like),
            )
        )
    if node_ids is not None:
        conds.append(MevDataset.node_id.in_(node_ids))
    base = (
        select(MevDispute)
        .join(MevEvalReport, MevEvalReport.report_id == MevDispute.report_id)
        .join(MevDataset, MevDataset.dataset_id == MevEvalReport.dataset_id)
    )
    count_base = (
        select(func.count())
        .select_from(MevDispute)
        .join(MevEvalReport, MevEvalReport.report_id == MevDispute.report_id)
        .join(MevDataset, MevDataset.dataset_id == MevEvalReport.dataset_id)
    )
    if conds:
        base = base.where(*conds)
        count_base = count_base.where(*conds)
    total = (await session.execute(count_base)).scalar_one()
    rows = (
        (
            await session.execute(
                base.order_by(MevDispute.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    items = [dump(r) for r in rows]
    if items:
        report_ids = {it["report_id"] for it in items}
        reports = {
            r.report_id: r
            for r in (await session.execute(select(MevEvalReport).where(MevEvalReport.report_id.in_(report_ids))))
            .scalars()
            .all()
        }
        dataset_ids = {r.dataset_id for r in reports.values()}
        datasets = {}
        if dataset_ids:
            datasets = {
                d.dataset_id: d
                for d in (await session.execute(select(MevDataset).where(MevDataset.dataset_id.in_(dataset_ids))))
                .scalars()
                .all()
            }
        for it in items:
            rep = reports.get(it["report_id"])
            if rep is not None:
                ds = datasets.get(rep.dataset_id)
                it["dataset_id"] = rep.dataset_id
                it["dataset_title"] = ds.title if ds else rep.dataset_id
                it["node_id"] = ds.node_id if ds else None
                it["grade"] = rep.grade
                it["total_score"] = float(rep.total_score) if rep.total_score is not None else None
    return items, int(total)


async def dispute_stats(session: AsyncSession, request: Any, ctx: RequestContext) -> dict[str, int]:
    """申诉页签计数（全量口径，按数据范围过滤）。"""
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return {
            "all": 0,
            "open": 0,
            "evidence_review": 0,
            "arbitrating": 0,
            "resolved": 0,
            "rejected": 0,
            "withdrawn": 0,
        }
    base = (
        select(MevDispute.status, func.count())
        .select_from(MevDispute)
        .join(MevEvalReport, MevEvalReport.report_id == MevDispute.report_id)
        .join(MevDataset, MevDataset.dataset_id == MevEvalReport.dataset_id)
    )
    if node_ids is not None:
        base = base.where(MevDataset.node_id.in_(node_ids))
    base = base.group_by(MevDispute.status)
    counts = {status: int(n) for status, n in (await session.execute(base)).all()}
    out = {
        key: counts.get(key, 0)
        for key in ("open", "evidence_review", "arbitrating", "resolved", "rejected", "withdrawn")
    }
    out["all"] = sum(counts.values())
    return out


async def _dispute_review_records(session: AsyncSession, dispute_id: str) -> list[dict]:
    """复核与流转记录：从审计回放（dispute.* 且 target=本申诉）。"""
    rows = (
        (
            await session.execute(
                select(MevAuditLog)
                .where(
                    MevAuditLog.target_type == "dispute",
                    MevAuditLog.target_id == dispute_id,
                    MevAuditLog.action.like("dispute.%"),
                )
                .order_by(MevAuditLog.occurred_at, MevAuditLog.log_id)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "action": r.action,
            "actor_id": _jsonable(r.actor_id),
            "actor_type": r.actor_type,
            "detail": r.detail,
            "occurred_at": _jsonable(r.occurred_at),
            "trace_id": r.trace_id,
        }
        for r in rows
    ]


async def get_dispute(session: AsyncSession, request: Any, ctx: RequestContext, dispute_id: str) -> dict[str, Any]:
    dispute = (
        await session.execute(select(MevDispute).where(MevDispute.dispute_id == dispute_id))
    ).scalar_one_or_none()
    if dispute is None:
        raise not_found(MODULE_OPS, "申诉")
    node_ids = await scoped_node_ids(session, request, ctx)
    dataset = await _dispute_dataset(session, dispute)
    if node_ids == [] or (node_ids is not None and dataset is not None and dataset.node_id not in node_ids):
        raise not_found(MODULE_OPS, "申诉")
    report = (
        await session.execute(select(MevEvalReport).where(MevEvalReport.report_id == dispute.report_id))
    ).scalar_one_or_none()
    extra = {
        "review_records": await _dispute_review_records(session, dispute_id),
        "dataset_id": dataset.dataset_id if dataset else None,
        "dataset_title": dataset.title if dataset else None,
        "node_id": dataset.node_id if dataset else None,
        "report_grade": report.grade if report else None,
        "report_status": report.status if report else None,
        "report_score": float(report.total_score) if report is not None and report.total_score is not None else None,
    }
    return dump(dispute, extra)


async def evidence_review(session: AsyncSession, ctx: RequestContext, dispute_id: str, req: Any) -> dict[str, Any]:
    """证据复核（mateval:review）：写复核记录（审计）→ status=arbitrating。"""
    dispute = (
        await session.execute(select(MevDispute).where(MevDispute.dispute_id == dispute_id))
    ).scalar_one_or_none()
    if dispute is None:
        raise not_found(MODULE_OPS, "申诉")
    if dispute.status not in ("open", "evidence_review"):
        raise biz(MODULE_OPS, 409, 2, "申诉当前状态不允许证据复核", [{"field": "status", "value": dispute.status}])
    dispute.status = "arbitrating"
    await session.flush()
    await audit.record(
        session,
        action="dispute.evidence_review",
        target_type="dispute",
        target_id=dispute.dispute_id,
        detail={
            "reviewer_id": ctx.user_id,
            "reviewer_name": ctx.username,
            "conclusion": req.conclusion,
            "opinion": req.opinion,
        },
    )
    await notify_emit(
        session,
        kind="arbitration",
        title=f"申诉已进入仲裁：{dispute.dispute_id}",
        recipient_id=dispute.applicant_id,
        body=f"证据复核结论：{'成立' if req.conclusion == 'upheld' else '不成立'}；{req.opinion[:200]}",
        target_type="dispute",
        target_id=dispute.dispute_id,
        link=f"#/ops/disputes/{dispute.dispute_id}",
    )
    await session.commit()
    return dump(dispute)


async def arbitrate(session: AsyncSession, ctx: RequestContext, dispute_id: str, req: Any) -> dict[str, Any]:
    """仲裁（mateval:arbitrate）：写结论、解锁、upheld 时创建定向复评任务、出箱、审计、通知。"""
    dispute = (
        await session.execute(select(MevDispute).where(MevDispute.dispute_id == dispute_id))
    ).scalar_one_or_none()
    if dispute is None:
        raise not_found(MODULE_OPS, "申诉")
    if dispute.status != "arbitrating":
        raise biz(
            MODULE_OPS,
            409,
            3,
            "申诉当前状态不允许仲裁（须先完成证据复核）",
            [{"field": "status", "value": dispute.status}],
        )
    if req.upheld and not req.recompute_indicators:
        raise biz(MODULE_OPS, 422, 1, "仲裁结论缺少复评范围（upheld 时 recompute_indicators 必填）")

    now = _now()
    dataset = await _dispute_dataset(session, dispute)
    dispute.arbitration_result = {
        "upheld": req.upheld,
        "recompute_indicators": req.recompute_indicators,
        "note": req.note,
    }
    dispute.arbitrator_id = _uuid(ctx.user_id)
    dispute.arbitrated_at = now
    dispute.resolved_at = now
    dispute.status = "resolved" if req.upheld else "rejected"
    _unlock_dataset(dataset)

    if req.upheld:
        report = (
            await session.execute(select(MevEvalReport).where(MevEvalReport.report_id == dispute.report_id))
        ).scalar_one_or_none()
        scope = None
        if report is not None:
            origin_task = (
                await session.execute(select(MevEvalTask).where(MevEvalTask.task_id == report.task_id))
            ).scalar_one_or_none()
            scope = origin_task.scope if origin_task is not None else None
        task = await engine_create_task(
            session,
            dataset_id=report.dataset_id if report is not None else (dataset.dataset_id if dataset else ""),
            scope=scope or ["TRU", "GEN", "REL", "REP", "AIU"],
            trigger_type="appeal",
            priority="high",
            requested_by=ctx.user_id,
            targeted_indicators=req.recompute_indicators,
        )
        dispute.recompute_task_id = _task_id_of(task)

    await outbox_enqueue(
        session,
        event_type=f"dispute.{dispute.status}",
        aggregate_type="dispute",
        aggregate_id=dispute.dispute_id,
        payload={
            "dispute_id": dispute.dispute_id,
            "upheld": req.upheld,
            "recompute_task_id": dispute.recompute_task_id,
            "arbitrator_id": ctx.user_id,
        },
    )
    await notify_emit(
        session,
        kind="arbitration",
        title=f"申诉仲裁完成：{dispute.dispute_id}",
        recipient_id=dispute.applicant_id,
        body=("结论成立，已创建定向复评任务" if req.upheld else "结论不成立，报告维持原判")
        + (f"；{req.note}" if req.note else ""),
        target_type="dispute",
        target_id=dispute.dispute_id,
        severity="info",
        link=f"#/ops/disputes/{dispute.dispute_id}",
    )
    await audit.record(
        session,
        action="dispute.arbitrate",
        target_type="dispute",
        target_id=dispute.dispute_id,
        detail={
            "upheld": req.upheld,
            "recompute_indicators": req.recompute_indicators,
            "recompute_task_id": dispute.recompute_task_id,
            "note": req.note,
        },
        node_id=dataset.node_id if dataset is not None else None,
    )
    await session.commit()
    return dump(dispute)


TERMINAL_WORKFLOW_STATES = {
    "completed",
    "complete",
    "succeeded",
    "success",
    "finished",
    "resolved",
    "rejected",
    "cancelled",
    "canceled",
}


async def sync_workflow_disputes(session: AsyncSession) -> dict[str, int]:
    """轮询 Workflow 仲裁实例（worker 每 60s）：终态回写本地状态，upheld 起定向复评。"""
    rows = (
        (
            await session.execute(
                select(MevDispute).where(
                    MevDispute.workflow_instance_id.is_not(None),
                    MevDispute.status.in_(OPEN_STATUSES),
                )
            )
        )
        .scalars()
        .all()
    )
    checked = updated = 0
    from app.common import workflow as workflow_client

    for dispute in rows:
        checked += 1
        try:
            info = await workflow_client.get_instance(dispute.workflow_instance_id or "")
        except workflow_client.WorkflowUnavailable:
            if dispute.workflow_status != "unreachable":
                dispute.workflow_status = "unreachable"
                await outbox_enqueue(
                    session,
                    event_type="dispute.workflow.unreachable",
                    aggregate_type="dispute",
                    aggregate_id=dispute.dispute_id,
                    payload={"dispute_id": dispute.dispute_id, "reason": "轮询工作流状态失败"},
                )
            continue
        state = (info.get("status") or "").lower()
        if state:
            dispute.workflow_status = state
        if state not in TERMINAL_WORKFLOW_STATES:
            continue

        upheld = bool(info.get("upheld"))
        indicators = [str(i) for i in (info.get("recompute_indicators") or [])]
        note = str(info.get("note") or "")
        if upheld and not indicators:
            # 工作流结论缺少复评范围：保留未结状态并告警，交由人工补全，避免误判。
            await outbox_enqueue(
                session,
                event_type="dispute.workflow.needs_review",
                aggregate_type="dispute",
                aggregate_id=dispute.dispute_id,
                payload={"dispute_id": dispute.dispute_id, "reason": "upheld 缺少 recompute_indicators"},
            )
            continue

        now = _now()
        dataset = await _dispute_dataset(session, dispute)
        dispute.arbitration_result = {
            "upheld": upheld,
            "recompute_indicators": indicators,
            "note": note,
            "source": "workflow",
            "workflow_instance_id": dispute.workflow_instance_id,
        }
        dispute.arbitrator_id = SYSTEM_ACTOR
        dispute.arbitrated_at = now
        dispute.resolved_at = now
        dispute.status = "resolved" if upheld else "rejected"
        _unlock_dataset(dataset)

        if upheld:
            report = (
                await session.execute(select(MevEvalReport).where(MevEvalReport.report_id == dispute.report_id))
            ).scalar_one_or_none()
            scope = None
            if report is not None:
                origin_task = (
                    await session.execute(select(MevEvalTask).where(MevEvalTask.task_id == report.task_id))
                ).scalar_one_or_none()
                scope = origin_task.scope if origin_task is not None else None
            task = await engine_create_task(
                session,
                dataset_id=report.dataset_id if report is not None else (dataset.dataset_id if dataset else ""),
                scope=scope or ["TRU", "GEN", "REL", "REP", "AIU"],
                trigger_type="appeal",
                priority="high",
                requested_by=str(SYSTEM_ACTOR),
                targeted_indicators=indicators,
            )
            dispute.recompute_task_id = _task_id_of(task)

        await outbox_enqueue(
            session,
            event_type=f"dispute.{dispute.status}",
            aggregate_type="dispute",
            aggregate_id=dispute.dispute_id,
            payload={
                "dispute_id": dispute.dispute_id,
                "upheld": upheld,
                "recompute_task_id": dispute.recompute_task_id,
                "source": "workflow",
            },
        )
        await audit.record(
            session,
            action="dispute.arbitrate",
            target_type="dispute",
            target_id=dispute.dispute_id,
            detail={
                "upheld": upheld,
                "recompute_indicators": indicators,
                "recompute_task_id": dispute.recompute_task_id,
                "note": note,
                "source": "workflow",
            },
            node_id=dataset.node_id if dataset is not None else None,
        )
        updated += 1

    await session.commit()
    return {"checked": checked, "updated": updated}


async def withdraw_dispute(session: AsyncSession, ctx: RequestContext, dispute_id: str) -> dict[str, Any]:
    """撤回（仅申请人本人）。"""
    dispute = (
        await session.execute(select(MevDispute).where(MevDispute.dispute_id == dispute_id))
    ).scalar_one_or_none()
    if dispute is None:
        raise not_found(MODULE_OPS, "申诉")
    if str(dispute.applicant_id) != str(ctx.user_id):
        raise biz(MODULE_OPS, 403, 1, "仅申诉人本人可撤回申诉")
    if dispute.status not in OPEN_STATUSES:
        raise biz(MODULE_OPS, 409, 4, "申诉已结案，不能撤回", [{"field": "status", "value": dispute.status}])
    dispute.status = "withdrawn"
    dispute.resolved_at = _now()
    dataset = await _dispute_dataset(session, dispute)
    _unlock_dataset(dataset)
    await outbox_enqueue(
        session,
        event_type="dispute.withdrawn",
        aggregate_type="dispute",
        aggregate_id=dispute.dispute_id,
        payload={"dispute_id": dispute.dispute_id, "withdrawn_by": ctx.user_id},
    )
    await audit.record(session, action="dispute.withdraw", target_type="dispute", target_id=dispute.dispute_id)
    await session.commit()
    return dump(dispute)


# ── 复核任务 ──


async def list_review_tasks(
    session: AsyncSession,
    request: Any,
    ctx: RequestContext,
    *,
    status: str | None = None,
    kind: str | None = None,
    overdue: bool = False,
    mine: bool = False,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return [], 0
    conds = []
    if status:
        conds.append(MevReviewTask.status == status)
    if kind:
        conds.append(MevReviewTask.kind == kind)
    if overdue:
        conds.append(MevReviewTask.status.in_(("pending", "assigned")))
        conds.append(MevReviewTask.sla_due_at < _now())
    if mine:
        user_id = _uuid(ctx.user_id) if ctx.user_id else None
        if user_id is None:
            return [], 0
        conds.append(MevReviewTask.assignee_id == user_id)
    if keyword:
        like = f"%{keyword}%"
        conds.append(or_(MevReviewTask.title.ilike(like), MevReviewTask.review_id.ilike(like)))
    joins = [
        MevEvalTask.task_id == MevReviewTask.task_id,
        MevDataset.dataset_id == MevEvalTask.dataset_id,
    ]
    if node_ids is not None:
        # 无关联评价任务的复核（系统级）不受节点范围过滤；有任务的一并按范围过滤
        scope_cond = or_(MevReviewTask.task_id.is_(None), and_(*joins, MevDataset.node_id.in_(node_ids)))
        conds.append(scope_cond)
    base = select(MevReviewTask)
    count_base = select(func.count()).select_from(MevReviewTask)
    if conds:
        base = base.where(*conds)
        count_base = count_base.where(*conds)
    total = (await session.execute(count_base)).scalar_one()
    rows = (
        (
            await session.execute(
                base.order_by(MevReviewTask.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [dump(r) for r in rows], int(total)


async def get_review_task(session: AsyncSession, review_id: str) -> dict[str, Any]:
    row = (
        await session.execute(select(MevReviewTask).where(MevReviewTask.review_id == review_id))
    ).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_OPS, "复核任务")
    return dump(row)


async def create_review_task(session: AsyncSession, ctx: RequestContext, req: Any) -> dict[str, Any]:
    """创建复核任务（mateval:review 或系统通道）；复核人/角色可选，SLA 默认 120h。"""
    now = _now()
    row = MevReviewTask(
        review_id=f"mev.review.{uuid.uuid4()}",
        kind=req.kind,
        target_type=req.target_type,
        target_id=req.target_id,
        task_id=req.task_id,
        title=req.title,
        assignee_id=_uuid(req.assignee_id),
        assignee_role=req.assignee_role,
        status="pending",
        sla_due_at=now + timedelta(hours=req.sla_hours),
        created_at=now,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        action="review.create",
        target_type="review_task",
        target_id=row.review_id,
        detail={"kind": req.kind, "target": f"{req.target_type}:{req.target_id}"},
    )
    if row.assignee_id is not None:
        await notify_emit(
            session,
            kind="review",
            title=f"复核任务：{req.title}",
            recipient_id=row.assignee_id,
            target_type="review_task",
            target_id=row.review_id,
            severity="warning",
            link=f"#/ops/review-tasks/{row.review_id}",
        )
    await session.commit()
    return dump(row)


async def decide_review_task(session: AsyncSession, ctx: RequestContext, review_id: str, req: Any) -> dict[str, Any]:
    """复核结论：approve/reject/override；overrides 非空时 note 必填（改分留痕）。报告侧联动由引擎轮询。"""
    row = (
        await session.execute(select(MevReviewTask).where(MevReviewTask.review_id == review_id))
    ).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_OPS, "复核任务")
    if row.status not in ("pending", "assigned"):
        raise biz(MODULE_OPS, 409, 5, "复核任务已处理或已关闭", [{"field": "status", "value": row.status}])
    if req.overrides and not (req.note or "").strip():
        raise biz(MODULE_OPS, 422, 3, "改分（overrides 非空）必须填写复核意见 note")
    row.decision = {"action": req.action, "note": req.note, "overrides": req.overrides}
    row.decided_by = _uuid(ctx.user_id)
    row.decided_at = _now()
    row.status = "rejected" if req.action == "reject" else "decided"
    await audit.record(
        session,
        action="review.decision",
        target_type="review_task",
        target_id=row.review_id,
        detail={"action": req.action, "overrides": req.overrides, "has_note": bool(req.note)},
    )
    await session.commit()
    return dump(row)


# ── 节点 ──


async def list_nodes(session: AsyncSession, page: int = 1, page_size: int = 20) -> tuple[list[dict], int]:
    total = (await session.execute(select(func.count()).select_from(MevNodeRegistry))).scalar_one()
    rows = (
        (
            await session.execute(
                select(MevNodeRegistry)
                .order_by(MevNodeRegistry.registered_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [dump(r) for r in rows], int(total)


async def create_node(session: AsyncSession, ctx: RequestContext, req: Any) -> dict[str, Any]:
    """注册节点：返回初始节点令牌明文一次，库内只存 sha256。"""
    from app.auth.core import new_node_token

    dup = (
        await session.execute(select(MevNodeRegistry.node_id).where(MevNodeRegistry.node_id == req.node_id).limit(1))
    ).scalar_one_or_none()
    if dup is not None:
        raise biz(MODULE_OPS, 409, 6, "节点已存在", [{"field": "node_id", "value": req.node_id}])
    token, token_hash = new_node_token()
    now = _now()
    row = MevNodeRegistry(
        node_id=req.node_id,
        name=req.name,
        kind=req.kind,
        domains=req.domains,
        status="active",
        owner_dept_id=_uuid(req.owner_dept_id),
        contact_name=req.contact_name,
        contact_email=req.contact_email,
        agent_base_url=req.agent_base_url,
        tenant_id=req.tenant_id,
        data_domain_refs=req.data_domain_refs or None,
        isolation_rules=req.isolation_rules or None,
        agent_token_hash=token_hash,
        registered_at=now,
        updated_at=now,
    )
    session.add(row)
    await audit.record(
        session,
        action="node.register",
        target_type="node",
        target_id=req.node_id,
        detail={"name": req.name, "kind": req.kind},
    )
    await session.commit()
    return dump(row, {"token": token, "token_note": "节点令牌明文仅此一次返回，请妥善保存"})


async def node_dashboard(session: AsyncSession, request: Any, ctx: RequestContext, node_id: str) -> dict[str, Any]:
    """节点数据集统计 + 等级分布 + 近 30 天任务分布（缺省给默认值，前端兜底）。"""
    await _require_dataset_node_scope(session, request, ctx, node_id)
    node = (
        await session.execute(select(MevNodeRegistry).where(MevNodeRegistry.node_id == node_id))
    ).scalar_one_or_none()
    if node is None:
        raise not_found(MODULE_OPS, "节点")

    ds_rows = (
        await session.execute(
            select(MevDataset.status, func.count()).where(MevDataset.node_id == node_id).group_by(MevDataset.status)
        )
    ).all()
    datasets_by_status = {s: int(c) for s, c in ds_rows}

    grade_rows = (
        await session.execute(
            select(MevEvalReport.grade, func.count())
            .join(MevDataset, MevDataset.dataset_id == MevEvalReport.dataset_id)
            .where(
                MevDataset.node_id == node_id,
                MevEvalReport.status == "published",
                MevEvalReport.superseded_by.is_(None),
            )
            .group_by(MevEvalReport.grade)
        )
    ).all()
    grade_distribution = {g: int(c) for g, c in grade_rows}

    cutoff = _now() - timedelta(days=30)
    task_rows = (
        await session.execute(
            select(MevEvalTask.status, func.count())
            .join(MevDataset, MevDataset.dataset_id == MevEvalTask.dataset_id)
            .where(MevDataset.node_id == node_id, MevEvalTask.created_at >= cutoff)
            .group_by(MevEvalTask.status)
        )
    ).all()
    tasks_by_status = {s: int(c) for s, c in task_rows}

    # 二期 §3.4：节点代理在线状态、能力与在途任务（在线窗口来自 MATEVAL_NODE_ONLINE_SECONDS）。
    settings = get_settings()
    window = int(settings.node_online_seconds)
    last_seen = node.last_seen_at
    if last_seen is not None and last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=UTC)
    online = bool(last_seen is not None and (_now() - last_seen).total_seconds() <= window)
    inflight = int(
        (
            await session.execute(
                select(func.count())
                .select_from(MevReproTask)
                .where(
                    MevReproTask.executor == "node",
                    MevReproTask.node_id == node_id,
                    MevReproTask.status.in_(("dispatched", "running")),
                )
            )
        ).scalar_one()
    )
    agent = {
        "online": online,
        "last_seen_at": last_seen.isoformat(timespec="seconds").replace("+00:00", "Z") if last_seen else None,
        "version": node.agent_version,
        "capabilities": node.capabilities or {},
        "inflight": inflight,
        "online_window_seconds": window,
    }

    return {
        "node": dump(node),
        "agent": agent,
        "datasets": {"total": sum(datasets_by_status.values()), "by_status": datasets_by_status},
        "grades": {"distribution": grade_distribution, "total": sum(grade_distribution.values())},
        "tasks_last_30d": {"total": sum(tasks_by_status.values()), "by_status": tasks_by_status},
    }


async def update_node_isolation(session: AsyncSession, ctx: RequestContext, node_id: str, req: Any) -> dict[str, Any]:
    """P-30 更新节点隔离规则：只记录展示字段与复核人，不改变现有 RLS。"""
    row = await session.get(MevNodeRegistry, node_id)
    if row is None:
        raise biz(MODULE_OPS, 404, 6, "节点不存在", [{"field": "node_id", "value": node_id}])
    now = _now()
    row.tenant_id = req.tenant_id
    row.data_domain_refs = req.data_domain_refs or None
    row.isolation_rules = req.isolation_rules or None
    row.updated_at = now
    if req.review:
        row.access_reviewed_at = now
        row.access_reviewed_by = _uuid(ctx.user_id)
    await audit.record(
        session,
        action="ops.node.isolation",
        target_type="node_registry",
        target_id=node_id,
        detail={
            "tenant_id": req.tenant_id,
            "data_domain_refs": req.data_domain_refs,
            "reviewed": bool(req.review),
        },
    )
    await session.commit()
    data = dump(row)
    data.pop("agent_token_hash", None)
    return data


async def rotate_node_token(session: AsyncSession, ctx: RequestContext, node_id: str) -> dict[str, Any]:
    """重签节点令牌：新明文一次返回；旧令牌立即失效（哈希被覆盖）。"""
    from app.auth.core import new_node_token

    node = (
        await session.execute(select(MevNodeRegistry).where(MevNodeRegistry.node_id == node_id))
    ).scalar_one_or_none()
    if node is None:
        raise not_found(MODULE_OPS, "节点")
    token, token_hash = new_node_token()
    node.agent_token_hash = token_hash
    node.updated_at = _now()
    await audit.record(session, action="node.token.rotate", target_type="node", target_id=node_id)
    await session.commit()
    return {"node_id": node_id, "token": token, "token_note": "新节点令牌明文仅此一次返回，旧令牌已失效"}


# ── 贡献计量 ──

CONTRIBUTION_PROFILE_ID = "mev.weight.contribution"
CONTRIBUTION_DEFAULT_WEIGHTS = {"reuse": 0.30, "cite": 0.25, "download": 0.10, "model_gain": 0.20, "quality": 0.15}
GRADE_Q = {"A": 1.0, "B": 0.9, "C": 0.75, "D": 0.5}


def _parse_period(period: str) -> date | None:
    """'YYYY-MM'（或 'YYYY-MM-DD'）→ 月首 date；非法返回 None。"""
    try:
        parts = period.split("-")
        if len(parts) == 2:
            return date(int(parts[0]), int(parts[1]), 1)
        if len(parts) == 3:
            return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except (ValueError, TypeError):
        return None
    return None


def _p90(values: list[float]) -> float:
    """同类基准：90 分位。一期同类 = 参与本期计量的全体数据集（二期换领域+模板+规模分箱）。"""
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round(0.9 * (len(s) - 1)))))
    return float(s[idx])


def _norm(x: float, baseline: float) -> float:
    """n(x) = log1p(x)/log1p(基准) 截断到 1；基准非正记 0。"""
    if x <= 0 or baseline <= 0:
        return 0.0
    return min(1.0, math.log1p(x) / math.log1p(baseline))


async def list_contributions(
    session: AsyncSession,
    request: Any,
    ctx: RequestContext,
    *,
    node_id: str | None = None,
    period: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return [], 0
    conds = []
    if node_id:
        conds.append(MevContribution.node_id == node_id)
    if period:
        p = _parse_period(period)
        if p is None:
            raise biz(
                MODULE_OPS,
                422,
                4,
                "period 格式非法（应为 YYYY-MM 或 YYYY-MM-DD）",
                [{"field": "period", "value": period}],
            )
        conds.append(MevContribution.period == p)
    if node_ids is not None:
        conds.append(MevContribution.node_id.in_(node_ids))
    base = select(MevContribution)
    count_base = select(func.count()).select_from(MevContribution)
    if conds:
        base = base.where(*conds)
        count_base = count_base.where(*conds)
    total = (await session.execute(count_base)).scalar_one()
    rows = (
        (
            await session.execute(
                base.order_by(MevContribution.period.desc(), MevContribution.score.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [dump(r) for r in rows], int(total)


async def recompute_contributions(
    session: AsyncSession, request: Any, ctx: RequestContext, period: str
) -> dict[str, Any]:
    """贡献计量重算并覆盖（详细设计 §7.8 公式）；门控命中的生效报告 q=0 → 贡献分 0、不计入结算。"""
    period_date = _parse_period(period)
    if period_date is None or period_date.day != 1:
        raise biz(MODULE_OPS, 422, 4, "period 格式非法（应为 YYYY-MM）", [{"field": "period", "value": period}])
    next_month = date(period_date.year + period_date.month // 12, period_date.month % 12 + 1, 1)
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return {"period": str(period_date), "datasets": 0, "gate_zeroed": 0, "total_score": 0.0}

    # 系数：类型 weight、标识 mev.weight.contribution 的已发布配置集；缺省用内置系数
    profile = (
        await session.execute(
            select(MevConfigProfile)
            .where(
                MevConfigProfile.profile_type == "weight",
                MevConfigProfile.profile_id == CONTRIBUTION_PROFILE_ID,
                MevConfigProfile.status == "published",
            )
            .order_by(MevConfigProfile.approved_at.desc(), MevConfigProfile.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    weights = dict(CONTRIBUTION_DEFAULT_WEIGHTS)
    if profile is not None and isinstance(profile.payload, dict):
        for k in weights:
            v = profile.payload.get(k)
            if isinstance(v, (int, float)) and 0 <= float(v) <= 1:
                weights[k] = float(v)

    report_rows = (
        await session.execute(
            select(MevEvalReport, MevDataset)
            .join(MevDataset, MevDataset.dataset_id == MevEvalReport.dataset_id)
            .where(
                MevEvalReport.status == "published",
                MevEvalReport.superseded_by.is_(None),
                *([] if node_ids is None else [MevDataset.node_id.in_(node_ids)]),
            )
        )
    ).all()

    ds_ids = [ds.dataset_id for _, ds in report_rows]
    month_start = datetime(period_date.year, period_date.month, 1, tzinfo=UTC)
    month_end = datetime(next_month.year, next_month.month, 1, tzinfo=UTC)
    usage_map: dict[str, dict[str, int]] = {}
    gain_map: dict[str, list[float]] = {}
    if ds_ids:
        rows = await session.execute(
            select(
                MevUsageEvent.dataset_id,
                MevUsageEvent.event_type,
                func.coalesce(func.sum(MevUsageEvent.event_count), 0),
            )
            .where(
                MevUsageEvent.dataset_id.in_(ds_ids),
                MevUsageEvent.occurred_date >= period_date,
                MevUsageEvent.occurred_date < next_month,
            )
            .group_by(MevUsageEvent.dataset_id, MevUsageEvent.event_type)
        )
        for ds_id, etype, total in rows.all():
            usage_map.setdefault(ds_id, {})[etype] = int(total or 0)
        rows = await session.execute(
            select(MevEnablementFeedback.dataset_id, MevEnablementFeedback.model_gain).where(
                MevEnablementFeedback.dataset_id.in_(ds_ids),
                MevEnablementFeedback.received_at >= month_start,
                MevEnablementFeedback.received_at < month_end,
                MevEnablementFeedback.model_gain.is_not(None),
            )
        )
        for ds_id, gain in rows.all():
            gain_map.setdefault(ds_id, []).append(float(gain))

    reuse_n = {d: usage_map.get(d, {}).get("reuse", 0) + usage_map.get(d, {}).get("train_job", 0) for d in ds_ids}
    cite_n = {d: usage_map.get(d, {}).get("cite", 0) for d in ds_ids}
    dl_n = {d: usage_map.get(d, {}).get("download", 0) for d in ds_ids}
    gain_n = {d: (sum(v) / len(v) if v else 0.0) for d, v in gain_map.items()}
    for d in ds_ids:
        gain_n.setdefault(d, 0.0)

    baselines = {
        "reuse": _p90([float(v) for v in reuse_n.values()]),
        "cite": _p90([float(v) for v in cite_n.values()]),
        "download": _p90([float(v) for v in dl_n.values()]),
        "model_gain": _p90([float(v) for v in gain_n.values()]),
    }
    now = _now()
    written = 0
    gate_zeroed = 0
    total_score = 0.0
    for report, ds in report_rows:
        gate_hit = bool(report.gate_hits)
        q = 0.0 if gate_hit else GRADE_Q.get(report.grade or "", 0.0)  # 门控命中 → q=0，贡献分 0
        gate_zeroed += 1 if gate_hit else 0
        score = round(
            100.0
            * (
                weights["reuse"] * _norm(float(reuse_n[ds.dataset_id]), baselines["reuse"])
                + weights["cite"] * _norm(float(cite_n[ds.dataset_id]), baselines["cite"])
                + weights["download"] * _norm(float(dl_n[ds.dataset_id]), baselines["download"])
                + weights["model_gain"] * _norm(gain_n[ds.dataset_id], baselines["model_gain"])
                + weights["quality"] * q
            ),
            4,
        )
        existing = (
            await session.execute(
                select(MevContribution).where(
                    MevContribution.node_id == ds.node_id,
                    MevContribution.dataset_id == ds.dataset_id,
                    MevContribution.period == period_date,
                )
            )
        ).scalar_one_or_none()
        values = {
            "reuse_cnt": reuse_n[ds.dataset_id],
            "cite_cnt": cite_n[ds.dataset_id],
            "download_cnt": dl_n[ds.dataset_id],
            "model_gain": gain_n[ds.dataset_id],
            "quality_grade": report.grade,
            "quality_factor": q,
            "score": score,
            "computed_at": now,
        }
        if existing is None:
            session.add(MevContribution(node_id=ds.node_id, dataset_id=ds.dataset_id, period=period_date, **values))
        else:
            for k, v in values.items():
                setattr(existing, k, v)
        written += 1
        total_score += score
    await audit.record(
        session,
        action="ops.contribution.recompute",
        target_type="contribution",
        target_id=str(period_date),
        detail={"datasets": written, "gate_zeroed": gate_zeroed, "baselines": baselines, "weights": weights},
    )
    await session.commit()
    return {
        "period": str(period_date),
        "datasets": written,
        "gate_zeroed": gate_zeroed,
        "total_score": round(total_score, 4),
        "baselines": baselines,
        "weights": weights,
    }


# ── 复评策略 ──


async def list_reeval_policies(session: AsyncSession) -> list[dict]:
    rows = (
        (await session.execute(select(MevReevalPolicy).order_by(MevReevalPolicy.domain, MevReevalPolicy.grade)))
        .scalars()
        .all()
    )
    return [dump(r) for r in rows]


async def upsert_reeval_policy(session: AsyncSession, ctx: RequestContext, req: Any) -> dict[str, Any]:
    """按唯一键 (domain, grade) upsert；domain 为空 = 全部领域。"""
    row = (
        await session.execute(
            select(MevReevalPolicy).where(
                MevReevalPolicy.domain == (req.domain or None), MevReevalPolicy.grade == req.grade
            )
        )
    ).scalar_one_or_none()
    now = _now()
    if row is None:
        row = MevReevalPolicy(
            domain=req.domain or None,
            grade=req.grade,
            interval_months=req.interval_months,
            fingerprint_change_reval=req.fingerprint_change_reval,
            reval_delay_hours=req.reval_delay_hours,
            enabled=req.enabled,
            created_by=_actor_uuid(ctx),
            created_at=now,
        )
        session.add(row)
    else:
        row.interval_months = req.interval_months
        row.fingerprint_change_reval = req.fingerprint_change_reval
        row.reval_delay_hours = req.reval_delay_hours
        row.enabled = req.enabled
    await audit.record(
        session,
        action="ops.reeval_policy.upsert",
        target_type="reeval_policy",
        target_id=f"{req.domain or '*'}:{req.grade}",
        detail=req.model_dump(),
    )
    await session.commit()
    return dump(row)


# ── 批量评价排程 ──


def _validate_cron(cron: str) -> None:
    """五段式 cron 的形状校验（不做完整解析，调度器运行时再校验语义）。"""
    fields = (cron or "").split()
    if len(fields) != 5:
        raise biz(MODULE_OPS, 422, 5, "cron 应为五段式（分 时 日 月 周）", [{"field": "cron", "value": cron}])


async def list_batch_schedules(
    session: AsyncSession, request: Any, ctx: RequestContext, *, page: int = 1, page_size: int = 20
) -> tuple[list[dict], int]:
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return [], 0
    conds = []
    if node_ids is not None:
        conds.append(or_(MevBatchSchedule.node_id.is_(None), MevBatchSchedule.node_id.in_(node_ids)))
    base = select(MevBatchSchedule)
    count_base = select(func.count()).select_from(MevBatchSchedule)
    if conds:
        base = base.where(*conds)
        count_base = count_base.where(*conds)
    total = (await session.execute(count_base)).scalar_one()
    rows = (
        (
            await session.execute(
                base.order_by(MevBatchSchedule.id.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [dump(r) for r in rows], int(total)


async def batch_schedule_summary(session: AsyncSession, request: Any, ctx: RequestContext) -> dict[str, Any]:
    """排程统计条（全部/启用/停用）与最近一次执行时间。"""
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return {"all": 0, "enabled": 0, "disabled": 0, "last_run_at": None}
    conds = []
    if node_ids is not None:
        conds.append(or_(MevBatchSchedule.node_id.is_(None), MevBatchSchedule.node_id.in_(node_ids)))
    base = select(
        func.count(),
        func.sum(case((MevBatchSchedule.enabled.is_(True), 1), else_=0)),
        func.max(MevBatchSchedule.last_run_at),
    ).select_from(MevBatchSchedule)
    if conds:
        base = base.where(*conds)
    total, enabled, last_run = (await session.execute(base)).one()
    total = int(total or 0)
    enabled = int(enabled or 0)
    return {
        "all": total,
        "enabled": enabled,
        "disabled": total - enabled,
        "last_run_at": _jsonable(last_run),
    }


async def create_batch_schedule(session: AsyncSession, ctx: RequestContext, req: Any) -> dict[str, Any]:
    _validate_cron(req.cron)
    if req.node_id is not None:
        exists = (
            await session.execute(
                select(MevNodeRegistry.node_id).where(MevNodeRegistry.node_id == req.node_id).limit(1)
            )
        ).scalar_one_or_none()
        if exists is None:
            raise not_found(MODULE_OPS, "节点")
    row = MevBatchSchedule(
        name=req.name,
        node_id=req.node_id,
        filter=req.filter,
        cron=req.cron,
        scope=req.scope or ["TRU", "GEN", "REL", "REP", "AIU"],
        enabled=req.enabled,
        created_by=_actor_uuid(ctx),
        created_at=_now(),
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        action="ops.batch_schedule.create",
        target_type="batch_schedule",
        target_id=str(row.id),
        detail={"name": req.name, "cron": req.cron},
    )
    await session.commit()
    return dump(row)


async def update_batch_schedule(
    session: AsyncSession, ctx: RequestContext, schedule_id: int, req: Any
) -> dict[str, Any]:
    row = (
        await session.execute(select(MevBatchSchedule).where(MevBatchSchedule.id == schedule_id))
    ).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_OPS, "批量排程")
    if req.cron is not None:
        _validate_cron(req.cron)
        row.cron = req.cron
    if req.name is not None:
        row.name = req.name
    if req.node_id is not None:
        row.node_id = req.node_id
    if req.filter is not None:
        row.filter = req.filter
    if req.scope is not None:
        row.scope = req.scope
    if req.enabled is not None:
        row.enabled = req.enabled
    await audit.record(
        session,
        action="ops.batch_schedule.update",
        target_type="batch_schedule",
        target_id=str(schedule_id),
        detail=req.model_dump(exclude_none=True),
    )
    await session.commit()
    return dump(row)


async def delete_batch_schedule(session: AsyncSession, ctx: RequestContext, schedule_id: int) -> dict[str, Any]:
    row = (
        await session.execute(select(MevBatchSchedule).where(MevBatchSchedule.id == schedule_id))
    ).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_OPS, "批量排程")
    await session.delete(row)
    await audit.record(
        session,
        action="ops.batch_schedule.delete",
        target_type="batch_schedule",
        target_id=str(schedule_id),
        detail={"name": row.name},
    )
    await session.commit()
    return {"deleted": True, "id": schedule_id}


def _match_schedule_filter(ds: MevDataset, flt: dict[str, Any]) -> bool:
    """排程 filter：支持的键 domain / data_class / status；其余键忽略。"""
    if not isinstance(flt, dict):
        return True
    for key in ("domain", "data_class", "status"):
        want = flt.get(key)
        if want and str(getattr(ds, key, "") or "") != str(want):
            return False
    return True


async def _batch_create_tasks(
    session: AsyncSession,
    ctx: RequestContext,
    *,
    node_ids: list[str] | None,
    node_id: str | None,
    flt: dict[str, Any],
    scope: list[str] | None,
) -> tuple[list[str], list[dict]]:
    """批量建评价任务（排程立即运行与节点批量评价共用）：返回 (created, skipped)。

    只取 active 且未被仲裁锁定的数据集；同一数据集已有在途任务时跳过，单条失败不阻断。
    """
    datasets = (
        (
            await session.execute(
                select(MevDataset)
                .where(
                    MevDataset.status == "active",
                    MevDataset.eval_lock == "none",
                    *([] if node_id is None else [MevDataset.node_id == node_id]),
                    *([] if node_ids is None else [MevDataset.node_id.in_(node_ids)]),
                )
                .order_by(MevDataset.dataset_id)
            )
        )
        .scalars()
        .all()
    )

    active_ds = set(
        (
            await session.execute(
                select(MevEvalTask.dataset_id).where(
                    MevEvalTask.status.in_(("pending", "running", "waiting_review", "suspended"))
                )
            )
        )
        .scalars()
        .all()
    )

    created: list[str] = []
    skipped: list[dict] = []
    for ds in datasets:
        if len(created) >= BATCH_RUN_LIMIT:
            break
        if not _match_schedule_filter(ds, flt):
            continue
        if ds.dataset_id in active_ds:
            skipped.append({"dataset_id": ds.dataset_id, "reason": "已有进行中的评价任务"})
            continue
        try:
            task = await engine_create_task(
                session,
                dataset_id=ds.dataset_id,
                scope=scope if isinstance(scope, list) and scope else ["TRU", "GEN", "REL", "REP", "AIU"],
                trigger_type="manual",
                priority="low",
                requested_by=ctx.user_id,
            )
            created.append(_task_id_of(task) or "")
            active_ds.add(ds.dataset_id)
        except Exception as exc:  # noqa: BLE001 —— 批量场景单条失败不阻断
            skipped.append({"dataset_id": ds.dataset_id, "reason": str(exc)[:200]})
    return created, skipped


async def run_batch_schedule(
    session: AsyncSession, request: Any, ctx: RequestContext, schedule_id: int
) -> dict[str, Any]:
    """手动"立即运行"：对筛选命中的数据集批量建评价任务，限流 200。"""
    schedule = (
        await session.execute(select(MevBatchSchedule).where(MevBatchSchedule.id == schedule_id))
    ).scalar_one_or_none()
    if schedule is None:
        raise not_found(MODULE_OPS, "批量排程")
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return {"schedule_id": schedule_id, "created": 0, "task_ids": [], "skipped": [], "limit": BATCH_RUN_LIMIT}
    created, skipped = await _batch_create_tasks(
        session,
        ctx,
        node_ids=node_ids,
        node_id=schedule.node_id,
        flt=schedule.filter if isinstance(schedule.filter, dict) else {},
        scope=schedule.scope if isinstance(schedule.scope, list) else None,
    )
    schedule.last_run_at = _now()
    await audit.record(
        session,
        action="ops.batch.run",
        target_type="batch_schedule",
        target_id=str(schedule_id),
        detail={"created": len(created), "skipped": len(skipped), "limit": BATCH_RUN_LIMIT},
    )
    await session.commit()
    return {
        "schedule_id": schedule_id,
        "created": len(created),
        "task_ids": created,
        "skipped": skipped,
        "limit": BATCH_RUN_LIMIT,
    }


async def batch_eval_node(
    session: AsyncSession, request: Any, ctx: RequestContext, node_id: str, req: Any
) -> dict[str, Any]:
    """节点批量评价（§9.3 `POST /ops/nodes/{id}/batch-eval`）：对该节点下可评价数据集建任务。

    与排程立即运行同一套口径（active、未锁定、无在途任务），限流 200；空范围直接返回 0。
    """
    from app.models.lineage import MevNodeRegistry

    node = (
        await session.execute(select(MevNodeRegistry).where(MevNodeRegistry.node_id == node_id))
    ).scalar_one_or_none()
    if node is None:
        raise not_found(MODULE_OPS, "节点")
    await _require_dataset_node_scope(session, request, ctx, node_id)
    created, skipped = await _batch_create_tasks(
        session,
        ctx,
        node_ids=None,
        node_id=node_id,
        flt=req.filter if isinstance(req.filter, dict) else {},
        scope=list(req.scope or []),
    )
    await audit.record(
        session,
        action="node.batch_eval",
        target_type="node",
        target_id=node_id,
        detail={"created": len(created), "skipped": len(skipped), "limit": BATCH_RUN_LIMIT},
    )
    await session.commit()
    return {
        "node_id": node_id,
        "created": len(created),
        "task_ids": created,
        "skipped": skipped,
        "limit": BATCH_RUN_LIMIT,
    }


# ── 看板与审计 ──


async def _task_window_rows(session: AsyncSession, request: Any, ctx: RequestContext, days: int = 30):
    """近 N 天任务行（created_at, status, started_at, finished_at, gate_hits），范围过滤在 SQL 内。"""
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return []
    conds = [MevEvalTask.created_at >= _now() - timedelta(days=days)]
    if node_ids is not None:
        conds.append(MevEvalTask.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids))))
    rows = await session.execute(select(MevEvalTask).where(*conds))
    return rows.scalars().all()


def _gate_code(item: Any) -> str | None:
    if isinstance(item, dict):
        return str(item.get("code") or item.get("gate") or item.get("name") or item)
    return str(item) if item is not None else None


async def metrics_overview(session: AsyncSession, request: Any, ctx: RequestContext) -> dict[str, Any]:
    """近 30 天：任务成功率、平均耗时、门控命中率、复算平均偏差（表内聚合）。"""
    tasks = await _task_window_rows(session, request, ctx, days=30)
    finished = [t for t in tasks if t.status in ("succeeded", "failed", "timeout")]
    succeeded = [t for t in tasks if t.status == "succeeded"]
    success_rate = round(len(succeeded) / len(finished), 4) if finished else 0.0
    durations = [
        (t.finished_at - (t.started_at or t.created_at)).total_seconds()
        for t in succeeded
        if t.finished_at is not None and (t.started_at or t.created_at) is not None
    ]
    avg_duration_seconds = round(sum(durations) / len(durations), 1) if durations else 0.0
    gate_tasks = [t for t in tasks if t.gate_hits]
    gate_hit_rate = round(len(gate_tasks) / len(tasks), 4) if tasks else 0.0
    gate_hits_count = sum(len(t.gate_hits) for t in gate_tasks if isinstance(t.gate_hits, list))

    node_ids = await scoped_node_ids(session, request, ctx)
    deviation_conds = [
        MevReproTask.deviation_mean.is_not(None),
        MevReproTask.finished_at >= _now() - timedelta(days=30),
    ]
    if node_ids == []:
        avg_deviation = 0.0
    else:
        if node_ids is not None:
            deviation_conds.append(
                MevReproTask.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids)))
            )
        devs = (await session.execute(select(MevReproTask.deviation_mean).where(*deviation_conds))).scalars().all()
        vals = [float(d) for d in devs]
        avg_deviation = round(sum(vals) / len(vals), 6) if vals else 0.0

    return {
        "window_days": 30,
        "tasks": {
            "total": len(tasks),
            "succeeded": len(succeeded),
            "failed": sum(1 for t in tasks if t.status in ("failed", "timeout")),
        },
        "success_rate": success_rate,
        "avg_duration_seconds": avg_duration_seconds,
        "gate_hit_rate": gate_hit_rate,
        "gate_hits_count": gate_hits_count,
        "recompute_avg_deviation": avg_deviation,
        "recompute_deviation": avg_deviation,
        "misjudge_rate": await _misjudge_rate(session, request, ctx),
    }


async def _misjudge_rate(session: AsyncSession, request: Any, ctx: RequestContext) -> float | None:
    """GEN 鉴定误判率 = FP ÷ (FP + TN)（人工复核与机器结论冲突为 FP）。无可复核样本返回 None。"""
    from app.models.gen import MevGenAssay

    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return None
    conds = [MevGenAssay.reviewed_at.is_not(None), MevGenAssay.reviewed_at >= _now() - timedelta(days=90)]
    if node_ids is not None:
        conds.append(MevGenAssay.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids))))
    rows = (await session.execute(select(MevGenAssay).where(*conds))).scalars().all()
    fp = tn = 0
    for row in rows:
        decision = row.review_decision if isinstance(row.review_decision, dict) else {}
        human = str(decision.get("human_verdict") or decision.get("verdict") or "").lower()
        if not human:
            continue
        machine_pos = str(row.verdict or "").lower() in ("suspected", "likely", "generated")
        human_pos = human in ("suspected", "likely", "generated", "yes", "positive")
        if human_pos:
            continue
        if machine_pos:
            fp += 1
        else:
            tn += 1
    total = fp + tn
    return round(fp / total, 4) if total else None


async def operator_duration_top(
    session: AsyncSession, request: Any, ctx: RequestContext, *, days: int = 30, limit: int = 5
) -> dict[str, Any]:
    """算子耗时 Top N：近 N 天指标结果按算子聚合平均耗时（含调用次数）。"""
    from app.models.eval import MevIndicatorResult

    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return {"window_days": days, "items": []}
    conds = [MevIndicatorResult.computed_at >= _now() - timedelta(days=days)]
    if node_ids is not None:
        conds.append(
            MevIndicatorResult.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids)))
        )
    rows = (
        await session.execute(
            select(
                MevIndicatorResult.operator_id,
                MevIndicatorResult.operator_version,
                func.count(),
                func.avg(MevIndicatorResult.duration_ms),
                func.max(MevIndicatorResult.duration_ms),
            )
            .where(*conds)
            .group_by(MevIndicatorResult.operator_id, MevIndicatorResult.operator_version)
        )
    ).all()
    items = [
        {
            "operator_id": operator_id,
            "operator_version": version,
            "calls": int(calls),
            "avg_duration_ms": round(float(avg_ms), 1) if avg_ms is not None else 0.0,
            "max_duration_ms": int(max_ms) if max_ms is not None else 0,
        }
        for operator_id, version, calls, avg_ms, max_ms in rows
    ]
    items.sort(key=lambda x: x["avg_duration_ms"], reverse=True)
    return {"window_days": days, "items": items[:limit]}


async def gate_hits_stats(session: AsyncSession, request: Any, ctx: RequestContext) -> dict[str, Any]:
    """门控命中统计：近 90 天生效报告 gate_hits 按门控码聚合。"""
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return {"window_days": GATE_WINDOW_DAYS, "total": 0, "by_gate": []}
    conds = [
        MevEvalReport.status == "published",
        MevEvalReport.created_at >= _now() - timedelta(days=GATE_WINDOW_DAYS),
    ]
    if node_ids is not None:
        conds.append(
            MevEvalReport.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids)))
        )
    reports = (await session.execute(select(MevEvalReport.gate_hits).where(*conds))).scalars().all()
    by_gate: dict[str, int] = {}
    total = 0
    for hits in reports:
        for item in hits if isinstance(hits, list) else []:
            code = _gate_code(item)
            if code:
                by_gate[code] = by_gate.get(code, 0) + 1
                total += 1
    ranked = sorted(by_gate.items(), key=lambda kv: -kv[1])
    return {"window_days": GATE_WINDOW_DAYS, "total": total, "by_gate": [{"gate": k, "count": v} for k, v in ranked]}


async def list_audit_logs(
    session: AsyncSession,
    *,
    actor_id: str | None = None,
    action: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    trace_id: str | None = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    conds = []
    if occurred_from is not None:
        conds.append(MevAuditLog.occurred_at >= occurred_from)
    if occurred_to is not None:
        conds.append(MevAuditLog.occurred_at <= occurred_to)
    if actor_id:
        u = _uuid(actor_id)
        conds.append(MevAuditLog.actor_id == u if u else MevAuditLog.actor_name == actor_id)
    if action:
        conds.append(MevAuditLog.action == action)
    if target_type:
        conds.append(MevAuditLog.target_type == target_type)
    if target_id:
        conds.append(MevAuditLog.target_id == target_id)
    if trace_id:
        conds.append(MevAuditLog.trace_id.ilike(f"%{trace_id}%"))
    base = select(MevAuditLog)
    count_base = select(func.count()).select_from(MevAuditLog)
    if conds:
        base = base.where(*conds)
        count_base = count_base.where(*conds)
    total = (await session.execute(count_base)).scalar_one()
    rows = (
        (
            await session.execute(
                base.order_by(MevAuditLog.occurred_at.desc(), MevAuditLog.log_id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [dump(r) for r in rows], int(total)


async def export_audit_logs(session: AsyncSession, ctx: RequestContext, filters: dict[str, Any]) -> list[dict]:
    """导出快照（上限 10000 条）；导出行为本身记审计，与业务同事务。"""
    items, _total = await list_audit_logs(session, page=1, page_size=10000, **filters)
    recorded = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in filters.items() if v not in (None, "")}
    await audit.record(
        session,
        action="audit.export",
        target_type="audit_log",
        target_id=None,
        detail={"filters": recorded, "count": len(items)},
    )
    await session.commit()
    return items


async def ops_dashboard(session: AsyncSession, request: Any, ctx: RequestContext) -> dict[str, Any]:
    """工作台/看板聚合；字段缺失给默认值（前端兜底）。"""
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        datasets_total = 0
        grade_distribution: dict[str, int] = {}
    else:
        ds_conds = [] if node_ids is None else [MevDataset.node_id.in_(node_ids)]
        datasets_total = (
            await session.execute(select(func.count()).select_from(MevDataset).where(*ds_conds))
        ).scalar_one()
        grade_rows = (
            await session.execute(
                select(MevEvalReport.grade, func.count())
                .join(MevDataset, MevDataset.dataset_id == MevEvalReport.dataset_id)
                .where(
                    MevEvalReport.status == "published",
                    MevEvalReport.superseded_by.is_(None),
                    *([] if node_ids is None else [MevDataset.node_id.in_(node_ids)]),
                )
                .group_by(MevEvalReport.grade)
            )
        ).all()
        grade_distribution = {g: int(c) for g, c in grade_rows}

    # 进行中任务数（工作台统计条）：待执行与执行中的任务，按数据范围过滤。
    active_tasks = 0
    if node_ids != []:
        task_conds: list[Any] = [MevEvalTask.status.in_(("pending", "running", "waiting_review", "suspended"))]
        if node_ids is not None:
            task_conds.append(
                MevEvalTask.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids)))
            )
        active_tasks = (
            await session.execute(select(func.count()).select_from(MevEvalTask).where(*task_conds))
        ).scalar_one()

    metrics = await metrics_overview(session, request, ctx)

    # 近 30 天趋势（原型：评价任务 / 发布报告）：按天聚合创建任务数与发布报告数
    tasks = await _task_window_rows(session, request, ctx, days=30)
    today = _now().date()
    labels = [(today - timedelta(days=29 - i)).isoformat() for i in range(30)]
    task_map = {lab: 0 for lab in labels}
    report_map = {lab: 0 for lab in labels}
    for t in tasks:
        lab = t.created_at.date().isoformat() if t.created_at is not None else None
        if lab in task_map:
            task_map[lab] += 1
    if node_ids != []:
        r_conds = [MevEvalReport.published_at >= _now() - timedelta(days=30), MevEvalReport.status == "published"]
        if node_ids is not None:
            r_conds.append(
                MevEvalReport.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids)))
            )
        published = (await session.execute(select(MevEvalReport.published_at).where(*r_conds))).scalars().all()
        for ts in published:
            lab = ts.date().isoformat() if ts is not None else None
            if lab in report_map:
                report_map[lab] += 1
    trend = {
        "labels": labels,
        "series": [
            {"name": "评价任务", "data": [task_map[lab] for lab in labels]},
            {"name": "发布报告", "data": [report_map[lab] for lab in labels]},
        ],
    }

    open_disputes = (
        await session.execute(select(func.count()).select_from(MevDispute).where(MevDispute.status.in_(OPEN_STATUSES)))
    ).scalar_one()
    pending_reviews = (
        await session.execute(
            select(func.count()).select_from(MevReviewTask).where(MevReviewTask.status.in_(("pending", "assigned")))
        )
    ).scalar_one()
    overdue_reviews = (
        await session.execute(
            select(func.count())
            .select_from(MevReviewTask)
            .where(MevReviewTask.status.in_(("pending", "assigned")), MevReviewTask.sla_due_at < _now())
        )
    ).scalar_one()
    todos = {
        "open_disputes": int(open_disputes),
        "pending_reviews": int(pending_reviews),
        "overdue_reviews": int(overdue_reviews),
    }

    # 我的待办明细（原型工作台逐条列出）：复核任务、待仲裁申诉、待确认解释。
    todo_items: list[dict] = []
    review_conds = [MevReviewTask.status.in_(("pending", "assigned"))]
    if node_ids is not None:
        review_conds.append(
            MevReviewTask.target_id.in_(
                select(MevEvalReport.report_id)
                .join(MevDataset, MevDataset.dataset_id == MevEvalReport.dataset_id)
                .where(MevDataset.node_id.in_(node_ids))
            )
        )
    review_rows = (
        (
            await session.execute(
                select(MevReviewTask)
                .where(*review_conds)
                .order_by(MevReviewTask.sla_due_at.asc().nulls_last())
                .limit(5)
            )
        )
        .scalars()
        .all()
    )
    for rt in review_rows:
        overdue_flag = rt.sla_due_at is not None and rt.sla_due_at < _now()
        todo_items.append(
            {
                "tag": "复核超时" if overdue_flag else "待复核",
                "tone": "err" if overdue_flag else "warn",
                "title": rt.title,
                "link": f"/reviews/{rt.review_id}",
                "action_label": "去复核",
                "at": _jsonable(rt.created_at),
            }
        )
    dispute_conds = [MevDispute.status.in_(OPEN_STATUSES)]
    if node_ids is not None:
        dispute_conds.append(
            MevDispute.report_id.in_(
                select(MevEvalReport.report_id)
                .join(MevDataset, MevDataset.dataset_id == MevEvalReport.dataset_id)
                .where(MevDataset.node_id.in_(node_ids))
            )
        )
    dispute_rows = (
        (
            await session.execute(
                select(MevDispute).where(*dispute_conds).order_by(MevDispute.created_at.desc()).limit(5)
            )
        )
        .scalars()
        .all()
    )
    for dp in dispute_rows:
        todo_items.append(
            {
                "tag": "证据审核" if dp.status in ("open", "evidence_review") else "仲裁中",
                "tone": "warn",
                "title": f"申诉 {dp.dispute_id} · {dp.reason[:80]}",
                "link": f"/disputes/{dp.dispute_id}",
                "action_label": "去处理",
                "at": _jsonable(dp.created_at),
            }
        )
    confirm_conds = [MevEvalReport.status == "in_review", MevEvalReport.explanation.is_not(None)]
    if node_ids is not None:
        confirm_conds.append(
            MevEvalReport.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids)))
        )
    confirm_rows = (
        (
            await session.execute(
                select(MevEvalReport).where(*confirm_conds).order_by(MevEvalReport.created_at.desc()).limit(5)
            )
        )
        .scalars()
        .all()
    )
    for rp in confirm_rows:
        todo_items.append(
            {
                "tag": "待确认",
                "tone": "info",
                "title": f"报告 {rp.report_id} 的解释与整改建议待确认",
                "link": f"/eval/reports/{rp.report_id}",
                "action_label": "去确认",
                "at": _jsonable(rp.created_at),
            }
        )
    todos["items"] = todo_items[:8]

    # 告警：出箱死信 + 复核超时 + 申诉超 SLA
    alerts: list[dict] = []
    dead = (
        (
            await session.execute(
                select(MevEventOutbox)
                .where(MevEventOutbox.status == "dead")
                .order_by(MevEventOutbox.created_at.desc())
                .limit(10)
            )
        )
        .scalars()
        .all()
    )
    for ev in dead:
        alerts.append(
            {
                "kind": "outbox_dead",
                "id": ev.id,
                "title": f"事件投递失败：{ev.event_type}",
                "detail": ev.last_error,
                "at": _jsonable(ev.created_at),
                "severity": "critical",
                "target_type": "outbox",
                "target_id": str(ev.id),
            }
        )
    overdue = (
        (
            await session.execute(
                select(MevReviewTask)
                .where(MevReviewTask.status.in_(("pending", "assigned")), MevReviewTask.sla_due_at < _now())
                .order_by(MevReviewTask.sla_due_at)
                .limit(10)
            )
        )
        .scalars()
        .all()
    )
    for rt in overdue:
        alerts.append(
            {
                "kind": "review_overdue",
                "id": rt.review_id,
                "title": f"复核超时：{rt.title}",
                "detail": f"SLA 截止 {_jsonable(rt.sla_due_at)}",
                "at": _jsonable(rt.sla_due_at),
                "severity": "warning",
                "target_type": "review_task",
                "target_id": rt.review_id,
            }
        )
    sla_breached = (
        (
            await session.execute(
                select(MevDispute)
                .where(MevDispute.status.in_(OPEN_STATUSES), MevDispute.sla_due_at < _now())
                .order_by(MevDispute.sla_due_at)
                .limit(10)
            )
        )
        .scalars()
        .all()
    )
    for dp in sla_breached:
        alerts.append(
            {
                "kind": "dispute_sla",
                "id": dp.dispute_id,
                "title": f"申诉超 SLA：{dp.dispute_id}",
                "detail": f"SLA 截止 {_jsonable(dp.sla_due_at)}",
                "at": _jsonable(dp.sla_due_at),
                "severity": "critical",
                "target_type": "dispute",
                "target_id": dp.dispute_id,
            }
        )

    return {
        "datasets": {"total": datasets_total, "active_tasks": int(active_tasks)},
        "metrics": {
            "success_rate_30d": metrics["success_rate"],
            "avg_duration_seconds_30d": metrics["avg_duration_seconds"],
            "gate_hit_rate_30d": metrics["gate_hit_rate"],
        },
        "grades": {"distribution": grade_distribution, "total": sum(grade_distribution.values())},
        "gate_hits": {"count_30d": metrics["gate_hits_count"]},
        "trend": trend,
        "todos": todos,
        "alerts": alerts,
    }


# —— 人工复核工作台：列表、上下文与批量认领/转派（原型 reviews）。


async def list_review_tasks_enriched(
    session: AsyncSession,
    request: Any,
    ctx: RequestContext,
    *,
    status: str | None = None,
    kind: str | None = None,
    overdue: bool = False,
    mine: bool = False,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    """复核列表：补数据集标题、等级/可信度、SLA 剩余与超时标记。"""
    items, total = await list_review_tasks(
        session,
        request,
        ctx,
        status=status,
        kind=kind,
        overdue=overdue,
        mine=mine,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )
    now = _now()
    titles = await _review_target_titles(session, items)
    for it in items:
        it.update(titles.get(it["target_id"], {}))
        due = _parse_dt(it.get("sla_due_at"))
        if due and it.get("status") in ("pending", "assigned"):
            it["overdue"] = due < now
            it["sla_remaining_hours"] = round((due - now).total_seconds() / 3600, 1)
        else:
            it["overdue"] = False
            it["sla_remaining_hours"] = None
    return items, total


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


async def _review_target_titles(session: AsyncSession, items: list[dict]) -> dict[str, dict]:
    """按 target_id 批量取报告等级/可信度与数据集标题（避免逐条查询）。"""
    report_ids = {it["target_id"] for it in items if it.get("target_type") in ("report", "eval_report")}
    task_ids = {it["task_id"] for it in items if it.get("task_id")}
    out: dict[str, dict] = {}
    reports: dict[str, Any] = {}
    if report_ids:
        reports = {
            r.report_id: r
            for r in (await session.execute(select(MevEvalReport).where(MevEvalReport.report_id.in_(report_ids))))
            .scalars()
            .all()
        }
        dataset_ids = {r.dataset_id for r in reports.values()}
        datasets = {}
        if dataset_ids:
            datasets = {
                d.dataset_id: d
                for d in (await session.execute(select(MevDataset).where(MevDataset.dataset_id.in_(dataset_ids))))
                .scalars()
                .all()
            }
        for rid, r in reports.items():
            ds = datasets.get(r.dataset_id)
            out[rid] = {
                "target_title": ds.title if ds else r.dataset_id,
                "dataset_id": r.dataset_id,
                "grade": r.grade,
                "total_score": float(r.total_score) if r.total_score is not None else None,
                "confidence": float(r.confidence) if r.confidence is not None else None,
                "coverage": float(r.coverage) if r.coverage is not None else None,
                "target_status": r.status,
                "limited": bool(r.limited),
            }
    if task_ids:
        tasks = {
            t.task_id: t
            for t in (await session.execute(select(MevEvalTask).where(MevEvalTask.task_id.in_(task_ids))))
            .scalars()
            .all()
        }
        dataset_ids = {t.dataset_id for t in tasks.values()}
        datasets = {}
        if dataset_ids:
            datasets = {
                d.dataset_id: d
                for d in (await session.execute(select(MevDataset).where(MevDataset.dataset_id.in_(dataset_ids))))
                .scalars()
                .all()
            }
        for it in items:
            tid = it.get("task_id")
            if tid and tid in tasks and it["target_id"] not in out:
                t = tasks[tid]
                ds = datasets.get(t.dataset_id)
                out[it["target_id"]] = {"target_title": ds.title if ds else t.dataset_id, "dataset_id": t.dataset_id}
    return out


async def review_context(session: AsyncSession, review_id: str) -> dict[str, Any]:
    """复核上下文聚合：报告摘要 + 待确认项 + 关联指标 + 操作时间线（原型 reviews 详情）。"""
    review = await get_review_task(session, review_id)
    summary: dict[str, Any] = {}
    pending: list[dict] = []
    samples: list[dict] = []
    timeline: list[dict] = []

    report = None
    if review.get("target_type") in ("report", "eval_report"):
        report = (
            await session.execute(select(MevEvalReport).where(MevEvalReport.report_id == review["target_id"]))
        ).scalar_one_or_none()
    if report is None and review.get("task_id"):
        report = (
            await session.execute(select(MevEvalReport).where(MevEvalReport.task_id == review["task_id"]))
        ).scalar_one_or_none()
    dataset = None
    if report is not None:
        dataset = await session.get(MevDataset, report.dataset_id)
        summary = {
            "report_id": report.report_id,
            "dataset_id": report.dataset_id,
            "dataset_title": dataset.title if dataset else report.dataset_id,
            "grade": report.grade,
            "total_score": float(report.total_score) if report.total_score is not None else None,
            "confidence": float(report.confidence) if report.confidence is not None else None,
            "coverage": float(report.coverage) if report.coverage is not None else None,
            "limited": bool(report.limited),
            "status": report.status,
            "gate_hits": report.gate_hits or [],
            "dim_scores": report.dim_scores or {},
            "evidence_complete": bool(report.evidence_complete),
            "published_at": _jsonable(report.published_at),
            "sample_count": 0,
            "abnormal_count": 0,
        }
        from app.models.eval import MevIndicatorResult

        results = (
            (
                await session.execute(
                    select(MevIndicatorResult)
                    .where(MevIndicatorResult.task_id == report.task_id)
                    .order_by(MevIndicatorResult.indicator_id.asc())
                )
            )
            .scalars()
            .all()
        )
        summary["sample_count"] = len(results)
        for r in results:
            item = {
                "result_id": int(r.result_id),
                "indicator_id": r.indicator_id,
                "indicator_version": r.indicator_version,
                "score": float(r.score) if r.score is not None else None,
                "verdict": r.verdict,
                "na_flag": bool(r.na_flag),
                "na_reason": r.na_reason,
                "audit_required": bool(r.audit_required),
                "chain_complete": bool(r.chain_complete),
                "rule_hits": r.rule_hits or [],
                "computed_at": _jsonable(r.computed_at),
            }
            samples.append(item)
            if item["audit_required"] or item["na_flag"] or (item["score"] is not None and item["score"] < 0.6):
                pending.append(item)
        summary["abnormal_count"] = len(pending)
    elif review.get("task_id"):
        task = await session.get(MevEvalTask, review["task_id"])
        if task is not None:
            dataset = await session.get(MevDataset, task.dataset_id)
            summary = {
                "task_id": task.task_id,
                "dataset_id": task.dataset_id,
                "dataset_title": dataset.title if dataset else task.dataset_id,
                "status": task.status,
                "progress": float(task.progress) if task.progress is not None else None,
            }

    timeline.append({"at": review.get("created_at"), "event": "复核任务创建", "actor": "system"})
    if review.get("decided_at"):
        timeline.append(
            {
                "at": review.get("decided_at"),
                "event": f"复核结论 {review.get('status')}",
                "actor": str(review.get("decided_by") or ""),
            }
        )
    audit_rows = (
        (
            await session.execute(
                select(MevAuditLog)
                .where(MevAuditLog.target_type == "review_task", MevAuditLog.target_id == review_id)
                .order_by(MevAuditLog.occurred_at.asc())
            )
        )
        .scalars()
        .all()
    )
    for row in audit_rows:
        timeline.append(
            {
                "at": _jsonable(row.occurred_at),
                "event": row.action,
                "actor": row.actor_name or (str(row.actor_id) if row.actor_id else ""),
                "detail": row.detail or {},
            }
        )
    return {
        "review": review,
        "summary": summary,
        "pending_items": pending,
        "samples": samples,
        "timeline": timeline,
    }


async def bulk_claim_reviews(session: AsyncSession, ctx: RequestContext, review_ids: list[str]) -> dict[str, Any]:
    """批量认领：pending/assigned → assigned，assignee 置为当前用户。"""
    if not review_ids:
        raise biz(MODULE_OPS, 422, 1, "review_ids 不能为空")
    now = _now()
    rows = (await session.execute(select(MevReviewTask).where(MevReviewTask.review_id.in_(review_ids)))).scalars().all()
    claimed = []
    for row in rows:
        if row.status in ("pending", "assigned"):
            row.assignee_id = _uuid(ctx.user_id)
            row.status = "assigned"
            claimed.append(row.review_id)
            await audit.record(
                session,
                action="review.claim",
                target_type="review_task",
                target_id=row.review_id,
                detail={"claimed_at": now.isoformat()},
            )
    await session.commit()
    return {"claimed": claimed, "count": len(claimed)}


async def assign_review(
    session: AsyncSession, ctx: RequestContext, review_id: str, assignee_id: str | None, assignee_role: str | None
) -> dict[str, Any]:
    """转派：按 assignee_id/assignee_role 转派，未结束的任务状态置 assigned。"""
    row = (
        await session.execute(select(MevReviewTask).where(MevReviewTask.review_id == review_id))
    ).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_OPS, "复核任务")
    if row.status not in ("pending", "assigned"):
        raise biz(MODULE_OPS, 409, 5, "复核任务已处理或已关闭", [{"field": "status", "value": row.status}])
    row.assignee_id = _uuid(assignee_id)
    row.assignee_role = assignee_role
    row.status = "assigned"
    await audit.record(
        session,
        action="review.assign",
        target_type="review_task",
        target_id=review_id,
        detail={"assignee_id": assignee_id, "assignee_role": assignee_role},
    )
    await session.commit()
    return dump(row)


# —— 节点清单：增强卡片、贡献与删除（原型 ops-nodes / ops-contributions / ops-schedules）。


async def list_nodes_enriched(
    session: AsyncSession, *, page: int = 1, page_size: int = 20, status: str | None = None, keyword: str | None = None
) -> tuple[list[dict], int]:
    """节点列表：补数据集数量、有效率、任务等分布与最近活跃时间。"""
    conds = []
    if status:
        conds.append(MevNodeRegistry.status == status)
    if keyword:
        like = f"%{keyword}%"
        conds.append(or_(MevNodeRegistry.node_id.ilike(like), MevNodeRegistry.name.ilike(like)))
    count_q = select(func.count()).select_from(MevNodeRegistry)
    if conds:
        count_q = count_q.where(*conds)
    total = (await session.execute(count_q)).scalar_one()
    q = select(MevNodeRegistry)
    if conds:
        q = q.where(*conds)
    rows = (
        (
            await session.execute(
                q.order_by(MevNodeRegistry.registered_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    node_ids = {r.node_id for r in rows}
    ds_counts: dict[str, int] = {}
    report_counts: dict[str, int] = {}
    last_active: dict[str, Any] = {}
    grades: dict[str, dict[str, int]] = {}
    if node_ids:
        for node_id, count in (
            await session.execute(
                select(MevDataset.node_id, func.count())
                .where(MevDataset.node_id.in_(node_ids))
                .group_by(MevDataset.node_id)
            )
        ).all():
            ds_counts[node_id] = int(count)
        for node_id, count in (
            await session.execute(
                select(MevDataset.node_id, func.count())
                .select_from(MevEvalReport)
                .join(MevDataset, MevDataset.dataset_id == MevEvalReport.dataset_id)
                .where(MevDataset.node_id.in_(node_ids), MevEvalReport.status == "published")
                .group_by(MevDataset.node_id)
            )
        ).all():
            report_counts[node_id] = int(count)
        for node_id, updated in (
            await session.execute(
                select(MevDataset.node_id, func.max(MevDataset.updated_at))
                .where(MevDataset.node_id.in_(node_ids))
                .group_by(MevDataset.node_id)
            )
        ).all():
            last_active[node_id] = _jsonable(updated)
        for node_id, grade, count in (
            await session.execute(
                select(MevDataset.node_id, MevEvalReport.grade, func.count())
                .select_from(MevEvalReport)
                .join(MevDataset, MevDataset.dataset_id == MevEvalReport.dataset_id)
                .where(MevDataset.node_id.in_(node_ids), MevEvalReport.status == "published")
                .group_by(MevDataset.node_id, MevEvalReport.grade)
            )
        ).all():
            grades.setdefault(node_id, {})[grade] = int(count)
    items = []
    for r in rows:
        item = dump(r)
        item["dataset_count"] = ds_counts.get(r.node_id, 0)
        item["published_report_count"] = report_counts.get(r.node_id, 0)
        item["grade_distribution"] = grades.get(r.node_id, {})
        item["last_active_at"] = last_active.get(r.node_id)
        token_hash = getattr(r, "agent_token_hash", None)
        item["token_fingerprint"] = f"{token_hash[:12]}…" if token_hash else None
        item.pop("agent_token_hash", None)
        items.append(item)
    return items, int(total)


async def node_stats(session: AsyncSession) -> dict[str, Any]:
    """节点统计条：总数与状态分布、数据集/生效报告总量、近 24 小时活跃与沉默节点。

    节点尚无独立心跳表，以血缘事件 ``reported_by`` 的近 24 小时上报作为活跃判据；
    无上报的已接入节点计入 ``stale``（原型“心跳异常”）。
    """
    from app.models.lineage import MevLineageEdge

    rows = (await session.execute(select(MevNodeRegistry.status, func.count()).group_by(MevNodeRegistry.status))).all()
    counts = {status: int(n) for status, n in rows}
    datasets = (await session.execute(select(func.count()).select_from(MevDataset))).scalar_one()
    published = (
        await session.execute(
            select(func.count())
            .select_from(MevEvalReport)
            .where(MevEvalReport.status == "published", MevEvalReport.superseded_by.is_(None))
        )
    ).scalar_one()
    cutoff = _now() - timedelta(hours=24)
    active_rows = (
        await session.execute(
            select(MevLineageEdge.reported_by, func.max(MevLineageEdge.occurred_at))
            .where(MevLineageEdge.occurred_at >= cutoff)
            .group_by(MevLineageEdge.reported_by)
        )
    ).all()
    active_nodes = {str(node) for node, _seen in active_rows if node}
    all_nodes = {node_id for (node_id,) in (await session.execute(select(MevNodeRegistry.node_id))).all()}
    stale = len(all_nodes - active_nodes)
    return {
        "all": sum(counts.values()),
        **counts,
        "datasets": int(datasets),
        "published_reports": int(published),
        "active_24h": len(active_nodes & all_nodes),
        "stale": stale,
    }


async def contributions_summary(
    session: AsyncSession, request: Any, ctx: RequestContext, *, period: str | None = None, node_id: str | None = None
) -> dict[str, Any]:
    """本期贡献汇总：总贡献分、参与节点、参与数据集、Top 节点与较上期变化。

    未指定 ``period`` 时取最近一个有贡献记录的结算周期（与原型“本期”一致），
    避免把历史各期混加进总额。
    """
    node_ids = await scoped_node_ids(session, request, ctx)
    empty: dict[str, Any] = {
        "period": period,
        "total_score": 0.0,
        "nodes": 0,
        "datasets": 0,
        "top_node": None,
        "previous": None,
        "change_pct": None,
    }
    if node_ids == []:
        return empty
    base_conds = []
    if node_id:
        base_conds.append(MevContribution.node_id == node_id)
    if node_ids is not None:
        base_conds.append(MevContribution.node_id.in_(node_ids))
    effective: date | None
    if period:
        effective = _parse_period(period)
        if effective is None:
            raise biz(MODULE_OPS, 422, 4, "period 格式非法，应为 YYYY-MM", [{"field": "period", "value": period}])
    else:
        effective = (await session.execute(select(func.max(MevContribution.period)).where(*base_conds))).scalar_one()
    if effective is None:
        return empty
    rows = (
        (await session.execute(select(MevContribution).where(*base_conds, MevContribution.period == effective)))
        .scalars()
        .all()
    )
    total = sum(float(r.score or 0) for r in rows)
    by_node: dict[str, float] = {}
    for r in rows:
        by_node[r.node_id] = by_node.get(r.node_id, 0.0) + float(r.score or 0)
    top = max(by_node.items(), key=lambda kv: kv[1]) if by_node else None
    prev_month = (effective.replace(day=1) - timedelta(days=1)).replace(day=1)
    prev_rows = (
        (await session.execute(select(MevContribution).where(*base_conds, MevContribution.period == prev_month)))
        .scalars()
        .all()
    )
    prev_total = sum(float(r.score or 0) for r in prev_rows)
    previous = {"period": prev_month.isoformat()[:7], "total_score": round(prev_total, 2)}
    change_pct = None
    if prev_total:
        change_pct = round((total - prev_total) / prev_total * 100, 1)
    return {
        "period": effective.isoformat()[:7],
        "total_score": round(total, 2),
        "nodes": len(by_node),
        "datasets": len({r.dataset_id for r in rows}),
        "top_node": {"node_id": top[0], "score": round(top[1], 2)} if top else None,
        "previous": previous,
        "change_pct": change_pct,
    }


async def delete_reeval_policy(session: AsyncSession, ctx: RequestContext, policy_id: int) -> dict[str, Any]:
    row = await session.get(MevReevalPolicy, policy_id)
    if row is None:
        raise not_found(MODULE_OPS, "复评策略")
    await session.delete(row)
    await audit.record(
        session, action="reeval_policy.delete", target_type="reeval_policy", target_id=str(policy_id), detail={}
    )
    await session.commit()
    return {"policy_id": policy_id, "deleted": True}
