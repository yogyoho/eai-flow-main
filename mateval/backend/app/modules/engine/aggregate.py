"""评价聚合（详细设计 §7.3 聚合公式表；§5.3/§5.4 口径在任务书中对应本文件）。

纯函数模块：不 import ORM、不访问数据库，输入是已算分的指标条目与维度权重，
输出是报告的分数、覆盖率、置信度、等级与整改计划。这样 pytest 可直接测试，
pipeline 只负责把数据库行装换成 ``ScoredItem``。

公式（R⁺ = 非"不可评"指标集合，即 score 非空的条目）：

| 量       | 公式                                                        |
| -------- | ----------------------------------------------------------- |
| 维度分   | D_d = Σ_{i∈d∩R⁺} wᵢ·sᵢ ÷ Σ_{i∈d∩R⁺} wᵢ（N/A 重归一化）      |
| 维度覆盖 | cov_d = Σ_{i∈d∩R⁺} wᵢ ÷ Σ_{i∈d} wᵢ                          |
| 总分     | T = Σ_{cov_d>0} W_d·D_d ÷ Σ_{cov_d>0} W_d                   |
| 总覆盖   | cov = Σ_d W_d·cov_d ÷ Σ_d W_d                               |
| 证据完整 | e = 五维 R⁺ 内按权重加权的 chain_complete 占比               |
| 置信度   | C = cov × e                                                 |
| 受限     | cov < 0.60 或 DOC 维度分 < 0.60（受限报告不得发布，只能作草稿并输出补齐项）|
| 等级     | 门控命中 → D；否则 A ≥ 0.90，B ≥ 0.75，C ≥ 0.60，其余 D      |

DOC 为报告级门槛维度（P-18）：DOC 条目不进 `dim_scores`、不参与总分与置信度加权，
单独产出 `doc_score`，低于 `DOC_MIN` 时报告受限。
"""

from __future__ import annotations

from dataclasses import dataclass

# 等级与受限阈值（默认值，可由阈值配置集覆盖后再传入 grade / evaluate_report）
GRADE_THRESHOLDS: dict[str, float] = {"A": 0.90, "B": 0.75, "C": 0.60}
LIMITED_COVERAGE = 0.60
DOC_MIN = 0.60  # P-18：DOC 为报告级门槛维度，低于 0.60 报告受限；NULL 不默认 0
# 单指标判定阈值：优 ≥ 0.90，良 ≥ 0.75，合格 ≥ 0.60，其余不合格
VERDICT_THRESHOLDS: dict[str, float] = {"excellent": 0.90, "good": 0.75, "pass": 0.60}


@dataclass(frozen=True)
class ScoredItem:
    """单指标聚合输入：pipeline 从 mev_indicator_result 行 + 指标卡权重装配。"""

    indicator_id: str
    dim: str
    weight: float
    score: float | None  # None = 不可评（N/A）
    chain_complete: bool = False
    na_reason: str | None = None
    label: str = ""
    key_downgrade: bool = False


@dataclass(frozen=True)
class DimScore:
    """单维度聚合输出。"""

    dim: str
    weight: float
    score: float | None
    coverage: float


