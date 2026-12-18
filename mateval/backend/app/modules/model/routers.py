"""P-27 模型注册与评估路由（前缀 /api/v1/models）。

权限：读 require_read；注册/评估/模式调整 mateval:config；发布/退役 mateval:approve。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common import idempotency
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.model import service
from app.modules.model.schemas import ModeIn, ModelEvalIn, ModelIn, RetireIn

router = APIRouter(prefix="/api/v1/models", tags=["模型注册"])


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
async def list_models(
    usage_mode: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_models(
        session, usage_mode=usage_mode, status=status, keyword=keyword, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.get("/stats")
async def model_stats(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.model_stats(session))


@router.get("/export")
async def export_models(
    usage_mode: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    content = await service.export_csv(session, usage_mode=usage_mode, status=status, keyword=keyword)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="models.csv"'},
    )


@router.post("")
async def create_model(
    request: Request,
    body: ModelIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.create_model(session, ctx, body, idem_key=key, req_hash=req_hash)
    return created(data)


@router.get("/{model_id}/{version}")
async def get_model(
    model_id: str,
    version: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_model(session, model_id, version))


@router.post("/{model_id}/{version}/evaluate")
async def evaluate_model(
    request: Request,
    model_id: str,
    version: str,
    body: ModelEvalIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash, cached = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    if cached is not None:
        return cached
    data = await service.evaluate_model(session, ctx, model_id, version, body, idem_key=key, req_hash=req_hash)
    return ok(data, "评估结果已写入")


@router.post("/{model_id}/{version}/mode")
async def set_mode(
    model_id: str,
    version: str,
    body: ModeIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.set_mode(session, ctx, model_id, version, body.usage_mode), "使用模式已更新")


@router.post("/{model_id}/{version}/publish")
async def publish_model(
    model_id: str,
    version: str,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.publish_model(session, ctx, model_id, version), "模型已发布")


@router.post("/{model_id}/{version}/retire")
async def retire_model(
    model_id: str,
    version: str,
    body: RetireIn,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.retire_model(session, ctx, model_id, version, body.reason), "模型已退役")
