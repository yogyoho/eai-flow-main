"""数据快照路由（前缀 /api/v1/data；二期设计 §4.2）。

权限：
- 上传 `POST /snapshots` → `mateval:evaluate`（高值数据集样本包另需 `mateval:highvalue`）；
- 数据集成推送 `POST /snapshots/sync` → 服务通道 `require_service`；
- 读 `GET /snapshots`、`GET /snapshots/{id}` → `require_read`。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.auth.core import RequestContext
from app.auth.deps import require, require_read, require_service
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.data import service
from app.modules.data.schemas import SnapshotSyncIn, SnapshotUploadIn

router = APIRouter(prefix="/api/v1/data", tags=["数据快照"])


@router.post("/snapshots")
async def create_snapshot(
    body: SnapshotUploadIn,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
):
    data = await service.create_snapshot(session, ctx=ctx, body=body, request=request)
    return created(data)


@router.post("/snapshots/sync")
async def sync_snapshot(
    body: SnapshotSyncIn,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_service),
):
    data = await service.create_snapshot(
        session, ctx=ctx, body=body, request=request, source=body.source or "data-integration"
    )
    return created(data)


@router.get("/snapshots")
async def list_snapshots(
    request: Request,
    dataset_id: str | None = None,
    modality: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_snapshots(
        session, request=request, ctx=ctx, dataset_id=dataset_id, modality=modality, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.get("/snapshots/{snapshot_id}")
async def get_snapshot(
    snapshot_id: str,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_snapshot(session, ctx, snapshot_id, request=request))
