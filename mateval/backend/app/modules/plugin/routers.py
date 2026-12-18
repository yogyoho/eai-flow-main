"""P-21 插件管理路由（前缀 /api/v1/meta/plugins）。

权限：读 require_read；注册/提交/回归回传 mateval:config；审核/发布/退役 mateval:approve。
平台不执行插件代码，只登记 manifest、代码包地址与回归结果。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common import idempotency
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.plugin import service
from app.modules.plugin.schemas import (
    PluginIn,
    PluginReviewIn,
    RegressionIn,
    RetireIn,
    SubmitIn,
)

router = APIRouter(prefix="/api/v1/meta/plugins", tags=["插件管理"])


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
async def list_plugins(
    kind: str | None = None,
    status: str | None = None,
    generated_by: str | None = None,
    keyword: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_plugins(
        session,
        kind=kind,
        status=status,
        generated_by=generated_by,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )
    return paged(items, total, page, page_size)


@router.get("/stats")
async def plugin_stats(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.plugin_stats(session))


@router.get("/export")
async def export_plugins(
    kind: str | None = None,
    status: str | None = None,
    generated_by: str | None = None,
    keyword: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    content = await service.export_csv(session, kind=kind, status=status, generated_by=generated_by, keyword=keyword)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="plugins.csv"'},
    )


@router.post("")
async def create_plugin(
    request: Request,
    body: PluginIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.create_plugin(session, ctx, body, idem_key=key, req_hash=req_hash)
    return created(data)


@router.get("/{plugin_id}/{version}")
async def get_plugin(
    plugin_id: str,
    version: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_plugin(session, plugin_id, version))


@router.post("/{plugin_id}/{version}/submit")
async def submit_plugin(
    request: Request,
    plugin_id: str,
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
    data = await service.submit_plugin(
        session, ctx, plugin_id, version, body.note if body else None, idem_key=key, req_hash=req_hash
    )
    return ok(data, "已提交审核")


@router.post("/{plugin_id}/{version}/review")
async def review_plugin(
    request: Request,
    plugin_id: str,
    version: str,
    body: PluginReviewIn,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.review_plugin(session, ctx, plugin_id, version, body, idem_key=key, req_hash=req_hash)
    return ok(data, "审核通过" if body.approve else "已驳回")


@router.post("/{plugin_id}/{version}/regression")
async def record_regression(
    request: Request,
    plugin_id: str,
    version: str,
    body: RegressionIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.record_regression(session, ctx, plugin_id, version, body, idem_key=key, req_hash=req_hash)
    return ok(data, "回归结果已登记")


@router.post("/{plugin_id}/{version}/publish")
async def publish_plugin(
    request: Request,
    plugin_id: str,
    version: str,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, None)
    if cached is not None:
        return cached
    data = await service.publish_plugin(session, ctx, plugin_id, version, idem_key=key, req_hash=req_hash)
    return ok(data, "插件已发布")


@router.post("/{plugin_id}/{version}/retire")
async def retire_plugin(
    request: Request,
    plugin_id: str,
    version: str,
    body: RetireIn,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json"))
    if cached is not None:
        return cached
    data = await service.retire_plugin(session, ctx, plugin_id, version, body.reason, idem_key=key, req_hash=req_hash)
    return ok(data, "插件已退役")
