"""执行器请求模型。

一次调用 = 一个 run，参数刻意收得很窄：镜像、脚本、任务包、超时、资源上限。
没有「再执行一条命令」的入口，所以这个服务不能被当成远程 shell 复用。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RunLimits(BaseModel):
    memory_mb: int | None = Field(default=None, ge=64, le=65536)
    cpus: float | None = Field(default=None, gt=0, le=64)
    pids_limit: int | None = Field(default=None, ge=16, le=8192)


class RunRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=200, description="幂等键，重复提交返回首次结果")
    image: str = Field(min_length=1, max_length=300, description="必须命中白名单")
    script: str = Field(min_length=1, description="复现脚本源码（落成 /work/run.py）")
    package: dict[str, Any] = Field(default_factory=dict, description="任务包（落成 /work/task.json）")
    timeout_seconds: int = Field(default=1800, ge=1, description="超过即 SIGKILL，按 timeout 回传")
    limits: RunLimits | None = None
