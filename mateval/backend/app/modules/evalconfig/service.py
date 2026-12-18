"""评价配置服务层：指标卡、算子、配置集、指标字典（详细设计 §7.3 配置对象生命周期）。

状态机与冻结（§7.3）：
- 指标卡：草稿 → 发布 → 弃用；发布后冻结，仅允许弃用；发布校验算子绑定指向 active 算子。
- 算子：草稿 → 启用 → 灰度 → 退役；启用后入口与契约不可改（重复提交 → MEV-OPS-42202）。
- 配置集：草稿 → 待审批 → 发布 / 驳回 → 弃用；进入待审批（pending）后载荷不可改
  （MEV-OPS-42202），驳回后可再编辑（回到草稿）或直接重新提交；审批执行按类型载荷校验
  （MEV-EVL-42206），起草人与审批人不得为同一人（MEV-OPS-40301）。
- 指标字典：发布即冻结；仅收录已发布指标卡（MEV-EVL-42202）。

会话：一个业务动作一个事务，由本层 commit；审计与业务同事务。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import audit, idempotency
from app.common.errors import MODULE_COM, MODULE_EVL, MODULE_OPS, biz, not_found
from app.common.hashing import sha256_of
from app.models.meta import MevConfigProfile, MevDictRelease, MevIndicatorCard, MevOperator

# 系统账号（种子数据与无法解析的用户标识回退值）
SYSTEM_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

DIMS = ("TRU", "GEN", "REL", "REP", "AIU")
VALUE_WEIGHT_KEYS = ("scarcity", "demand", "coverage", "reuse", "enablement", "rights_clarity", "econ_ref")

# 门控可引用的内置指标（§7.3 门控判定依据 G1–G5）；指标编号在校验时并入已发布指标卡集合
BUILTIN_GATE_METRICS = frozenset(
    {
        "credentials.invalid_count",  # G1 凭证验签失败数
        "credentials.subject_mismatch",  # G1 凭证主体与数据集主体不符
        "fingerprint.mismatch",  # G2 数据指纹与注册指纹不一致
        "label.tampered",  # G2 AI 生成标识被篡改
        "label.removed",  # G2 AI 生成标识被删除
        "data.duplicate_ratio",  # G3 重复行比例
        "repro.out_of_tolerance_rate",  # G3 复现全量超差比例
        "benchmark.overlap_ratio",  # G4 与基准集重复/近似比例
        "sensitive.hit_ratio",  # G4 敏感信息成规模检出比例
        "authz.missing",  # G5 无有效授权凭证
        "authz.out_of_scope",  # G5 超出授权范围
    }
)
GATE_OPS = frozenset({">", ">=", "<", "<=", "==", "!="})

_PROFILE_FROZEN_STATUS = frozenset({"pending", "published", "deprecated"})


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_uuid(raw: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(raw))
    except (TypeError, ValueError, AttributeError):
        return None


def _user_uuid(raw: Any) -> uuid.UUID:
    """请求方用户标识 → UUID；解析失败（如内部服务通道）回退系统账号。"""
    return _parse_uuid(raw) or SYSTEM_USER_ID


def _vfail(message: str, fields: list[dict[str, Any]]) -> Any:
    """配置校验失败：MEV-EVL-42206，details 给字段级明细。"""
    return biz(MODULE_EVL, 422, 6, message, fields)


async def _save_idem(
    session: AsyncSession, idem_key: str | None, req_hash: str | None, status_code: int, data: Any
) -> None:
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=status_code, response=data)


# ─────────────────────────── 序列化 ───────────────────────────


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else value


def card_dto(row: MevIndicatorCard) -> dict[str, Any]:
    return {
        "id": row.id,
        "indicator_id": row.indicator_id,
        "version": row.version,
        "dim_l1": row.dim_l1,
        "dim_l2": row.dim_l2,
        "name": row.name,
        "definition": row.definition,
        "formula": row.formula,
        "operator_id": row.operator_id,
        "operator_version": row.operator_version,
        "inputs": row.inputs or [],
        "value_domain": row.value_domain,
        "thresholds": row.thresholds,
        "na_rule": row.na_rule,
        "default_weight": float(row.default_weight),
        "base_indicator_id": row.base_indicator_id,
        "base_version": row.base_version,
        "is_key": bool(row.is_key),
        "evaluation_level": row.evaluation_level,
        "sampling_mode": row.sampling_mode,
        "applicability": row.applicability,
        "audit_level": row.audit_level,
        "status": row.status,
        "published_at": _iso(row.published_at),
        "deprecated_at": _iso(row.deprecated_at),
        "created_by": str(row.created_by),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def operator_dto(row: MevOperator) -> dict[str, Any]:
    return {
        "operator_id": row.operator_id,
        "version": row.version,
        "name": row.name,
        "dim_scope": row.dim_scope or [],
        "input_schema": row.input_schema,
        "output_schema": row.output_schema,
        "entrypoint": row.entrypoint,
        "image_ref": row.image_ref,
        "resource_class": row.resource_class,
        "needs_gpu": bool(row.needs_gpu),
        "timeout_seconds": row.timeout_seconds,
        "status": row.status,
        "gray_percent": row.gray_percent,
        "registered_at": _iso(row.registered_at),
        "retired_at": _iso(row.retired_at),
        "created_by": str(row.created_by),
    }


def profile_dto(row: MevConfigProfile) -> dict[str, Any]:
    return {
        "id": row.id,
        "profile_type": row.profile_type,
        "profile_id": row.profile_id,
        "version": row.version,
        "domain": row.domain,
        "scenario": row.scenario,
        "payload": row.payload,
        "payload_hash": row.payload_hash,
        "change_note": row.change_note,
        "status": row.status,
        "created_by": str(row.created_by),
        "submitted_by": str(row.submitted_by) if row.submitted_by else None,
        "submitted_at": _iso(row.submitted_at),
        "approved_by": str(row.approved_by) if row.approved_by else None,
        "approved_at": _iso(row.approved_at),
        "reject_reason": row.reject_reason,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def dict_dto(row: MevDictRelease) -> dict[str, Any]:
    return {
        "dict_ver": row.dict_ver,
        "cards": row.cards or [],
        "cards_hash": row.cards_hash,
        "note": row.note,
        "status": row.status,
        "published_by": str(row.published_by),
        "published_at": _iso(row.published_at),
    }


# ─────────────────────────── 指标卡 ───────────────────────────


async def _get_card(session: AsyncSession, indicator_id: str, version: str) -> MevIndicatorCard:
    row = (
        await session.execute(
            select(MevIndicatorCard).where(
                MevIndicatorCard.indicator_id == indicator_id, MevIndicatorCard.version == version
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_EVL, f"指标卡 {indicator_id}@{version}")
    return row


async def list_indicators(
    session: AsyncSession,
    *,
    dim_l1: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    conds = []
    if dim_l1:
        conds.append(MevIndicatorCard.dim_l1 == dim_l1)
    if status:
        conds.append(MevIndicatorCard.status == status)
    if keyword:
        like = f"%{keyword}%"
        conds.append(
            or_(
                MevIndicatorCard.indicator_id.ilike(like),
                MevIndicatorCard.name.ilike(like),
                MevIndicatorCard.operator_id.ilike(like),
            )
        )
    total = (await session.execute(select(func.count()).select_from(MevIndicatorCard).where(*conds))).scalar_one()
    rows = (
        (
            await session.execute(
                select(MevIndicatorCard)
                .where(*conds)
                .order_by(MevIndicatorCard.indicator_id, MevIndicatorCard.version)
                .offset(max(page - 1, 0) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [card_dto(r) for r in rows], int(total)


async def get_indicator(session: AsyncSession, indicator_id: str, version: str) -> dict[str, Any]:
    return card_dto(await _get_card(session, indicator_id, version))


async def create_indicator(
    session: AsyncSession, ctx: Any, body: Any, *, idem_key=None, req_hash=None
) -> dict[str, Any]:
    dup = (
        await session.execute(
            select(MevIndicatorCard).where(
                MevIndicatorCard.indicator_id == body.indicator_id, MevIndicatorCard.version == body.version
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise biz(MODULE_EVL, 409, 1, f"指标卡 {body.indicator_id}@{body.version} 已存在")
    if body.base_indicator_id and not body.base_version:
        raise biz(MODULE_EVL, 400, 1, "继承通用指标时 base_version 必填", [{"field": "base_version"}])
    if body.operator_id and not body.operator_version:
        raise biz(MODULE_EVL, 400, 1, "绑定算子时 operator_version 必填", [{"field": "operator_version"}])
    row = MevIndicatorCard(
        indicator_id=body.indicator_id,
        version=body.version,
        dim_l1=body.dim_l1,
        dim_l2=body.dim_l2,
        name=body.name,
        definition=body.definition,
        formula=body.formula,
        operator_id=body.operator_id,
        operator_version=body.operator_version,
        inputs=body.inputs,
        value_domain=body.value_domain,
        thresholds=body.thresholds,
        na_rule=body.na_rule,
        default_weight=Decimal(str(body.default_weight)),
        base_indicator_id=body.base_indicator_id,
        base_version=body.base_version,
        is_key=body.is_key,
        evaluation_level=body.evaluation_level,
        sampling_mode=body.sampling_mode,
        applicability=body.applicability,
        audit_level=body.audit_level,
        status="draft",
        created_by=_user_uuid(ctx.user_id),
        created_at=_now(),
        updated_at=_now(),
    )
    session.add(row)
    await audit.record(
        session,
        action="indicator.create",
        target_type="indicator_card",
        target_id=f"{row.indicator_id}@{row.version}",
        detail={"dim_l1": row.dim_l1, "status": row.status},
    )
    data = card_dto(row)
    await _save_idem(session, idem_key, req_hash, 201, data)
    await session.commit()
    return data


async def _assert_active_operator(session: AsyncSession, card: MevIndicatorCard) -> None:
    """发布校验：operator_id/operator_version 已填且指向 active 算子（§7.3 生命周期）。"""
    fields: list[dict[str, Any]] = []
    if not card.operator_id or not card.operator_version:
        fields.append({"field": "operator_id", "message": "发布前必须绑定算子（operator_id/operator_version）"})
    else:
        op = await session.get(MevOperator, {"operator_id": card.operator_id, "version": card.operator_version})
        if op is None:
            fields.append(
                {"field": "operator_id", "message": f"算子 {card.operator_id}@{card.operator_version} 不存在"}
            )
        elif op.status != "active":
            fields.append({"field": "operator_id", "message": f"算子状态为 {op.status}，发布要求 active"})
    if fields:
        raise _vfail(f"指标卡 {card.indicator_id}@{card.version} 发布校验失败", fields)


async def publish_indicator(
    session: AsyncSession, ctx: Any, indicator_id: str, version: str, *, idem_key=None, req_hash=None
) -> dict[str, Any]:
    card = await _get_card(session, indicator_id, version)
    if card.status != "draft":
        raise biz(MODULE_COM, 422, 1, f"仅草稿可发布，当前状态 {card.status}")
    await _assert_active_operator(session, card)
    card.status = "published"
    card.published_at = _now()
    card.updated_at = _now()
    await audit.record(
        session,
        action="indicator.publish",
        target_type="indicator_card",
        target_id=f"{card.indicator_id}@{card.version}",
        detail={"operator": f"{card.operator_id}@{card.operator_version}", "published_at": _iso(card.published_at)},
    )
    data = card_dto(card)
    await _save_idem(session, idem_key, req_hash, 200, data)
    await session.commit()
    return data


async def deprecate_indicator(
    session: AsyncSession, ctx: Any, indicator_id: str, version: str, *, idem_key=None, req_hash=None
) -> dict[str, Any]:
    """发布后只允许弃用（冻结：其余字段一律不再变更）。"""
    card = await _get_card(session, indicator_id, version)
    if card.status != "published":
        raise biz(MODULE_COM, 422, 1, f"仅已发布指标卡可弃用，当前状态 {card.status}")
    card.status = "deprecated"
    card.deprecated_at = _now()
    card.updated_at = _now()
    await audit.record(
        session,
        action="indicator.deprecate",
        target_type="indicator_card",
        target_id=f"{card.indicator_id}@{card.version}",
        detail={"deprecated_at": _iso(card.deprecated_at)},
    )
    data = card_dto(card)
    await _save_idem(session, idem_key, req_hash, 200, data)
    await session.commit()
    return data


# ─────────────────────────── 算子 ───────────────────────────


async def list_operators(
    session: AsyncSession,
    *,
    operator_id: str | None = None,
    status: str | None = None,
    dim: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    conds = []
    if operator_id:
        conds.append(MevOperator.operator_id == operator_id)
    if status:
        conds.append(MevOperator.status == status)
    rows = (
        (
            await session.execute(
                select(MevOperator).where(*conds).order_by(MevOperator.operator_id, MevOperator.version)
            )
        )
        .scalars()
        .all()
    )
    if dim:  # dim_scope 为 JSON 列，维度过滤取可移植的内存实现（注册表规模小）
        rows = [r for r in rows if dim in (r.dim_scope or [])]
    total = len(rows)
    start = max(page - 1, 0) * page_size
    return [operator_dto(r) for r in rows[start : start + page_size]], total


async def create_operator(
    session: AsyncSession, ctx: Any, body: Any, *, idem_key=None, req_hash=None
) -> dict[str, Any]:
    """登记算子；重复提交：草稿状态可更新入口与契约，其余状态冻结（MEV-OPS-42202）。"""
    row = await session.get(MevOperator, {"operator_id": body.operator_id, "version": body.version})
    fields = {
        "name": body.name,
        "dim_scope": list(body.dim_scope),
        "input_schema": body.input_schema,
        "output_schema": body.output_schema,
        "entrypoint": body.entrypoint,
        "image_ref": body.image_ref,
        "resource_class": body.resource_class,
        "needs_gpu": body.needs_gpu,
        "timeout_seconds": body.timeout_seconds,
    }
    if row is None:
        row = MevOperator(
            operator_id=body.operator_id,
            version=body.version,
            gray_percent=None,
            status="draft",
            created_by=_user_uuid(ctx.user_id),
            registered_at=_now(),
            **fields,
        )
        session.add(row)
        action = "operator.create"
    elif row.status != "draft":
        raise biz(MODULE_OPS, 422, 2, f"算子 {row.operator_id}@{row.version} 已启用，入口与契约不可修改")
    else:
        for key, value in fields.items():
            setattr(row, key, value)
        action = "operator.update"
    await audit.record(
        session,
        action=action,
        target_type="operator",
        target_id=f"{row.operator_id}@{row.version}",
        detail={"status": row.status},
    )
    data = operator_dto(row)
    await _save_idem(session, idem_key, req_hash, 201, data)
    await session.commit()
    return data


_OPERATOR_TRANSITIONS = {
    "activate": frozenset({"draft", "gray"}),  # 灰度转正也走 activate
    "gray": frozenset({"draft", "active"}),
    "retire": frozenset({"draft", "active", "gray"}),
}


async def transition_operator(
    session: AsyncSession,
    ctx: Any,
    operator_id: str,
    version: str,
    action: str,
    *,
    gray_percent: int | None = None,
    idem_key=None,
    req_hash=None,
) -> dict[str, Any]:
    """算子状态机：草稿 → 启用 → 灰度 → 退役；gray 必填 gray_percent。"""
    row = await session.get(MevOperator, {"operator_id": operator_id, "version": version})
    if row is None:
        raise not_found(MODULE_EVL, f"算子 {operator_id}@{version}")
    if action not in _OPERATOR_TRANSITIONS:
        raise biz(MODULE_EVL, 400, 1, f"不支持的算子动作 {action}")
    if row.status not in _OPERATOR_TRANSITIONS[action]:
        raise biz(
            MODULE_COM, 422, 1, f"不允许 {row.status} → {action}，允许来源：{sorted(_OPERATOR_TRANSITIONS[action])}"
        )
    if action == "gray":
        if gray_percent is None:
            raise biz(MODULE_EVL, 400, 1, "灰度发布必须提供 gray_percent", [{"field": "gray_percent"}])
        row.gray_percent = gray_percent
    else:
        row.gray_percent = None
    row.status = "active" if action == "activate" else ("gray" if action == "gray" else "retired")
    if action == "retire":
        row.retired_at = _now()
    await audit.record(
        session,
        action=f"operator.{action}",
        target_type="operator",
        target_id=f"{row.operator_id}@{row.version}",
        detail={"status": row.status, "gray_percent": row.gray_percent},
    )
    data = operator_dto(row)
    await _save_idem(session, idem_key, req_hash, 200, data)
    await session.commit()
    return data


# ─────────────────────────── 配置集：载荷校验 ───────────────────────────


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, str)):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _validate_weight(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """维度权重：键 ⊆ {TRU,GEN,REL,REP,AIU} 且 Σ=1。"""
    fields: list[dict[str, Any]] = []
    unknown = [k for k in payload if k not in DIMS]
    if unknown:
        fields.append({"field": "payload", "message": f"权重键只允许维度 {list(DIMS)}，非法键：{unknown}"})
    values: dict[str, float] = {}
    for key, value in payload.items():
        num = _num(value)
        if num is None or num < 0 or num > 1:
            fields.append({"field": f"payload.{key}", "message": "权重必须为 [0,1] 内的数值"})
        else:
            values[key] = num
    total = sum(values.values())
    if abs(total - 1.0) > 1e-9:
        fields.append({"field": "payload", "message": f"权重之和必须为 1，当前 Σ={total:.6f}"})
    return fields


def _validate_value_weight(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """价值权重：七维键齐备且 Σ=1；可选 thresholds 不计入权重和。"""
    fields: list[dict[str, Any]] = []
    allowed = set(VALUE_WEIGHT_KEYS) | {"thresholds"}
    missing = [k for k in VALUE_WEIGHT_KEYS if k not in payload]
    unknown = [k for k in payload if k not in allowed]
    if missing:
        fields.append({"field": "payload", "message": f"缺少价值维度键：{missing}"})
    if unknown:
        fields.append({"field": "payload", "message": f"非法键：{unknown}"})
    total = 0.0
    for key in VALUE_WEIGHT_KEYS:
        num = _num(payload.get(key))
        if num is None or num < 0 or num > 1:
            fields.append({"field": f"payload.{key}", "message": "权重必须为 [0,1] 内的数值"})
        else:
            total += num
    if abs(total - 1.0) > 1e-9:
        fields.append({"field": "payload", "message": f"权重之和必须为 1，当前 Σ={total:.6f}"})
    thresholds = payload.get("thresholds")
    if thresholds is not None:
        if not isinstance(thresholds, dict):
            fields.append({"field": "payload.thresholds", "message": "thresholds 必须是对象"})
        else:
            values: dict[str, float] = {}
            for grade in ("A", "B", "C", "D"):
                num = _num(thresholds.get(grade))
                if num is None or num < 0 or num > 1:
                    fields.append({"field": f"payload.thresholds.{grade}", "message": "分级门槛必须为 [0,1] 内的数值"})
                else:
                    values[grade] = num
            if len(values) == 4 and not (values["D"] <= values["C"] < values["B"] < values["A"]):
                fields.append({"field": "payload.thresholds", "message": "分级门槛必须满足 D ≤ C < B < A"})
    return fields


def _validate_gate_conditions(
    conditions: Any, path: str, allowed_metrics: frozenset[str], fields: list[dict[str, Any]]
) -> None:
    if not isinstance(conditions, dict) or not (set(conditions) & {"all", "any"}):
        fields.append({"field": path, "message": 'conditions 必须包含 "all" 或 "any" 条件组'})
        return
    for group in ("all", "any"):
        items = conditions.get(group)
        if items is None:
            continue
        if not isinstance(items, list) or not items:
            fields.append({"field": f"{path}.{group}", "message": "条件组必须为非空数组"})
            continue
        for i, cond in enumerate(items):
            cpath = f"{path}.{group}[{i}]"
            if not isinstance(cond, dict):
                fields.append({"field": cpath, "message": "条件必须为 {metric, op, value} 对象"})
                continue
            metric = cond.get("metric")
            if not isinstance(metric, str) or not metric:
                fields.append({"field": f"{cpath}.metric", "message": "metric 必填"})
            elif metric not in allowed_metrics:
                fields.append({"field": f"{cpath}.metric", "message": f"metric {metric} 不在指标号或内置指标集合内"})
            if cond.get("op") not in GATE_OPS:
                fields.append({"field": f"{cpath}.op", "message": f"op 必须是 {sorted(GATE_OPS)} 之一"})
            if "value" not in cond:
                fields.append({"field": f"{cpath}.value", "message": "value 必填"})


async def _gate_allowed_metrics(session: AsyncSession) -> frozenset[str]:
    rows = (
        (await session.execute(select(MevIndicatorCard.indicator_id).where(MevIndicatorCard.status == "published")))
        .scalars()
        .all()
    )
    return BUILTIN_GATE_METRICS | set(rows)


async def validate_profile_payload(session: AsyncSession, profile_type: str, payload: dict[str, Any]) -> None:
    """按类型的载荷校验（approve 时执行）：不合法 → MEV-EVL-42206，details 给字段。"""
    if profile_type == "weight":
        fields = _validate_weight(payload)
    elif profile_type == "value_weight":
        fields = _validate_value_weight(payload)
    elif profile_type == "gate":
        fields: list[dict[str, Any]] = []
        gates = payload.get("gates")
        if not isinstance(gates, list) or not gates:
            fields.append({"field": "payload.gates", "message": "gates 必须为非空数组"})
        else:
            allowed = await _gate_allowed_metrics(session)
            seen_ids: set[str] = set()
            for i, gate in enumerate(gates):
                gpath = f"payload.gates[{i}]"
                if not isinstance(gate, dict):
                    fields.append({"field": gpath, "message": "门控必须为对象"})
                    continue
                if not isinstance(gate.get("id"), str) or not gate.get("id"):
                    fields.append({"field": f"{gpath}.id", "message": "门控 id 必填（如 G1）"})
                elif gate["id"] in seen_ids:
                    fields.append({"field": f"{gpath}.id", "message": f"门控 id 重复：{gate['id']}"})
                else:
                    seen_ids.add(gate["id"])
                if not isinstance(gate.get("name"), str) or not gate.get("name"):
                    fields.append({"field": f"{gpath}.name", "message": "门控 name 必填"})
                _validate_gate_conditions(gate.get("conditions"), f"{gpath}.conditions", allowed, fields)
    elif profile_type == "tolerance":
        fields: list[dict[str, Any]] = []
        keys = ("tolerance_pct", "default_tolerance_pct", "absolute_tolerance", "relative_tolerance")
        num = next((_num(payload[k]) for k in keys if k in payload), None)
        if num is None:
            fields.append({"field": "payload", "message": f"容差载荷须含数值型 {keys} 之一"})
        elif num < 0:
            fields.append({"field": "payload", "message": "容差不能为负"})
    elif profile_type == "rule_set":
        fields: list[dict[str, Any]] = []
        rules = payload.get("rules")
        if not isinstance(rules, list) or not rules:
            fields.append({"field": "payload.rules", "message": "rules 必须为非空数组"})
        else:
            for i, rule in enumerate(rules):
                if not isinstance(rule, dict):
                    fields.append({"field": f"payload.rules[{i}]", "message": "规则必须为对象"})
                    continue
                for key in ("id", "severity", "kind", "field", "condition"):
                    if rule.get(key) in (None, ""):
                        fields.append({"field": f"payload.rules[{i}].{key}", "message": "规则字段必填"})
    else:  # threshold / detector：载荷结构自由，仅要求对象
        fields = []
    if fields:
        raise _vfail(f"配置集载荷校验失败（{profile_type}）", fields)


# ─────────────────────────── 配置集：生命周期 ───────────────────────────


async def _get_profile(session: AsyncSession, profile_id: str, version: str) -> MevConfigProfile:
    row = (
        await session.execute(
            select(MevConfigProfile).where(
                MevConfigProfile.profile_id == profile_id, MevConfigProfile.version == version
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_EVL, f"配置集 {profile_id}@{version}")
    return row


async def list_profiles(
    session: AsyncSession,
    *,
    profile_type: str | None = None,
    domain: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    conds = []
    if profile_type:
        conds.append(MevConfigProfile.profile_type == profile_type)
    if domain:
        conds.append(MevConfigProfile.domain == domain)
    if status:
        conds.append(MevConfigProfile.status == status)
    if keyword:
        like = f"%{keyword}%"
        conds.append(
            or_(
                MevConfigProfile.profile_id.ilike(like),
                MevConfigProfile.change_note.ilike(like),
            )
        )
    total = (await session.execute(select(func.count()).select_from(MevConfigProfile).where(*conds))).scalar_one()
    rows = (
        (
            await session.execute(
                select(MevConfigProfile)
                .where(*conds)
                .order_by(MevConfigProfile.profile_id, MevConfigProfile.version)
                .offset(max(page - 1, 0) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [profile_dto(r) for r in rows], int(total)


async def get_profile(session: AsyncSession, profile_id: str, version: str) -> dict[str, Any]:
    return profile_dto(await _get_profile(session, profile_id, version))


async def create_profile(session: AsyncSession, ctx: Any, body: Any, *, idem_key=None, req_hash=None) -> dict[str, Any]:
    """创建配置集草稿；重复提交：draft/rejected 可改载荷（rejected 回到 draft），
    pending/published/deprecated 冻结 → MEV-OPS-42202。"""
    row = (
        await session.execute(
            select(MevConfigProfile).where(
                MevConfigProfile.profile_type == body.profile_type,
                MevConfigProfile.profile_id == body.profile_id,
                MevConfigProfile.version == body.version,
            )
        )
    ).scalar_one_or_none()
    if row is not None and row.status in _PROFILE_FROZEN_STATUS:
        raise biz(MODULE_OPS, 422, 2, f"配置集 {row.profile_id}@{row.version} 状态为 {row.status}，载荷不可修改")
    payload_hash = sha256_of(body.payload)
    if row is None:
        row = MevConfigProfile(
            profile_type=body.profile_type,
            profile_id=body.profile_id,
            version=body.version,
            domain=body.domain,
            scenario=body.scenario,
            payload=body.payload,
            payload_hash=payload_hash,
            change_note=body.change_note,
            status="draft",
            created_by=_user_uuid(ctx.user_id),
            created_at=_now(),
            updated_at=_now(),
        )
        session.add(row)
        action = "config.create"
    else:  # draft / rejected → 重新编辑，回到草稿
        row.domain = body.domain
        row.scenario = body.scenario
        row.payload = body.payload
        row.payload_hash = payload_hash
        row.change_note = body.change_note
        row.status = "draft"
        row.updated_at = _now()
        action = "config.update"
    await audit.record(
        session,
        action=action,
        target_type="config_profile",
        target_id=f"{row.profile_id}@{row.version}",
        detail={"profile_type": row.profile_type, "payload_hash": row.payload_hash, "status": row.status},
    )
    data = profile_dto(row)
    await _save_idem(session, idem_key, req_hash, 201, data)
    await session.commit()
    return data


async def submit_profile(
    session: AsyncSession, ctx: Any, profile_id: str, version: str, body: Any, *, idem_key=None, req_hash=None
) -> dict[str, Any]:
    """提交审批：draft/rejected → pending，记录 submitted_by/at。"""
    row = await _get_profile(session, profile_id, version)
    if row.status not in ("draft", "rejected"):
        raise biz(MODULE_COM, 422, 1, f"仅草稿或被驳回的配置集可提交，当前状态 {row.status}")
    row.status = "pending"
    row.submitted_by = _user_uuid(ctx.user_id)
    row.submitted_at = _now()
    row.updated_at = _now()
    if getattr(body, "change_note", None):
        row.change_note = body.change_note
    await audit.record(
        session,
        action="config.submit",
        target_type="config_profile",
        target_id=f"{row.profile_id}@{row.version}",
        detail={"submitted_by": str(row.submitted_by)},
    )
    data = profile_dto(row)
    await _save_idem(session, idem_key, req_hash, 200, data)
    await session.commit()
    return data


async def approve_profile(
    session: AsyncSession, ctx: Any, profile_id: str, version: str, *, idem_key=None, req_hash=None
) -> dict[str, Any]:
    """审批：pending → published；先载荷校验，再落 approved_by/at。起草人==审批人 → 403。"""
    row = await _get_profile(session, profile_id, version)
    if row.status != "pending":
        raise biz(MODULE_COM, 422, 1, f"仅待审批配置集可审批，当前状态 {row.status}")
    approver = _parse_uuid(ctx.user_id)
    if approver is not None and approver == row.created_by:
        raise biz(MODULE_OPS, 403, 1, "起草人与审批人不得为同一人")
    await validate_profile_payload(session, row.profile_type, row.payload)
    row.status = "published"
    row.approved_by = _user_uuid(ctx.user_id)
    row.approved_at = _now()
    row.updated_at = _now()
    await audit.record(
        session,
        action="config.approve",
        target_type="config_profile",
        target_id=f"{row.profile_id}@{row.version}",
        detail={"payload_hash": row.payload_hash, "approved_by": str(row.approved_by)},
    )
    data = profile_dto(row)
    await _save_idem(session, idem_key, req_hash, 200, data)
    await session.commit()
    return data


async def reject_profile(
    session: AsyncSession, ctx: Any, profile_id: str, version: str, reason: str, *, idem_key=None, req_hash=None
) -> dict[str, Any]:
    """驳回：pending → rejected（记录原因；重新编辑/提交后回到流转）。"""
    row = await _get_profile(session, profile_id, version)
    if row.status != "pending":
        raise biz(MODULE_COM, 422, 1, f"仅待审批配置集可驳回，当前状态 {row.status}")
    row.status = "rejected"
    row.reject_reason = reason
    row.updated_at = _now()
    await audit.record(
        session,
        action="config.reject",
        target_type="config_profile",
        target_id=f"{row.profile_id}@{row.version}",
        detail={"reason": reason},
    )
    data = profile_dto(row)
    await _save_idem(session, idem_key, req_hash, 200, data)
    await session.commit()
    return data


async def deprecate_profile(
    session: AsyncSession, ctx: Any, profile_id: str, version: str, *, idem_key=None, req_hash=None
) -> dict[str, Any]:
    row = await _get_profile(session, profile_id, version)
    if row.status != "published":
        raise biz(MODULE_COM, 422, 1, f"仅已发布配置集可弃用，当前状态 {row.status}")
    row.status = "deprecated"
    row.updated_at = _now()
    await audit.record(
        session,
        action="config.deprecate",
        target_type="config_profile",
        target_id=f"{row.profile_id}@{row.version}",
        detail=None,
    )
    data = profile_dto(row)
    await _save_idem(session, idem_key, req_hash, 200, data)
    await session.commit()
    return data


# ─────────────────────────── 指标字典 ───────────────────────────


async def list_dict_releases(
    session: AsyncSession, *, page: int = 1, page_size: int = 20
) -> tuple[list[dict[str, Any]], int]:
    total = (await session.execute(select(func.count()).select_from(MevDictRelease))).scalar_one()
    rows = (
        (
            await session.execute(
                select(MevDictRelease)
                .order_by(MevDictRelease.published_at.desc(), MevDictRelease.dict_ver)
                .offset(max(page - 1, 0) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [dict_dto(r) for r in rows], int(total)


async def create_dict_release(
    session: AsyncSession, ctx: Any, body: Any, *, idem_key=None, req_hash=None
) -> dict[str, Any]:
    """字典发布即冻结：cards 全部须为已发布指标卡（MEV-EVL-42202），版本号唯一（409）。"""
    dup = await session.get(MevDictRelease, body.dict_ver)
    if dup is not None:
        raise biz(MODULE_EVL, 409, 1, f"指标字典版本 {body.dict_ver} 已存在")
    cards: list[dict[str, str]] = []
    for ref in body.cards:
        card = await _get_card(session, ref.indicator_id, ref.version)
        if card.status != "published":
            raise biz(
                MODULE_EVL,
                422,
                2,
                f"指标卡 {card.indicator_id}@{card.version} 未发布，不能纳入字典",
                [{"field": "cards", "value": f"{card.indicator_id}@{card.version}", "status": card.status}],
            )
        cards.append({"indicator_id": card.indicator_id, "version": card.version})
    row = MevDictRelease(
        dict_ver=body.dict_ver,
        cards=cards,
        cards_hash=sha256_of(cards),
        note=body.note,
        status="published",
        published_by=_user_uuid(ctx.user_id),
        published_at=_now(),
    )
    session.add(row)
    await audit.record(
        session,
        action="dict.create",
        target_type="dict_release",
        target_id=row.dict_ver,
        detail={"cards_hash": row.cards_hash, "card_count": len(cards)},
    )
    data = dict_dto(row)
    await _save_idem(session, idem_key, req_hash, 201, data)
    await session.commit()
    return data
