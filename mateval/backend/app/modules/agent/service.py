"""节点代理服务（二期设计 §3.3）。

协议 v1：
- `heartbeat`：登记能力/版本，刷新 last_seen_at，返回租约时长与队列长度；
- `tasks/poll`：按容量原子领取 `executor=node` 且 `status=pending` 的任务，置租约；
- `tasks/{id}/heartbeat`：续租 + 进度；
- `tasks/{id}/report`：回传偏差/结论，校验领取方。

鉴权在 `app.auth.deps.require_agent`：节点令牌 `Authorization: Bearer mev_…`
或平台内部 `X-Internal-Auth`。节点令牌只映射到自身 node_id。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common.errors import MODULE_REP, BizError, err, not_found
from app.config import get_settings
from app.models.lineage import MevNodeRegistry
from app.models.rel import MevReproTask
from app.modules.repro import service as repro_service
from app.modules.repro.schemas import ReproTaskHeartbeat, ReproTaskReport


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return _aware(dt).isoformat(timespec="seconds").replace("+00:00", "Z")  # type: ignore[union-attr]


def _lease_until() -> datetime:
    return _now() + timedelta(seconds=int(get_settings().node_lease_seconds))


def _service_ctx() -> RequestContext:
    """内部回填上下文：节点不是用户，定向评价的 requested_by 留空。"""
    return RequestContext(user_id="", username="node-agent", actor_type="node_agent", is_admin=False)


def _require_node_identity(ctx: RequestContext, node_id: str) -> None:
    if ctx.actor_type == "node_agent" and ctx.user_id != node_id:
        raise BizError(
            err(MODULE_REP, 403, 1),
            "节点令牌只能访问自身任务",
            status_code=403,
            details=[{"field": "node_id", "value": node_id}],
        )


async def heartbeat(
    session: AsyncSession, *, ctx: RequestContext, node_id: str, capabilities: dict[str, Any], version: str
) -> dict[str, Any]:
    _require_node_identity(ctx, node_id)
    node = await session.get(MevNodeRegistry, node_id)
    if node is None:
        raise not_found(MODULE_REP, "节点")
    if node.status != "active":
        raise BizError(err(MODULE_REP, 403, 2), "节点已停用", status_code=403)
    node.capabilities = capabilities or node.capabilities
    node.agent_version = version or node.agent_version
    node.last_seen_at = _now()
    queued = int(
        (
            await session.execute(
                select(func.count())
                .select_from(MevReproTask)
                .where(
                    MevReproTask.executor == "node",
                    MevReproTask.node_id == node_id,
                    MevReproTask.status == "pending",
                )
            )
        ).scalar_one()
    )
    await session.commit()
    settings = get_settings()
    return {
        "node_id": node_id,
        "acknowledged": True,
        "server_time": _iso(_now()),
        "lease_ttl_seconds": int(settings.node_lease_seconds),
        "queued": queued,
        "online_window_seconds": int(settings.node_online_seconds),
    }


async def poll_tasks(session: AsyncSession, *, ctx: RequestContext, node_id: str, capacity: int) -> dict[str, Any]:
    _require_node_identity(ctx, node_id)
    node = await session.get(MevNodeRegistry, node_id)
    if node is None or node.status != "active":
        raise BizError(err(MODULE_REP, 403, 2), "节点不存在或已停用", status_code=403)
    node.last_seen_at = _now()

    candidates = (
        (
            await session.execute(
                select(MevReproTask)
                .where(
                    MevReproTask.executor == "node",
                    MevReproTask.node_id == node_id,
                    MevReproTask.status == "pending",
                )
                .order_by(MevReproTask.created_at)
                .limit(max(1, int(capacity)))
            )
        )
        .scalars()
        .all()
    )

    claimed: list[MevReproTask] = []
    now = _now()
    expires = _lease_until()
    for row in candidates:
        # 条件更新保证领取互斥：只有仍为 pending 的行才会被置为 dispatched。
        result = await session.execute(
            update(MevReproTask)
            .where(MevReproTask.task_id == row.task_id, MevReproTask.status == "pending")
            .values(
                status="dispatched",
                lease_owner=node_id,
                lease_expires_at=expires,
                heartbeat_at=now,
                started_at=func.coalesce(MevReproTask.started_at, now),
            )
        )
        if result.rowcount == 1:  # type: ignore[attr-defined]
            row.status = "dispatched"
            row.lease_owner = node_id
            row.lease_expires_at = expires
            claimed.append(row)

    await session.commit()

    tasks: list[dict[str, Any]] = []
    for row in claimed:
        package = await repro_service.build_task_package(session, row)
        tasks.append(
            {
                "task_id": row.task_id,
                "snapshot": package["snapshot"],
                "tolerance": package["tolerance"],
                "random_seed": package.get("random_seed"),
                "sample_ratio": package["sample_ratio"],
                "timeout_minutes": package["timeout_minutes"],
                "return_format": package["return_format"],
                "lease_expires_at": _iso(row.lease_expires_at),
                "report_url": f"/api/v1/agent/tasks/{row.task_id}/report",
            }
        )
    return {
        "node_id": node_id,
        "capacity": capacity,
        "tasks": tasks,
        "lease_ttl_seconds": int(get_settings().node_lease_seconds),
    }


async def _leased_task(session: AsyncSession, *, ctx: RequestContext, task_id: str) -> MevReproTask:
    row = await session.get(MevReproTask, task_id)
    if row is None:
        raise not_found(MODULE_REP, "复现任务")
    if row.executor != "node":
        raise BizError(err(MODULE_REP, 403, 3), "任务不是节点执行器", status_code=403)
    if ctx.actor_type == "node_agent":
        if row.lease_owner != ctx.user_id:
            raise BizError(
                err(MODULE_REP, 403, 4),
                "任务租约不属于本节点（可能已被回收重派）",
                status_code=403,
                details=[{"field": "task_id", "value": task_id}],
            )
        expires = _aware(row.lease_expires_at)
        if expires is not None and expires < _now():
            raise BizError(
                err(MODULE_REP, 408, 1),
                "租约已过期（MEV-REP-40801）",
                status_code=409,
                details=[{"field": "task_id", "value": task_id}],
            )
    return row


async def heartbeat_task(
    session: AsyncSession, *, ctx: RequestContext, task_id: str, body: ReproTaskHeartbeat
) -> dict[str, Any]:
    row = await _leased_task(session, ctx=ctx, task_id=task_id)
    if row.status not in ("succeeded", "failed", "timeout", "not_evaluable", "cancelled"):
        row.lease_expires_at = _lease_until()
        row.lease_owner = row.lease_owner or (ctx.user_id or None)
    return await repro_service.heartbeat_task(session, ctx=_service_ctx(), task_id=task_id, body=body)


async def report_task(
    session: AsyncSession, *, ctx: RequestContext, task_id: str, body: ReproTaskReport
) -> dict[str, Any]:
    await _leased_task(session, ctx=ctx, task_id=task_id)
    return await repro_service.report_task(session, ctx=_service_ctx(), task_id=task_id, body=body)


__all__ = ["heartbeat", "heartbeat_task", "poll_tasks", "report_task"]
