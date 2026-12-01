"""存证链（详细设计 §6.4）。

- PG：追加只能经 `mev_proof_append`（哈希链行间串行化由事务级咨询锁保证）；
- SQLite（测试）：按同一算法在应用层模拟（advisory 锁不存在，用进程内锁）。
- 核验：`mev_proof_verify`，SQLite 上按同一算法逐行重算。
- 锚定与签名在应用层完成（私钥不进库）：活动读取上次锚定之后的行，计算 Merkle 根，
  写 mev_proof_anchor 并回填 anchor_id。
"""

from __future__ import annotations

import hashlib
import json
import threading

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.hashing import sha256_hex

_lock = threading.Lock()


def _row_hash(
    seq: int, event_type: str, target_type: str, target_id: str, payload_hash: str, prev_hash: str | None
) -> str:
    material = f"{seq}|{event_type}|{target_type}|{target_id}|{payload_hash}|{prev_hash or ''}"
    return "sha256:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


async def append(
    session: AsyncSession,
    *,
    event_type: str,
    target_type: str,
    target_id: str,
    payload_hash: str,
) -> int:
    """追加一条链记录，返回链序号。PG 走 mev_proof_append；SQLite 走应用层模拟。"""
    from app.db.engine import is_postgres

    if is_postgres():
        row = (
            await session.execute(
                text("SELECT mev_proof_append(:et, :tt, :tid, :ph)"),
                {"et": event_type, "tt": target_type, "tid": target_id, "ph": payload_hash},
            )
        ).scalar()
        return int(row)
    with _lock:
        prev = (await session.execute(text("SELECT hash, seq FROM mev_proof_chain ORDER BY seq DESC LIMIT 1"))).first()
        prev_hash = prev.hash if prev else None
        seq_row = (await session.execute(text("SELECT COALESCE(MAX(seq), 0) + 1 FROM mev_proof_chain"))).scalar()
        seq = int(seq_row)
        row_hash = _row_hash(seq, event_type, target_type, target_id, payload_hash, prev_hash)
        await session.execute(
            text(
                "INSERT INTO mev_proof_chain (seq, event_type, target_type, target_id, payload_hash, prev_hash, hash) "
                "VALUES (:seq, :et, :tt, :tid, :ph, :prev, :h)"
            ),
            {
                "seq": seq,
                "et": event_type,
                "tt": target_type,
                "tid": target_id,
                "ph": payload_hash,
                "prev": prev_hash,
                "h": row_hash,
            },
        )
        return seq


async def verify(session: AsyncSession, from_seq: int, to_seq: int) -> bool:
    """核验区间：逐行重算 hash 并校验 prev_hash 衔接。"""
    from app.db.engine import is_postgres

    if is_postgres():
        row = (await session.execute(text("SELECT mev_proof_verify(:a, :b)"), {"a": from_seq, "b": to_seq})).scalar()
        return bool(row)
    rows = (
        await session.execute(
            text(
                "SELECT seq, event_type, target_type, target_id, payload_hash, prev_hash, hash FROM mev_proof_chain "
                "WHERE seq BETWEEN :a AND :b ORDER BY seq"
            ),
            {"a": from_seq, "b": to_seq},
        )
    ).all()
    prev = None
    for row in rows:
        if row.prev_hash != prev:
            return False
        if row.hash != _row_hash(
            row.seq, row.event_type, row.target_type, row.target_id, row.payload_hash, row.prev_hash
        ):
            return False
        prev = row.hash
    return True


def event_payload_hash(payload: dict) -> str:
    """事件规范化载荷哈希：键排序、紧凑 JSON 的 sha256。"""
    return sha256_hex(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
