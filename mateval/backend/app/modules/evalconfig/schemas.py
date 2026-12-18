"""评价配置模块的请求体模型（Pydantic v2）。

取值枚举与数据库 CHECK 逐字相同（数据库物理设计 §9 枚举字典）。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

Dim = Literal["TRU", "GEN", "REL", "REP", "AIU", "DOC"]
# ck_card_audit 只允许 none/sampled/mandatory；DDL 的 DEFAULT 'standard' 不在其 CHECK 内
# （模型/迁移任务需修正），接口侧仅开放合法值。
AuditLevel = Literal["none", "sampled", "mandatory"]
ResourceClass = Literal["cpu", "gpu", "memory", "io"]
ProfileType = Literal["weight", "threshold", "tolerance", "rule_set", "detector", "value_weight", "gate"]

OBJECT_SCHEMA: dict[str, Any] = {"type": "object"}  # 算子契约占位


class IndicatorCardIn(BaseModel):
    """指标卡草稿（POST /indicators）。发布前必须补齐算子绑定。"""

    indicator_id: str = Field(min_length=1, description="指标编号，如 TRU-01")
    version: str = Field(min_length=1, description="语义化版本，如 1.0.0")
    dim_l1: Dim
    dim_l2: str = Field(min_length=1, description="二级归类")
    name: str = Field(min_length=1)
    definition: str = Field(min_length=1, description="口径描述")
    formula: str | None = None
    operator_id: str | None = None
    operator_version: str | None = None
    inputs: list[Any] = Field(default_factory=list, description="输入依赖清单")
    value_domain: dict[str, Any] | None = None
    thresholds: dict[str, Any] | None = None
    na_rule: str | None = None
    default_weight: Decimal = Field(default=Decimal("0.1000"), gt=0, le=1)
    base_indicator_id: str | None = None
    base_version: str | None = None
    is_key: bool = False
    evaluation_level: Literal["record", "dataset"] = "dataset"
    sampling_mode: Literal["full", "sample"] = "full"
    applicability: dict[str, Any] | None = None
    audit_level: AuditLevel = "none"  # DDL 的 'standard' 不在 ck_card_audit 域内，接口不开放


class OperatorIn(BaseModel):
    """算子登记（POST /operators）。同一 (operator_id, version) 重复提交：草稿可改，其余冻结。"""

    operator_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    name: str = Field(min_length=1)
    dim_scope: list[Dim] = Field(min_length=1, description="适用维度，非空子集")
    input_schema: dict[str, Any] = Field(default_factory=lambda: dict(OBJECT_SCHEMA))
    output_schema: dict[str, Any] = Field(default_factory=lambda: dict(OBJECT_SCHEMA))
    entrypoint: str = Field(min_length=1, description="module:callable")
    image_ref: str | None = None
    resource_class: ResourceClass = "cpu"
    needs_gpu: bool = False
    timeout_seconds: int = Field(default=900, gt=0)
    gray_percent: int | None = Field(default=None, ge=0, le=100)


class OperatorGrayIn(BaseModel):
    """灰度发布请求体：gray_percent 必填（0–100）。"""

    gray_percent: int = Field(ge=0, le=100)


class CardRef(BaseModel):
    indicator_id: str = Field(min_length=1)
    version: str = Field(min_length=1)


class ConfigProfileIn(BaseModel):
    """配置集草稿（POST /config-profiles）。payload_hash 由服务端按规范 JSON 计算。"""

    profile_type: ProfileType
    profile_id: str = Field(min_length=1, description="如 mev.weight.general")
    version: str = Field(min_length=1)
    domain: str | None = Field(default=None, description="适用领域，NULL=通用")
    scenario: str | None = Field(default=None, description="training / trading / regulation")
    payload: dict[str, Any]
    change_note: str | None = None


class DictReleaseIn(BaseModel):
    """指标字典版本（POST /dict-releases）：一组已发布指标卡版本快照，发布即冻结。"""

    dict_ver: str = Field(min_length=1, description="如 2026.11.1")
    cards: list[CardRef] = Field(min_length=1)
    note: str | None = None


class SubmitIn(BaseModel):
    """提交审批（draft/rejected → pending）。"""

    change_note: str | None = None


class RejectIn(BaseModel):
    """驳回（pending → rejected）：原因必填。"""

    reason: str = Field(min_length=1)


class DeprecateIn(BaseModel):
    note: str | None = None
