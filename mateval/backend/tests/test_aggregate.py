"""聚合公式纯函数测试（详细设计 §7.3 公式表）。

只 import app.modules.engine.aggregate（纯模块，不触碰 ORM 与数据库）。
"""

from __future__ import annotations

from app.modules.engine.aggregate import (
    DimScore,
    ScoredItem,
    build_improvement_plan,
    confidence,
    dim_coverage,
    dim_score,
    evaluate_report,
    evidence_completeness,
    grade,
    indicator_verdict,
    total_coverage,
    total_score,
)


def _item(
    indicator: str, dim: str, weight: float, score: float | None, chain: bool = True, na_reason: str | None = None
) -> ScoredItem:
    return ScoredItem(
        indicator_id=indicator, dim=dim, weight=weight, score=score, chain_complete=chain, na_reason=na_reason
    )


# ── 维度分（N/A 重归一化） ──


def test_dim_score_renormalizes_over_evaluable_only():
    items = [
        _item("TRU-01", "TRU", 0.5, 1.0),
        _item("TRU-02", "TRU", 0.3, None, na_reason="一期未实现"),
        _item("TRU-03", "TRU", 0.2, 0.5),
    ]
    # R⁺ 权重 = 0.7：D = (0.5·1.0 + 0.2·0.5) / 0.7
    assert dim_score(items) == (0.5 * 1.0 + 0.2 * 0.5) / 0.7


def test_dim_score_all_na_returns_none():
    items = [_item("REL-02", "REL", 0.5, None), _item("REL-03", "REL", 0.5, None)]
    assert dim_score(items) is None


def test_dim_score_empty_dimension_returns_none():
    assert dim_score([]) is None


# ── 维度覆盖率 ──


def test_dim_coverage_is_evaluable_weight_share():
    items = [
        _item("TRU-01", "TRU", 0.5, 1.0),
        _item("TRU-02", "TRU", 0.3, None),
        _item("TRU-03", "TRU", 0.2, 0.5),
    ]
    assert dim_coverage(items) == 0.7


def test_dim_coverage_full_when_all_evaluable_and_zero_when_none():
    full = [_item("GEN-01", "GEN", 0.4, 1.0), _item("GEN-02", "GEN", 0.6, 0.2)]
    assert dim_coverage(full) == 1.0
    assert dim_coverage([_item("GEN-01", "GEN", 0.4, None)]) == 0.0
    assert dim_coverage([]) == 0.0


# ── 总分（跳过零覆盖维度） ──


def test_total_score_skips_zero_coverage_dimensions():
    dims = [
        DimScore(dim="TRU", weight=0.5, score=0.8, coverage=1.0),
        DimScore(dim="REL", weight=0.5, score=None, coverage=0.0),
    ]
    # REL 零覆盖不参与：T = 0.8
    assert total_score(dims) == 0.8


def test_total_score_weights_by_dim_weight():
    dims = [
        DimScore(dim="TRU", weight=0.75, score=0.8, coverage=1.0),
        DimScore(dim="REP", weight=0.25, score=0.4, coverage=1.0),
    ]
    assert total_score(dims) == 0.75 * 0.8 + 0.25 * 0.4


def test_total_score_none_when_all_dimensions_uncovered():
    dims = [DimScore(dim="TRU", weight=1.0, score=None, coverage=0.0)]
    assert total_score(dims) is None


# ── 总覆盖率 ──


def test_total_coverage_is_weighted_average():
    dims = [
        DimScore(dim="TRU", weight=0.25, score=0.9, coverage=1.0),
        DimScore(dim="REL", weight=0.75, score=0.9, coverage=0.5),
    ]
    assert total_coverage(dims) == 0.25 * 1.0 + 0.75 * 0.5


def test_total_coverage_zero_without_dimensions():
    assert total_coverage([]) == 0.0


# ── 证据完整度与置信度 ──


