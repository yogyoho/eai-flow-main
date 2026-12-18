"""P-24～P-25 四臂对照实验路由（前缀 /api/v1/value/benchmark-runs）。

权限：读 require_read；创建/校验/运行/完成 mateval:value。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common import idempotency
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.benchmark import service
from app.modules.benchmark.schemas import BenchmarkCreate, CompleteIn

router = APIRouter(prefix="/api/v1/value/benchmark-runs", tags=["价值对照实验"])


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
async def list_runs(
    dataset_id: str | None = None,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_runs(
        session, dataset_id=dataset_id, status=status, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.post("")
async def create_run(
    request: Request,
    body: BenchmarkCreate,
    ctx: RequestContext = Depends(require("mateval:value")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.create_run(session, ctx, body, idem_key=key, req_hash=req_hash)
    return created(data)


@router.get("/{benchmark_id}")
async def get_run(
    benchmark_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_run(session, benchmark_id))


@router.post("/{benchmark_id}/check")
async def recheck_run(
    benchmark_id: str,
    ctx: RequestContext = Depends(require("mateval:value")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.recheck_run(session, ctx, benchmark_id), "一致性预检已重跑")


@router.post("/{benchmark_id}/start")
async def start_run(
    benchmark_id: str,
    ctx: RequestContext = Depends(require("mateval:value")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.start_run(session, ctx, benchmark_id), "实验已提交运行")


@router.post("/{benchmark_id}/complete")
async def complete_run(
    request: Request,
    benchmark_id: str,
    body: CompleteIn,
    ctx: RequestContext = Depends(require("mateval:value")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.complete_run(session, ctx, benchmark_id, body, idem_key=key, req_hash=req_hash)
    return ok(data, "实验结果与贡献记录已写入")
