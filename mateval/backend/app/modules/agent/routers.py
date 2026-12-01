"""节点代理路由（§9.4 节点代理契约；全部走节点/服务通道 require_service）。

二期交付：心跳、任务轮询与结果回传。一期仅定契约占位：
- heartbeat / poll 返回受理与空队列；
- report 返回 MEV-REP-42301（节点代理二期交付）。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.auth.core import RequestContext
from app.auth.deps import require_service
from app.common.errors import MODULE_REP, biz
from app.common.responses import ok

router = APIRouter(prefix="/api/v1/agent", tags=["节点代理"])


class HeartbeatIn(BaseModel):
    """POST /agent/heartbeat：{node_id, capabilities{modalities, executors, cpu, gpu}, version}。"""

    node_id: str = Field(min_length=1)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    version: str = ""


class TaskPollIn(BaseModel):
    """POST /agent/tasks/poll：{node_id, capacity} → 待执行的复现任务包（二期）。"""

    node_id: str = Field(min_length=1)
    capacity: int = Field(default=1, ge=1)


class TaskReportIn(BaseModel):
    """POST /agent/tasks/{id}/report：进度 / 结果对象地址与指纹；幂等键 task_id+阶段（二期）。"""

    stage: str | None = None
    progress: float | None = Field(default=None, ge=0, le=100)
    result_uri: str | None = None
    result_fingerprint: str | None = None
    error: str | None = None


@router.post("/heartbeat")
async def heartbeat(
    payload: HeartbeatIn,
    ctx: RequestContext = Depends(require_service),
):
    _ = ctx
    return ok({"node_id": payload.node_id, "acknowledged": True, "phase": "placeholder（节点代理二期交付）"})


@router.post("/tasks/poll")
async def poll_tasks(
    payload: TaskPollIn,
    ctx: RequestContext = Depends(require_service),
):
    _ = ctx
    return ok({"node_id": payload.node_id, "capacity": payload.capacity, "tasks": []})


@router.post("/tasks/{task_id}/report")
async def report_task(
    task_id: str,
    payload: TaskReportIn,
    ctx: RequestContext = Depends(require_service),
):
    _ = payload, ctx
    raise biz(MODULE_REP, 423, 1, "节点代理二期交付", [{"field": "task_id", "value": task_id}])
