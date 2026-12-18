"""节点代理路由（二期设计 §3.3；详细设计 §9.4 节点代理契约）。

鉴权走 `require_agent`：节点令牌 `Authorization: Bearer mev_…` 或平台内部
`X-Internal-Auth`。节点令牌只映射到自身 node_id，只能访问本节点任务。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require_agent
from app.common.responses import ok
from app.db.engine import get_db
from app.modules.agent import service
from app.modules.repro.schemas import DeviationItem, ReproTaskHeartbeat, ReproTaskReport

router = APIRouter(prefix="/api/v1/agent", tags=["节点代理"])


class HeartbeatIn(BaseModel):
    """POST /agent/heartbeat：{node_id, capabilities{modalities, executors, cpu, gpu}, version}。"""

    node_id: str = Field(min_length=1)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    version: str = ""


class TaskPollIn(BaseModel):
    """POST /agent/tasks/poll：{node_id, capacity} → 已领取任务（含租约与任务包）。"""

    node_id: str = Field(min_length=1)
    capacity: int = Field(default=1, ge=1, le=50)


class TaskReportIn(BaseModel):
    """POST /agent/tasks/{id}/report：偏差明细与结论（与 ReproTaskReport 同构）。"""

    success: bool | None = None
    success_rate: float | None = Field(default=None, ge=0, le=1)
    deviations: list[DeviationItem] = Field(default_factory=list)
    failure_taxonomy: list[str] = Field(default_factory=list)
    result_uri: str | None = None
    result_fingerprint: str | None = None
    actual_image_ref: str | None = Field(default=None, max_length=300)
    actual_env_fingerprint: str | None = Field(default=None, max_length=200)
    failure_reason: str | None = None


@router.post("/heartbeat")
async def heartbeat(
    payload: HeartbeatIn,
    ctx: RequestContext = Depends(require_agent),
    session: AsyncSession = Depends(get_db),
):
    return ok(
        await service.heartbeat(
            session,
            ctx=ctx,
            node_id=payload.node_id,
            capabilities=payload.capabilities,
            version=payload.version,
        )
    )


@router.post("/tasks/poll")
async def poll_tasks(
    payload: TaskPollIn,
    ctx: RequestContext = Depends(require_agent),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.poll_tasks(session, ctx=ctx, node_id=payload.node_id, capacity=payload.capacity))


@router.post("/tasks/{task_id}/heartbeat")
async def heartbeat_task(
    task_id: str,
    payload: ReproTaskHeartbeat,
    ctx: RequestContext = Depends(require_agent),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.heartbeat_task(session, ctx=ctx, task_id=task_id, body=payload))


@router.post("/tasks/{task_id}/report")
async def report_task(
    task_id: str,
    payload: TaskReportIn,
    ctx: RequestContext = Depends(require_agent),
    session: AsyncSession = Depends(get_db),
):
    body = ReproTaskReport(**payload.model_dump())
    return ok(await service.report_task(session, ctx=ctx, task_id=task_id, body=body))
