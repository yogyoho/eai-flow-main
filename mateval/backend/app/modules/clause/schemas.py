"""P-19 标准条款台账请求体模型（Pydantic v2）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ClauseDimension = Literal["document", "data_quality", "model_application"]


class IndicatorRef(BaseModel):
    indicator_id: str = Field(min_length=1, description="指标编号，如 REL-02")
    indicator_version: str | None = Field(default=None, description="缺省取最近已发布版本")


class ClauseCreateIn(BaseModel):
    """登记条款：服务端强制 status=pending，不接受客户端指定状态。"""

    clause_id: str = Field(min_length=1, description="条款码，如 TC609-Q9")
    standard_id: str = Field(min_length=1, description="标准号，如 TC609-5-2025-04")
    standard_version: str = Field(min_length=1, description="版本，如 2025-04")
    dimension: ClauseDimension
    sub_indicator: str = Field(min_length=1)
    intent: str = Field(min_length=1, description="检查意图")
    source_ref: str | None = Field(default=None, description="正式文本定位（章/节/页）")
    note: str | None = None


class ClauseUpdateIn(BaseModel):
    """修改条款正文/来源：成功后回退 pending，需重新核对。"""

    dimension: ClauseDimension | None = None
    sub_indicator: str | None = Field(default=None, min_length=1)
    intent: str | None = Field(default=None, min_length=1)
    source_ref: str | None = None
    note: str | None = None


class ClauseConfirmIn(BaseModel):
    """pending → mapped：正式文本核对结论 + 至少一条 primary。"""

    source_ref: str = Field(min_length=1, description="正式文本定位，必填")
    primary: list[IndicatorRef] = Field(min_length=1)
    supporting: list[IndicatorRef] = Field(default_factory=list)
    note: str | None = None


class ClauseMapIn(BaseModel):
    """更新映射；verified 条款会回退 mapped 并清空核对人/时间。"""

    primary: list[IndicatorRef] = Field(min_length=1)
    supporting: list[IndicatorRef] = Field(default_factory=list)


class ClauseDeprecateIn(BaseModel):
    reason: str = Field(min_length=1)


class ClauseImportIn(BaseModel):
    """CSV 文本导入；新增行一律 pending，映射列忽略。"""

    content: str = Field(min_length=1)
