"""异步引擎与会话。

- PostgreSQL（compose）：pool_pre_ping + 连接池；
- SQLite（测试 / 本地）：NullPool；
- get_db：请求级会话，异常回滚；
- set_scope：按请求把数据范围写入 PG 会话变量（app.is_admin / app.node_ids / app.can_high_value），
  作为行级安全的会话侧输入；SQLite 上为空操作。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import event as _event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings

_engine: Any = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def is_postgres() -> bool:
    return get_settings().database_url.startswith("postgresql")


def get_engine() -> Any:
    global _engine, _session_factory
    if _engine is None:
        url = get_settings().database_url
        if url.startswith("sqlite"):
            # WAL + busy_timeout：本地 / 测试并发写（后台流水线与请求并发）读不阻塞写、
            # 写冲突等待而非立即报 database is locked；NullPool 每连接独立，避免跨事件循环复用
            _engine = create_async_engine(url, poolclass=NullPool, connect_args={"timeout": 30})

            @_event.listens_for(_engine.sync_engine, "connect")
            def _sqlite_pragma(dbapi_conn: Any, _record: Any) -> None:  # noqa: ANN001
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA busy_timeout=30000")
                cursor.close()
        else:
            _engine = create_async_engine(
                url,
                pool_pre_ping=True,
                pool_size=10,
                max_overflow=20,
                pool_recycle=900,
                connect_args={"timeout": get_settings().db_connect_timeout},
            )
        _session_factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def new_session() -> AsyncSession:
    get_engine()
    assert _session_factory is not None
    return _session_factory()


async def get_db() -> AsyncIterator[AsyncSession]:
    session = new_session()
    try:
        yield session
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def set_scope(session: AsyncSession, *, is_admin: bool, node_ids: list[str], can_high_value: bool) -> None:
    """行级安全会话变量（仅 PG；SQLite 测试为空操作）。"""
    if not is_postgres():
        return
    from sqlalchemy import text

    await session.execute(text("SELECT set_config('app.is_admin', :v, true)"), {"v": "true" if is_admin else "false"})
    await session.execute(text("SELECT set_config('app.node_ids', :v, true)"), {"v": ",".join(node_ids)})
    await session.execute(
        text("SELECT set_config('app.can_high_value', :v, true)"), {"v": "true" if can_high_value else "false"}
    )


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
