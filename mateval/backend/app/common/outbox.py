"""平台内事件出箱：逐任务回调、外部 webhook、死信同一张表（详细设计 §8.6）。

投递器（ops 模块的 worker 循环 / Temporal 活动）负责投递：
- 抢占式领取（UPDATE ... WHERE status='pending'）；
- 指数退避 5·2^n 封顶 300 秒，最多 10 次，之后 status='dead'；
- 卡死回收（delivering 超过 120 秒放回 pending）。
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import MevEventOutbox

BACKOFF_BASE = 5
MAX_ATTEMPTS = 10
STALE_SECONDS = 120


def compact(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sign(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), timestamp.encode("utf-8") + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


async def enqueue(
    session: AsyncSession,
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    payload: dict,
    destination: str = "platform",
    secret_ref: str | None = None,
) -> None:
    session.add(
        MevEventOutbox(
            event_type=event_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            payload=payload,
            destination=destination,
            secret_ref=secret_ref,
            status="pending",
        )
    )


async def deliver_pending(session: AsyncSession, limit: int = 50) -> int:
    """投递一批到期事件；返回成功条数。"""
    now = datetime.now(UTC)
    rows = (
        (
            await session.execute(
                select(MevEventOutbox)
                .where(MevEventOutbox.status == "pending", MevEventOutbox.next_retry_at <= now)
                .order_by(MevEventOutbox.id)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    delivered = 0
    for event in rows:
        event.status = "delivering"
    await session.flush()
    for event in rows:
        ok = False
        error = ""
        try:
            if event.destination and event.destination != "platform":
                body = compact(
                    {
                        "event": event.event_type,
                        "occurred_at": datetime.now(UTC).isoformat(),
                        **(event.payload if isinstance(event.payload, dict) else {"payload": event.payload}),
                    }
                )
                timestamp = datetime.now(UTC).isoformat()
                headers = {
                    "Content-Type": "application/json",
                    "X-MatEval-Event": event.event_type,
                    "X-MatEval-Delivery": str(event.id),
                    "X-MatEval-Timestamp": timestamp,
                }
                secret = _secret_for(event.secret_ref)
                if secret:
                    headers["X-MatEval-Signature"] = sign(secret, timestamp, body)
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.post(event.destination, content=body, headers=headers)
                resp.raise_for_status()
                ok = True
            else:
                # platform 目的地：由订阅方（EAI Workflow / 数据集成平台）轮询事件接口消费
                ok = True
        except Exception as exc:  # noqa: BLE001
            error = str(exc)[:500]
        event.attempts += 1
        if ok:
            event.status = "delivered"
            event.delivered_at = datetime.now(UTC)
            delivered += 1
        elif event.attempts >= MAX_ATTEMPTS:
            event.status = "dead"
            event.last_error = error
        else:
            event.status = "pending"
            event.last_error = error
            event.next_retry_at = now + timedelta(seconds=min(300, BACKOFF_BASE * (2 ** min(event.attempts, 7))))
    await session.commit()
    return delivered


def _secret_for(secret_ref: str | None) -> str | None:
    if not secret_ref:
        return None
    from app.config import get_settings as gs

    mapping = {
        "internal": gs().internal_token or None,
        "workflow": gs().workflow_internal_token or None,
    }
    return mapping.get(secret_ref)


async def reclaim_stale(session: AsyncSession) -> int:
    """把 delivering 超过 STALE_SECONDS 的行放回 pending（at-least-once；接收方按投递 ID 去重）。"""
    cutoff = datetime.now(UTC) - timedelta(seconds=STALE_SECONDS)
    result = await session.execute(
        update(MevEventOutbox)
        .where(MevEventOutbox.status == "delivering", MevEventOutbox.next_retry_at < cutoff)
        .values(status="pending")
    )
    await session.commit()
    return result.rowcount or 0
