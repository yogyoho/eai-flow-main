"""P-21 插件管理请求体模型（Pydantic v2）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

PluginKind = Literal["parser", "validator", "detector", "adapter"]
GeneratedBy = Literal["human", "llm"]
CaseResult = Literal["pass", "fail"]


class SandboxIn(BaseModel):
    network: bool = False
    filesystem: str = "readonly:/work"
    cpu: float = 2
    memory_gb: float = 2
    timeout_seconds: int = 60


class PluginIn(BaseModel):
    """注册插件：只登记 manifest/代码包地址，平台不执行代码。"""

    plugin_id: str = Field(min_length=1, description="如 plugin-xrd-parser")
    version: str = Field(min_length=1, description="语义版本，不可覆盖")
    name: str = Field(min_length=1)
    kind: PluginKind
    generated_by: GeneratedBy = "human"
    author: str | None = None
    description: str | None = None
    manifest: dict[str, Any] = Field(min_length=1, description="须含 entrypoint")
    code_uri: str | None = None
    code_digest: str | None = Field(default=None, description="sha256:<64 hex>")
    signature: str | None = None
    sandbox: SandboxIn = Field(default_factory=SandboxIn)


class SubmitIn(BaseModel):
    note: str | None = None


class PluginReviewIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, description="驳回时必填")


class RegressionCaseIn(BaseModel):
    case: str = Field(min_length=1)
    input: str | None = None
    expected: str | None = None
    actual: str | None = None
    result: CaseResult = "fail"


class RegressionIn(BaseModel):
    """回传回归结果；passed_rate 由服务端计算，不允许客户端传入。"""

    suite_id: str = Field(min_length=1)
    total: int = Field(ge=1)
    passed: int = Field(ge=0)
    failed: int | None = Field(default=None, ge=0, description="缺省 = total - passed")
    duration_seconds: float | None = Field(default=None, ge=0)
    detail: list[RegressionCaseIn] = Field(default_factory=list)


class RetireIn(BaseModel):
    reason: str = Field(min_length=1)
