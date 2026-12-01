"""GEN-03 用途受控声明完备度（详细设计 §7.4）。

口径：卡片公式 ``score = declared_usage_fields / required_usage_fields``，必需项来自材料
数据用途受控的最小契约——允许用途、禁用场景、隔离存储要求。声明随数据快照 ``metadata``
上报并绑定指纹；判不了就 N/A，**不**拿 0/1 分冒充。

要求触发（缺省，待产品确认）：``data_class = high_value`` 的高值数据集必须声明。快照
``metadata.usage_declaration_required = true`` 只能加严（非高值数据也可要求），不能反过来
让高值数据集借声明逃避要求——放行只能靠改 ``data_class``，那是有审计的正规路径。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.data import MevDataSnapshot

REQUIRED_USAGE_FIELDS = ("allowed_purposes", "prohibited_scenarios", "isolation_requirement")
NESTED_DECLARATION_KEYS = ("usage_declaration", "usage")
REQUIREMENT_FLAG_KEY = "usage_declaration_required"
ISOLATION_LEVELS = ("none", "tenant", "physical")

# 缺省只有高值数据要求用途声明；扩展触发面时改这里即可（不要改成"所有数据都要求"，
# 那会把 96% 的普通数据集从"不适用"变成"0 分"，等于给全量数据扣分）。
USAGE_REQUIRED_DATA_CLASSES = frozenset({"high_value"})


@dataclass
class UsageOutcome:
    """完备度结论；score=None 即不可评（绝不伪造分数）。"""

    score: float | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None
    hits: list[str] = field(default_factory=list)


def _declared_value(value: Any) -> Any | None:
    """声明值归一：空白字符串、空列表、非法类型都算未声明。"""
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, (list, tuple)):
        items = [str(v).strip() for v in value if isinstance(v, (str, int, float)) and str(v).strip()]
        return items or None
    return None


def read_declaration(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """从快照 metadata 提取已声明字段：嵌套 ``usage_declaration`` 优先，回退同名顶层字段。"""
    meta = metadata or {}
    nested: dict[str, Any] = {}
    for key in NESTED_DECLARATION_KEYS:
        value = meta.get(key)
        if isinstance(value, dict):
            nested = value
            break
    merged = {**{k: meta.get(k) for k in REQUIRED_USAGE_FIELDS}, **nested}
    declaration: dict[str, Any] = {}
    for name in REQUIRED_USAGE_FIELDS:
        value = _declared_value(merged.get(name))
        if value is not None:
            declaration[name] = value
    return declaration


def requirement_flag(metadata: dict[str, Any] | None) -> bool | None:
    """快照声明的"是否要求用途声明"；只认布尔，其它类型按未声明。"""
    value = (metadata or {}).get(REQUIREMENT_FLAG_KEY)
    return value if isinstance(value, bool) else None


def is_required(data_class: str | None, flag: bool | None) -> tuple[bool, str]:
    """是否要求用途声明 → (required, 依据)。flag 只能加严，不能放行。"""
    if data_class in USAGE_REQUIRED_DATA_CLASSES:
        return True, "data_class"
    if flag is True:
        return True, "snapshot_metadata"
    return False, "none"


def usage_metric(
    declaration: dict[str, Any] | None,
    *,
    required: bool,
    requirement_source: str = "none",
    snapshot_id: str | None = None,
) -> UsageOutcome:
    """完备度 = 已声明必需项 ÷ 必需项总数；`declaration=None` 表示没有证据面。"""
    detail: dict[str, Any] = {
        "required": required,
        "requirement_source": requirement_source,
        "required_fields": list(REQUIRED_USAGE_FIELDS),
        "snapshot_id": snapshot_id,
    }
    if not required:
        return UsageOutcome(
            detail=detail,
            reason="该数据集未纳入用途声明要求（非高值数据且未声明要求），用途受控不可评",
        )
    if declaration is None:
        return UsageOutcome(detail=detail, reason="未接入数据快照，无法读取用途声明（补齐即可评）")

    declared = [name for name in REQUIRED_USAGE_FIELDS if name in declaration]
    missing = [name for name in REQUIRED_USAGE_FIELDS if name not in declaration]
    detail.update(
        {
            "declared_fields": declared,
            "missing_fields": missing,
            "declared_count": len(declared),
            "required_count": len(REQUIRED_USAGE_FIELDS),
            "declaration": declaration,
        }
    )
    hits = [f"usage_field_missing:{name}" for name in missing]
    return UsageOutcome(score=len(declared) / len(REQUIRED_USAGE_FIELDS), detail=detail, hits=hits)


async def load_usage_evidence(
    session: AsyncSession, dataset_id: str, dataset_fingerprint: str | None = None
) -> tuple[dict[str, Any] | None, bool | None, str | None]:
    """读该数据集（可选限定指纹）的用途声明 → (声明, 要求标记, 快照 ID)。

    无快照 → 声明为 None（不可评）；有快照但都没声明 → 空 dict（完备度 0，不是"未知"）。
    多个快照取最新一份含声明的：声明是数据集级信息，任一快照带上即算已声明。
    """
    stmt = select(MevDataSnapshot).where(MevDataSnapshot.dataset_id == dataset_id)
    if dataset_fingerprint:
        stmt = stmt.where(MevDataSnapshot.dataset_fingerprint == dataset_fingerprint)
    rows = (await session.execute(stmt.order_by(MevDataSnapshot.created_at.desc()))).scalars().all()
    if not rows:
        return None, None, None

    flag: bool | None = None
    for row in rows:
        flag = requirement_flag(row.metadata_json)
        if flag is not None:
            break
    for row in rows:
        declaration = read_declaration(row.metadata_json)
        if declaration:
            return declaration, flag, row.snapshot_id
    return {}, flag, rows[0].snapshot_id
