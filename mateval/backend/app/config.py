"""MatEval 后端配置（env 前缀 MATEVAL_；与平台共享的变量保持平台原名）。

环境变量清单见详细设计附录 C。要点：
- 会话验签密钥：MATEVAL_JWT_SECRET → 回退网关同名 AUTH_JWT_SECRET（与 OntoStudio 同约定），
  未配置或不足 32 字节时鉴权层返回 503（fail-closed）。
- 委托鉴权地址：EAI_BASE_URL（容器内默认 http://gateway:8001）。
- 数据库：MATEVAL_DATABASE_URL，compose 指向 business-db 上的 mateval 库；
  测试用 sqlite+aiosqlite。
"""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MATEVAL_", env_file=".env", extra="ignore")

    # ── 应用 ──
    app_name: str = "MatEval 可信评价"
    docs_enabled: bool = False
    log_level: str = "INFO"

    # ── 数据库 ──
    database_url: str = "sqlite+aiosqlite:///./mateval.db"
    auto_create_schema: bool = True
    db_connect_timeout: int = 5

    # ── 认证（与网关同源） ──
    jwt_secret: str = Field(default="", validation_alias="MATEVAL_JWT_SECRET")
    jwt_algorithm: str = Field(default="HS256", validation_alias="JWT_ALGORITHM")
    access_token_cookie: str = Field(default="access_token", validation_alias="ACCESS_TOKEN_COOKIE")
    eai_base_url: str = Field(default="http://gateway:8001", validation_alias="EAI_BASE_URL")
    eai_timeout_seconds: float = Field(default=4.0, validation_alias="EAI_TIMEOUT_SECONDS")
    permission_cache_ttl_seconds: int = Field(default=60, validation_alias="PERMISSION_CACHE_TTL_SECONDS")
    internal_token: str = Field(default="", validation_alias="MATEVAL_INTERNAL_TOKEN")
    csrf_enforce: bool = True

    # ── Temporal ──
    temporal_enabled: bool = False
    temporal_url: str = Field(default="temporal:7233", validation_alias="TEMPORAL_URL")
    temporal_namespace: str = Field(default="default", validation_alias="TEMPORAL_NAMESPACE")
    temporal_task_queue: str = Field(default="mateval-orchestration", validation_alias="MATEVAL_TEMPORAL_TASK_QUEUE")
    worker_queues: str = Field(
        default="mateval-orchestration,mateval-calc,mateval-gpu,mateval-repro,mateval-ops",
        validation_alias="MATEVAL_WORKER_QUEUES",
    )

    # ── 评价引擎默认 ──
    dispute_flow_mode: str = "builtin"  # builtin | workflow
    repro_allow_local: bool = False
    evidence_dir: str = "./data/evidence"
    # P-01：新注册数据集是否强制六要素；测试/历史兼容可设 0。
    require_six_elements: bool = Field(default=True, validation_alias="MATEVAL_REQUIRE_SIX_ELEMENTS")

    # ── 对象存储（一期本地卷；s3 为二期） ──
    object_store_type: str = "local"  # local | s3
    data_dir: str = "./data"
    presign_ttl_seconds: int = 900

    # ── 二期：执行面（§3） ──
    provisioner_url: str = Field(default="", validation_alias="PROVISIONER_URL")
    provisioner_api_key: str = Field(default="", validation_alias="PROVISIONER_API_KEY")
    # MateVal 自有沙箱执行器（mateval/sandbox-runner）。配置 URL 后 sandbox 优先走它，
    # 不再依赖平台供给器；令牌须与执行器的 MATEVAL_SANDBOX_INTERNAL_TOKEN 一致。
    # image 是部署侧钉死的复算镜像（快照 image_ref 存 digest 时用作兜底）。
    repro_runner_url: str = Field(default="", validation_alias="MATEVAL_REPRO_RUNNER_URL")
    repro_runner_token: str = Field(default="", validation_alias="MATEVAL_REPRO_RUNNER_TOKEN")
    repro_runner_image: str = Field(default="", validation_alias="MATEVAL_REPRO_RUNNER_IMAGE")
    node_lease_seconds: int = Field(default=120, validation_alias="MATEVAL_NODE_LEASE_SECONDS")
    node_online_seconds: int = Field(default=90, validation_alias="MATEVAL_NODE_ONLINE_SECONDS")
    node_lease_renewals: int = Field(default=2, validation_alias="MATEVAL_NODE_LEASE_RENEWALS")
    data_snapshot_max_bytes: int = Field(default=52428800, validation_alias="MATEVAL_DATA_SNAPSHOT_MAX_BYTES")
    data_snapshot_max_records: int = Field(default=5000, validation_alias="MATEVAL_DATA_SNAPSHOT_MAX_RECORDS")

    # ── 外部能力（可选；不可用即降级） ──
    ragflow_base_url: str = Field(default="", validation_alias="RAGFLOW_BASE_URL")
    ragflow_api_key: str = Field(default="", validation_alias="RAGFLOW_API_KEY")
    ragflow_dataset_id: str = Field(default="", validation_alias="MATEVAL_RAGFLOW_DATASET_ID")
    llm_mode: str = "direct"  # gateway | direct
    llm_base_url: str = Field(default="", validation_alias="MATEVAL_LLM_BASE_URL")
    llm_api_key: str = Field(default="", validation_alias="MATEVAL_LLM_API_KEY")
    llm_model: str = Field(default="", validation_alias="MATEVAL_LLM_MODEL")
    deerflow_internal_token: str = Field(default="", validation_alias="DEER_FLOW_INTERNAL_AUTH_TOKEN")
    workflow_base_url: str = Field(
        default="http://workflow-backend:8020/api/workflow", validation_alias="WORKFLOW_BASE_URL"
    )
    workflow_internal_token: str = Field(default="", validation_alias="WORKFLOW_INTERNAL_TOKEN")
    ontostudio_base_url: str = Field(default="", validation_alias="ONTOSTUDIO_BASE_URL")
    ontostudio_internal_token: str = Field(default="", validation_alias="ONTOSTUDIO_INTERNAL_AUTH_TOKEN")
    # 本体适配（详细设计 §10.4）：未配 ONTOSTUDIO_BASE_URL 即整体停用，单位归一退回本地别名表
    ontology_enabled: bool = Field(default=True, validation_alias="MATEVAL_ONTOLOGY_ENABLED")
    ontology_timeout_seconds: float = Field(default=3.0, validation_alias="MATEVAL_ONTOLOGY_TIMEOUT")
    ontology_cache_ttl_seconds: int = Field(default=300, validation_alias="MATEVAL_ONTOLOGY_CACHE_TTL")
    ocr_base_url: str = Field(default="http://eai-flow-ocr:8010", validation_alias="OCR_BASE_URL")
    signing_key_file: str = Field(default="", validation_alias="MATEVAL_SIGNING_KEY_FILE")
    credential_pubkey_file: str = Field(default="", validation_alias="MATEVAL_CREDENTIAL_PUBKEY_FILE")
    # 国密双算法（§7.1）：alg 缺省 ed25519；选 sm2 时用 hex 私钥/公钥（gmssl，纯 Python）
    signing_alg: str = Field(default="ed25519", validation_alias="MATEVAL_SIGNING_ALG")
    signing_sm2_private_key: str = Field(default="", validation_alias="MATEVAL_SIGNING_SM2_PRIVATE_KEY")
    signing_sm2_public_key: str = Field(default="", validation_alias="MATEVAL_SIGNING_SM2_PUBLIC_KEY")
    credential_sm2_pubkey: str = Field(default="", validation_alias="MATEVAL_CREDENTIAL_SM2_PUBKEY")

    # ── 二期：外部锚定（§5.2） ──
    external_anchor_mode: str = Field(default="none", validation_alias="MATEVAL_EXTERNAL_ANCHOR_MODE")
    external_anchor_url: str = Field(default="", validation_alias="MATEVAL_EXTERNAL_ANCHOR_URL")
    external_anchor_token: str = Field(default="", validation_alias="MATEVAL_EXTERNAL_ANCHOR_TOKEN")
    external_anchor_timeout: float = Field(default=10.0, validation_alias="MATEVAL_EXTERNAL_ANCHOR_TIMEOUT")

    @property
    def effective_jwt_secret(self) -> str:
        """MATEVAL_JWT_SECRET → 网关同名 AUTH_JWT_SECRET；两者皆空返回空串（鉴权层 503）。"""
        return self.jwt_secret or os.environ.get("AUTH_JWT_SECRET", "")


@lru_cache
def get_settings() -> Settings:
    return Settings()