def test_evidence_completeness_weighted_over_r_plus():
    items = [
        _item("TRU-01", "TRU", 0.5, 1.0, chain=True),
        _item("TRU-02", "TRU", 0.3, 0.8, chain=False),
        _item("TRU-04", "TRU", 0.2, None),  # N/A 不计入
    ]
    # R⁺ 权重 0.8，其中 0.5 链完整
    assert evidence_completeness(items) == 0.5 / 0.8


def test_evidence_completeness_zero_without_evaluable():
    assert evidence_completeness([_item("X", "TRU", 1.0, None)]) == 0.0


def test_confidence_is_coverage_times_evidence_and_bounded():
    assert confidence(0.8, 0.5) == 0.4
    assert confidence(1.0, 0.0) == 0.0
    assert confidence(0.0, 1.0) == 0.0


# ── 等级与单指标判定 ──


def test_grade_thresholds():
    assert grade(0.90) == "A"
    assert grade(0.8999) == "B"
    assert grade(0.75) == "B"
    assert grade(0.60) == "C"
    assert grade(0.5999) == "D"


def test_grade_gate_hit_or_unscorable_forces_d():
    assert grade(0.99, gate_hit=True) == "D"
    assert grade(None) == "D"


def test_grade_key_downgrade_caps_at_c():
    assert grade(0.95, key_downgrade=True) == "C"
    assert grade(0.80, key_downgrade=True) == "C"
    assert grade(0.65, key_downgrade=True) == "C"


def test_indicator_verdict_mapping():
    assert indicator_verdict(0.9) == "excellent"
    assert indicator_verdict(0.7499) == "pass"
    assert indicator_verdict(0.75) == "good"
    assert indicator_verdict(0.59) == "fail"


# ── 整改计划与报告级聚合 ──


def test_improvement_plan_flags_na_and_failing_items():
    items = [
        _item("REL-02", "REL", 0.5, None, na_reason="一期未实现"),
        _item("TRU-01", "TRU", 0.5, 0.4),
        _item("TRU-02", "TRU", 0.5, 0.9),
    ]
    plan = build_improvement_plan(items)
    by_id = {p["indicator_id"]: p for p in plan}
    assert by_id["REL-02"]["type"] == "missing_input"
    assert by_id["REL-02"]["detail"] == "一期未实现"
    assert by_id["TRU-01"]["type"] == "rectify"
    assert "TRU-02" not in by_id


def test_evaluate_report_composes_all_quantities():
    items = [
        _item("TRU-01", "TRU", 1.0, 0.9),
        _item("REP-01", "REP", 1.0, 0.8),
    ]
    out = evaluate_report(items, {"TRU": 0.5, "REP": 0.5})
    assert out["total_score"] == (0.5 * 0.9 + 0.5 * 0.8)
    assert out["coverage"] == 1.0
    assert out["confidence"] == out["coverage"] * out["evidence_ratio"]
    assert out["limited"] is False
    assert out["grade"] == "B"  # 0.85 ∈ [0.75, 0.90)


def test_evaluate_report_limited_when_coverage_below_threshold():
    items = [_item("TRU-01", "TRU", 1.0, 0.95)]  # 仅 TRU 维度可评
    out = evaluate_report(items, {"TRU": 0.25, "REL": 0.25, "AIU": 0.20, "REP": 0.15, "GEN": 0.15})
    assert out["coverage"] == 0.25
    assert out["limited"] is True


def test_evaluate_report_gate_hit_yields_grade_d():
    items = [_item("TRU-01", "TRU", 1.0, 0.99)]
    out = evaluate_report(items, {"TRU": 1.0}, gate_hit=True)
    assert out["grade"] == "D"


def test_evaluate_report_key_downgrade_caps_grade_and_flags_report():
    items = [
        ScoredItem(
            indicator_id="TRU-01",
            dim="TRU",
            weight=1.0,
            score=0.99,
            chain_complete=True,
            key_downgrade=True,
        )
    ]
    out = evaluate_report(items, {"TRU": 1.0})
    assert out["grade"] == "C"
    assert out["key_downgrade"] is True
