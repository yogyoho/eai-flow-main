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
    """核验区间：逐行重算 hash 并校验 prev_hash 衔接。

    区间首行的 prev_hash 作为边界信任：目标区间通常不是从创世行开始，其边界由该区间
    所覆盖的锚定批次（Merkle 根 + 头哈希）保证；区间内部逐行重算与衔接校验不放宽。
    """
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
    if not rows:
        return False
    prev = rows[0].prev_hash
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


def _leaf_bytes(leaf_hash: str) -> bytes:
    """规范化叶子哈希（sha256:<64hex> 或 64hex）为 32 字节。"""
    text = leaf_hash.strip().lower()
    if text.startswith("sha256:"):
        text = text[7:]
    if len(text) != 64 or any(c not in "0123456789abcdef" for c in text):
        raise ValueError(f"非法叶子哈希：{leaf_hash[:32]}")
    return bytes.fromhex(text)


def dataset_merkle_root(leaf_hashes: list[str]) -> str:
    """数据集叶子 Merkle 根（PATCH P0 / P-02b 口径）。

    叶子为原始 32 字节摘要，按调用方给定顺序（record_key 升序）两两拼接再 sha256；
    右子缺失时复制左子。与事件链 merkle_root 的行哈希口径分开，避免混用。
    """
    if not leaf_hashes:
        raise ValueError("dataset_merkle_root 需要至少一个叶子")
    level = [_leaf_bytes(h) for h in leaf_hashes]
    while len(level) > 1:
        nxt: list[bytes] = []
        for i in range(0, len(level), 2):
            left = level[i]
            right = level[i + 1] if i + 1 < len(level) else left
            nxt.append(hashlib.sha256(left + right).digest())
        level = nxt
    return "sha256:" + level[0].hex()


def dataset_merkle_proof(leaf_hashes: list[str], index: int) -> list[str]:
    """返回第 index 个叶子的 Merkle 验证路径（兄弟节点哈希，自底向上，sha256: 前缀）。"""
    if not leaf_hashes or index < 0 or index >= len(leaf_hashes):
        raise ValueError("叶子下标越界")
    level = [_leaf_bytes(h) for h in leaf_hashes]
    path: list[str] = []
    idx = index
    while len(level) > 1:
        if idx % 2 == 0:
            sibling = level[idx + 1] if idx + 1 < len(level) else level[idx]
        else:
            sibling = level[idx - 1]
        path.append("sha256:" + sibling.hex())
        nxt: list[bytes] = []
        for i in range(0, len(level), 2):
            left = level[i]
            right = level[i + 1] if i + 1 < len(level) else left
            nxt.append(hashlib.sha256(left + right).digest())
        level = nxt
        idx //= 2
    return path


def merkle_root(row_hashes: list[str]) -> str:
    """区间行哈希的 Merkle 根（确定性、可离线复算）。

    叶子为行哈希字符串的 sha256；相邻两两拼接再哈希，右子缺失时复制左子；空区间不合法。
    """
    if not row_hashes:
        raise ValueError("merkle_root 需要至少一行")
    level = [hashlib.sha256(h.encode("utf-8")).digest() for h in row_hashes]
    while len(level) > 1:
        nxt: list[bytes] = []
        for i in range(0, len(level), 2):
            left = level[i]
            right = level[i + 1] if i + 1 < len(level) else left
            nxt.append(hashlib.sha256(left + right).digest())
        level = nxt
    return "sha256:" + level[0].hex()
