"""鉴定详情聚合（原型 gen-assay-detail 的「误判率」页签）。

人工结论（mev_gen_assay_sample.human_verdict）与机器结论对照得到混淆矩阵，
误判率口径与产品一致：误判率 = FP ÷ (FP + TN)，漏判率 = FN ÷ (FN + TP)。
基准集公开指标来自 mev_gen_detector_metrics（按检测器配置与模态）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gen import MevGenAssaySample, MevGenDetectorMetrics
from app.modules.gen.service import _visible_assay

SYNTHETIC = {"likely", "generated"}


def _ratio(num: int, den: int) -> float | None:
    if den <= 0:
        return None
    return round(num / den, 4)


async def assay_analysis(session: AsyncSession, *, request: Any, ctx: Any, assay_id: str) -> dict[str, Any]:
    """复核集混淆矩阵、误判/漏判率与检测器基准集公开指标。"""
    row = await _visible_assay(session, request=request, ctx=ctx, assay_id=assay_id)
    samples = (
        (await session.execute(select(MevGenAssaySample).where(MevGenAssaySample.assay_id == assay_id))).scalars().all()
    )

    labeled = [s for s in samples if s.human_verdict]
    tp = fp = fn = tn = 0
    inconsistent = 0
    for s in labeled:
        machine_syn = (s.machine_verdict or "") in SYNTHETIC or (s.machine_verdict or "") == "conflict"
        human_syn = (s.human_verdict or "") in SYNTHETIC
        if machine_syn != human_syn:
            inconsistent += 1
        if machine_syn and human_syn:
            tp += 1
        elif machine_syn and not human_syn:
            fp += 1
        elif not machine_syn and human_syn:
            fn += 1
        else:
            tn += 1

    metrics = []
    if row.detector_profile_id:
        conds = [MevGenDetectorMetrics.detector_profile_id == row.detector_profile_id]
        if row.detector_profile_version:
            conds.append(MevGenDetectorMetrics.detector_profile_version == row.detector_profile_version)
        metrics = [
            {
                "profile_id": m.detector_profile_id,
                "profile_version": m.detector_profile_version,
                "modality": m.modality,
                "review_set_size": m.review_set_size,
                "tp": m.tp,
                "fp": m.fp,
                "fn": m.fn,
                "tn": m.tn,
                "false_positive_rate": float(m.false_positive_rate) if m.false_positive_rate is not None else None,
                "false_negative_rate": float(m.false_negative_rate) if m.false_negative_rate is not None else None,
                "computed_at": m.computed_at.isoformat() if m.computed_at is not None else None,
            }
            for m in (
                await session.execute(
                    select(MevGenDetectorMetrics).where(*conds).order_by(MevGenDetectorMetrics.modality)
                )
            )
            .scalars()
            .all()
        ]

    return {
        "assay_id": assay_id,
        "labeled_count": len(labeled),
        "sample_count": len(samples),
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "total": tp + fp + fn + tn},
        "rates": {
            # 产品口径：误判率 = FP ÷ (FP + TN)；漏判率 = FN ÷ (FN + TP)
            "false_positive_rate": _ratio(fp, fp + tn),
            "false_negative_rate": _ratio(fn, fn + tp),
            "precision": _ratio(tp, tp + fp),
            "recall": _ratio(tp, tp + fn),
        },
        "inconsistent": inconsistent,
        "consistent": len(labeled) - inconsistent,
        "metrics": metrics,
        "note": (
            "误判率 = FP ÷ (FP + TN)，漏判率 = FN ÷ (FN + TP)；"
            "复核集人工结论为样本级，合成占比在有效样本 <30 时不出占比（§7.4）。"
        ),
    }
