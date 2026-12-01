"""站内通知服务：写收件箱（emit 供各模块同事务调用）与收件箱读取。

投递语义：recipient_id 与 role_code 至少一项（CHECK 约束）；
recipient_id 为空 = 按角色广播。已知限制（一期）：广播消息的已读状态是全局的，
没有按用户的已读回执表（本任务不允许建表）。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common.errors import MODULE_COM, biz, not_found
from app.models.ops import MevNotification

KINDS = ("review", "arbitration", "gate_hit", "eval_done", "sla", "system")
SEVERITIES = ("info", "warning", "critical")


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid_or_none(value: Any) -> uuid.UUID | None:
    if value in (None, ""):
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _jsonable(value: Any) -> Any:
    import decimal

    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def dump(notif: MevNotification) -> dict[str, Any]:
    return {attr.key: _jsonable(getattr(notif, attr.key)) for attr in sa.inspect(notif).mapper.column_attrs}


async def emit(
    session: AsyncSession,
    *,
    kind: str,
    title: str,
    recipient_id: Any = None,
    role_code: str | None = None,
    body: str | None = None,
    link: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    severity: str = "info",
) -> MevNotification:
    """写一条站内通知；不提交——与调用方的业务动作同事务（公约：一个业务动作一个事务）。"""
    if kind not in KINDS:
        kind = "system"
    if severity not in SEVERITIES:
        severity = "info"
    rid = _uuid_or_none(recipient_id)
    if rid is None and not role_code:
        # 无收件人（如服务通道未带 X-On-Behalf-Of-User-Id）：跳过而不是违反 CHECK 约束
        return None
    row = MevNotification(
        recipient_id=rid,
        role_code=role_code,
        kind=kind,
        title=title,
        body=body,
        link=link,
        target_type=target_type,
        target_id=target_id,
        severity=severity,
        created_at=_now(),
    )
    session.add(row)
    return row


def _inbox_filter(ctx: RequestContext):
    """我的收件箱：recipient_id = 我，或 role_code = 我的 identity.role_code 的广播。"""
    conds = []
    me = _uuid_or_none(ctx.user_id)
    if me is not None:
        conds.append(MevNotification.recipient_id == me)
    my_role = ctx.identity.get("role_code")
    if my_role:
        conds.append(and_(MevNotification.recipient_id.is_(None), MevNotification.role_code == str(my_role)))
    if not conds:
        # 服务通道无用户身份（未带 X-On-Behalf-Of-User-Id）：收件箱视为空
        return None
    return or_(*conds)


async def list_inbox(
    session: AsyncSession,
    ctx: RequestContext,
    *,
    page: int = 1,
    page_size: int = 20,
    unread_only: bool = False,
) -> tuple[list[dict], int, int]:
    """返回（items, total, unread）；按 created_at 倒序。"""
    flt = _inbox_filter(ctx)
    if flt is None:
        return [], 0, 0
    conds = [flt]
    if unread_only:
        conds.append(MevNotification.read_at.is_(None))
    total = (await session.execute(select(func.count()).select_from(MevNotification).where(*conds))).scalar_one()
    rows = (
        (
            await session.execute(
                select(MevNotification)
                .where(*conds)
                .order_by(MevNotification.created_at.desc(), MevNotification.id.desc())
                .offset(max(0, (page - 1)) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    unread = (
        await session.execute(
            select(func.count()).select_from(MevNotification).where(flt, MevNotification.read_at.is_(None))
        )
    ).scalar_one()
    return [dump(r) for r in rows], int(total), int(unread)


async def mark_read(session: AsyncSession, ctx: RequestContext, notif_id: int) -> dict:
    """单条已读；仅收件人可见的消息可操作（广播消息任何人可标记已读——一期全局已读）。"""
    row = (await session.execute(select(MevNotification).where(MevNotification.id == notif_id))).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_COM, "站内通知")
    flt = _inbox_filter(ctx)
    visible = False
    if flt is not None:
        visible = (
            await session.execute(
                select(func.count()).select_from(MevNotification).where(flt, MevNotification.id == notif_id)
            )
        ).scalar_one() > 0
    if not visible:
        raise biz(MODULE_COM, 403, 2, "只能操作自己的站内通知")
    if row.read_at is None:
        row.read_at = _now()
    await session.commit()
    return dump(row)


async def mark_all_read(session: AsyncSession, ctx: RequestContext) -> int:
    """全部已读；返回置为已读的条数。"""
    flt = _inbox_filter(ctx)
    if flt is None:
        await session.commit()
        return 0
    rows = (
        (await session.execute(select(MevNotification).where(flt, MevNotification.read_at.is_(None)))).scalars().all()
    )
    now = _now()
    for row in rows:
        row.read_at = now
    await session.commit()
    return len(rows)
