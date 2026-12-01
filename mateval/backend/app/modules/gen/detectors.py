"""GEN 痕迹检测器（详细设计 §7.4 + 指标字典 GEN-02 融合规则）。

一期落地范围（§7.4 一期边界）：
- 数值：numeric-distribution-anomaly / numeric-simulation-signature / numeric-repro-consistency
  —— 纯统计实现，无模型依赖；样本源为复现回传的逐记录偏差（MevReproDeviation，
  一期唯一真实存在的数据集数值样本面）。
- 文本：text-style-probe / text-perplexity-probe —— 走 LLM 直连通道（§10.7）；
  一期无文本样本面（数据快照二期）→ 判不可评；LLM 未配置同样不可评。
- 水印核验与图像探针：not_integrated（设计表保持占位，融合权重为 0）。

统一协议：每个检测器产出 DetectorOutcome（score ∈ [0,1]，**越高越像合成**；
available=False 表示该检测器本次不可评，不参与融合，计入 degraded）。
融合：weighted_logit（model_based 0.5 / statistical 0.3 / watermark 0.2，按可用检测器
重归一）；分档：no_sign <0.35 / suspected 0.35–0.60 / likely 0.60–0.80 / generated >0.80。
检测器异常不阻断鉴定（§12.2：不得阻断流水线）——单检测器失败记 degraded。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.llm import LlmUnavailable
from app.models.rel import MevReproDeviation, MevReproTask

# ── 结果契约 ────────────────────────────────────────────────────────────────


@dataclass
class DetectorOutcome:
    detector_id: str
    modality: str
    category: str  # model_based | statistical | watermark（融合权重类目）
    available: bool = False
    score: float | None = None  # [0,1]，越高越像合成；不可评时 None
    detail: dict[str, Any] = field(default_factory=dict)
    degraded: str | None = None  # 不可评原因（进 degraded 清单）
    sample_scores: list[dict[str, Any]] = field(default_factory=list)


# ── 数值样本收集 ────────────────────────────────────────────────────────────


async def load_numeric_samples(session: AsyncSession, dataset_id: str) -> dict[str, Any]:
    """取同数据集最新成功复现任务的逐记录偏差作为数值样本。

    返回 {"series": {metric: [original 值]}, "pairs": [(original, reproduced)],
    "within_ratio": float|None, "deviation_mean": float|None}；无复现数据 → 空样本。
    """
    task = (
        await session.execute(
            select(MevReproTask)
            .where(MevReproTask.dataset_id == dataset_id, MevReproTask.status == "succeeded")
            .order_by(MevReproTask.created_at.desc(), MevReproTask.task_id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if task is None:
        return {"series": {}, "pairs": [], "within_ratio": None, "deviation_mean": None}

    rows = (
        (await session.execute(select(MevReproDeviation).where(MevReproDeviation.task_id == task.task_id)))
        .scalars()
        .all()
    )
    series: dict[str, list[float]] = {}
    pairs: list[tuple[float, float]] = []
    within = 0

    def _f(v: Any) -> float | None:
        # Numeric 列返回 Decimal，统一转 float
        return float(v) if isinstance(v, (int, float, Decimal)) else None

    for r in rows:
        orig, rep = _f(r.original_value), _f(r.reproduced_value)
        if orig is not None and rep is not None:
            series.setdefault(r.metric, []).append(orig)
            pairs.append((orig, rep))
        within += 1 if r.within_tolerance else 0
    return {
        "series": series,
        "pairs": pairs,
        "within_ratio": (within / len(rows)) if rows else None,
        "deviation_mean": None if task.deviation_mean is None else float(task.deviation_mean),
    }


# ── 统计小工具（纯 Python，无第三方依赖） ───────────────────────────────────


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def _stdev(xs: list[float]) -> float:
    m = _mean(xs)
    if len(xs) < 2:
        return 0.0
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _skew_kurtosis(xs: list[float]) -> tuple[float, float]:
    """样本偏度与超额峰度（峰度-3）；n<3 时 (0, 0)。"""
    n = len(xs)
    if n < 3:
        return 0.0, 0.0
    m = _mean(xs)
    s = _stdev(xs)
    if s == 0:
        return 0.0, 0.0
    skew = sum((x - m) ** 3 for x in xs) / n / s**3
    kurt = sum((x - m) ** 4 for x in xs) / n / s**4 - 3.0
    return skew, kurt


def _decimal_places(x: float) -> int:
    text = repr(float(x))
    if "e" in text or "E" in text:
        return 0
    return len(text.rstrip("0").split(".")[-1]) if "." in text else 0


# ── 探针 1：分布异常（合成数据的规整性特征） ────────────────────────────────


def probe_distribution(values: list[float]) -> float | None:
    """数值分布合成痕迹分：小数位规整 + 重复率 + 步长均匀 + 过正态。样本 <8 不可评。"""
    n = len(values)
    if n < 8:
        return None

    evidence = 0.0
    detail: dict[str, Any] = {"n": n}

    # a) 小数位规整：合成数据常为统一小数位（真实仪器读数有变动）
    places = [_decimal_places(v) for v in values]
    mode_count = max(places.count(p) for p in set(places))
    mode_ratio = mode_count / n
    detail["decimal_mode_ratio"] = round(mode_ratio, 4)
    if mode_ratio > 0.9 and n >= 20:
        evidence += 0.3

    # b) 重复值率：连续物理量几乎不重复
    unique_ratio = len(set(values)) / n
    detail["unique_ratio"] = round(unique_ratio, 4)
    if unique_ratio < 0.95:
        evidence += 0.2

    # c) 步长均匀：相邻差分的变异系数过低（人工/算法造数常见）
    diffs = [abs(values[i + 1] - values[i]) for i in range(n - 1)]
    nonzero = [d for d in diffs if d > 0]
    if len(nonzero) >= 5:
        cv = _stdev(nonzero) / _mean(nonzero)
        detail["diff_cv"] = round(cv, 4)
        if cv < 0.05:
            evidence += 0.3

    # d) 过正态：偏度近 0 且峰度明显偏离（过度规整的"正态"）
    skew, kurt = _skew_kurtosis(values)
    detail["skew"] = round(skew, 4)
    detail["kurtosis"] = round(kurt, 4)
    if abs(skew) < 0.2 and abs(kurt) > 1.2:
        evidence += 0.2

    return min(1.0, round(evidence, 4))


# ── 探针 2：仿真特征（单调与过平滑） ────────────────────────────────────────


def probe_simulation_signature(values: list[float]) -> float | None:
    """仿真/造数痕迹：长单调段 + 差分换向过少。样本 <8 不可评。"""
    n = len(values)
    if n < 8:
        return None

    detail: dict[str, Any] = {"n": n}
    evidence = 0.0

    # a) 全序列单调（真实试验数据有测量波动；仿真曲线常单调）
    sign_changes = sum(1 for i in range(n - 2) if (values[i + 1] - values[i]) * (values[i + 2] - values[i + 1]) < 0)
    turn_rate = sign_changes / max(1, n - 2)
    detail["turn_rate"] = round(turn_rate, 4)
    if turn_rate < 0.1:
        evidence += 0.4
    elif turn_rate < 0.2:
        evidence += 0.2

    # b) 等差/等比步长（算法生成序列的特征）
    diffs = [values[i + 1] - values[i] for i in range(n - 1)]
    nonzero = [abs(d) for d in diffs if d != 0]
    if len(nonzero) >= 5:
        cv = _stdev(nonzero) / _mean(nonzero)
        detail["step_cv"] = round(cv, 4)
        if cv < 0.02:
            evidence += 0.3

    # c) 相对波动过小：极差/均值 < 1%（物理量通常有散布）
    m = abs(_mean(values))
    if m > 0:
        spread = (max(values) - min(values)) / m
        detail["spread_ratio"] = round(spread, 4)
        if spread < 0.01:
            evidence += 0.3

    return min(1.0, round(evidence, 4))


# ── 探针 3：复现一致性 ──────────────────────────────────────────────────────


def probe_repro_consistency(within_ratio: float | None) -> float | None:
    """容差内比例越低越可疑（复现不出来是编造数据的强信号）。无复现任务 → 不可评。"""
    if within_ratio is None:
        return None
    if within_ratio >= 0.95:
        score = 0.05
    elif within_ratio <= 0.5:
        score = 0.7
    else:
        # [0.5, 0.95] 线性插值 0.7 → 0.05
        score = 0.7 - (within_ratio - 0.5) / 0.45 * 0.65
    return round(score, 4)


# ── 文本探针（LLM 通道；一期无文本样本面 → 不可评） ────────────────────────


async def probe_text_style(text_samples: list[str], llm_chat) -> tuple[float | None, str | None, dict]:
    """LLM 判定文本风格（试验记录 vs 生成文本）；输出合成痕迹分。

    text_samples 为空（数据快照二期）或 LLM 不可用 → (None, 原因, detail)。
    """
    if not text_samples:
        return None, "无文本样本面（数据快照二期接入）", {}
    prompt = (
        '判定以下材料数据记录是否为 AI 生成/编造。只输出 JSON：{"synthetic_score": <0-1 小数>,'
        ' "reason": "<≤50字>"}。分数越高越像合成。\n\n' + "\n---\n".join(text_samples[:10])
    )
    try:
        entry = await llm_chat(
            [{"role": "user", "content": prompt}],
            json_mode=True,
            max_tokens=200,
        )
    except LlmUnavailable as exc:
        return None, str(exc), {}
    try:
        import json

        parsed = json.loads(entry["content"])
        return max(0.0, min(1.0, float(parsed["synthetic_score"]))), None, {"reason": parsed.get("reason", "")}
    except (ValueError, KeyError, TypeError):
        return None, "LLM 输出解析失败", {"raw": entry["content"][:200]}


async def probe_text_perplexity(text_samples: list[str], llm_chat) -> tuple[float | None, str | None, dict]:
    """困惑度探针：生成文本困惑度显著低于人类文本（logprobs 通道）。"""
    if not text_samples:
        return None, "无文本样本面（数据快照二期接入）", {}
    joined = "\n".join(text_samples[:3])[:4000]
    try:
        entry = await llm_chat(
            [{"role": "user", "content": f"逐字复述以下文本:\n{joined}"}],
            logprobs=True,
            top_logprobs=1,
            max_tokens=512,
            temperature=0.0,
        )
    except LlmUnavailable as exc:
        return None, str(exc), {}
    from app.common.llm import mean_logprob, perplexity

    lp = mean_logprob(entry)
    if lp is None:
        return None, "端点未返回 logprobs", {}
    ppl = perplexity(lp)
    # 经验分档：ppl < 8 强可疑；< 15 可疑；其余低疑；映射到 [0,1] 合成痕迹分
    score = 0.8 if ppl < 8 else 0.5 if ppl < 15 else 0.15
    return score, None, {"perplexity": round(ppl, 2), "mean_logprob": round(lp, 4)}


# ── 融合与分档（指标字典 GEN-02） ───────────────────────────────────────────

CATEGORY_WEIGHTS = {"model_based": 0.5, "statistical": 0.3, "watermark": 0.2}
VERDICT_BANDS = {"no_sign": 0.35, "suspected": 0.60, "likely": 0.80}  # >0.80 → generated


def fuse(outcomes: list[DetectorOutcome], category_weights: dict[str, float] | None = None) -> float | None:
    """weighted_logit 融合（按可用检测器重归一）；无可用检测器 → None。"""
    usable = [o for o in outcomes if o.available and o.score is not None]
    if not usable:
        return None
    weights = category_weights or CATEGORY_WEIGHTS
    clamped = []
    for o in usable:
        p = min(max(o.score, 1e-4), 1.0 - 1e-4)
        w = weights.get(o.category, 0.1)
        clamped.append((math.log(p / (1 - p)), w))
    total_w = sum(w for _lp, w in clamped)
    if total_w <= 0:
        return None
    fused_logit = sum(lp * w for lp, w in clamped) / total_w
    p = 1 / (1 + math.exp(-fused_logit))
    return round(max(0.0, min(1.0, p)), 4)


def verdict_of(fusion: float | None) -> str:
    """融合分 → 结论档：<0.35 no_sign / <0.60 suspected / <0.80 likely / ≥0.80 generated。"""
    if fusion is None:
        return "not_evaluable"
    if fusion < VERDICT_BANDS["no_sign"]:
        return "no_sign"
    if fusion < VERDICT_BANDS["suspected"]:
        return "suspected"
    if fusion < VERDICT_BANDS["likely"]:
        return "likely"
    return "generated"


def wilson_interval(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson 95% 区间（§7.4 占比口径）；n=0 → (0,0)。"""
    if n <= 0:
        return 0.0, 0.0
    phat = k / n
    denom = 1 + z**2 / n
    center = (phat + z**2 / (2 * n)) / denom
    half = z * math.sqrt(phat * (1 - phat) / n + z**2 / (4 * n**2)) / denom
    return round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)
