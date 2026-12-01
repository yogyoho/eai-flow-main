"""节点执行租约回收（二期设计 §3.3）。

worker 每 60 秒调用 `reap_expired`：
- 租约已过期且仍在 dispatched/running → 置回 pending 并清空领取方，允许重派；
- 连续回收达到 `MATEVAL_NODE_LEASE_RENEWALS`（默认 2）次 → 判 failed
  （`MEV-REP-40801`），结论 `not_evaluable`，不误判为数据不合格。

租约是控制列（允许 UPDATE）；偏差明细仍只追加。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import audit, outbox
from app.config import get_settings
from app.models.rel import MevReproTask

logger = logging.getLogger("mateval.repro.lease")

RECLAIMABLE = ("dispatched", "running")


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


async def reap_expired(session: AsyncSession) -> dict:
    """回收过期租约；返回 {reclaimed, failed, task_ids}。"""
    settings = get_settings()
    max_renewals = max(1, int(settings.node_lease_renewals))
    now = _now()
    rows = (
        (
            await session.execute(
                select(MevReproTask).where(MevReproTask.status.in_(RECLAIMABLE), MevReproTask.lease_owner.is_not(None))
            )
        )
        .scalars()
        .all()
    )

    reclaimed: list[str] = []
    failed: list[str] = []
    for row in rows:
        expires = _aware(row.lease_expires_at)
        if expires is not None and expires > now:
            continue
        renewals = int(row.lease_renewals or 0) + 1
        row.lease_renewals = renewals
        row.lease_owner = None
        row.lease_expires_at = None
        if renewals >= max_renewals:
            row.status = "failed"
            row.verdict = "not_evaluable"
            row.failure_reason = f"节点租约连续 {renewals} 次超时被回收（MEV-REP-40801）"
            row.failure_taxonomy = [*list(row.failure_taxonomy or []), "timeout"]
            row.finished_at = now
            failed.append(row.task_id)
            await outbox.enqueue(
                session,
                event_type="repro.task.completed",
                aggregate_type="repro_task",
                aggregate_id=row.task_id,
                payload={
                    "task_id": row.task_id,
                    "dataset_id": row.dataset_id,
                    "snapshot_id": row.snapshot_id,
                    "status": "failed",
                    "verdict": "not_evaluable",
                    "reason": "lease_expired",
                },
                destination="platform",
            )
        else:
            row.status = "pending"
            reclaimed.append(row.task_id)
        await audit.record(
            session,
            action="repro.lease.reap",
            target_type="repro_task",
            target_id=row.task_id,
            detail={"renewals": renewals, "status": row.status},
        )
    if reclaimed or failed:
        await session.commit()
        logger.info("租约回收：重派 %d，判失败 %d", len(reclaimed), len(failed))
    else:
        await session.commit()
    return {"reclaimed": len(reclaimed), "failed": len(failed), "task_ids": reclaimed + failed}
