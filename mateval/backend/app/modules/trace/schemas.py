"""trace 模块请求模型（取值与数据库 CHECK 逐字相同，见 DDL §9 枚举字典）。"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# 与 DDL CHECK 逐字相同：^sha256:[0-9a-f]{64}$
FINGERPRINT_PATTERN = r"^sha256:[0-9a-f]{64}$"

Fingerprint = Annotated[str, StringConstraints(pattern=FINGERPRINT_PATTERN)]

EVENT_TYPES = (
    "collect",
    "extract",
    "clean",
    "crop",
    "denoise",
    "parse",
    "transform",
    "annotate",
    "evaluate",
    "authorize",
    "publish",
)
EVENT_SOURCES = ("pipeline", "agent", "manual")
DATA_CLASSES = ("public", "internal", "high_value")
DATASET_STATUSES = ("active", "frozen", "retired")
CRED_SUBJECTS = ("dataset", "node", "org", "instrument", "literature")
CRED_TYPES = ("org_qualification", "instrument_calibration", "literature_doi", "node_signature")


class DatasetRegisterIn(BaseModel):
    """POST /trace/datasets：注册数据集（建 dataset + v1 版本）。"""

    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    title: str | None = None
    template_ref: str | None = None
    mapping_ref: str | None = None
    data_class: Literal["public", "internal", "high_value"] = "internal"
    license: str | None = None
    fingerprint: Fingerprint
    hash_algo: Literal["sha256", "sha3_256", "sm3"] | None = None
    record_count: int | None = Field(default=None, ge=0)
    size_bytes: int | None = Field(default=None, ge=0)
    snapshot_uri: str | None = None
    change_note: str | None = None
    external_ref: str | None = None
    source_system: str | None = None
    source_subject: str | None = None
    sample_object: str | None = None
    instrument_software: str | None = None
    generation_conditions: str | None = None
    raw_record_ref: str | None = None
    processing_version: str | None = None


class DatasetVersionIn(BaseModel):
    """POST /trace/datasets/{id}/versions：指纹变化即新版本。"""

    model_config = ConfigDict(extra="forbid")

    fingerprint: str = Fingerprint
    hash_algo: Literal["sha256", "sha3_256", "sm3"] | None = None
    parent_version_no: int | None = Field(default=None, ge=1)
    change_summary: str | None = Field(default=None, min_length=10)
    change_type: Literal["append", "correct", "reprocess", "retract"] | None = None
    dispute_id: str | None = None
    proof_id: str | None = None
    record_count: int | None = Field(default=None, ge=0)
    size_bytes: int | None = Field(default=None, ge=0)
    snapshot_uri: str | None = None
    change_note: str | None = None


class LineageEventIn(BaseModel):
    """POST /trace/lineage/events 的单条事件（批量路径逐行校验，坏行单独拒绝）。"""

    model_config = ConfigDict(extra="forbid")

    edge_id: str = Field(min_length=1)
    dataset_id: str = Field(min_length=1)
    event_type: Literal[
        "collect",
        "extract",
        "clean",
        "crop",
        "denoise",
        "parse",
        "transform",
        "annotate",
        "evaluate",
        "authorize",
        "publish",
    ]
    sub_type: str | None = None
    from_ref: str = Field(min_length=1)
    to_ref: str = Field(min_length=1)
    operator: str = Field(min_length=1)
    operator_version: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    actor_user_id: str | None = None
    source: Literal["pipeline", "agent", "manual"] = "pipeline"
    input_fingerprint: Fingerprint
    output_fingerprint: Fingerprint
    params_uri: str | None = None
    proof_uri: str | None = None
    payload_hash: Fingerprint | None = None  # 缺省由服务端按规范化载荷计算
    occurred_at: datetime | None = None


class VoidEdgeIn(BaseModel):
    """POST /trace/lineage/edges/{edge_id}/void：补偿作废，只打标不删除。"""

    model_config = ConfigDict(extra="forbid")

    void_reason: str = Field(min_length=1, description="作废理由（必填）")


class CredentialRevokeIn(BaseModel):
    """POST /trace/credentials/{id}/revoke。"""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, description="吊销理由（必填）")


class CredentialIn(BaseModel):
    """POST /trace/credentials：登记来源凭证。"""

    model_config = ConfigDict(extra="forbid")

    subject_type: Literal["dataset", "node", "org", "instrument", "literature"]
    subject_id: str = Field(min_length=1)
    type: Literal["org_qualification", "instrument_calibration", "literature_doi", "node_signature"]
    payload_uri: str | None = None
    payload_fingerprint: Fingerprint | None = None
    payload_b64: str | None = None  # 直接上传的载荷（base64）：入对象存储并计算指纹
    issuer_signature: str | None = None
    issued_by: str | None = None  # 缺省取当前用户
    issued_at: datetime
    expires_at: datetime | None = None


class ProofVerifyIn(BaseModel):
    """POST /trace/proofs/verify：生成存证证据包。"""

    model_config = ConfigDict(extra="forbid")

    target_type: str = Field(min_length=1)
    target_id: str = Field(min_length=1)


class AnchorCreateIn(BaseModel):
    """POST /trace/anchors：运维为链区间创建锚定批次。"""

    model_config = ConfigDict(extra="forbid")

    from_seq: int | None = Field(default=None, ge=1)
    to_seq: int | None = Field(default=None, ge=1)
    anchor_type: Literal["internal", "external"] = "internal"
    external_ref: str | None = Field(default=None, max_length=200)


class CredentialBatchVerifyIn(BaseModel):
    """POST /trace/credentials/batch-verify：批量验签。"""

    model_config = ConfigDict(extra="forbid")

    cred_ids: list[str] = Field(min_length=1, max_length=200)
