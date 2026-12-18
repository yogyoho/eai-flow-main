"""P-19 标准条款台账路由（前缀 /api/v1/meta）。

权限：读 require_read；登记/修改/确认/映射/导入 mateval:config；核对/弃用 mateval:approve。
写接口支持 Idempotency-Key（同键同载荷返回首次响应，同键不同载荷 409）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common import idempotency
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.clause import service
from app.modules.clause.schemas import (
    ClauseConfirmIn,
    ClauseCreateIn,
    ClauseDeprecateIn,
    ClauseImportIn,
    ClauseMapIn,
    ClauseUpdateIn,
)

router = APIRouter(prefix="/api/v1/meta", tags=["标准条款"])


async def _idem(
    session: AsyncSession, request: Request, payload: dict | None
) -> tuple[str | None, str | None, object | None]:
    """返回 (key, hash, cached_response)；命中幂等时直接返回首次响应。"""
    key = request.headers.get("Idempotency-Key")
    if not key:
        return None, None, None
    req_hash = idempotency.request_hash(payload or {})
    hit = await idempotency.check(session, key, req_hash)
    if hit is not None:
        return key, req_hash, ok(hit["data"], status_code=hit["status_code"])
    return key, req_hash, None


# ── 查询 ────────────────────────────────────────────────


@router.get("/clauses")
async def list_clauses(
    standard_id: str | None = None,
    standard_version: str | None = None,
    dimension: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_clauses(
        session,
        standard_id=standard_id,
        standard_version=standard_version,
        dimension=dimension,
        status=status,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )
    return paged(items, total, page, page_size)


@router.get("/clauses/standards")
async def list_standards(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.list_standards(session))


@router.get("/clauses/stats")
async def clause_stats(
    standard_id: str | None = None,
    standard_version: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.clause_stats(session, standard_id=standard_id, standard_version=standard_version))


@router.get("/clauses/coverage")
async def clause_coverage(
    standard_id: str = Query(..., min_length=1),
    standard_version: str = Query(..., min_length=1),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.coverage(session, standard_id=standard_id, standard_version=standard_version))


@router.get("/clauses/export")
async def export_clauses(
    standard_id: str | None = None,
    standard_version: str | None = None,
    dimension: str | None = None,
    status: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    content = await service.export_csv(
        session,
        standard_id=standard_id,
        standard_version=standard_version,
        dimension=dimension,
        status=status,
    )
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="clause-indicator-map.csv"'},
    )


# ── 写入 ────────────────────────────────────────────────


@router.post("/clauses/import")
async def import_clauses(
    request: Request,
    body: ClauseImportIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json"))
    if cached is not None:
        return cached
    data = await service.import_clauses(session, ctx, body.content, idem_key=key, req_hash=req_hash)
    return ok(data, "条款表已导入（新增行均为 pending）")


@router.post("/clauses")
async def create_clause(
    request: Request,
    body: ClauseCreateIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.create_clause(session, ctx, body, idem_key=key, req_hash=req_hash)
    return created(data)


@router.get("/clauses/{clause_id}")
async def get_clause(
    clause_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_clause(session, clause_id))


@router.post("/clauses/{clause_id}/update")
async def update_clause(
    request: Request,
    clause_id: str,
    body: ClauseUpdateIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.update_clause(session, ctx, clause_id, body, idem_key=key, req_hash=req_hash)
    return ok(data, "条款已更新，状态回到待核对")


@router.post("/clauses/{clause_id}/confirm")
async def confirm_clause(
    request: Request,
    clause_id: str,
    body: ClauseConfirmIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.confirm_clause(session, ctx, clause_id, body, idem_key=key, req_hash=req_hash)
    return ok(data, "条款已确认并映射")


@router.post("/clauses/{clause_id}/map")
async def map_clause(
    request: Request,
    clause_id: str,
    body: ClauseMapIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.map_clause(session, ctx, clause_id, body, idem_key=key, req_hash=req_hash)
    return ok(data, "映射已更新")


@router.post("/clauses/{clause_id}/verify")
async def verify_clause(
    request: Request,
    clause_id: str,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, None)
    if cached is not None:
        return cached
    data = await service.verify_clause(session, ctx, clause_id, idem_key=key, req_hash=req_hash)
    return ok(data, "条款已核对")


@router.post("/clauses/{clause_id}/deprecate")
async def deprecate_clause(
    request: Request,
    clause_id: str,
    body: ClauseDeprecateIn,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json"))
    if cached is not None:
        return cached
    data = await service.deprecate_clause(session, ctx, clause_id, body.reason, idem_key=key, req_hash=req_hash)
    return ok(data, "条款已弃用")
