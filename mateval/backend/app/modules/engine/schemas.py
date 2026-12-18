"""评价引擎的请求模型与出参序列化。

请求用 pydantic 模型（校验保持宽松，业务约束在 service 层给出统一错误信封）；
出参一律是可 JSON 化的 dict（ok/paged 信封负责包装），Numeric 转 float、
datetime 转 RFC3339 字符串。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EvalTaskCreate(BaseModel):
    """POST /tasks 请求体。"""

    dataset_id: str
    scope: list[str] = Field(default_factory=lambda: ["TRU", "GEN", "REL", "REP", "AIU"])
    trigger_type: str = "manual"
    weight_profile_id: str | None = None
    weight_profile_version: str | None = None
    dict_ver: str | None = None
    sampling_plan_id: str | None = None
    sampling_plan_version: str | None = None
    priority: str = "normal"
    callback_url: str | None = None
    idempotency_key: str | None = None


class RecomputeCreate(BaseModel):
    """POST /reports/{id}/recompute 请求体：缺省 indicators = 全量复算。"""

    indicators: list[str] | None = None
    reason: str | None = None


class SampleRecomputeCreate(BaseModel):
    """POST /recompute/sample 请求体。"""

    ratio: float = 0.1


class TaskBatchCreate(BaseModel):
    """POST /tasks/batch：一次对多个数据集发起评价（数据集列表页多选）。"""

    dataset_ids: list[str] = Field(min_length=1, max_length=50)
    scope: list[str] = Field(default_factory=lambda: ["TRU", "GEN", "REL", "REP", "AIU"])
    trigger_type: str = "manual"
    priority: str = "normal"
    weight_profile_id: str | None = None
    weight_profile_version: str | None = None


class RecordResultItemIn(BaseModel):
    """记录级结果单行；A/B 口径字段由服务端派生。"""

    model_config = ConfigDict(extra="forbid")

    record_key: str = Field(min_length=1)
    field_path: str = ""
    observed: dict[str, Any] | None = None
    expected: dict[str, Any] | None = None
    score: float | None = Field(default=None, ge=0, le=1)
    verdict: Literal["pass", "abnormal", "key_missing", "insufficient"]
    rule_id: str | None = None
    rule_version: str | None = None
    evidence_uri: str | None = None
    evidence_fingerprint: str | None = None


class RecordResultBatchIn(BaseModel):
    """POST /eval/tasks/{task_id}/records：批量写入记录级结果。"""

    model_config = ConfigDict(extra="forbid")

    indicator_id: str = Field(min_length=1)
    indicator_version: str = Field(min_length=1)
    source: Literal["pipeline", "manual"] = "pipeline"
    records: list[RecordResultItemIn] = Field(min_length=1, max_length=10000)


class ReportVerdictsIn(BaseModel):
    """POST /reports/{id}/verdicts：报告双层判定与 PATCH P0 字段（只写新增列）。"""

    model_config = ConfigDict(extra="forbid")

    file_integrity: Literal["pass", "fail", "na"] | None = None
    integrity_verdict: Literal["pass", "fail", "na"] | None = None
    authenticity_verdict: Literal["pass", "fail", "na"] | None = None
    evidence_sufficiency: Literal["full", "partial", "lacking", "na"] | None = None
    content_consistency: Literal["consistent", "partial", "inconsistent", "na"] | None = None
    applicability: dict[str, Any] | None = None
    clause_refs: list[str] | None = None
    feature_contribution: dict[str, Any] | None = None
    llm_report_uri: str | None = None

    @field_validator("clause_refs")
    @classmethod
    def _dedupe_clauses(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return list(dict.fromkeys(v.strip() for v in value if v and v.strip()))


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (Decimal, int, float)) else None


def task_to_dict(task: Any) -> dict:
    return {
        "task_id": task.task_id,
        "dataset_id": task.dataset_id,
        "dataset_fingerprint": task.dataset_fingerprint,
        "scope": task.scope,
        "targeted_indicators": task.targeted_indicators,
        "carried_from_task_id": task.carried_from_task_id,
        "trigger_type": task.trigger_type,
        "weight_profile_id": task.weight_profile_id,
        "weight_profile_version": task.weight_profile_version,
        "dict_ver": task.dict_ver,
        "sampling_plan_id": task.sampling_plan_id,
        "sampling_plan_version": task.sampling_plan_version,
        "priority": task.priority,
        "status": task.status,
        "stage": task.stage,
        "progress": _num(task.progress),
        "gate_hits": task.gate_hits or [],
        "callback_url": task.callback_url,
        "requested_by": str(task.requested_by) if task.requested_by else None,
        "error_code": task.error_code,
        "error_message": task.error_message,
        "created_at": _iso(task.created_at),
        "started_at": _iso(task.started_at),
        "finished_at": _iso(task.finished_at),
    }


def stage_to_dict(stage: Any) -> dict:
    duration = None
    if stage.started_at and stage.finished_at:
        duration = round((stage.finished_at - stage.started_at).total_seconds(), 1)
    detail = stage.detail or {}
    return {
        "task_id": stage.task_id,
        "stage": stage.stage,
        "status": stage.status,
        "started_at": _iso(stage.started_at),
        "finished_at": _iso(stage.finished_at),
        "duration_seconds": duration,
        "note": detail.get("note") if isinstance(detail, dict) else None,
        "error_code": stage.error_code,
        "detail": detail,
    }


def result_to_dict(result: Any) -> dict:
    return {
        "result_id": int(result.result_id),
        "task_id": result.task_id,
        "dataset_id": result.dataset_id,
        "indicator_id": result.indicator_id,
        "indicator_version": result.indicator_version,
        "operator_id": result.operator_id,
        "operator_version": result.operator_version,
        "score": _num(result.score),
        "verdict": result.verdict,
        "na_flag": bool(result.na_flag),
        "na_reason": result.na_reason,
        "raw_value": result.raw_value or {},
        "inputs": result.inputs or {},
        "input_fingerprint": result.input_fingerprint,
        "rule_hits": result.rule_hits or [],
        "evidence_uri": result.evidence_uri,
        "evidence_fingerprint": result.evidence_fingerprint,
        "chain_complete": bool(result.chain_complete),
        "carried_from_result_id": int(result.carried_from_result_id) if result.carried_from_result_id else None,
        "audit_required": bool(result.audit_required),
        "duration_ms": result.duration_ms,
        "computed_at": _iso(result.computed_at),
    }


def report_to_dict(report: Any) -> dict:
    return {
        "report_id": report.report_id,
        "version": report.report_id.split("@v")[-1] if "@v" in report.report_id else None,
        "task_id": report.task_id,
        "dataset_id": report.dataset_id,
        "dataset_fingerprint": report.dataset_fingerprint,
        "dict_ver": report.dict_ver,
        "weight_profile_id": report.weight_profile_id,
        "weight_profile_version": report.weight_profile_version,
        "operator_set_hash": report.operator_set_hash,
        "total_score": _num(report.total_score),
        "confidence": _num(report.confidence),
        "coverage": _num(report.coverage),
        "grade": report.grade,
        "limited": bool(report.limited),
        "key_downgrade": bool(getattr(report, "key_downgrade", False)),
        "doc_score": _num(report.doc_score),
        "doc_threshold": 0.6,
        "sampling_plan_id": report.sampling_plan_id,
        "sampling_plan_version": report.sampling_plan_version,
        "sampling_run_id": report.sampling_run_id,
        "sample_size": report.sample_size,
        "sampling_coverage": report.sampling_coverage,
        "dim_scores": report.dim_scores or {},
        "gate_hits": report.gate_hits or [],
        "blocked": bool(report.blocked),
        "evidence_complete": bool(report.evidence_complete),
        "improvement_plan": report.improvement_plan or [],
        "explanation": report.explanation,
        "explanation_confirmed_by": str(report.explanation_confirmed_by) if report.explanation_confirmed_by else None,
        "review_override_note": report.review_override_note,
        "evidence_bundle_uri": report.evidence_bundle_uri,
        "report_file_uri": report.report_file_uri,
        "report_hash": report.report_hash,
        "status": report.status,
        "signed_by": str(report.signed_by) if report.signed_by else None,
        "signed_by_name": report.signed_by_name,
        "published_at": _iso(report.published_at),
        "superseded_by": report.superseded_by,
        "proof_seq": int(report.proof_seq) if report.proof_seq else None,
        "created_at": _iso(report.created_at),
        # PATCH P0：双层判定与条款/特征贡献（历史报告为 NULL）
        "file_integrity": report.file_integrity,
        "integrity_verdict": report.integrity_verdict,
        "authenticity_verdict": report.authenticity_verdict,
        "evidence_sufficiency": report.evidence_sufficiency,
        "content_consistency": report.content_consistency,
        "applicability": report.applicability,
        "clause_refs": report.clause_refs,
        "feature_contribution": report.feature_contribution,
        "llm_report_uri": report.llm_report_uri,
    }
