"""价值评估路由（详细设计 §9.3）。

权限：评估创建 = mateval:value；usage/feedback = 服务通道（require_service）；其余读 = mateval:read。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read, require_service
from app.common.idempotency import check as idem_check
from app.common.idempotency import request_hash
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.models.value import MevValueAssessment
from app.modules.value import extras, schemas, service

router = APIRouter(prefix="/api/v1/value", tags=["价值"])


@router.post("/assessments")
async def create_assessment(
    request: Request,
    body: schemas.AssessmentCreate,
    ctx: RequestContext = Depends(require("mateval:value")),
    session: AsyncSession = Depends(get_db),
):
    """创建价值评估：同步计算一期口径，返回评估（含 dims/attribution/econ_reference/disclaimer）。"""
    idem = request.headers.get("Idempotency-Key")
    req_hash = request_hash(body.model_dump())
    if idem:
        hit = await idem_check(session, f"value.assess:{idem}", req_hash)
        if hit is not None:
            return ok(hit["data"])
    data = await service.create_assessment(session, ctx, body)
    if idem:
        from app.common.idempotency import save as idem_save

        idem_save(session, idem_key=f"value.assess:{idem}", req_hash=req_hash, status_code=200, response=data)
        await session.commit()
    return ok(data, "评估完成")


@router.post("/weights/preview")
async def preview_value_weights(
    body: schemas.WeightPreviewIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    """P-23 权重影响预演：按新权重重算历史评估，返回等级变化比例（不落库）。"""
    return ok(
        await service.preview_weights(session, weights=body.weights, thresholds=body.thresholds, scenario=body.scenario)
    )


@router.get("/assessments")
async def list_assessments(
    request: Request,
    dataset_id: str | None = None,
    scenario: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_assessments(
        session,
        request,
        ctx,
        dataset_id=dataset_id,
        scenario=scenario,
        status=status,
        page=max(1, page),
        page_size=min(max(1, page_size), 100),
    )
    return paged(items, total, page, page_size)


@router.get("/assessments/{assess_id}")
async def get_assessment(
    request: Request,
    assess_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    data = await service.get_assessment(session, request, ctx, assess_id)
    row = await session.get(MevValueAssessment, assess_id)
    if row is not None:
        data.update(await extras.assessment_insights(session, request, ctx, row, data))
    return ok(data)


@router.get("/peer-comparison")
async def peer_comparison(
    request: Request,
    domain: str,
    scenario: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """同类对标排名（mev_value_benchmark 最新快照；cohort 前缀 = 领域）。"""
    return ok(await service.peer_comparison(session, request, ctx, domain=domain, scenario=scenario))


@router.get("/scenario-profiles")
async def scenario_profiles(
    scenario: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """场景价值权重配置集（type=value_weight）。"""
    _ = ctx
    return ok(await service.scenario_profiles(session, scenario))


@router.post("/feedback")
async def ingest_feedback(
    body: schemas.EnablementFeedbackIn,
    ctx: RequestContext = Depends(require_service),
    session: AsyncSession = Depends(get_db),
):
    """赋能成效反馈接收（幂等：source_system+external_ref）。"""
    _ = ctx
    return created(await service.ingest_enablement_feedback(session, body), "反馈已接收")


@router.post("/usage-events")
async def ingest_usage_event(
    body: schemas.UsageEventIn,
    ctx: RequestContext = Depends(require_service),
    session: AsyncSession = Depends(get_db),
):
    """复用/引用/下载事件接收（幂等：source_system+external_ref）。"""
    _ = ctx
    return created(await service.ingest_usage_event(session, body), "事件已接收")


@router.get("/benchmarks")
async def latest_benchmarks(
    request: Request,
    dataset_id: str | None = None,
    cohort: str | None = None,
    scenario: str | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """对标快照最新一批（mev_value_benchmark）。"""
    items, total = await service.latest_benchmarks(
        session,
        request,
        ctx,
        dataset_id=dataset_id,
        cohort=cohort,
        scenario=scenario,
        page=max(1, page),
        page_size=min(max(1, page_size), 100),
    )
    return paged(items, total, page, page_size)
