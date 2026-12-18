"""复现模块请求模型（pydantic v2）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SnapshotElement(BaseModel):
    present: bool = False
    uri: str | None = None
    fingerprint: str | None = None
    note: str | None = None
    value: str | None = None


class SnapshotCreate(BaseModel):
    dataset_id: str
    template_ref: Literal["general@1.0", "vasp@2.1", "qe@1.4"] = "general@1.0"
    elements: dict[str, SnapshotElement] = Field(
        min_length=1, description="要素登记，键见 EIGHT_ELEMENTS + SNAPSHOT_METADATA + TEMPLATE_REQUIRED"
    )
    image_ref: str | None = None
    script_uri: str | None = None
    random_seed: str | None = None
    env_uri: str | None = None


class ReproTaskCreate(BaseModel):
    snapshot_id: str
    tolerance_profile_id: str
    tolerance_profile_version: str
    executor: Literal["sandbox", "node", "offline"]
    node_id: str | None = None
    sample_ratio: float = Field(default=0.2, ge=0.05, le=1)
    timeout_minutes: int = Field(default=120, gt=0)
    eval_task_id: str | None = None


class DeviationItem(BaseModel):
    record_fingerprint: str
    metric: str
    original_value: float | None = None
    reproduced_value: float | None = None
    tolerance: float | None = None
    within_tolerance: bool | None = None


class ReproTaskReport(BaseModel):
    """执行器回传（服务/节点通道）。deviations 非空 → 成功回传；否则按失败归因处理。

    actual_* 为实际环境画像（REP-01 强校验）：沙箱路径由执行器回执的镜像 digest 回填，
    节点路径由节点采集回传；缺省 NULL，算子按"不可比"如实降级。
    """

    success: bool | None = None
    success_rate: float | None = Field(default=None, ge=0, le=1)
    deviations: list[DeviationItem] = Field(default_factory=list)
    failure_taxonomy: list[str] = Field(default_factory=list)
    result_uri: str | None = None
    result_fingerprint: str | None = None
    actual_image_ref: str | None = Field(default=None, max_length=300)
    actual_env_fingerprint: str | None = Field(default=None, max_length=200)
    failure_reason: str | None = None


class ReproTaskHeartbeat(BaseModel):
    """执行器心跳（服务/节点通道，§9.3）：只推进进度与心跳时间；终态幂等返回当前结果。"""

    progress: float | None = Field(default=None, ge=0, le=100)
    executor_ref: str | None = Field(default=None, max_length=200)
    message: str | None = Field(default=None, max_length=500)
