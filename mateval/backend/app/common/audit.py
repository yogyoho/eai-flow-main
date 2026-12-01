"""审计（与业务变更同事务写入；详细设计 FR-COM-04）。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.context import current_trace_id
from app.models.audit import MevAuditLog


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

    actor_id, actor_type = current_actor()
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
