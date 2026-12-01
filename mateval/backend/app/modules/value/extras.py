"""价值评估详情聚合（原型 value-assessment-detail）。

单条评估之外，详情页还需要：同类对标排名（mev_value_benchmark 最新快照）、
窗口内复用事件计数（mev_usage_event）、赋能成效反馈（mev_enablement_feedback）。
本模块只读，不改变评估口径：对标与复用统计仅用于展示与置信度解释。
"""

from __future__ import annotations

import statistics
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.models.lineage import MevDataset
from app.models.value import MevEnablementFeedback, MevUsageEvent, MevValueAssessment, MevValueBenchmark
from app.modules.value.service import scoped_node_ids

PEER_LIMIT = 20
FEEDBACK_LIMIT = 5


def _now() -> datetime:
    return datetime.now(UTC)


def _float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


async def _peer_rows(
    session: AsyncSession,
    *,
    row: MevValueAssessment,
    dataset: MevDataset | None,
    allowed: list[str] | None,
) -> list[dict[str, Any]]:
    """同类对标：优先用评估上记录的 cohort，其次按数据集领域前缀匹配。"""
    conds = [MevValueBenchmark.scenario == row.scenario]
    if row.peer_cohort:
        conds.append(MevValueBenchmark.cohort == row.peer_cohort)
    elif dataset is not None and dataset.domain:
        conds.append(MevValueBenchmark.cohort.like(f"{dataset.domain}|%"))
    else:
        return []
    if allowed is not None:
        conds.append(
            MevValueBenchmark.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(allowed)))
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
                .limit(PEER_LIMIT)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return []

    dataset_ids = [r.dataset_id for r in rows]
    titles = {
        d.dataset_id: d.title
        for d in (await session.execute(select(MevDataset).where(MevDataset.dataset_id.in_(dataset_ids)))).scalars()
    }
    # 每个数据集取最新一条评估的等级与置信度，用于对标表展示（缺失留空，不阻断）。
    grades: dict[str, tuple[str | None, float | None]] = {}
    for a in (
        (
            await session.execute(
                select(MevValueAssessment)
                .where(MevValueAssessment.dataset_id.in_(dataset_ids))
                .order_by(MevValueAssessment.created_at.desc())
            )
        )
        .scalars()
        .all()
    ):
        if a.dataset_id not in grades:
            grades[a.dataset_id] = (a.quality_grade, _float(a.confidence))

    out: list[dict[str, Any]] = []
    for r in rows:
        grade, confidence = grades.get(r.dataset_id, (None, None))
        out.append(
            {
                "rank": r.rank,
                "total": r.total,
                "dataset_id": r.dataset_id,
                "dataset_title": titles.get(r.dataset_id),
                "value_score": _float(r.value_score),
                "quality_grade": grade,
                "confidence": confidence,
                "cohort": r.cohort,
                "is_self": r.dataset_id == row.dataset_id,
            }
        )
    return out


async def assessment_insights(
    session: AsyncSession,
    request: Any,
    ctx: RequestContext,
    row: MevValueAssessment,
    data: dict[str, Any],
) -> dict[str, Any]:
    """在单条评估字典上追加 dataset_title / peers / peer_stats / usage / enablement。"""
    _ = data
    dataset = (
        await session.execute(select(MevDataset).where(MevDataset.dataset_id == row.dataset_id))
    ).scalar_one_or_none()
    allowed = await scoped_node_ids(session, request, ctx)
    peers = await _peer_rows(session, row=row, dataset=dataset, allowed=allowed)

    scores = [p["value_score"] for p in peers if p["value_score"] is not None]
    peer_stats = {
        "cohort": row.peer_cohort or (peers[0]["cohort"] if peers else None),
        "scenario": row.scenario,
        "total": row.peer_total if row.peer_total is not None else len(peers),
        "sampled": len(peers),
        "mean": round(sum(scores) / len(scores), 4) if scores else None,
        "median": round(statistics.median(scores), 4) if scores else None,
    }

    months = max(1, int(row.window_months or 12))
    now = _now()
    created = row.created_at or now
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    window_start = created - timedelta(days=30 * months)
    usage_rows = (
        await session.execute(
            select(MevUsageEvent.event_type, func.sum(MevUsageEvent.event_count))
            .where(
                MevUsageEvent.dataset_id == row.dataset_id,
                MevUsageEvent.occurred_date >= window_start.date(),
            )
            .group_by(MevUsageEvent.event_type)
        )
    ).all()
    usage_counts = {str(k): int(v or 0) for k, v in usage_rows}
    usage = {
        "window_start": window_start.date().isoformat(),
        "window_end": now.date().isoformat(),
        "months": months,
        "download": usage_counts.get("download", 0),
        "view": usage_counts.get("view", 0),
        "cite": usage_counts.get("cite", 0),
        "reuse": usage_counts.get("reuse", 0),
        "train_job": usage_counts.get("train_job", 0),
        "total": sum(usage_counts.values()),
        "by_type": usage_counts,
    }

    feedback_rows = (
        (
            await session.execute(
                select(MevEnablementFeedback)
                .where(MevEnablementFeedback.dataset_id == row.dataset_id)
                .order_by(MevEnablementFeedback.received_at.desc())
                .limit(FEEDBACK_LIMIT)
            )
        )
        .scalars()
        .all()
    )
    gains = [g for g in (_float(f.model_gain) for f in feedback_rows) if g is not None]
    cycles = [c for c in (_float(f.cycle_shortening) for f in feedback_rows) if c is not None]
    enablement = {
        "count": len(feedback_rows),
        "model_gain": max(gains) if gains else None,
        "cycle_shortening": max(cycles) if cycles else None,
        "latest_at": _iso(feedback_rows[0].received_at) if feedback_rows else None,
        "sources": sorted({f.source_system for f in feedback_rows if f.source_system}),
        "items": [
            {
                "id": f.id,
                "source_system": f.source_system,
                "external_ref": f.external_ref,
                "model_gain": _float(f.model_gain),
                "cycle_shortening": _float(f.cycle_shortening),
                "evidence_uri": f.evidence_uri,
                "received_at": _iso(f.received_at),
            }
            for f in feedback_rows
        ],
    }

    return {
        "dataset_title": dataset.title if dataset is not None else None,
        "dataset_domain": dataset.domain if dataset is not None else None,
        "peers": peers,
        "peer_stats": peer_stats,
        "usage": usage,
        "enablement": enablement,
    }