def _clip(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _rplus(items: list[ScoredItem]) -> list[ScoredItem]:
    """R⁺：非不可评（可评）的指标集合。"""
    return [i for i in items if i.score is not None]


def dim_score(items: list[ScoredItem]) -> float | None:
    """维度分 D_d：在 R⁺ 内按权重加权平均（N/A 重归一化）；无可评指标 → None。"""
    evaluable = _rplus(items)
    total_weight = sum(i.weight for i in evaluable)
    if total_weight <= 0:
        return None
    return _clip(sum(i.weight * i.score for i in evaluable) / total_weight)


def dim_coverage(items: list[ScoredItem]) -> float:
    """维度覆盖率 cov_d：可评指标权重 ÷ 该维度全部指标权重；维度无指标 → 0。"""
    total_weight = sum(i.weight for i in items)
    if total_weight <= 0:
        return 0.0
    evaluable_weight = sum(i.weight for i in _rplus(items))
    return _clip(evaluable_weight / total_weight)


def total_score(dims: list[DimScore]) -> float | None:
    """总分 T：只对 cov_d>0 且可评的维度按维度权重加权；全部维度不可评 → None。"""
    used = [d for d in dims if d.coverage > 0 and d.score is not None]
    weight_sum = sum(d.weight for d in used)
    if weight_sum <= 0:
        return None
    return _clip(sum(d.weight * d.score for d in used) / weight_sum)


def total_coverage(dims: list[DimScore]) -> float:
    """总覆盖率 cov = Σ W_d·cov_d ÷ Σ W_d。"""
    weight_sum = sum(d.weight for d in dims)
    if weight_sum <= 0:
        return 0.0
    return _clip(sum(d.weight * d.coverage for d in dims) / weight_sum)


def evidence_completeness(items: list[ScoredItem]) -> float:
    """证据完整度 e：R⁺ 内按权重加权的 chain_complete 占比；无可评指标 → 0。"""
    evaluable = _rplus(items)
    weight_sum = sum(i.weight for i in evaluable)
    if weight_sum <= 0:
        return 0.0
    complete_weight = sum(i.weight for i in evaluable if i.chain_complete)
    return _clip(complete_weight / weight_sum)


def confidence(coverage: float, evidence: float) -> float:
    """置信度 C = cov × e，截断到 [0, 1]。"""
    return _clip(coverage * evidence)


def grade(total: float | None, gate_hit: bool = False, key_downgrade: bool = False) -> str:
    """等级映射：门控命中/无可评分 → D；关键项缺失时最高为 C；否则 A/B/C 按阈值。"""
    if gate_hit or total is None:
        return "D"
    result = "D"
    for g in ("A", "B", "C"):
        if total >= GRADE_THRESHOLDS[g]:
            result = g
            break
    if key_downgrade and result in ("A", "B"):
        return "C"
    return result


def indicator_verdict(score: float) -> str:
    """单指标判定：优 ≥ 0.90，良 ≥ 0.75，合格 ≥ 0.60，其余不合格。"""
    clipped = _clip(score)
    for verdict in ("excellent", "good", "pass"):
        if clipped >= VERDICT_THRESHOLDS[verdict]:
            return verdict
    return "fail"


def build_improvement_plan(items: list[ScoredItem]) -> list[dict]:
    """整改计划：由 N/A（补齐输入即可评）与扣分指标（低于合格线）生成。"""
    plan: list[dict] = []
    for i in items:
        if i.score is None:
            plan.append(
                {
                    "indicator_id": i.indicator_id,
                    "type": "missing_input",
                    "action": f"补齐{i.label or i.indicator_id}所需输入后即可评",
                    "detail": i.na_reason or "",
                }
            )
        elif i.score < VERDICT_THRESHOLDS["pass"]:
            plan.append(
                {
                    "indicator_id": i.indicator_id,
                    "type": "rectify",
                    "action": f"整改{i.label or i.indicator_id}对应的薄弱项",
                    "detail": f"当前得分 {i.score:.4f}，低于合格线 {VERDICT_THRESHOLDS['pass']:.2f}",
                }
            )
    return plan


def evaluate_report(items: list[ScoredItem], dim_weights: dict[str, float], gate_hit: bool = False) -> dict:
    """聚合成报告草稿数值：pipeline 据此写 mev_eval_report。

    返回 dim_scores / total_score / coverage / evidence_ratio / confidence /
    limited / grade / improvement_plan；limited=True 时报告状态必须停在 draft。
    """
    dims = [
        DimScore(
            dim=dim,
            weight=float(weight),
            score=dim_score([i for i in items if i.dim == dim]),
            coverage=dim_coverage([i for i in items if i.dim == dim]),
        )
        for dim, weight in dim_weights.items()
    ]
    coverage = total_coverage(dims)
    # 证据完整度只统计五维加权口径的条目：DOC 是报告级门槛维度，不参与加权，
    # 让它稀释置信度会变相把 DOC 计入总分口径（与「不参与加权」冲突）。
    weighted_items = [i for i in items if i.dim in dim_weights]
    evidence = evidence_completeness(weighted_items)
    total = total_score(dims)
    doc_score = dim_score([i for i in items if i.dim == "DOC"])
    key_downgrade = any(i.key_downgrade for i in items)
    return {
        "dim_scores": {d.dim: {"score": d.score, "coverage": d.coverage, "weight": d.weight} for d in dims},
        "doc_score": doc_score,
        "total_score": total,
        "coverage": coverage,
        "evidence_ratio": evidence,
        "confidence": confidence(coverage, evidence),
        "limited": coverage < LIMITED_COVERAGE or (doc_score is not None and doc_score < DOC_MIN),
        "grade": grade(total, gate_hit, key_downgrade),
        "key_downgrade": key_downgrade,
        "improvement_plan": build_improvement_plan(items),
    }
