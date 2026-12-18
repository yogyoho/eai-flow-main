"""P-29 考核指标路由（前缀 /api/v1/ops/metrics）。

权限：读 require_read；写快照 mateval:ops。
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common.responses import ok
from app.db.engine import get_db
from app.modules.metrics import service

router = APIRouter(prefix="/api/v1/ops/metrics", tags=["考核指标"])


@router.get("/acceptance")
async def acceptance(
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = None,
    scope_type: str = "global",
    scope_id: str = "",
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(
        await service.compute_acceptance(
            session, window_from=from_, window_to=to, scope_type=scope_type, scope_id=scope_id
        )
    )


@router.post("/snapshot")
async def snapshot(
    metric_date: date | None = None,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.snapshot(session, ctx, metric_date=metric_date), "指标快照已写入")


@router.get("/daily")
async def daily(
    metric_key: str | None = None,
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.daily_history(session, metric_key=metric_key, window_from=from_, window_to=to))


@router.get("/export-package")
async def export_package(
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    content = await service.export_package(session, ctx, window_from=from_, window_to=to)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="acceptance-metrics.csv"'},
    )
