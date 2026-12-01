"""AI 可用性模块请求模型（pydantic v2）。"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

DEPENDENCY_KINDS = ("template_validation", "contamination_check", "annotation_audit", "modality_alignment")
FINGERPRINT_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")


class DependencyCreate(BaseModel):
    dataset_id: str
    dataset_fingerprint: str
    kind: str
    source_system: str
    source_version: str
    external_ref: str
    payload: dict[str, Any] = Field(default_factory=dict)
    evidence_uri: str | None = None

    @field_validator("dataset_fingerprint")
    @classmethod
    def _check_fingerprint(cls, v: str) -> str:
        if not FINGERPRINT_PATTERN.match(v):
            raise ValueError("dataset_fingerprint 须为 sha256:<64位十六进制>")
        return v


class ScoreCreate(BaseModel):
    dataset_id: str
