"""P-24～P-25 四臂对照实验与贡献记录请求模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Scenario = Literal["training", "trading", "regulation"]
Direction = Literal["lower_better", "higher_better"]


class BudgetIn(BaseModel):
    gpu_h: float = Field(gt=0)
    hours: float = Field(gt=0)
    cost: float = Field(gt=0)


class ArmIn(BaseModel):
    sample_size: int | None = Field(default=None, ge=0)
    note: str | None = None


class BenchmarkCreate(BaseModel):
    """创建四臂对照实验；benchmark_id 缺省由服务端生成。"""

    benchmark_id: str | None = None
    dataset_id: str
    scenario: Scenario
    reference_model: str = Field(min_length=1)
    test_split_id: str = Field(min_length=1)
    test_split_frozen: bool = False
    test_split_note: str | None = None
    train_pipeline: str = Field(min_length=1)
    budget: BudgetIn
    arms: dict[str, ArmIn] = Field(default_factory=dict)
    repeat_cnt: int = Field(default=1, ge=1)
    random_seed: str = Field(min_length=1)
    metrics: list[str] = Field(default_factory=lambda: ["MAE", "准确率", "F1", "方差", "空白格覆盖"])


class MetricResultIn(BaseModel):
    metric: str = Field(min_length=1)
    direction: Direction = "lower_better"
    before: float
    after: float
    same_size_ctrl: float
    quality_ctrl: float
    ci_low: float | None = None
    ci_high: float | None = None


class CompleteIn(BaseModel):
    metrics: list[MetricResultIn] = Field(min_length=1)
