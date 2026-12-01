"""站内通知路由（详细设计 §9.3：读 = mateval:read）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import current_context, require_read
from app.common.responses import ok
from app.db.engine import get_db
from app.modules.notify import service

router = APIRouter(prefix="/api/v1/notify", tags=["通知"])


@router.get("/me")
async def my_inbox(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    unread_only: bool = False,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """我的收件箱（recipient=我 或 role_code=我的角色），按 created_at 倒序，带 unread 数。"""
    items, total, unread = await service.list_inbox(
        session, ctx, page=max(1, page), page_size=min(max(1, page_size), 100), unread_only=unread_only
    )
    return ok({"items": items, "unread": unread, "page": page, "page_size": page_size, "total": total})


@router.post("/{notif_id}/read")
async def mark_read(
    notif_id: int,
    ctx: RequestContext = Depends(current_context),
    session: AsyncSession = Depends(get_db),
):
    """单条已读。"""
    return ok(await service.mark_read(session, ctx, notif_id))


@router.post("/read-all")
async def mark_all_read(
    ctx: RequestContext = Depends(current_context),
    session: AsyncSession = Depends(get_db),
):
    """全部已读。"""
    count = await service.mark_all_read(session, ctx)
    return ok({"updated": count})
