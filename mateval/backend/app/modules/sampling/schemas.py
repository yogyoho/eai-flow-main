"""P-20 抽样方案请求体模型（Pydantic v2）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SamplingMethod = Literal["stratified_random", "simple_random"]


class StratumIn(BaseModel):
    key: str = Field(min_length=1, description="分层键，如 Q690D / B03")
    population: int = Field(ge=0, description="该层总体")
    exception_note: str | None = Field(default=None, description="样本不足层必须注明例外")


class KeyItemIn(BaseModel):
    item: str = Field(min_length=1)
    field: str | None = None
    rule: str | None = None
    weight: float = Field(default=1.0, ge=0)
    required: bool = True


class SamplingPlanBody(BaseModel):
    """方案内容；sample_size/total_samples 由服务端计算，客户端不得传。"""

    name: str = Field(min_length=1)
    domain: str | None = None
    dataset_id: str | None = None
    linked_indicator: str | None = None
    sampling_method: SamplingMethod = "stratified_random"
    round_no: str | None = None
    population_size: int | None = Field(default=None, ge=1)
    confidence: float = 0.95
    margin: float = 0.022
    min_per_stratum: int = Field(default=30, ge=1)
    extra_samples: int = Field(default=0, ge=0)
    strata_dimensions: list[str] = Field(default_factory=list)
    strata: list[StratumIn] = Field(default_factory=list)
    key_items: list[KeyItemIn] = Field(default_factory=list)
    note: str | None = None


class SamplingPlanIn(SamplingPlanBody):
    plan_id: str = Field(min_length=1, description="方案编号，如 sp-strength-2026-3")
    version: str = Field(min_length=1, description="方案版本，如 v3")


class SamplingPreviewIn(SamplingPlanBody):
    pass


class SubmitIn(BaseModel):
    note: str | None = None


class ReviewIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, description="驳回时必填")


class DeprecateIn(BaseModel):
    reason: str = Field(min_length=1)


class SamplingExecuteIn(BaseModel):
    dataset_id: str = Field(min_length=1)
    task_id: str | None = None
