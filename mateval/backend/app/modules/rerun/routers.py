"""P-26 重跑稳定性路由（前缀 /api/v1/value/rerun-stats）。

权限：读 require_read；登记重跑 mateval:value。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common.responses import created, ok
from app.db.engine import get_db
from app.modules.rerun import service
from app.modules.rerun.schemas import RerunIn

router = APIRouter(prefix="/api/v1/value/rerun-stats", tags=["价值稳定性"])


@router.get("")
async def list_reruns(
    assess_id: str = Query(..., min_length=1),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.list_reruns(session, assess_id))


@router.get("/summary")
async def rerun_summary(
    assess_id: str = Query(..., min_length=1),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.summary(session, assess_id))


@router.get("/export")
async def export_reruns(
    assess_id: str = Query(..., min_length=1),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    content = await service.export_csv(session, assess_id)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="value-rerun-stats.csv"'},
    )


@router.post("")
async def record_rerun(
    body: RerunIn,
    ctx: RequestContext = Depends(require("mateval:value")),
    session: AsyncSession = Depends(get_db),
):
    data = await service.record_rerun(session, ctx, body)
    return created(data)
