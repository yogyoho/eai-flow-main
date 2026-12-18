"""P-29 考核指标服务：实时口径 + 日快照。

指标来源必须可追溯；无法计算的来源返回 pending_source，不伪造数值。
"""

from __future__ import annotations

import csv
import io
import statistics
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import audit
from app.models.eval import MevEvalReport, MevEvalTask
from app.models.lineage import MevDataset
from app.models.ops import MevMetricDaily, MevMetricTarget
from app.models.value import MevUsageEvent

SOURCE_SQL = {
    "availability_rate": (
        "SELECT count(DISTINCT r.dataset_id), count(DISTINCT d.dataset_id) "
        "FROM mev_dataset d LEFT JOIN mev_eval_report r ON r.dataset_id = d.dataset_id "
        "AND r.status = 'published' AND (r.integrity_verdict IS NULL OR r.integrity_verdict = 'pass') "
        "WHERE d.status = 'active'"
    ),
    "coverage_rate": (
        "SELECT count(DISTINCT t.dataset_id), count(DISTINCT d.dataset_id) "
        "FROM mev_dataset d LEFT JOIN mev_eval_task t ON t.dataset_id = d.dataset_id "
        "AND t.status = 'succeeded' WHERE d.status = 'active'"
    ),
    "adoption_rate": (
        "SELECT count(DISTINCT r.dataset_id), count(DISTINCT r.dataset_id) "
        "FROM mev_eval_report r WHERE r.status = 'published' AND EXISTS ("
        "SELECT 1 FROM mev_usage_event u WHERE u.dataset_id = r.dataset_id "
        "AND u.event_type IN ('cite','reuse','train_job'))"
    ),
    "avg_turnaround_hours": (
        "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY "
        "EXTRACT(EPOCH FROM (r.published_at - t.created_at)) / 3600.0) "
        "FROM mev_eval_report r JOIN mev_eval_task t ON t.task_id = r.task_id "
        "WHERE r.status = 'published'"
    ),
    "review_kappa": "未接入：缺少人工复核结论与系统判定配对数据",
}

PENDING_SOURCE = {"review_kappa"}


def _num(value: Any) -> float | None:
    return float(value) if value is not None else None


async def _targets(session: AsyncSession) -> dict[str, MevMetricTarget]:
    rows = (await session.execute(select(MevMetricTarget))).scalars().all()
    return {row.metric_key: row for row in rows}


def _card(
    target: MevMetricTarget | None, key: str, value: float | None, numerator: int, denominator: int
) -> dict[str, Any]:
    if key in PENDING_SOURCE:
        status = "pending_source"
        value = None
    elif denominator == 0:
        status = "na"
        value = None
    elif target is None:
        status = "no_target"
    else:
        direction = target.direction
        ok = value is not None and (
            value >= float(target.target) if direction == "gte" else value <= float(target.target)
        )
        status = "met" if ok else "missed"
    return {
        "metric_key": key,
        "label": target.label if target else key,
        "direction": target.direction if target else "gte",
        "target": _num(target.target) if target else None,
        "confirmed": bool(target.confirmed) if target else False,
        "unit": target.unit if target else "",
        "definition": target.definition if target else "目标未配置",
        "note": target.note if target else None,
        "value": value,
        "numerator": numerator,
        "denominator": denominator,
        "status": status,
        "source_sql": SOURCE_SQL.get(key, target.source_sql if target else None),
    }


async def compute_acceptance(
    session: AsyncSession,
    *,
    window_from: date | None = None,
    window_to: date | None = None,
    scope_type: str = "global",
    scope_id: str = "",
) -> dict[str, Any]:
    """实时计算五项验收指标；当前仅支持全局口径。"""
    window_to = window_to or datetime.now(UTC).date()
    window_from = window_from or (window_to - timedelta(days=365))
    targets = await _targets(session)
    cutoff = datetime(window_to.year, window_to.month, window_to.day, 23, 59, 59, tzinfo=UTC)

    active_datasets = int(
        (
            await session.execute(select(func.count()).select_from(MevDataset).where(MevDataset.status == "active"))
        ).scalar_one()
    )

    availability = int(
        (
            await session.execute(
                select(func.count(func.distinct(MevEvalReport.dataset_id))).where(
                    MevEvalReport.status == "published",
                    MevEvalReport.published_at <= cutoff,
                    (MevEvalReport.integrity_verdict.is_(None)) | (MevEvalReport.integrity_verdict == "pass"),
                )
            )
        ).scalar_one()
    )

    coverage = int(
        (
            await session.execute(
                select(func.count(func.distinct(MevEvalTask.dataset_id))).where(
                    MevEvalTask.status == "succeeded",
                    MevEvalTask.created_at <= cutoff,
                )
            )
        ).scalar_one()
    )

    published_datasets = int(
        (
            await session.execute(
                select(func.count(func.distinct(MevEvalReport.dataset_id))).where(
                    MevEvalReport.status == "published",
                    MevEvalReport.published_at <= cutoff,
                )
            )
        ).scalar_one()
    )
    adopted = int(
        (
            await session.execute(
                select(func.count(func.distinct(MevEvalReport.dataset_id))).where(
                    MevEvalReport.status == "published",
                    MevEvalReport.published_at <= cutoff,
                    MevEvalReport.dataset_id.in_(
                        select(MevUsageEvent.dataset_id).where(
                            MevUsageEvent.event_type.in_(("cite", "reuse", "train_job"))
                        )
                    ),
                )
            )
        ).scalar_one()
    )

    turnaround_rows = (
        await session.execute(
            select(MevEvalReport.published_at, MevEvalTask.created_at)
            .join(MevEvalTask, MevEvalTask.task_id == MevEvalReport.task_id)
            .where(
                MevEvalReport.status == "published",
                MevEvalReport.published_at.is_not(None),
                MevEvalReport.published_at <= cutoff,
            )
        )
    ).all()
    durations = [
        (published - created).total_seconds() / 3600.0
        for published, created in turnaround_rows
        if published is not None and created is not None
    ]
    turnaround = round(float(statistics.median(durations)), 4) if durations else None

    cards = [
        _card(
            targets.get("availability_rate"),
            "availability_rate",
            round(availability / active_datasets, 4) if active_datasets else None,
            availability,
            active_datasets,
        ),
        _card(
            targets.get("coverage_rate"),
            "coverage_rate",
            round(coverage / active_datasets, 4) if active_datasets else None,
            coverage,
            active_datasets,
        ),
        _card(
            targets.get("adoption_rate"),
            "adoption_rate",
            round(adopted / published_datasets, 4) if published_datasets else None,
            adopted,
            published_datasets,
        ),
        _card(targets.get("avg_turnaround_hours"), "avg_turnaround_hours", turnaround, len(durations), len(durations)),
        _card(targets.get("review_kappa"), "review_kappa", None, 0, 0),
    ]
    return {
        "window": {"from": window_from.isoformat(), "to": window_to.isoformat()},
        "scope_type": scope_type,
        "scope_id": scope_id,
        "cards": cards,
        "met": sum(1 for card in cards if card["status"] == "met"),
        "missed": sum(1 for card in cards if card["status"] == "missed"),
        "pending": sum(1 for card in cards if card["status"] in ("pending_source", "na", "no_target")),
        "disclaimer": "目标值待与考核办法确认；未接入来源的指标明确标注，不伪造数值。",
    }


