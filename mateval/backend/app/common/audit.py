"""审计（与业务变更同事务写入；详细设计 FR-COM-04）。"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.context import current_trace_id
from app.models.audit import MevAuditLog


def _actor_uuid(value: str) -> uuid.UUID | None:
    """actor_id 列是 UUID：请求上下文给的是字符串，SQLite 需要真正的 UUID 值。

    非 UUID 标识（理论上不该出现）按匿名处理，actor_type 仍记录来源。
    """
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


async def record(
    session: AsyncSession,
    *,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    detail: dict | None = None,
    node_id: str | None = None,
) -> None:
    from app.common.context import current_actor
    from app.db.engine import is_postgres

    raw_actor, actor_type = current_actor()
    actor_id = _actor_uuid(raw_actor)
    # PG 走序列 DEFAULT nextval；SQLite 复合主键不自增，显式取号（测试用）。
    # 并发连接可能取到同号（MAX+1 竞态）→ 保存点内 flush，撞唯一约束就递增重试。
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    if not is_postgres():
        for _attempt in range(4):
            candidate = (await session.execute(text("SELECT COALESCE(MAX(log_id), 0) + 1 FROM mev_audit_log"))).scalar()
            try:
                async with session.begin_nested():
                    session.add(
                        MevAuditLog(
                            log_id=candidate,
                            actor_id=actor_id or None,
                            actor_type=actor_type,
                            actor_name=None,
                            node_id=node_id,
                            action=action,
                            target_type=target_type,
                            target_id=target_id,
                            detail=detail or {},
                            trace_id=current_trace_id(),
                            ip=None,
                            occurred_at=datetime.now(UTC),
                        )
                    )
                    await session.flush()
                break
            except IntegrityError:
                continue
        return
    session.add(
        MevAuditLog(
            actor_id=actor_id or None,
            actor_type=actor_type,
            actor_name=None,
            node_id=node_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail or {},
            trace_id=current_trace_id(),
            ip=None,
            occurred_at=datetime.now(UTC),
        )
    )
    # 审计与业务同事务：调用方 commit 时一并提交；失败随业务回滚。


def dumps(detail: dict) -> str:
    return json.dumps(detail, ensure_ascii=False, separators=(",", ":"))
