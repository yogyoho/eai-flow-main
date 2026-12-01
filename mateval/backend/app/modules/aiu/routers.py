"""AI 可用性模块路由（前缀 /api/v1/aiu；路由总表 §9.3）。

权限：依赖上报 `trace` 或机器（服务令牌 ctx.permissions=["*"] 天然通过 require）；评分创建
mateval:evaluate；读一律 require_read。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common.responses import accepted, created, ok, paged
from app.db.engine import get_db
from app.modules.aiu import service
from app.modules.aiu.schemas import DependencyCreate, ScoreCreate

router = APIRouter(prefix="/api/v1/aiu", tags=["可用性"])


@router.post("/dependencies")
async def receive_dependency(
    body: DependencyCreate,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:trace")),
):
    data, duplicated = await service.receive_dependency(session, ctx=ctx, body=body)
    if duplicated:
        # 幂等：唯一键（dataset_id+kind+source_system+external_ref）重复 → 409 返回已有行
        return ok(data, message="依赖已登记（幂等返回已有记录）", status_code=409)
    return created(data)


@router.get("/dependencies")
async def list_dependencies(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    dataset_id: str | None = None,
    kind: str | None = None,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_dependencies(
        session, request=request, ctx=ctx, page=page, page_size=page_size, dataset_id=dataset_id, kind=kind
    )
    return paged(items, total, page, page_size)


@router.post("/scores")
async def create_score(
    body: ScoreCreate,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    task = await service.create_score(session, ctx=ctx, body=body, idempotency_key=idempotency_key)
    task_id = str(task.get("task_id"))
    return accepted(
        task_id,
        str(task.get("status", "pending")),
        f"/api/v1/aiu/scores/{task_id}",
        extra={"eval_task_url": f"/api/v1/eval/tasks/{task_id}"},
    )


@router.get("/scores/{task_id}")
async def get_score(
    task_id: str,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_score(session, request=request, ctx=ctx, task_id=task_id))


@router.get("/readiness")
async def readiness(
    request: Request,
    dataset_id: str = Query(...),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.readiness(session, request=request, ctx=ctx, dataset_id=dataset_id))