async def snapshot(session: AsyncSession, ctx: Any, *, metric_date: date | None = None) -> dict[str, Any]:
    metric_date = metric_date or datetime.now(UTC).date()
    data = await compute_acceptance(session, window_to=metric_date)
    inserted = 0
    for card in data["cards"]:
        session.add(
            MevMetricDaily(
                metric_date=metric_date,
                metric_key=card["metric_key"],
                scope_type="global",
                scope_id="",
                value=card["value"],
                target=card["target"],
                numerator=card["numerator"],
                denominator=card["denominator"],
                source_table="mev_dataset/mev_eval_report/mev_eval_task/mev_usage_event",
                sql_ref=card["source_sql"],
                computed_at=datetime.now(UTC),
            )
        )
        inserted += 1
    await audit.record(
        session,
        action="ops.metric.snapshot",
        target_type="metric_daily",
        target_id=metric_date.isoformat(),
        detail={"inserted": inserted},
    )
    await session.commit()
    return {"metric_date": metric_date.isoformat(), "inserted": inserted}


async def daily_history(
    session: AsyncSession,
    *,
    metric_key: str | None = None,
    window_from: date | None = None,
    window_to: date | None = None,
) -> list[dict[str, Any]]:
    window_to = window_to or datetime.now(UTC).date()
    window_from = window_from or (window_to - timedelta(days=30))
    conds = [MevMetricDaily.metric_date.between(window_from, window_to)]
    if metric_key:
        conds.append(MevMetricDaily.metric_key == metric_key)
    rows = (
        (
            await session.execute(
                select(MevMetricDaily)
                .where(*conds)
                .order_by(MevMetricDaily.metric_date.asc(), MevMetricDaily.computed_at.desc())
            )
        )
        .scalars()
        .all()
    )
    latest: dict[tuple[str, date], MevMetricDaily] = {}
    for row in rows:
        latest.setdefault((row.metric_key, row.metric_date), row)
    return [
        {
            "metric_date": row.metric_date.isoformat(),
            "metric_key": row.metric_key,
            "value": _num(row.value),
            "target": _num(row.target),
            "numerator": row.numerator,
            "denominator": row.denominator,
            "computed_at": row.computed_at.isoformat() if isinstance(row.computed_at, datetime) else row.computed_at,
        }
        for key, row in sorted(latest.items(), key=lambda item: (item[0][1], item[0][0]))
    ]


async def export_package(
    session: AsyncSession,
    ctx: Any,
    *,
    window_from: date | None = None,
    window_to: date | None = None,
) -> str:
    data = await compute_acceptance(session, window_from=window_from, window_to=window_to)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "指标",
            "窗口起",
            "窗口止",
            "实际值",
            "目标值",
            "方向",
            "状态",
            "分子",
            "分母",
            "来源表",
            "统计SQL/来源说明",
            "目标已确认",
            "导出时间",
            "责任人",
        ]
    )
    exported_at = datetime.now(UTC).isoformat(timespec="seconds")
    owner = getattr(ctx, "username", None) or "service"
    for card in data["cards"]:
        writer.writerow(
            [
                card["label"],
                data["window"]["from"],
                data["window"]["to"],
                card["value"] if card["value"] is not None else "",
                card["target"] if card["target"] is not None else "",
                card["direction"],
                card["status"],
                card["numerator"],
                card["denominator"],
                "mev_dataset/mev_eval_report/mev_eval_task/mev_usage_event",
                card["source_sql"] or "",
                "是" if card["confirmed"] else "否",
                exported_at,
                owner,
            ]
        )
    return "\ufeff" + buffer.getvalue()
