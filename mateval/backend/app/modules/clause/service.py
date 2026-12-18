"""P-19 标准条款台账服务层。

状态机：pending → mapped → verified；修改正文回退 pending，修改映射使 verified 回退 mapped。
未核对条款（pending）整行锁定，禁止映射、禁止进入报告条款依据。
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import audit, idempotency
from app.common.errors import MODULE_EVL, biz, not_found
from app.models.meta import MevClauseIndicatorMap, MevClauseRegistry, MevIndicatorCard

SYSTEM_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
DIMENSIONS = ("document", "data_quality", "model_application")
DIMENSION_LABELS = {
    "document": "说明文档",
    "data_quality": "数据质量",
    "model_application": "模型应用",
}
DIMENSION_ALIASES = {label: code for code, label in DIMENSION_LABELS.items()}
STATUSES = ("pending", "mapped", "verified", "deprecated")
STATUS_LABELS = {
    "pending": "待核对",
    "mapped": "已映射",
    "verified": "已核对",
    "deprecated": "已弃用",
}
INDICATOR_RE = re.compile(r"^[A-Z]{3}-\d{2}$")


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_uuid(raw: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(raw))
    except (TypeError, ValueError, AttributeError):
        return None


def _user_uuid(raw: Any) -> uuid.UUID:
    return _parse_uuid(raw) or SYSTEM_USER_ID


def _err(status: int, seq: int, message: str, field: str | None = None) -> Any:
    return biz(MODULE_EVL, status, seq, message, [{"field": field}] if field else None)


def _map_dto(row: MevClauseIndicatorMap) -> dict[str, Any]:
    return {
        "indicator_id": row.indicator_id,
        "indicator_version": row.indicator_version,
        "relation": row.relation,
    }


def _clause_dto(row: MevClauseRegistry, mappings: list[MevClauseIndicatorMap] | None = None) -> dict[str, Any]:
    maps = mappings or []
    return {
        "clause_id": row.clause_id,
        "standard_id": row.standard_id,
        "standard_version": row.standard_version,
        "dimension": row.dimension,
        "dimension_label": DIMENSION_LABELS.get(row.dimension, row.dimension),
        "sub_indicator": row.sub_indicator,
        "intent": row.intent,
        "source_ref": row.source_ref,
        "note": row.note,
        "status": row.status,
        "status_label": STATUS_LABELS.get(row.status, row.status),
        "primary": [_map_dto(m) for m in maps if m.relation == "primary"],
        "supporting": [_map_dto(m) for m in maps if m.relation == "supporting"],
        "verified_by": str(row.verified_by) if row.verified_by else None,
        "verified_at": row.verified_at.isoformat() if isinstance(row.verified_at, datetime) else row.verified_at,
        "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else row.created_at,
        "updated_at": row.updated_at.isoformat() if isinstance(row.updated_at, datetime) else row.updated_at,
    }


async def _get(session: AsyncSession, clause_id: str) -> MevClauseRegistry:
    row = await session.get(MevClauseRegistry, clause_id)
    if row is None:
        raise not_found(MODULE_EVL, "标准条款")
    return row


async def _maps_for(session: AsyncSession, clause_ids: list[str]) -> dict[str, list[MevClauseIndicatorMap]]:
    if not clause_ids:
        return {}
    rows = (
        (
            await session.execute(
                select(MevClauseIndicatorMap)
                .where(MevClauseIndicatorMap.clause_id.in_(clause_ids))
                .order_by(MevClauseIndicatorMap.id)
            )
        )
        .scalars()
        .all()
    )
    grouped: dict[str, list[MevClauseIndicatorMap]] = {}
    for row in rows:
        grouped.setdefault(row.clause_id, []).append(row)
    return grouped


async def _dto(session: AsyncSession, row: MevClauseRegistry) -> dict[str, Any]:
    grouped = await _maps_for(session, [row.clause_id])
    return _clause_dto(row, grouped.get(row.clause_id, []))


async def get_clause(session: AsyncSession, clause_id: str) -> dict[str, Any]:
    return await _dto(session, await _get(session, clause_id))


def _filters(
    *,
    standard_id: str | None,
    standard_version: str | None,
    dimension: str | None,
    status: str | None,
    keyword: str | None,
) -> list[Any]:
    conds: list[Any] = []
    if standard_id:
        conds.append(MevClauseRegistry.standard_id == standard_id)
    if standard_version:
        conds.append(MevClauseRegistry.standard_version == standard_version)
    if dimension:
        conds.append(MevClauseRegistry.dimension == dimension)
    if status:
        conds.append(MevClauseRegistry.status == status)
    if keyword:
        like = f"%{keyword}%"
        conds.append(
            or_(
                MevClauseRegistry.clause_id.ilike(like),
                MevClauseRegistry.sub_indicator.ilike(like),
                MevClauseRegistry.intent.ilike(like),
            )
        )
    return conds


async def list_clauses(
    session: AsyncSession,
    *,
    standard_id: str | None = None,
    standard_version: str | None = None,
    dimension: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    conds = _filters(
        standard_id=standard_id,
        standard_version=standard_version,
        dimension=dimension,
        status=status,
        keyword=keyword,
    )
    total = int((await session.execute(select(func.count()).select_from(MevClauseRegistry).where(*conds))).scalar_one())
    rows = (
        (
            await session.execute(
                select(MevClauseRegistry)
                .where(*conds)
                .order_by(MevClauseRegistry.dimension, MevClauseRegistry.clause_id)
                .offset(max(page - 1, 0) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    grouped = await _maps_for(session, [r.clause_id for r in rows])
    return [_clause_dto(r, grouped.get(r.clause_id, [])) for r in rows], total


async def list_standards(session: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(
                MevClauseRegistry.standard_id,
                MevClauseRegistry.standard_version,
                func.count(),
            )
            .group_by(MevClauseRegistry.standard_id, MevClauseRegistry.standard_version)
            .order_by(MevClauseRegistry.standard_id, MevClauseRegistry.standard_version)
        )
    ).all()
    return [
        {"standard_id": standard_id, "standard_version": version, "clauses": int(count)}
        for standard_id, version, count in rows
    ]


async def clause_stats(
    session: AsyncSession,
    *,
    standard_id: str | None = None,
    standard_version: str | None = None,
) -> dict[str, Any]:
    conds: list[Any] = []
    if standard_id:
        conds.append(MevClauseRegistry.standard_id == standard_id)
    if standard_version:
        conds.append(MevClauseRegistry.standard_version == standard_version)
    status_rows = (
        await session.execute(
            select(MevClauseRegistry.status, func.count())
            .select_from(MevClauseRegistry)
            .where(*conds)
            .group_by(MevClauseRegistry.status)
        )
    ).all()
    dim_rows = (
        await session.execute(
            select(MevClauseRegistry.dimension, func.count())
            .select_from(MevClauseRegistry)
            .where(*conds)
            .group_by(MevClauseRegistry.dimension)
        )
    ).all()
    by_status = {key: 0 for key in STATUSES}
    by_dimension = {key: 0 for key in DIMENSIONS}
    for key, count in status_rows:
        by_status[key] = int(count)
    for key, count in dim_rows:
        by_dimension[key] = int(count)
    return {"all": sum(by_status.values()), "by_status": by_status, "by_dimension": by_dimension}


async def coverage(
    session: AsyncSession,
    *,
    standard_id: str,
    standard_version: str,
) -> dict[str, Any]:
    rows = (
        (
            await session.execute(
                select(MevClauseRegistry).where(
                    MevClauseRegistry.standard_id == standard_id,
                    MevClauseRegistry.standard_version == standard_version,
                )
            )
        )
        .scalars()
        .all()
    )
    grouped = await _maps_for(session, [r.clause_id for r in rows])
    total = len(rows)
    counts = {key: 0 for key in STATUSES}
    by_dimension = {key: 0 for key in DIMENSIONS}
    pending_clauses: list[str] = []
    without_primary: list[str] = []
    mapped_codes: set[str] = set()
    for row in rows:
        counts[row.status] = counts.get(row.status, 0) + 1
        by_dimension[row.dimension] = by_dimension.get(row.dimension, 0) + 1
        maps = grouped.get(row.clause_id, [])
        mapped_codes.update(m.indicator_id for m in maps)
        if row.status == "pending":
            pending_clauses.append(row.clause_id)
        if row.status in ("mapped", "verified") and not any(m.relation == "primary" for m in maps):
            without_primary.append(row.clause_id)
    published = (
        {
            r[0]
            for r in (
                await session.execute(
                    select(MevIndicatorCard.indicator_id).where(
                        MevIndicatorCard.indicator_id.in_(sorted(mapped_codes)),
                        MevIndicatorCard.status == "published",
                    )
                )
            ).all()
        }
        if mapped_codes
        else set()
    )
    unregistered = sorted(code for code in mapped_codes if code not in published)
    denominator = total - counts.get("deprecated", 0)
    covered = counts.get("mapped", 0) + counts.get("verified", 0)
    rate = round(covered / denominator, 4) if denominator > 0 else 0.0
    return {
        "standard_id": standard_id,
        "standard_version": standard_version,
        "total": total,
        "pending": counts.get("pending", 0),
        "mapped": counts.get("mapped", 0),
        "verified": counts.get("verified", 0),
        "deprecated": counts.get("deprecated", 0),
        "coverage_rate": rate,
        "pending_clauses": sorted(pending_clauses),
        "clauses_without_primary": sorted(without_primary),
        "unregistered_indicators": unregistered,
        "by_dimension": by_dimension,
    }


async def _latest_published(session: AsyncSession, indicator_id: str) -> str:
    version = (
        await session.execute(
            select(MevIndicatorCard.version)
            .where(
                MevIndicatorCard.indicator_id == indicator_id,
                MevIndicatorCard.status == "published",
            )
            .order_by(MevIndicatorCard.published_at.desc(), MevIndicatorCard.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return str(version or "")


async def _normalize_mappings(
    session: AsyncSession,
    primary: list[Any],
    supporting: list[Any],
) -> list[dict[str, str]]:
    """校验指标编号、解析指标卡版本，返回可落库的映射行。"""
    rows: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    primary_codes: list[str] = []
    support_codes: list[str] = []
    for refs, relation in ((primary, "primary"), (supporting, "supporting")):
        for ref in refs:
            code = str(ref.indicator_id).strip()
            if not INDICATOR_RE.match(code):
                raise _err(422, 12, f"指标编号格式非法：{code}", "indicator_id")
            version = str(ref.indicator_version or "").strip()
            if not version:
                version = await _latest_published(session, code)
            key = (code, version, relation)
            if key in seen:
                continue
            seen.add(key)
            rows.append({"indicator_id": code, "indicator_version": version, "relation": relation})
            (primary_codes if relation == "primary" else support_codes).append(code)
    if not primary_codes:
        raise _err(422, 12, "条款至少需要一条 primary 指标", "primary")
    conflict = sorted(set(primary_codes) & set(support_codes))
    if conflict:
        raise _err(422, 12, f"指标不能同时作为主指标与辅助指标：{'、'.join(conflict)}", "supporting")
    return rows


async def _replace_mappings(session: AsyncSession, clause_id: str, rows: list[dict[str, str]]) -> None:
    """条款映射是配置数据，允许替换（非事实表）；条款本身不物理删除。"""
    await session.execute(delete(MevClauseIndicatorMap).where(MevClauseIndicatorMap.clause_id == clause_id))
    now = _now()
    for row in rows:
        session.add(MevClauseIndicatorMap(clause_id=clause_id, created_at=now, **row))


async def create_clause(
    session: AsyncSession,
    ctx: Any,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    if await session.get(MevClauseRegistry, body.clause_id) is not None:
        raise _err(409, 1, f"条款 {body.clause_id} 已存在", "clause_id")
    now = _now()
    row = MevClauseRegistry(
        clause_id=body.clause_id.strip(),
        standard_id=body.standard_id.strip(),
        standard_version=body.standard_version.strip(),
        dimension=body.dimension,
        sub_indicator=body.sub_indicator.strip(),
        intent=body.intent.strip(),
        source_ref=(body.source_ref or "").strip() or None,
        note=body.note,
        status="pending",
        created_by=_user_uuid(ctx.user_id),
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await audit.record(
        session,
        action="clause.create",
        target_type="clause_registry",
        target_id=row.clause_id,
        detail={"standard_id": row.standard_id, "version": row.standard_version, "dimension": row.dimension},
    )
    data = await _dto(session, row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=201, response=data)
    await session.commit()
    return data


async def update_clause(
    session: AsyncSession,
    ctx: Any,
    clause_id: str,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, clause_id)
    if row.status == "deprecated":
        raise _err(422, 14, "条款已弃用，不能修改", "status")
    payload = body.model_dump(exclude_none=True, mode="json")
    for field in ("dimension", "sub_indicator", "intent", "source_ref", "note"):
        if field in payload:
            value = payload[field]
            if field == "source_ref":
                value = str(value).strip() or None
            setattr(row, field, value)
    row.status = "pending"
    row.verified_by = None
    row.verified_at = None
    row.updated_at = _now()
    await audit.record(
        session,
        action="clause.update",
        target_type="clause_registry",
        target_id=clause_id,
        detail={"fields": sorted(payload), "status": "pending"},
    )
    data = await _dto(session, row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def confirm_clause(
    session: AsyncSession,
    ctx: Any,
    clause_id: str,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, clause_id)
    if row.status != "pending":
        raise _err(422, 11, "仅待核对条款需要确认；已映射条款请直接更新映射", "status")
    source_ref = body.source_ref.strip()
    if not source_ref:
        raise _err(422, 13, "核对条款必须填写来源文本定位", "source_ref")
    rows = await _normalize_mappings(session, body.primary, body.supporting)
    await _replace_mappings(session, clause_id, rows)
    row.source_ref = source_ref
    row.status = "mapped"
    row.verified_by = None
    row.verified_at = None
    row.updated_at = _now()
    if body.note is not None:
        row.note = body.note
    await audit.record(
        session,
        action="clause.confirm",
        target_type="clause_registry",
        target_id=clause_id,
        detail={"source_ref": source_ref, "primary": [r["indicator_id"] for r in rows if r["relation"] == "primary"]},
    )
    data = await _dto(session, row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def map_clause(
    session: AsyncSession,
    ctx: Any,
    clause_id: str,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, clause_id)
    if row.status == "deprecated":
        raise _err(422, 14, "条款已弃用，不能修改映射", "status")
    if row.status == "pending":
        raise _err(422, 11, "待核对条款已锁定，请先确认来源文本与 primary 指标", "status")
    rows = await _normalize_mappings(session, body.primary, body.supporting)
    await _replace_mappings(session, clause_id, rows)
    regressed = row.status == "verified"
    if regressed:
        row.status = "mapped"
        row.verified_by = None
        row.verified_at = None
    row.updated_at = _now()
    await audit.record(
        session,
        action="clause.map",
        target_type="clause_registry",
        target_id=clause_id,
        detail={"primary": [r["indicator_id"] for r in rows if r["relation"] == "primary"], "regressed": regressed},
    )
    data = await _dto(session, row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def verify_clause(
    session: AsyncSession,
    ctx: Any,
    clause_id: str,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, clause_id)
    if row.status == "deprecated":
        raise _err(422, 14, "条款已弃用，不能核对", "status")
    if row.status == "pending":
        raise _err(422, 11, "待核对条款缺少映射，请先确认", "status")
    if not (row.source_ref or "").strip():
        raise _err(422, 13, "核对前必须填写来源文本定位", "source_ref")
    has_primary = int(
        (
            await session.execute(
                select(func.count())
                .select_from(MevClauseIndicatorMap)
                .where(
                    MevClauseIndicatorMap.clause_id == clause_id,
                    MevClauseIndicatorMap.relation == "primary",
                )
            )
        ).scalar_one()
    )
    if not has_primary:
        raise _err(422, 12, "条款至少需要一条 primary 指标", "primary")
    row.status = "verified"
    row.verified_by = _user_uuid(ctx.user_id)
    row.verified_at = _now()
    row.updated_at = row.verified_at
    await audit.record(
        session,
        action="clause.verify",
        target_type="clause_registry",
        target_id=clause_id,
        detail={"source_ref": row.source_ref},
    )
    data = await _dto(session, row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def deprecate_clause(
    session: AsyncSession,
    ctx: Any,
    clause_id: str,
    reason: str,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, clause_id)
    if row.status == "deprecated":
        raise _err(422, 14, "条款已弃用", "status")
    row.status = "deprecated"
    row.note = f"{row.note}\n弃用：{reason.strip()}" if row.note else f"弃用：{reason.strip()}"
    row.updated_at = _now()
    await audit.record(
        session,
        action="clause.deprecate",
        target_type="clause_registry",
        target_id=clause_id,
        detail={"reason": reason.strip()},
    )
    data = await _dto(session, row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


_HEADER_ALIASES = {
    "clause_id": "clause_id",
    "条款码": "clause_id",
    "standard_id": "standard_id",
    "标准号": "standard_id",
    "standard_version": "standard_version",
    "版本": "standard_version",
    "dimension": "dimension",
    "所属维度": "dimension",
    "sub_indicator": "sub_indicator",
    "子指标": "sub_indicator",
    "intent": "intent",
    "检查意图": "intent",
    "source_ref": "source_ref",
    "来源文本": "source_ref",
    "来源条款": "source_ref",
    "note": "note",
    "核对备注": "note",
}
_IMPORT_REQUIRED = {"clause_id", "standard_id", "standard_version", "dimension", "sub_indicator", "intent"}


async def import_clauses(
    session: AsyncSession,
    ctx: Any,
    content: str,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    reader = csv.reader(io.StringIO(content.lstrip("\ufeff")))
    table = [row for row in reader]
    if not table:
        raise _err(422, 15, "CSV 为空", "content")
    header = [_HEADER_ALIASES.get(cell.strip(), cell.strip()) for cell in table[0]]
    missing = _IMPORT_REQUIRED - set(header)
    if missing:
        raise _err(422, 15, f"CSV 缺少列：{'、'.join(sorted(missing))}", "content")
    index = {name: i for i, name in enumerate(header)}
    inserted = 0
    skipped = 0
    errors: list[dict[str, Any]] = []
    new_ids: set[str] = set()
    now = _now()
    user = _user_uuid(ctx.user_id)
    for line_no, raw in enumerate(table[1:], start=2):
        if not raw or not any(cell.strip() for cell in raw):
            continue

        def cell(name: str, cells: list[str] = raw) -> str:
            pos = index.get(name)
            return cells[pos].strip() if pos is not None and pos < len(cells) else ""

        clause_id = cell("clause_id")
        standard_id = cell("standard_id")
        standard_version = cell("standard_version")
        dimension_raw = cell("dimension")
        dimension = DIMENSION_ALIASES.get(dimension_raw, dimension_raw)
        sub_indicator = cell("sub_indicator")
        intent = cell("intent")
        if not clause_id or not standard_id or not standard_version or not sub_indicator or not intent:
            errors.append({"line": line_no, "message": "必填列存在空值"})
            continue
        if dimension not in DIMENSIONS:
            errors.append({"line": line_no, "message": f"所属维度非法：{dimension_raw}"})
            continue
        if clause_id in new_ids or await session.get(MevClauseRegistry, clause_id) is not None:
            skipped += 1
            continue
        session.add(
            MevClauseRegistry(
                clause_id=clause_id,
                standard_id=standard_id,
                standard_version=standard_version,
                dimension=dimension,
                sub_indicator=sub_indicator,
                intent=intent,
                source_ref=cell("source_ref") or None,
                note=cell("note") or "CSV 导入：待正式文本核对",
                status="pending",
                created_by=user,
                created_at=now,
                updated_at=now,
            )
        )
        new_ids.add(clause_id)
        inserted += 1
    await audit.record(
        session,
        action="clause.import",
        target_type="clause_registry",
        detail={"inserted": inserted, "skipped": skipped, "errors": len(errors)},
    )
    data = {"inserted": inserted, "skipped": skipped, "errors": errors, "mappings_ignored": True}
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def export_csv(
    session: AsyncSession,
    *,
    standard_id: str | None = None,
    standard_version: str | None = None,
    dimension: str | None = None,
    status: str | None = None,
) -> str:
    conds = _filters(
        standard_id=standard_id,
        standard_version=standard_version,
        dimension=dimension,
        status=status,
        keyword=None,
    )
    rows = (
        (
            await session.execute(
                select(MevClauseRegistry)
                .where(*conds)
                .order_by(MevClauseRegistry.dimension, MevClauseRegistry.clause_id)
            )
        )
        .scalars()
        .all()
    )
    grouped = await _maps_for(session, [r.clause_id for r in rows])
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "条款码",
            "标准号",
            "版本",
            "所属维度",
            "子指标",
            "检查意图",
            "主指标",
            "辅助指标",
            "状态",
            "来源文本",
            "核对备注",
        ]
    )
    for row in rows:
        maps = grouped.get(row.clause_id, [])

        def join(relation: str, items: list[MevClauseIndicatorMap] = maps) -> str:
            return ";".join(
                f"{m.indicator_id}@{m.indicator_version}" if m.indicator_version else m.indicator_id
                for m in items
                if m.relation == relation
            )

        writer.writerow(
            [
                row.clause_id,
                row.standard_id,
                row.standard_version,
                DIMENSION_LABELS.get(row.dimension, row.dimension),
                row.sub_indicator,
                row.intent,
                join("primary"),
                join("supporting"),
                row.status,
                row.source_ref or "",
                row.note or "",
            ]
        )
    return "\ufeff" + buffer.getvalue()
