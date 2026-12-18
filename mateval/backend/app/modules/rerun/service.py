"""P-26 重跑稳定性服务层。

有效运行 = 未标记异常且无排除理由。
一致率 = 众数等级次数 / 有效运行数；< 80% 强制“结论不确定”。
"""

from __future__ import annotations

import csv
import io
import statistics
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import audit
from app.common.errors import MODULE_VAL, biz, not_found
from app.models.value import MevValueAssessment, MevValueRerunStat

DEFAULT_THRESHOLDS = {"A": 0.85, "B": 0.72, "C": 0.60}
CONSISTENCY_THRESHOLD = 0.80


def _now() -> datetime:
    return datetime.now(UTC)


def _err(status: int, seq: int, message: str, field: str | None = None) -> Any:
    return biz(MODULE_VAL, status, seq, message, [{"field": field}] if field else None)


def grade_of(score: float) -> str:
    value = float(score) / 100.0
    if value >= DEFAULT_THRESHOLDS["A"]:
        return "A"
    if value >= DEFAULT_THRESHOLDS["B"]:
        return "B"
    if value >= DEFAULT_THRESHOLDS["C"]:
        return "C"
    return "D"


def _dto(row: MevValueRerunStat) -> dict[str, Any]:
    return {
        "rerun_id": row.rerun_id,
        "assess_id": row.assess_id,
        "run_no": int(row.run_no),
        "value_score": float(row.value_score),
        "grade": row.grade,
        "outlier": bool(row.outlier),
        "excluded_reason": row.excluded_reason,
        "run_at": row.run_at.isoformat() if isinstance(row.run_at, datetime) else row.run_at,
    }


async def record_rerun(session: AsyncSession, ctx: Any, body: Any) -> dict[str, Any]:
    assessment = await session.get(MevValueAssessment, body.assess_id)
    if assessment is None:
        raise not_found(MODULE_VAL, "价值评估")
    dup = (
        await session.execute(
            select(MevValueRerunStat).where(
                MevValueRerunStat.assess_id == body.assess_id,
                MevValueRerunStat.run_no == body.run_no,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise _err(409, 1, f"第 {body.run_no} 次重跑已登记", "run_no")
    row = MevValueRerunStat(
        rerun_id=f"mev.valuereun.{uuid.uuid4()}",
        assess_id=body.assess_id,
        run_no=body.run_no,
        value_score=body.value_score,
        grade=grade_of(body.value_score),
        outlier=body.outlier,
        excluded_reason=(body.excluded_reason or "").strip() or None,
        run_at=_now(),
    )
    session.add(row)
    await audit.record(
        session,
        action="value.rerun.record",
        target_type="value_rerun_stat",
        target_id=row.rerun_id,
        detail={"assess_id": row.assess_id, "run_no": row.run_no, "score": float(row.value_score)},
    )
    data = _dto(row)
    await session.commit()
    return data


async def list_reruns(session: AsyncSession, assess_id: str) -> list[dict[str, Any]]:
    rows = (
        (
            await session.execute(
                select(MevValueRerunStat)
                .where(MevValueRerunStat.assess_id == assess_id)
                .order_by(MevValueRerunStat.run_no.asc())
            )
        )
        .scalars()
        .all()
    )
    return [_dto(row) for row in rows]


async def summary(session: AsyncSession, assess_id: str) -> dict[str, Any]:
    rows = (
        (
            await session.execute(
                select(MevValueRerunStat)
                .where(MevValueRerunStat.assess_id == assess_id)
                .order_by(MevValueRerunStat.run_no.asc())
            )
        )
        .scalars()
        .all()
    )
    effective = [row for row in rows if not row.outlier and not (row.excluded_reason or "").strip()]
    scores = [float(row.value_score) for row in effective]
    mean = round(statistics.fmean(scores), 6) if scores else None
    std = round(statistics.stdev(scores), 6) if len(scores) > 1 else 0.0 if scores else None
    cv = round(std / mean, 4) if scores and mean else 0.0 if scores else None
    counts = Counter(row.grade for row in effective)
    mode_grade = None
    mode_count = 0
    if counts:
        mode_grade, mode_count = counts.most_common(1)[0]
    consistency = round(mode_count / len(effective), 4) if effective else 0.0
    if len(effective) < 3:
        stability = "insufficient"
    elif consistency >= 0.9:
        stability = "stable"
    elif consistency >= CONSISTENCY_THRESHOLD:
        stability = "moderate"
    else:
        stability = "unstable"
    return {
        "assess_id": assess_id,
        "total_runs": len(rows),
        "effective_runs": len(effective),
        "outlier_runs": len(rows) - len(effective),
        "mean": mean,
        "std": std,
        "cv": cv,
        "min_score": min(scores) if scores else None,
        "max_score": max(scores) if scores else None,
        "grade_counts": {grade: counts.get(grade, 0) for grade in ("A", "B", "C", "D")},
        "mode_grade": mode_grade,
        "grade_consistency": consistency,
        "stability": stability,
        "conclusion_forced_uncertain": stability == "unstable",
        "threshold": CONSISTENCY_THRESHOLD,
    }


async def export_csv(session: AsyncSession, assess_id: str) -> str:
    rows = await list_reruns(session, assess_id)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["重跑序号", "价值分", "等级", "异常", "排除理由", "重跑时间"])
    for row in rows:
        writer.writerow(
            [
                row["run_no"],
                row["value_score"],
                row["grade"],
                "是" if row["outlier"] else "否",
                row["excluded_reason"] or "",
                row["run_at"] or "",
            ]
        )
    return "\ufeff" + buffer.getvalue()


async def count_for_assessments(session: AsyncSession, assess_ids: list[str]) -> dict[str, int]:
    if not assess_ids:
        return {}
    rows = (
        await session.execute(
            select(MevValueRerunStat.assess_id, func.count())
            .where(MevValueRerunStat.assess_id.in_(assess_ids))
            .group_by(MevValueRerunStat.assess_id)
        )
    ).all()
    return {key: int(count) for key, count in rows}
