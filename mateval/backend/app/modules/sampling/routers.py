"""P-20 抽样方案路由（前缀 /api/v1/meta/sampling-plans）。

权限：读 require_read；起草/试算/提交 mateval:config；审核/弃用 mateval:approve。
写接口支持 Idempotency-Key。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common import idempotency
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.sampling import service
from app.modules.sampling.schemas import (
    DeprecateIn,
    ReviewIn,
    SamplingExecuteIn,
    SamplingPlanBody,
    SamplingPlanIn,
    SamplingPreviewIn,
    SubmitIn,
)

router = APIRouter(prefix="/api/v1/meta/sampling-plans", tags=["抽样方案"])


async def _idem(
    session: AsyncSession, request: Request, payload: dict | None
) -> tuple[str | None, str | None, object | None]:
    key = request.headers.get("Idempotency-Key")
    if not key:
        return None, None, None
    req_hash = idempotency.request_hash(payload or {})
    hit = await idempotency.check(session, key, req_hash)
    if hit is not None:
        return key, req_hash, ok(hit["data"], status_code=hit["status_code"])
    return key, req_hash, None


@router.get("")
async def list_plans(
    status: str | None = None,
    domain: str | None = None,
    keyword: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_plans(
        session, status=status, domain=domain, keyword=keyword, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.get("/stats")
async def plan_stats(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.plan_stats(session))


@router.get("/published")
async def published_plans(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """任务发起选择器：只返回已发布方案。"""
    return ok(await service.published_versions(session))


@router.post("/preview")
async def preview_plan(
    body: SamplingPreviewIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.preview(body))


@router.post("")
async def create_plan(
    request: Request,
    body: SamplingPlanIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.create_plan(session, ctx, body, idem_key=key, req_hash=req_hash)
    return created(data)


@router.get("/{plan_id}/{version}")
async def get_plan(
    plan_id: str,
    version: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_plan(session, plan_id, version))


@router.post("/{plan_id}/{version}/update")
async def update_plan(
    request: Request,
    plan_id: str,
    version: str,
    body: SamplingPlanBody,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.update_plan(session, ctx, plan_id, version, body, idem_key=key, req_hash=req_hash)
    return ok(data, "方案已更新")


@router.post("/{plan_id}/{version}/submit")
async def submit_plan(
    request: Request,
    plan_id: str,
    version: str,
    body: SubmitIn | None = None,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(
        session, request, body.model_dump(mode="json", exclude_none=True) if body else None
    )
    if cached is not None:
        return cached
    data = await service.submit_plan(session, ctx, plan_id, version, body, idem_key=key, req_hash=req_hash)
    return ok(data, "已提交审核")


@router.post("/{plan_id}/{version}/review")
async def review_plan(
    request: Request,
    plan_id: str,
    version: str,
    body: ReviewIn,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.review_plan(session, ctx, plan_id, version, body, idem_key=key, req_hash=req_hash)
    return ok(data, "已发布" if body.approve else "已驳回")


@router.post("/{plan_id}/{version}/deprecate")
async def deprecate_plan(
    request: Request,
    plan_id: str,
    version: str,
    body: DeprecateIn,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json"))
    if cached is not None:
        return cached
    data = await service.deprecate_plan(session, ctx, plan_id, version, body.reason, idem_key=key, req_hash=req_hash)
    return ok(data, "方案已弃用")


@router.post("/{plan_id}/{version}/execute")
async def execute_plan(
    plan_id: str,
    version: str,
    body: SamplingExecuteIn,
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    session: AsyncSession = Depends(get_db),
):
    return created(await service.execute_plan(session, ctx, plan_id, version, body.dataset_id, body.task_id))


@router.get("/runs")
async def list_runs(
    dataset_id: str | None = None,
    task_id: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.list_runs(session, dataset_id=dataset_id, task_id=task_id, limit=limit))
