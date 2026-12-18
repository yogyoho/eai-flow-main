"""P-26 重跑稳定性请求模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class RerunIn(BaseModel):
    """登记一次重跑；等级由服务端按分数计算，客户端不得指定。"""

    assess_id: str = Field(min_length=1)
    run_no: int = Field(ge=1)
    value_score: float = Field(ge=0, le=99.9999)
    outlier: bool = False
    excluded_reason: str | None = None
