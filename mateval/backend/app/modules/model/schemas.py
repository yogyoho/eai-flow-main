"""P-27 模型注册与评估请求模型。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

UsageMode = Literal["primary", "assistant"]


class ModelIn(BaseModel):
    model_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    name: str = Field(min_length=1)
    kind: str | None = None
    training_job_ref: str | None = None
    training_data_ref: str | None = None
    test_split_id: str | None = None
    artifact_uri: str | None = None
    artifact_digest: str = Field(min_length=1, description="sha256:<64 hex>")
    metrics: dict[str, Any] = Field(default_factory=dict)


class ModelEvalIn(BaseModel):
    test_split_id: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    calibration_curve: list[Any] = Field(default_factory=list)
    ece: float = Field(ge=0, le=1)
    brier: float | None = Field(default=None, ge=0)
    rule_consistency: float | None = Field(default=None, ge=0, le=1)


class ModeIn(BaseModel):
    usage_mode: UsageMode


class RetireIn(BaseModel):
    reason: str = Field(min_length=1)
