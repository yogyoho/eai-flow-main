"""评价引擎路由（前缀 /api/v1/eval；详细设计 §9.3 评价行）。

权限：创建/取消/复算 mateval:evaluate；报告查看 mateval:read；发布 mateval:publish；
解释确认 mateval:review；抽检 mateval:ops。路由保持薄：参数收发 + 服务层调用。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common.responses import accepted, ok, paged
from app.db.engine import get_db
from app.modules.engine import service
from app.modules.engine.schemas import EvalTaskCreate, RecomputeCreate, SampleRecomputeCreate

router = APIRouter(prefix="/api/v1/eval", tags=["eval"])


@router.post("/tasks")
async def create_task(
    payload: EvalTaskCreate,
    request: Request,
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    session: AsyncSession = Depends(get_db),
):
    """发起评价任务（支持 Idempotency-Key 头或 body.idempotency_key）。"""
    idem_key = payload.idempotency_key or request.headers.get("idempotency-key")
    data = await service.create_task(ctx, request, session, payload, idem_key)
    return accepted(
        data["task_id"],
        data.get("status", "pending"),
        data.get("status_url", f"/api/v1/eval/tasks/{data['task_id']}"),
        extra={"driver": data.get("driver")},
    )


@router.get("/tasks")
async def list_tasks(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    status: str | None = None,
    dataset_id: str | None = None,
    trigger_type: str | None = None,
    keyword: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_tasks(
        ctx,
        request,
        session,
        page=page,
        page_size=page_size,
        status=status,
        dataset_id=dataset_id,
        trigger_type=trigger_type,
        keyword=keyword,
    )
    return paged(items, total, page, page_size)


@router.get("/tasks/{task_id}")
async def get_task(
    task_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_task(ctx, request, session, task_id))


@router.get("/tasks/{task_id}/stages")
async def get_task_stages(
    task_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    detail = await service.get_task(ctx, request, session, task_id)
    return ok({"task_id": task_id, "stages": detail["stages"]})


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.cancel_task(ctx, session, task_id))


@router.get("/tasks/{task_id}/results")
async def list_results(
    task_id: str,
    request: Request,
    page: int = 1,
    page_size: int = 20,
    dim: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_results(ctx, request, session, task_id, page=page, page_size=page_size, dim=dim)
    return paged(items, total, page, page_size)


@router.get("/reports")
async def list_reports(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    grade: str | None = None,
    dataset_id: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_reports(
        ctx,
        request,
        session,
        page=page,
        page_size=page_size,
        grade=grade,
        dataset_id=dataset_id,
        status=status,
        keyword=keyword,
    )
    return paged(items, total, page, page_size)


@router.get("/reports/{report_id}")
async def get_report(
    report_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_report(ctx, request, session, report_id))


@router.get("/reports/{report_id}/file")
async def get_report_file(
    report_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """证据包 JSON 下载（attachment）。"""
    content, filename = await service.report_file(ctx, request, session, report_id)
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/reports/{report_id}/publish")
async def publish_report(
    report_id: str,
    ctx: RequestContext = Depends(require("mateval:publish")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.publish_report(ctx, session, report_id))


@router.post("/reports/{report_id}/recompute")
async def recompute_report(
    report_id: str,
    payload: RecomputeCreate,
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    session: AsyncSession = Depends(get_db),
):
    data = await service.recompute(ctx, session, report_id, payload)
    return accepted(
        data["task_id"],
        data.get("status", "pending"),
        data.get("status_url", f"/api/v1/eval/tasks/{data['task_id']}"),
        extra={"carried_from_task_id": data.get("carried_from_task_id"), "driver": data.get("driver")},
    )


@router.post("/reports/{report_id}/explanation/confirm")
async def confirm_explanation(
    report_id: str,
    ctx: RequestContext = Depends(require("mateval:review")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.confirm_explanation(ctx, session, report_id))


@router.post("/recompute/sample")
async def sample_recompute(
    payload: SampleRecomputeCreate,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.sample_recompute(ctx, session, payload.ratio))


@router.get("/operators/registry")
async def operator_registry(ctx: RequestContext = Depends(require_read)):
    """内置算子注册表自检（一期读库算子清单）。"""
    from app.modules.engine import operators

    return ok({"operator_version": operators.OPERATOR_VERSION, "implemented": sorted(operators.REGISTRY.keys())})
