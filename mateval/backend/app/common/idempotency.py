"""幂等（详细设计 FR-COM-06）。

写接口支持 Idempotency-Key：同键同载荷返回首次响应；同键不同载荷 409；保留 24 小时。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.errors import MODULE_COM, biz
from app.models.audit import MevIdempotency

TTL_HOURS = 24


def request_hash(payload: Any) -> str:
    import hashlib

    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


async def check(session: AsyncSession, idem_key: str, req_hash: str) -> dict[str, Any] | None:
    """返回首次响应（{"status_code","data"}）或 None（首次出现）。同键不同载荷抛 409。"""
    row = (
        await session.execute(select(MevIdempotency).where(MevIdempotency.idem_key == idem_key))
    ).scalar_one_or_none()
    if row is None:
        return None
    if row.request_hash != req_hash:
        raise biz(MODULE_COM, 409, 1, "幂等键冲突：同键不同载荷", [{"field": "Idempotency-Key", "value": idem_key}])
    return {"status_code": row.status_code, "data": row.response}


async def save(session: AsyncSession, *, idem_key: str, req_hash: str, status_code: int, response: Any) -> None:
    now = datetime.now(UTC)
    session.add(
        MevIdempotency(
            idem_key=idem_key,
            request_hash=req_hash,
            status_code=status_code,
            response=response,
            created_at=now,
            expires_at=now + timedelta(hours=TTL_HOURS),
        )
    )
