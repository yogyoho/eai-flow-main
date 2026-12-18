"""鉴定模块请求模型（pydantic v2）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

MODALITIES = ("text", "image", "numeric", "mixed")
SAMPLINGS = ("stratified", "random", "full")


class AssayCreate(BaseModel):
    dataset_id: str
    modalities: list[Literal["text", "image", "numeric", "mixed"]] = Field(min_length=1)
    sample_size: int = Field(gt=0, description="抽样量；有效样本不足 30 不给出占比（§7.4）")
    sampling: Literal["stratified", "random", "full"] = "stratified"
    detector_profile_id: str | None = None
    detector_profile_version: str | None = None
    eval_task_id: str | None = None
    split_id: str | None = None


class AssayReview(BaseModel):
    decision: Literal["approve", "reject", "confirm_conflict"]
    note: str | None = None
    human_verdict: Literal["no_sign", "suspected", "likely", "generated", "uncertain"] | None = None


class LabelCheckRequest(BaseModel):
    dataset_id: str
