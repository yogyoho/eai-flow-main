"""可靠性模块请求模型（pydantic v2）。"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field

VALID_CHECK_KINDS = (
    "constraint",
    "reference_dev",
    "internal_consistency",
    "replicate_agreement",
    "outlier",
    "unit_norm",
)

VALID_SOURCE_TYPES = ("standard", "handbook", "cert_ref_material", "literature")


class RelCheckCreate(BaseModel):
    dataset_id: str
    rule_set_id: str
    rule_set_version: str
    checks: list[str] = Field(min_length=1, description="校核项，取值见 VALID_CHECK_KINDS")
    eval_task_id: str | None = None


class ReferenceLookup(BaseModel):
    domain: str
    material_system: str
    property: str
    conditions: dict[str, Any] = Field(default_factory=dict, description="试验条件，需为库内条件的子集")


class ReferenceValueCreate(BaseModel):
    domain: str
    material_system: str
    property: str
    value: float
    uncertainty: float | None = None
    unit: str
    conditions: dict[str, Any] = Field(default_factory=dict)
    template_field: str | None = None
    source_type: str
    source_ref: str
    valid_from: date | None = None
    valid_to: date | None = None


class ReferenceValueBatchIn(BaseModel):
    """批量导入参考值：逐行校验，重复/非法行整批拒绝并回传原因。"""

    items: list[ReferenceValueCreate] = Field(min_length=1, max_length=500)


class ReferenceValueUpdate(BaseModel):
    id: int
    value: float | None = None
    uncertainty: float | None = None
    unit: str | None = None
    conditions: dict[str, Any] | None = None
    template_field: str | None = None
    source_type: str | None = None
    source_ref: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None
