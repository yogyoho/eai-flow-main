"""请求级上下文：追踪号与当前操作者。"""

from __future__ import annotations

from contextvars import ContextVar

_trace_id: ContextVar[str] = ContextVar("mateval_trace_id", default="")
_actor: ContextVar[str] = ContextVar("mateval_actor", default="")
_actor_type: ContextVar[str] = ContextVar("mateval_actor_type", default="system")


def set_trace_id(value: str) -> None:
    _trace_id.set(value)


def current_trace_id() -> str:
    return _trace_id.get()


def set_actor(user_id: str, actor_type: str) -> None:
    _actor.set(user_id)
    _actor_type.set(actor_type)


def current_actor() -> tuple[str, str]:
    return _actor.get(), _actor_type.get()
