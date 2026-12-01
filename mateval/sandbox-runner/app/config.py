"""执行器配置（env 前缀 MATEVAL_SANDBOX_）。

fail-closed 口径：
- `internal_token` 为空时服务拒绝一切业务请求（除非 `allow_unauth=1`，仅本机调试）；
- `allowed_images` 为空时不允许跑任何镜像——白名单是边界，不是可选项。
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MATEVAL_SANDBOX_", extra="ignore")

    # 控制面
    docker_socket: str = "/var/run/docker.sock"
    internal_token: str = ""
    allow_unauth: bool = False

    # 沙箱边界
    allowed_images: str = ""
    network_mode: str = "none"
    default_memory_mb: int = 2048
    default_cpus: float = 2.0
    default_pids_limit: int = 256
    work_dir: str = "/work"
    max_timeout_seconds: int = 7200
    max_concurrency: int = 4
    queue_timeout_seconds: int = 60

    # 回传裁剪
    max_output_chars: int = 20000
    max_result_bytes: int = 2 * 1024 * 1024
    max_script_bytes: int = 1024 * 1024

    log_level: str = Field(default="INFO", validation_alias="MATEVAL_SANDBOX_LOG_LEVEL")

    def image_allowlist(self) -> list[str]:
        return [item.strip() for item in self.allowed_images.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
