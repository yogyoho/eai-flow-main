"""价值模块请求模型（详细设计 §7.7 / §9.3）。"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

Scenario = Literal["training", "trading", "regulation"]
UsageEventType = Literal["download", "view", "cite", "reuse", "train_job"]


class AssessmentCreate(BaseModel):
    """创建价值评估：引用已发布的质量报告（等级 A/B）。"""

    dataset_id: str
    quality_report_id: str
    scenario: Scenario
    window_months: int = Field(default=12, ge=1, le=60)
    benchmark_id: str | None = Field(default=None, description="P-24 对照实验；提供后价值结论标记为已验证/预期")


class WeightPreviewIn(BaseModel):
    """P-23 权重影响预演：返回等级变化比例，不落库。"""

    weights: dict[str, float]
    thresholds: dict[str, float] | None = None
    scenario: Scenario | None = None


class UsageEventIn(BaseModel):
    """复用/引用/下载事件接收（require_service；source_system+external_ref 幂等）。"""

    dataset_id: str
    event_type: UsageEventType
    event_count: int = Field(default=1, ge=0)
    occurred_date: date
    source_system: str = Field(min_length=1)
    external_ref: str = Field(min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)


class EnablementFeedbackIn(BaseModel):
    """赋能成效反馈接收（课题 3；require_service；source_system+external_ref 幂等）。"""

    dataset_id: str
    source_system: str = Field(min_length=1)
    external_ref: str = Field(min_length=1)
    model_gain: float | None = None
    cycle_shortening: float | None = None
    evidence_uri: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
