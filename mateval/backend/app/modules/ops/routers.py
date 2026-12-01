"""运营后台路由（详细设计 §9.3）。

权限映射：申诉 mateval:appeal；复核 mateval:review；仲裁 mateval:arbitrate；撤回仅本人；
节点/计量/策略/排程 mateval:ops；审计 mateval:audit；其余读 mateval:read。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import current_context, require, require_read
from app.common.idempotency import check as idem_check
from app.common.idempotency import request_hash
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.ops import schemas, service

router = APIRouter(prefix="/api/v1/ops", tags=["运营"])


# ── 申诉仲裁 ──


@router.post("/disputes")
async def create_dispute(
    request: Request,
    body: schemas.DisputeCreate,
    ctx: RequestContext = Depends(require("mateval:appeal")),
    session: AsyncSession = Depends(get_db),
):
    idem = request.headers.get("Idempotency-Key")
    req_hash = request_hash(body.model_dump())
    if idem:
        hit = await idem_check(session, f"ops.dispute:{idem}", req_hash)
        if hit is not None:
            return created(hit["data"], "申诉已受理")
    data = await service.create_dispute(session, ctx, body)
    if idem:
        from app.common.idempotency import save as idem_save

        idem_save(session, idem_key=f"ops.dispute:{idem}", req_hash=req_hash, status_code=201, response=data)
        await session.commit()
    return created(data, "申诉已受理")


@router.get("/disputes")
async def list_disputes(
    request: Request,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_disputes(
        session, request, ctx, status=status, page=max(1, page), page_size=min(max(1, page_size), 100)
    )
    return paged(items, total, page, page_size)


@router.get("/disputes/{dispute_id}")
async def get_dispute(
    request: Request,
    dispute_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_dispute(session, request, ctx, dispute_id))


@router.post("/disputes/{dispute_id}/evidence-review")
async def evidence_review(
    dispute_id: str,
    body: schemas.EvidenceReviewIn,
    ctx: RequestContext = Depends(require("mateval:review")),
    session: AsyncSession = Depends(get_db),
):
    """证据复核：写复核记录（审计）→ status=arbitrating。"""
    return ok(await service.evidence_review(session, ctx, dispute_id, body))


@router.post("/disputes/{dispute_id}/arbitrate")
async def arbitrate(
    dispute_id: str,
    body: schemas.ArbitrateIn,
    ctx: RequestContext = Depends(require("mateval:arbitrate")),
    session: AsyncSession = Depends(get_db),
):
    """仲裁：写结论、解锁数据集、upheld 创建定向复评任务（trigger_type=appeal）。"""
    return ok(await service.arbitrate(session, ctx, dispute_id, body))


@router.post("/disputes/{dispute_id}/withdraw")
async def withdraw_dispute(
    dispute_id: str,
    ctx: RequestContext = Depends(current_context),
    session: AsyncSession = Depends(get_db),
):
    """撤回申诉（仅申请人本人）。"""
    return ok(await service.withdraw_dispute(session, ctx, dispute_id))


# ── 复核任务 ──


@router.get("/review-tasks")
async def list_review_tasks(
    request: Request,
    status: str | None = None,
    kind: str | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_review_tasks(
        session, request, ctx, status=status, kind=kind, page=max(1, page), page_size=min(max(1, page_size), 100)
    )
    return paged(items, total, page, page_size)


@router.post("/review-tasks")
async def create_review_task(
    body: schemas.ReviewTaskCreate,
    ctx: RequestContext = Depends(require("mateval:review")),
    session: AsyncSession = Depends(get_db),
):
    """创建复核任务（用户 mateval:review 或系统通道）。"""
    return created(await service.create_review_task(session, ctx, body))


@router.get("/review-tasks/{review_id}")
async def get_review_task(
    review_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    _ = ctx
    return ok(await service.get_review_task(session, review_id))


@router.post("/review-tasks/{review_id}/decision")
async def decide_review_task(
    review_id: str,
    body: schemas.ReviewDecisionIn,
    ctx: RequestContext = Depends(require("mateval:review")),
    session: AsyncSession = Depends(get_db),
):
    """复核结论；overrides 非空时 note 必填。报告侧联动由引擎轮询复核任务表。"""
    return ok(await service.decide_review_task(session, ctx, review_id, body))


# ── 节点 ──


@router.get("/nodes")
async def list_nodes(
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    _ = ctx
    items, total = await service.list_nodes(session, page=max(1, page), page_size=min(max(1, page_size), 100))
    return paged(items, total, page, page_size)


@router.post("/nodes")
async def create_node(
    body: schemas.NodeCreate,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    """注册节点：初始令牌明文仅返回一次。"""
    return created(await service.create_node(session, ctx, body), "节点已注册")


@router.get("/nodes/{node_id}/dashboard")
async def node_dashboard(
    request: Request,
    node_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.node_dashboard(session, request, ctx, node_id))


@router.post("/nodes/{node_id}/token")
async def rotate_node_token(
    node_id: str,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    """重签节点令牌：新明文一次返回，旧令牌失效。"""
    return ok(await service.rotate_node_token(session, ctx, node_id))


# ── 贡献计量 ──


@router.get("/contributions")
async def list_contributions(
    request: Request,
    node_id: str | None = None,
    period: str | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_contributions(
        session, request, ctx, node_id=node_id, period=period, page=max(1, page), page_size=min(max(1, page_size), 100)
    )
    return paged(items, total, page, page_size)


@router.post("/contributions/recompute")
async def recompute_contributions(
    request: Request,
    body: schemas.ContributionRecomputeIn,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    """按 §7.8 公式重算并覆盖本期贡献；门控命中的生效报告 q=0。"""
    return ok(await service.recompute_contributions(session, request, ctx, body.period), "重算完成")


# ── 复评策略 ──


@router.get("/reeval-policies")
async def list_reeval_policies(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    _ = ctx
    return ok(await service.list_reeval_policies(session))


@router.put("/reeval-policies")
async def upsert_reeval_policy(
    body: schemas.ReevalPolicyIn,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.upsert_reeval_policy(session, ctx, body))


# ── 批量评价排程 ──


@router.get("/batch-schedules")
async def list_batch_schedules(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_batch_schedules(
        session, request, ctx, page=max(1, page), page_size=min(max(1, page_size), 100)
    )
    return paged(items, total, page, page_size)


@router.post("/batch-schedules")
async def create_batch_schedule(
    body: schemas.BatchScheduleIn,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    return created(await service.create_batch_schedule(session, ctx, body))


@router.put("/batch-schedules/{schedule_id}")
async def update_batch_schedule(
    schedule_id: int,
    body: schemas.BatchScheduleUpdate,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.update_batch_schedule(session, ctx, schedule_id, body))


@router.delete("/batch-schedules/{schedule_id}")
async def delete_batch_schedule(
    schedule_id: int,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.delete_batch_schedule(session, ctx, schedule_id))


@router.post("/batch-schedules/{schedule_id}/run")
async def run_batch_schedule(
    request: Request,
    schedule_id: int,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    """手动"立即运行"：对筛选命中的数据集批量建任务，限流 200。"""
    return ok(await service.run_batch_schedule(session, request, ctx, schedule_id), "批量任务已创建")


# ── 看板与审计 ──


@router.get("/metrics/overview")
async def metrics_overview(
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.metrics_overview(session, request, ctx))


@router.get("/gate-hits/stats")
async def gate_hits_stats(
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.gate_hits_stats(session, request, ctx))


@router.get("/audit-logs")
async def list_audit_logs(
    actor_id: str | None = None,
    action: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require("mateval:audit")),
    session: AsyncSession = Depends(get_db),
):
    _ = ctx
    items, total = await service.list_audit_logs(
        session,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        page=max(1, page),
        page_size=min(max(1, page_size), 100),
    )
    return paged(items, total, page, page_size)


@router.get("/audit-logs/export")
async def export_audit_logs(
    actor_id: str | None = None,
    action: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    ctx: RequestContext = Depends(require("mateval:audit")),
    session: AsyncSession = Depends(get_db),
):
    """审计日志 JSON 下载；导出行为本身记审计（audit.export）。"""
    items = await service.export_audit_logs(
        session,
        ctx,
        {
            "actor_id": actor_id,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
        },
    )
    resp = ok({"items": items, "total": len(items)})
    resp.headers["Content-Disposition"] = 'attachment; filename="mateval-audit-logs.json"'
    return resp


@router.get("/dashboard")
async def ops_dashboard(
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """工作台/看板聚合；缺失字段给默认值，前端兜底。"""
    return ok(await service.ops_dashboard(session, request, ctx))
