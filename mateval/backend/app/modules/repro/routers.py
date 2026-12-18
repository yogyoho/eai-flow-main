"""复现模块路由（前缀 /api/v1/repro；路由总表 §9.3）。

权限：任务与快照创建/取消 mateval:evaluate；回传 require_service（服务/节点通道）；读 require_read。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.auth.core import RequestContext
from app.auth.deps import require, require_read, require_service
from app.common.responses import accepted, created, ok, paged
from app.db.engine import get_db
from app.modules.repro import service
from app.modules.repro.schemas import ReproTaskCreate, ReproTaskHeartbeat, ReproTaskReport, SnapshotCreate

router = APIRouter(prefix="/api/v1/repro", tags=["复现"])


def _idem(idempotency_key: str | None, body: SnapshotCreate | ReproTaskCreate, scope: str) -> tuple[str, str] | None:
    if not idempotency_key:
        return None
    from app.common.idempotency import request_hash

    return (f"{scope}:{idempotency_key}", request_hash(body.model_dump()))


@router.post("/snapshots")
async def register_snapshot(
    body: SnapshotCreate,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    key = _idem(idempotency_key, body, "repro.snap")
    if key:
        from app.common import idempotency as idem

        hit = await idem.check(session, key[0], key[1])
        if hit:
            return ok(hit["data"], status_code=hit["status_code"])
    return created(await service.register_snapshot(session, ctx=ctx, body=body, idem=key))


@router.get("/snapshots")
async def list_snapshots(
    request: Request,
    dataset_id: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_snapshots(
        session, request=request, ctx=ctx, dataset_id=dataset_id, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.get("/snapshots/{snapshot_id}/completeness")
async def get_completeness(
    snapshot_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_completeness(session, snapshot_id=snapshot_id))


@router.post("/tasks")
async def create_task(
    body: ReproTaskCreate,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    key = _idem(idempotency_key, body, "repro.task")
    if key:
        from app.common import idempotency as idem

        hit = await idem.check(session, key[0], key[1])
        if hit:
            return ok(hit["data"], status_code=hit["status_code"])
    data = await service.create_task(session, ctx=ctx, body=body, idem=key)
    return accepted(
        data["task_id"],
        data["status"],
        f"/api/v1/repro/tasks/{data['task_id']}",
        extra={
            "download_url": data.get("download_url"),
            "package_key": data.get("package_key"),
            "package_fingerprint": data.get("package_fingerprint"),
            "executor": data.get("executor"),
            "executor_ref": data.get("executor_ref"),
            "dispatch_mode": data.get("mode"),
        },
    )


@router.get("/tasks")
async def list_tasks(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    dataset_id: str | None = None,
    snapshot_id: str | None = None,
    status: str | None = None,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_tasks(
        session,
        request=request,
        ctx=ctx,
        page=page,
        page_size=page_size,
        dataset_id=dataset_id,
        snapshot_id=snapshot_id,
        status=status,
    )
    return paged(items, total, page, page_size)


@router.get("/tasks/export")
async def export_tasks(
    request: Request,
    status: str | None = None,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    """复现任务清单 CSV。"""
    content = await service.export_tasks_csv(session, request=request, ctx=ctx, status=status)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="repro-tasks.csv"'},
    )


@router.get("/tasks/{task_id}")
async def get_task(
    task_id: str,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_task(session, request=request, ctx=ctx, task_id=task_id))


@router.get("/tasks/{task_id}/timeline")
async def get_task_timeline(
    task_id: str,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    """执行阶段时间线与心跳统计。"""
    return ok(await service.task_timeline(session, request=request, ctx=ctx, task_id=task_id))


@router.get("/tasks/{task_id}/result")
async def get_task_result(
    task_id: str,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_task_result(session, request=request, ctx=ctx, task_id=task_id))


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
):
    return ok(await service.cancel_task(session, ctx=ctx, request=request, task_id=task_id))


@router.post("/tasks/{task_id}/report")
async def report_task(
    task_id: str,
    body: ReproTaskReport,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_service),
):
    return ok(await service.report_task(session, ctx=ctx, task_id=task_id, body=body))


@router.post("/tasks/{task_id}/heartbeat")
async def heartbeat_task(
    task_id: str,
    body: ReproTaskHeartbeat,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_service),
):
    """执行器心跳（§9.3）：进度与心跳时间，pending/dispatched 推进为 running。"""
    return ok(await service.heartbeat_task(session, ctx=ctx, task_id=task_id, body=body))


@router.get("/tolerance-profiles")
async def list_tolerance_profiles(
    include_deprecated: bool = False,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.list_tolerance_profiles(session, include_deprecated=include_deprecated))
