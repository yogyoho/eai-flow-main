"""lineage 模块请求模型（PATCH-V0.1 §4/§7）。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MERKLE_ROOT_PATTERN = r"^sha256:[0-9a-f]{64}$"


class ProofCreateIn(BaseModel):
    """POST /api/v1/lineage/proofs —— 登记结构化数据级存证。"""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(min_length=1)
    dataset_version_no: int | None = Field(default=None, ge=1)
    merkle_root: str = Field(pattern=MERKLE_ROOT_PATTERN)
    leaf_count: int = Field(ge=1)
    leaf_hashes: list[str] | None = None
    leaf_hashes_uri: str | None = None
    proof_path: dict = Field(default_factory=dict)
    signature: str = Field(min_length=1)
    signer_id: str = Field(min_length=1)
    tsa_receipt: dict | None = None
    notarized_by: str = Field(min_length=1)
    notarized_at: datetime


class ProofVerifyIn(BaseModel):
    """POST /api/v1/lineage/proofs/{id}/verify：可空请求体。"""

    model_config = ConfigDict(extra="forbid")

    expected_root: str | None = Field(default=None, pattern=MERKLE_ROOT_PATTERN)
    dataset_version_no: int | None = Field(default=None, ge=1)


class CrossCheckIn(BaseModel):
    """POST /api/v1/lineage/cross-checks —— 三类证据交叉核验。"""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(min_length=1)
    record_key: str | None = None
    evidence_kind: Literal["exp_record", "calc_log", "literature"]
    evidence_ref: str = Field(min_length=1)
    compared_field: str | None = None
    observed: dict
    expected: dict
    tolerance_profile_ver: str = Field(min_length=1)
    mismatch_detail: dict | None = None
    rag_hits: list | None = None
    verdict: Literal["consistent", "partial", "inconsistent", "insufficient"]
    evidence_uri: str = Field(min_length=1)
    checked_by: str = Field(min_length=1)
    occurred_at: datetime | None = None

    @field_validator("tolerance_profile_ver")
    @classmethod
    def _no_latest(cls, value: str) -> str:
        if value.strip().lower() == "latest":
            raise ValueError("tolerance_profile_ver 禁止取 latest")
        return value
