"""数据快照请求模型（二期设计 §4.1）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class SnapshotUploadIn(BaseModel):
    dataset_id: str = Field(min_length=1)
    modality: Literal["text", "image", "tabular", "mixed"]
    records: list[dict[str, Any]] = Field(min_length=1)
    schema_: list[dict[str, Any]] | None = Field(default=None, alias="schema")
    metadata: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class SnapshotSyncIn(SnapshotUploadIn):
    """数据集成平台推送（服务通道）：字段同上传，另带来源标识。"""

    source: str = ""
