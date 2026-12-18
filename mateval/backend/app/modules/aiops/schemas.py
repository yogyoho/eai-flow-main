"""P-07/P-08/P-10/P-12/P-13/P-14 请求模型。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Modality = Literal["image", "tabular", "text"]
Category = Literal["real", "ai_generated", "partially_synthetic", "processed"]
License = Literal["open", "internal_only", "restricted"]
SplitType = Literal["train", "calib", "test"]
RegionType = Literal["patch", "bbox", "mask"]
Confidence = Literal["high", "medium", "low"]


class CorpusSampleIn(BaseModel):
    sample_id: str = Field(min_length=1)
    modality: Modality
    category: Category
    attribute: str | None = None
    source: str | None = None
    batch: str | None = None
    license: License = "open"
    fingerprint: str | None = None
    group_key: str | None = None
    in_training: bool = False
    meta: dict[str, Any] = Field(default_factory=dict)


class CorpusBatchIn(BaseModel):
    corpus_id: str = "corpus-sem-2026Q4"
    samples: list[CorpusSampleIn] = Field(min_length=1, max_length=5000)


class SplitGenerateIn(BaseModel):
    corpus_id: str = "corpus-sem-2026Q4"
    group_keys: list[str] = Field(default_factory=lambda: ["label", "batch", "source"])
    ratios: dict[str, float] = Field(default_factory=lambda: {"train": 0.7, "calib": 0.15, "test": 0.15})
    seed: str = "20261215"
    min_per_stratum: int = Field(default=30, ge=1)


class SplitMoveIn(BaseModel):
    target: SplitType = "train"
    proof_no: str | None = None


class SplitFreezeIn(BaseModel):
    proof_no: str = Field(min_length=1)


class AnomalyRegionIn(BaseModel):
    region_id: str | None = None
    region_type: RegionType
    score: float = Field(ge=0, le=1)
    area_ratio: float | None = Field(default=None, ge=0, le=1)
    x: int | None = Field(default=None, ge=0)
    y: int | None = Field(default=None, ge=0)
    w: int | None = Field(default=None, ge=0)
    h: int | None = Field(default=None, ge=0)
    description: str | None = None
    confidence_level: Confidence | None = None
    mask_uri: str | None = None
    coords: dict[str, Any] | None = None


class AnomalyCreateIn(BaseModel):
    sample_key: str = Field(min_length=1)
    assay_id: str | None = None
    regions: list[AnomalyRegionIn] = Field(min_length=1)


class AnomalyReviewIn(BaseModel):
    note: str = Field(min_length=1)
    decision: Literal["confirm", "reject", "uncertain"] = "confirm"


class ConsistencyItemIn(BaseModel):
    item: str = Field(min_length=1)
    declared: str | None = None
    observed: str | None = None
    verdict: Literal["consistent", "partial", "inconsistent", "insufficient"] = "insufficient"
    note: str | None = None


class ConsistencyCreateIn(BaseModel):
    dataset_id: str | None = None
    generation_ref: str | None = None
    declaration: dict[str, Any] = Field(default_factory=dict)
    run_log: dict[str, Any] = Field(default_factory=dict)
    evidence: dict[str, Any] = Field(default_factory=dict)
    items: list[ConsistencyItemIn] = Field(default_factory=list)
    verdict: Literal["consistent", "partial", "inconsistent", "insufficient"] = "insufficient"
    note: str | None = None


class TrainingJobIn(BaseModel):
    job_id: str | None = None
    job_type: Literal["train", "inference"] = "train"
    model_ref: str = Field(min_length=1)
    dataset_id: str | None = None
    gpu_count: int = Field(default=0, ge=0)
    metrics: dict[str, Any] = Field(default_factory=dict)


class TrainingArtifactIn(BaseModel):
    artifact_uri: str = Field(min_length=1)
    artifact_fingerprint: str = Field(min_length=1)
    metrics: dict[str, Any] = Field(default_factory=dict)


class RobustnessRowIn(BaseModel):
    perturbation: str = Field(min_length=1)
    strength: str | None = None
    auc: float | None = Field(default=None, ge=0, le=1)
    f1: float | None = Field(default=None, ge=0, le=1)
    accuracy: float | None = Field(default=None, ge=0, le=1)
    status: Literal["stable", "degraded", "severe", "uncovered"] = "stable"


class RobustnessCreateIn(BaseModel):
    report_id: str | None = None
    model_ref: str = Field(min_length=1)
    test_split_id: str = Field(min_length=1)
    rows: list[RobustnessRowIn] = Field(min_length=1)
    coverage: dict[str, Any] = Field(default_factory=dict)
    conclusion: str | None = None
