"""P-28 报告留痕请求模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AnchorType = Literal["indicator", "clause"]
Direction = Literal["positive", "negative", "na"]
Method = Literal["shap", "permutation"]


class FeatureAttrIn(BaseModel):
    feature: str = Field(min_length=1)
    indicator_id: str | None = None
    contribution: float | None = None
    direction: Direction = "na"
    method: Method = "shap"
    rank: int | None = Field(default=None, ge=1)
    note: str | None = None


class FeatureBatchIn(BaseModel):
    items: list[FeatureAttrIn] = Field(min_length=1)


class AnchorIn(BaseModel):
    type: AnchorType
    ref: str = Field(min_length=1)


class LlmSectionIn(BaseModel):
    section_no: int = Field(ge=1)
    title: str | None = None
    text: str = Field(min_length=1)
    anchors: list[AnchorIn] = Field(default_factory=list)


class LlmSectionBatchIn(BaseModel):
    items: list[LlmSectionIn] = Field(min_length=1)


class SectionEditIn(BaseModel):
    title: str | None = None
    text: str = Field(min_length=1)
    anchors: list[AnchorIn] = Field(default_factory=list)
    edit_note: str = Field(min_length=1)
