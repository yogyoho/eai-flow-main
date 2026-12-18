"""运营后台请求模型（详细设计 §7.8 / §9.3）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

DEFAULT_SCOPE = ["TRU", "GEN", "REL", "REP", "AIU"]


class DisputeCreate(BaseModel):
    """申诉受理：对报告整体或单个指标提出申诉。"""

    report_id: str
    scope: Literal["report", "indicator"] = "report"
    indicator_id: str | None = None
    reason: str = Field(min_length=1)
    requested_action: Literal["recompute", "rule_review", "withdraw"]
    evidence_uris: list[str] = Field(default_factory=list)


class EvidenceReviewIn(BaseModel):
    """证据复核：复核人意见 + 结论 pill（成立 / 不成立）。"""

    conclusion: Literal["upheld", "rejected"]
    opinion: str = Field(min_length=1)


class ArbitrateIn(BaseModel):
    """仲裁结论：成立时必须给出定向复评指标范围。"""

    upheld: bool
    recompute_indicators: list[str] = Field(default_factory=list)
    note: str = ""


class ReviewTaskCreate(BaseModel):
    """人工复核任务（mateval:review 或系统）。"""

    kind: Literal["eval_sample", "gate_hit", "low_confidence", "gen_assay", "publish_approval", "recompute_check"]
    target_type: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    task_id: str | None = None
    title: str = Field(min_length=1)
    assignee_id: str | None = None
    assignee_role: str | None = None
    sla_hours: int = Field(default=120, ge=1, le=24 * 30)


class ReviewDecisionIn(BaseModel):
    """复核结论；overrides（改分）非空时 note 必填——呼应报告改分留痕。"""

    action: Literal["approve", "reject", "override"]
    note: str = ""
    overrides: dict[str, float] = Field(default_factory=dict)


class NodeCreate(BaseModel):
    """节点注册：返回初始节点令牌明文一次，库内只存哈希；租户与数据域接入登记时确定。"""

    node_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    kind: Literal["center", "node"] = "node"
    domains: list[str] = Field(default_factory=list)
    owner_dept_id: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    agent_base_url: str | None = None
    tenant_id: str | None = None
    data_domain_refs: list[str] = Field(default_factory=list)
    isolation_rules: dict[str, Any] = Field(default_factory=dict)


class NodeIsolationIn(BaseModel):
    """P-30 节点隔离规则：只展示与审计，不改变现有行级安全执行。"""

    tenant_id: str | None = None
    data_domain_refs: list[str] = Field(default_factory=list)
    isolation_rules: dict[str, Any] = Field(default_factory=dict)
    review: bool = False


class ReevalPolicyIn(BaseModel):
    """复评策略 upsert（唯一键 domain+grade；domain 为空 = 全部领域）。"""

    domain: str | None = None
    grade: Literal["A", "B", "C", "D"]
    interval_months: int = Field(ge=1, le=36)
    fingerprint_change_reval: bool = True
    reval_delay_hours: int = Field(default=24, ge=0)
    enabled: bool = True


class BatchScheduleIn(BaseModel):
    """批量评价排程；手动"立即运行"走 /run。"""

    name: str = Field(min_length=1)
    node_id: str | None = None
    filter: dict[str, Any] = Field(default_factory=dict)
    cron: str = Field(min_length=1)
    scope: list[str] = Field(default_factory=lambda: list(DEFAULT_SCOPE))
    enabled: bool = True


class BatchScheduleUpdate(BaseModel):
    name: str | None = None
    node_id: str | None = None
    filter: dict[str, Any] | None = None
    cron: str | None = None
    scope: list[str] | None = None
    enabled: bool | None = None


class ContributionRecomputeIn(BaseModel):
    """贡献计量重算：period = YYYY-MM。"""

    period: str = Field(min_length=7, max_length=7, pattern=r"^\d{4}-\d{2}$")


class NodeBatchEvalIn(BaseModel):
    """节点批量评价：按范围与过滤条件创建评价任务。"""

    scope: list[str] = Field(default_factory=lambda: list(DEFAULT_SCOPE))
    filter: dict[str, Any] = Field(default_factory=dict)


class ReviewBulkClaimIn(BaseModel):
    """批量认领复核任务。"""

    review_ids: list[str] = Field(min_length=1, max_length=200)


class ReviewAssignIn(BaseModel):
    """转派复核任务：assignee_id 或 assignee_role 至少填一个。"""

    assignee_id: str | None = None
    assignee_role: str | None = None


class AuditChainVerifyIn(BaseModel):
    """审计窗口链式摘要校验：带 expected_tip 时返回是否一致。"""

    occurred_from: datetime | None = None
    occurred_to: datetime | None = None
    expected_tip: str | None = None
