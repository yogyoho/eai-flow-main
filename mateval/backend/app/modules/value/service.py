"""价值评估服务（详细设计 §7.7，FR-VAL 系列）。

一期简化但诚实的七维实现：
- 复用度 / 需求热度：mev_usage_event 在 window_months 窗口内的计数（log1p 归一，基准
  USAGE_BASELINE 为一期常量，二期换对标快照的分位数）；
- 权益清晰度：数据集 license 有无 + 数据集凭证有效率（MevCredential，未吊销且未过期）；
- 覆盖度：质量报告 dim_scores 的 REL 与 AIU 均值；
- 稀缺性 / 赋能成效 / 经济参考值：一期无数据源 → 记 0.5 中性，attribution 标注。

价值分 = 100 × Σ(w·d) × q，q：A 1.0 / B 0.9 / C 0.75（D 0.5，评估前置只允许 A/B）。
窗口内无复用事件 → low_confidence=True（FR-VAL-07：返回低置信结果而不是 422）。
权重配置缺失 → 等权兜底并 low_confidence 标注（同时物化一条系统生成的缺省
value_weight 配置集以满足复合外键）。
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import dataset_scope
from app.common import audit
from app.common.errors import MODULE_VAL, biz, not_found
from app.common.outbox import enqueue as outbox_enqueue
from app.models.eval import MevEvalReport
from app.models.lineage import MevCredential, MevDataset, MevNodeRegistry
from app.models.meta import MevConfigProfile
from app.models.value import (
    MevEnablementFeedback,
    MevUsageEvent,
    MevValueAssessment,
    MevValueBenchmark,
    MevValueBenchmarkRun,
    MevValueContribution,
)
from app.modules.notify.service import emit as notify_emit

DISCLAIMER = "参考值，不作为唯一交易定价依据"
NEUTRAL_NOTE = "无数据源，默认中性"
DIMENSIONS = ("scarcity", "demand", "coverage", "reuse", "enablement", "rights", "economy")
# 配置侧历史键 → 计算侧维度键
_WEIGHT_ALIASES = {"rights": "rights_clarity", "economy": "econ_ref"}
DIMENSION_LABELS = {
    "scarcity": "稀缺性",
    "demand": "需求热度",
    "coverage": "覆盖度",
    "reuse": "复用度",
    "enablement": "赋能成效",
    "rights": "权益清晰度",
    "economy": "经济参考值",
}
GRADE_Q = {"A": 1.0, "B": 0.9, "C": 0.75, "D": 0.5}
USAGE_BASELINE = 50.0  # 归一化基准：log1p(count)/log1p(50)；二期由对标快照分位替换
NEUTRAL_DIM_SCORE = 0.5
LOW_CONFIDENCE_VALUE = 0.4
NORMAL_CONFIDENCE_VALUE = 0.8


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid(value: Any) -> uuid.UUID | None:
    if value in (None, ""):
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat(timespec="seconds") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def dump(obj: Any, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out = {attr.key: _jsonable(getattr(obj, attr.key)) for attr in sa.inspect(obj).mapper.column_attrs}
    if extra:
        out.update(extra)
    return out


SYSTEM_ACTOR = uuid.UUID(int=0)  # 服务通道无用户身份时 created_by 等 NOT NULL 列的系统占位


def _actor_uuid(ctx: RequestContext) -> uuid.UUID:
    return _uuid(ctx.user_id) or SYSTEM_ACTOR


async def scoped_node_ids(session: AsyncSession, request: Any, ctx: RequestContext) -> list[str] | None:
    """数据范围（公约）：None=不过滤；[]=全拒；否则节点白名单（"*dept*" 按部门映射解析）。"""
    raw = await dataset_scope(request, ctx)
    if raw is None or not raw:
        return raw
    if raw == ["*dept*"]:
        dept_ids: set[uuid.UUID] = set()
        for d in ctx.identity.get("dept_ids") or []:
            u = _uuid(d)
            if u:
                dept_ids.add(u)
        u = _uuid(ctx.identity.get("dept_id"))
        if u:
            dept_ids.add(u)
        if not dept_ids:
            return []
        rows = await session.execute(
            select(MevNodeRegistry.node_id).where(MevNodeRegistry.owner_dept_id.in_(sorted(dept_ids)))
        )
        return [r[0] for r in rows.all()]
    return raw


# ── 权重配置 ──


def _equal_weights() -> dict[str, float]:
    return {dim: round(1.0 / len(DIMENSIONS), 6) for dim in DIMENSIONS}


def _normalize_weights(raw: Any) -> dict[str, float] | None:
    """配置 payload → 归一化权重（和为 1）；缺维补 0；非法返回 None。

    配置侧历史键 `rights_clarity / econ_ref` 映射到计算侧 `rights / economy`，
    否则权益与经济两维会被静默置 0 并把其余维度重新归一。
    """
    if not isinstance(raw, dict):
        return None
    weights: dict[str, float] = {}
    for dim in DIMENSIONS:
        v = raw.get(dim)
        if v is None:
            alias = _WEIGHT_ALIASES.get(dim)
            if alias and alias in raw:
                v = raw[alias]
        if v is None:
            v = 0
        if isinstance(v, bool) or not isinstance(v, (int, float, str, Decimal)):
            return None
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        if not 0.0 <= f <= 1.0:
            return None
        weights[dim] = f
    total = sum(weights.values())
    if total <= 0:
        return None
    return {k: round(v / total, 6) for k, v in weights.items()}


async def _resolve_weight_profile(
    session: AsyncSession, ctx: RequestContext, scenario: str
) -> tuple[MevConfigProfile, dict[str, float], bool]:
    """该场景已发布 value_weight 配置；缺失时物化等权缺省配置（系统生成，已审批标记为系统行为）。"""
    row = (
        await session.execute(
            select(MevConfigProfile)
            .where(
                MevConfigProfile.profile_type == "value_weight",
                MevConfigProfile.scenario == scenario,
                MevConfigProfile.status == "published",
            )
            .order_by(MevConfigProfile.approved_at.desc(), MevConfigProfile.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is not None:
        weights = _normalize_weights(row.payload)
        if weights is None:
            raise biz(MODULE_VAL, 400, 1, "场景权重配置非法（payload 缺七维或数值越界）")
        return row, weights, False
    payload = _equal_weights()
    actor = _actor_uuid(ctx)
    profile = MevConfigProfile(
        profile_type="value_weight",
        profile_id=f"value_weight.{scenario}.default",
        version="v1",
        scenario=scenario,
        payload=payload,
        payload_hash="sha256:" + hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
        change_note="权重配置缺失，系统按等权生成缺省配置（评估标注 low_confidence）",
        status="published",
        created_by=actor,
        submitted_by=actor,
        submitted_at=_now(),
        approved_by=actor,
        approved_at=_now(),
    )
    session.add(profile)
    await session.flush()
    await audit.record(
        session,
        action="value.weight_profile.default",
        target_type="config_profile",
        target_id=profile.profile_id,
        detail={"scenario": scenario, "payload": payload},
    )
    return profile, payload, True


# ── 维度计算 ──


def _log_norm(count: int) -> float:
    """log1p 归一：count=0 → 0；count≥USAGE_BASELINE 视为满。"""
    if count <= 0:
        return 0.0
    return round(min(1.0, math.log1p(count) / math.log1p(USAGE_BASELINE)), 6)


async def _usage_counts(session: AsyncSession, dataset_id: str, start: date) -> dict[str, int]:
    rows = await session.execute(
        select(MevUsageEvent.event_type, func.coalesce(func.sum(MevUsageEvent.event_count), 0))
        .where(MevUsageEvent.dataset_id == dataset_id, MevUsageEvent.occurred_date >= start)
        .group_by(MevUsageEvent.event_type)
    )
    return {etype: int(total or 0) for etype, total in rows.all()}


async def _credential_ratio(session: AsyncSession, dataset_id: str) -> tuple[float | None, int, int]:
    """数据集凭证有效率（未吊销且未过期 / 全部）；无凭证返回 (None, 0, 0)。"""
    rows = await session.execute(
        select(MevCredential.revoked, MevCredential.expires_at).where(
            MevCredential.subject_type == "dataset", MevCredential.subject_id == dataset_id
        )
    )
    all_rows = rows.all()
    total = len(all_rows)
    if total == 0:
        return None, 0, 0
    now = _now()
    valid = sum(1 for revoked, expires_at in all_rows if not revoked and (expires_at is None or expires_at > now))
    return round(valid / total, 6), valid, total


async def create_assessment(session: AsyncSession, ctx: RequestContext, req: Any) -> dict[str, Any]:
    """创建价值评估（同步计算一期口径）；一个事务内完成校验、计算、审计、出箱。"""
    dataset = (
        await session.execute(select(MevDataset).where(MevDataset.dataset_id == req.dataset_id))
    ).scalar_one_or_none()
    if dataset is None:
        raise not_found(MODULE_VAL, "数据集")
    report = (
        await session.execute(select(MevEvalReport).where(MevEvalReport.report_id == req.quality_report_id))
    ).scalar_one_or_none()
    if report is None:
        raise not_found(MODULE_VAL, "质量报告")
    if report.dataset_id != dataset.dataset_id:
        raise biz(MODULE_VAL, 422, 4, "质量报告与数据集不匹配")
    if report.status != "published" or report.grade not in ("A", "B"):
        raise biz(
            MODULE_VAL,
            422,
            1,
            "质量报告未发布或等级不满足 A/B（价值评估要求等级不低于 B）",
            [{"field": "grade", "value": report.grade}, {"field": "status", "value": report.status}],
        )
    if dataset.eval_lock == "arbitrating":
        raise biz(MODULE_VAL, 423, 1, "数据集处于仲裁锁定，禁止价值评估")

    dup = (
        await session.execute(
            select(MevValueAssessment.assess_id)
            .where(
                MevValueAssessment.dataset_id == req.dataset_id,
                MevValueAssessment.scenario == req.scenario,
                MevValueAssessment.status.in_(("pending", "running")),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise biz(MODULE_VAL, 409, 1, "同数据集同场景评估进行中", [{"field": "assess_id", "value": dup}])

    profile, weights, default_weights = await _resolve_weight_profile(session, ctx, req.scenario)

    # ── 窗口统计 ──
    now = _now()
    window_start = (now - timedelta(days=30 * req.window_months)).date()
    usage = await _usage_counts(session, req.dataset_id, window_start)
    reuse_count = usage.get("reuse", 0) + usage.get("train_job", 0)
    demand_count = sum(usage.values())
    low_confidence = reuse_count == 0  # FR-VAL-07：窗口内无复用事件 → 低置信（不再 422）

    cred_ratio, cred_valid, cred_total = await _credential_ratio(session, req.dataset_id)

    dim_scores = report.dim_scores if isinstance(report.dim_scores, dict) else {}
    rel = dim_scores.get("REL")
    aiu = dim_scores.get("AIU")
    coverage = NEUTRAL_DIM_SCORE
    coverage_note = "质量报告 dim_scores 缺 REL/AIU，默认中性"
    if rel is not None and aiu is not None:
        try:
            coverage = round((float(rel) + float(aiu)) / 2.0, 6)
            coverage_note = "质量报告 dim_scores 的 REL 与 AIU 均值"
        except (TypeError, ValueError):
            pass
    elif rel is not None or aiu is not None:
        only = rel if rel is not None else aiu
        try:
            coverage = round(float(only), 6)
            coverage_note = "质量报告 dim_scores 仅一维可取，取单值"
        except (TypeError, ValueError):
            pass

    license_ok = 1.0 if (dataset.license or "").strip() else 0.0
    rights_parts: list[str] = [f"license={'有' if license_ok else '无'}"]
    if cred_ratio is None:
        rights = round(0.5 * license_ok + 0.5 * NEUTRAL_DIM_SCORE, 6)
        rights_parts.append("无凭证记录，有效率取中性 0.5")
    else:
        rights = round(0.5 * license_ok + 0.5 * cred_ratio, 6)
        rights_parts.append(f"凭证有效率 {cred_valid}/{cred_total}")

    # 维度分（0..1）；贡献点 = weight × score × q × 100
    q = GRADE_Q.get(report.grade, 0.5)
    raw_scores: dict[str, float] = {
        "scarcity": NEUTRAL_DIM_SCORE,
        "demand": _log_norm(demand_count),
        "coverage": min(1.0, max(0.0, coverage)),
        "reuse": _log_norm(reuse_count),
        "enablement": NEUTRAL_DIM_SCORE,
        "rights": min(1.0, max(0.0, rights)),
        "economy": NEUTRAL_DIM_SCORE,
    }
    evidence = {
        "scarcity": None,
        "demand": f"usage_events:{req.window_months}m:all={demand_count}",
        "coverage": f"eval_report:{report.report_id}:dim_scores.REL+AIU",
        "reuse": f"usage_events:{req.window_months}m:reuse+train_job={reuse_count}",
        "enablement": None,
        "rights": "; ".join(rights_parts),
        "economy": None,
    }
    notes = {
        "scarcity": NEUTRAL_NOTE,
        "demand": f"窗口 {req.window_months} 个月事件总数 log1p 归一（基准 {USAGE_BASELINE:g}）",
        "coverage": coverage_note,
        "reuse": f"复用+训练任务计数 log1p 归一（基准 {USAGE_BASELINE:g}）",
        "enablement": NEUTRAL_NOTE,
        "rights": "license 有无与凭证有效率各占 0.5",
        "economy": NEUTRAL_NOTE,
    }
    if default_weights:
        low_confidence = True
        for dim in DIMENSIONS:
            notes[dim] = notes[dim] + "；权重配置缺失，等权兜底"
    attribution = [
        {
            "dimension": dim,
            "label": DIMENSION_LABELS[dim],
            "weight": weights[dim],
            "score": raw_scores[dim],
            "contribution": round(weights[dim] * raw_scores[dim] * q * 100.0, 4),
            "note": notes[dim],
            "evidence": evidence[dim],
        }
        for dim in DIMENSIONS
    ]
    value_score = round(100.0 * sum(weights[d] * raw_scores[d] for d in DIMENSIONS) * q, 4)

    # ── 同类对标（同类 = 领域 + 模板 + 规模分箱） ──
    cohort = _peer_cohort(dataset)
    bench = (
        await session.execute(
            select(MevValueBenchmark)
            .where(
                MevValueBenchmark.dataset_id == dataset.dataset_id,
                MevValueBenchmark.scenario == req.scenario,
            )
            .order_by(MevValueBenchmark.computed_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    peer_cohort = bench.cohort if bench is not None else cohort
    peer_rank = bench.rank if bench is not None else None
    peer_total = bench.total if bench is not None else None

    benchmark_id = getattr(req, "benchmark_id", None)
    benchmark_contributions: list[dict[str, Any]] = []
    value_basis = "expected"
    if benchmark_id:
        run = await session.get(MevValueBenchmarkRun, benchmark_id)
        if run is None or run.dataset_id != dataset.dataset_id:
            raise biz(MODULE_VAL, 422, 5, "对照实验不存在或不属于该数据集", [{"field": "benchmark_id"}])
        if run.status != "completed":
            raise biz(MODULE_VAL, 422, 6, "对照实验尚未完成，不能标记为已验证价值", [{"field": "benchmark_id"}])
        contributions = (
            (
                await session.execute(
                    select(MevValueContribution)
                    .where(MevValueContribution.benchmark_id == benchmark_id)
                    .order_by(MevValueContribution.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        if not contributions:
            raise biz(MODULE_VAL, 422, 7, "对照实验没有贡献记录，不能标记为已验证价值", [{"field": "benchmark_id"}])
        benchmark_contributions = [
            {
                "metric": item.metric,
                "direction": item.direction,
                "net_contribution": _jsonable(item.net_contribution),
                "ci_low": _jsonable(item.ci_low),
                "ci_high": _jsonable(item.ci_high),
                "conclusion": item.conclusion,
                "verified": bool(item.verified),
            }
            for item in contributions
        ]
        value_basis = "verified" if any(item.verified for item in contributions) else "expected"
        low_confidence = low_confidence or not any(item.verified for item in contributions)
        attribution.append(
            {
                "dimension": "benchmark",
                "label": "对照实验贡献",
                "weight": None,
                "score": None,
                "contribution": None,
                "note": f"对照实验 {benchmark_id}：{value_basis}",
                "evidence": benchmark_contributions,
            }
        )

    assess = MevValueAssessment(
        assess_id=f"mev.valueassess.{uuid.uuid4()}",
        dataset_id=dataset.dataset_id,
        quality_report_id=report.report_id,
        benchmark_id=benchmark_id,
        value_basis=value_basis,
        quality_score=report.total_score,
        quality_grade=report.grade,
        scenario=req.scenario,
        weight_profile_id=profile.profile_id,
        weight_profile_version=profile.version,
        window_months=req.window_months,
        value_score=value_score,
        confidence=LOW_CONFIDENCE_VALUE if low_confidence else NORMAL_CONFIDENCE_VALUE,
        low_confidence=low_confidence,
        dims=raw_scores,
        attribution=attribution,
        econ_reference={"available": False, "note": "一期暂无同类成交参考数据", "disclaimer": DISCLAIMER},
        peer_cohort=peer_cohort,
        peer_rank=peer_rank,
        peer_total=peer_total,
        status="succeeded",
        created_by=_uuid(ctx.user_id),
        created_at=now,
        finished_at=now,
    )
    session.add(assess)
    await session.flush()

    await audit.record(
        session,
        action="value.assess",
        target_type="value_assessment",
        target_id=assess.assess_id,
        detail={
            "dataset_id": dataset.dataset_id,
            "scenario": req.scenario,
            "value_score": value_score,
            "low_confidence": low_confidence,
        },
        node_id=dataset.node_id,
    )
    await outbox_enqueue(
        session,
        event_type="value.assessment.succeeded",
        aggregate_type="value_assessment",
        aggregate_id=assess.assess_id,
        payload={
            "assess_id": assess.assess_id,
            "dataset_id": dataset.dataset_id,
            "scenario": req.scenario,
            "value_score": value_score,
            "low_confidence": low_confidence,
        },
    )
    await notify_emit(
        session,
        kind="eval_done",
        title=f"价值评估完成：{dataset.title or dataset.dataset_id}",
        recipient_id=ctx.user_id,
        body=f"场景 {req.scenario} 价值分 {value_score}（置信{'低' if low_confidence else '正常'}）",
        target_type="value_assessment",
        target_id=assess.assess_id,
        link=f"#/value/assessments/{assess.assess_id}",
    )
    await session.commit()
    return dump(
        assess,
        {
            "disclaimer": DISCLAIMER,
            "cohort_effective": peer_cohort,
            "benchmark_contributions": benchmark_contributions,
        },
    )


def _peer_cohort(dataset: MevDataset) -> str:
    """同类 = 领域 + 模板 + 规模分箱（约定 "domain|template|size"）。"""
    rc = dataset.record_count
    if rc is None:
        size = "U"
    elif rc < 10_000:
        size = "S"
    elif rc < 1_000_000:
        size = "M"
    else:
        size = "L"
    return f"{dataset.domain}|{dataset.template_ref or '*'}|{size}"


# ── 列表 / 详情 / 对标 / 配置 ──


async def list_assessments(
    session: AsyncSession,
    request: Any,
    ctx: RequestContext,
    *,
    dataset_id: str | None = None,
    scenario: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return [], 0
    conds = []
    if dataset_id:
        conds.append(MevValueAssessment.dataset_id == dataset_id)
    if scenario:
        conds.append(MevValueAssessment.scenario == scenario)
    if status:
        conds.append(MevValueAssessment.status == status)
    base = select(MevValueAssessment).join(MevDataset, MevValueAssessment.dataset_id == MevDataset.dataset_id)
    count_base = (
        select(func.count())
        .select_from(MevValueAssessment)
        .join(MevDataset, MevValueAssessment.dataset_id == MevDataset.dataset_id)
    )
    if node_ids is not None:
        conds.append(MevDataset.node_id.in_(node_ids))
    if conds:
        base = base.where(*conds)
        count_base = count_base.where(*conds)
    total = (await session.execute(count_base)).scalar_one()
    rows = (
        (
            await session.execute(
                base.order_by(MevValueAssessment.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [dump(r) for r in rows], int(total)


async def get_assessment(session: AsyncSession, request: Any, ctx: RequestContext, assess_id: str) -> dict[str, Any]:
    row = (
        await session.execute(select(MevValueAssessment).where(MevValueAssessment.assess_id == assess_id))
    ).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_VAL, "价值评估")
    node_ids = await scoped_node_ids(session, request, ctx)
    dataset = (
        await session.execute(select(MevDataset).where(MevDataset.dataset_id == row.dataset_id))
    ).scalar_one_or_none()
    if node_ids == [] or (node_ids is not None and dataset is not None and dataset.node_id not in node_ids):
        raise not_found(MODULE_VAL, "价值评估")
    return dump(row, {"disclaimer": DISCLAIMER})


async def peer_comparison(
    session: AsyncSession, request: Any, ctx: RequestContext, *, domain: str, scenario: str | None = None
) -> list[dict]:
    """同类对标：mev_value_benchmark 最新快照（cohort 约定前缀为领域）。"""
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return []
    conds = [MevValueBenchmark.cohort.like(f"{domain}|%")]
    if scenario:
        conds.append(MevValueBenchmark.scenario == scenario)
    if node_ids is not None:
        conds.append(
            MevValueBenchmark.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids)))
        )
    latest = (await session.execute(select(func.max(MevValueBenchmark.computed_at)).where(*conds))).scalar_one_or_none()
    if latest is None:
        return []
    rows = (
        (
            await session.execute(
                select(MevValueBenchmark)
                .where(*conds, MevValueBenchmark.computed_at == latest)
                .order_by(MevValueBenchmark.rank)
            )
        )
        .scalars()
        .all()
    )
    return [dump(r) for r in rows]


async def scenario_profiles(session: AsyncSession, scenario: str | None = None) -> list[dict]:
    """配置集 type=value_weight（全部状态，前端可区分）。"""
    conds = [MevConfigProfile.profile_type == "value_weight"]
    if scenario:
        conds.append(MevConfigProfile.scenario == scenario)
    rows = (
        (
            await session.execute(
                select(MevConfigProfile)
                .where(*conds)
                .order_by(MevConfigProfile.scenario, MevConfigProfile.updated_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [dump(r) for r in rows]


async def latest_benchmarks(
    session: AsyncSession,
    request: Any,
    ctx: RequestContext,
    *,
    dataset_id: str | None = None,
    cohort: str | None = None,
    scenario: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    """mev_value_benchmark 最新快照：取匹配条件里 computed_at 最大的那一批。"""
    node_ids = await scoped_node_ids(session, request, ctx)
    if node_ids == []:
        return [], 0
    conds = []
    if dataset_id:
        conds.append(MevValueBenchmark.dataset_id == dataset_id)
    if cohort:
        conds.append(MevValueBenchmark.cohort == cohort)
    if scenario:
        conds.append(MevValueBenchmark.scenario == scenario)
    if node_ids is not None:
        conds.append(
            MevValueBenchmark.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids)))
        )
    latest = (await session.execute(select(func.max(MevValueBenchmark.computed_at)).where(*conds))).scalar_one_or_none()
    if latest is None:
        return [], 0
    conds.append(MevValueBenchmark.computed_at == latest)
    total = (await session.execute(select(func.count()).select_from(MevValueBenchmark).where(*conds))).scalar_one()
    rows = (
        (
            await session.execute(
                select(MevValueBenchmark)
                .where(*conds)
                .order_by(MevValueBenchmark.cohort, MevValueBenchmark.rank)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [dump(r) for r in rows], int(total)


# ── 接收接口（require_service） ──


async def _require_dataset(session: AsyncSession, dataset_id: str) -> MevDataset:
    row = (await session.execute(select(MevDataset).where(MevDataset.dataset_id == dataset_id))).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_VAL, "数据集")
    return row


async def ingest_usage_event(session: AsyncSession, req: Any) -> dict[str, Any]:
    """复用事件接收；(source_system, external_ref) 幂等——重复返回 deduplicated=true。"""
    await _require_dataset(session, req.dataset_id)
    dup = (
        await session.execute(
            select(MevUsageEvent).where(
                MevUsageEvent.source_system == req.source_system, MevUsageEvent.external_ref == req.external_ref
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        return {"id": dup.id, "deduplicated": True}
    row = MevUsageEvent(
        dataset_id=req.dataset_id,
        event_type=req.event_type,
        event_count=req.event_count,
        occurred_date=req.occurred_date,
        source_system=req.source_system,
        external_ref=req.external_ref,
        payload=req.payload,
        received_at=_now(),
    )
    session.add(row)
    await session.flush()
    await session.commit()
    return {"id": row.id, "deduplicated": False}


async def ingest_enablement_feedback(session: AsyncSession, req: Any) -> dict[str, Any]:
    """赋能成效反馈接收；幂等语义同 usage-events。"""
    await _require_dataset(session, req.dataset_id)
    dup = (
        await session.execute(
            select(MevEnablementFeedback).where(
                MevEnablementFeedback.source_system == req.source_system,
                MevEnablementFeedback.external_ref == req.external_ref,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        return {"id": dup.id, "deduplicated": True}
    row = MevEnablementFeedback(
        dataset_id=req.dataset_id,
        source_system=req.source_system,
        external_ref=req.external_ref,
        model_gain=req.model_gain,
        cycle_shortening=req.cycle_shortening,
        payload=req.payload,
        evidence_uri=req.evidence_uri,
        received_at=_now(),
    )
    session.add(row)
    await session.flush()
    await session.commit()
    return {"id": row.id, "deduplicated": False}


# ── P-23 权重影响预演 ────────────────────────────────────────────────────────

DEFAULT_VALUE_THRESHOLDS = {"A": 0.85, "B": 0.72, "C": 0.60, "D": 0.0}
GRADE_ORDER = {"A": 4, "B": 3, "C": 2, "D": 1}
PREVIEW_LIMIT = 500


def _parse_thresholds(raw: Any) -> dict[str, float]:
    thresholds = dict(DEFAULT_VALUE_THRESHOLDS)
    if raw:
        if not isinstance(raw, dict):
            raise biz(MODULE_VAL, 422, 53, "分级门槛必须是对象", [{"field": "thresholds"}])
        for grade in ("A", "B", "C", "D"):
            if raw.get(grade) is None:
                continue
            try:
                value = float(raw[grade])
            except (TypeError, ValueError):
                raise biz(MODULE_VAL, 422, 53, f"{grade} 级门槛非法", [{"field": f"thresholds.{grade}"}]) from None
            if value < 0 or value > 1:
                raise biz(MODULE_VAL, 422, 53, f"{grade} 级门槛必须在 [0,1]", [{"field": f"thresholds.{grade}"}])
            thresholds[grade] = value
    if not (thresholds["D"] <= thresholds["C"] < thresholds["B"] < thresholds["A"]):
        raise biz(MODULE_VAL, 422, 53, "分级门槛必须满足 D ≤ C < B < A", [{"field": "thresholds"}])
    return thresholds


def _value_grade(score01: float, thresholds: dict[str, float]) -> str:
    if score01 >= thresholds["A"]:
        return "A"
    if score01 >= thresholds["B"]:
        return "B"
    if score01 >= thresholds["C"]:
        return "C"
    return "D"


async def preview_weights(
    session: AsyncSession,
    *,
    weights: Any,
    thresholds: Any = None,
    scenario: str | None = None,
) -> dict[str, Any]:
    """按新权重重算历史评估，输出等级变化比例；无历史评估时 sample_size=0。"""
    normalized = _normalize_weights(weights)
    if normalized is None:
        raise biz(MODULE_VAL, 422, 53, "七维权重非法：需为 [0,1] 且和大于 0", [{"field": "weights"}])
    parsed_thresholds = _parse_thresholds(thresholds)
    conds = [MevValueAssessment.status == "succeeded", MevValueAssessment.dims.is_not(None)]
    if scenario:
        conds.append(MevValueAssessment.scenario == scenario)
    rows = (
        (
            await session.execute(
                select(MevValueAssessment)
                .where(*conds)
                .order_by(MevValueAssessment.created_at.desc())
                .limit(PREVIEW_LIMIT)
            )
        )
        .scalars()
        .all()
    )
    old_counts = {grade: 0 for grade in GRADE_ORDER}
    new_counts = {grade: 0 for grade in GRADE_ORDER}
    changed = upgrades = downgrades = 0
    sample_size = 0
    for row in rows:
        dims = row.dims or {}
        if not isinstance(dims, dict) or not any(float(dims.get(dim) or 0) > 0 for dim in DIMENSIONS):
            continue
        if row.value_score is None:
            continue
        q = GRADE_Q.get(row.quality_grade or "", 0.5)
        new_score = 100.0 * sum(normalized[d] * float(dims.get(d) or 0) for d in DIMENSIONS) * q
        old_grade = _value_grade(float(row.value_score) / 100.0, parsed_thresholds)
        new_grade = _value_grade(new_score / 100.0, parsed_thresholds)
        sample_size += 1
        old_counts[old_grade] += 1
        new_counts[new_grade] += 1
        if old_grade != new_grade:
            changed += 1
            if GRADE_ORDER[new_grade] > GRADE_ORDER[old_grade]:
                upgrades += 1
            else:
                downgrades += 1
    change_ratio = round(changed / sample_size, 4) if sample_size else 0.0
    return {
        "weights": normalized,
        "thresholds": parsed_thresholds,
        "scenario": scenario,
        "sample_size": sample_size,
        "changed": changed,
        "upgrades": upgrades,
        "downgrades": downgrades,
        "change_ratio": change_ratio,
        "old_counts": old_counts,
        "new_counts": new_counts,
        "requires_reason": change_ratio > 0.2,
        "note": "无历史评估样本，未计算等级变化" if sample_size == 0 else None,
    }
