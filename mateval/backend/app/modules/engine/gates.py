"""门控求值（详细设计 §7.3 门控判定 G1–G5）。

声明式 DSL：一条门控规则是
    {"gate": "G1", "name": "凭证伪造", "any": [ {metric, op, value}, ... ]}
或 {"all": [...]}；单个条件形如 {"metric", "op", "value"}。由本模块的安全求值器解释，
不使用 eval。metric 取自算子 raw_value / 采集阶段内置计数的扁平命名空间
（``build_metrics`` 生成，形如 ``credential.invalid_count``、``TRU-04.score``）。

未配置类型为 ``gate`` 的配置集时使用 ``DEFAULT_GATE_RULES``（G2/G3/G5 所需信号
一期不采集，只保留可计算的门控，其余由配置集按需启用）。
"""

from __future__ import annotations

import operator as _op
from typing import Any

_CONDITION_OPS = {
    ">": _op.gt,
    "<": _op.lt,
    "==": _op.eq,
    ">=": _op.ge,
    "<=": _op.le,
}

# 一期可由采集数据直接支撑的内置门控；G2/G3/G5 待相应信号接入后经配置集启用。
DEFAULT_GATE_RULES: list[dict[str, Any]] = [
    {
        "gate": "G1",
        "name": "凭证伪造",
        "any": [{"metric": "credential.invalid_count", "op": ">", "value": 0}],
    },
    {
        "gate": "G4",
        "name": "成规模泄漏/污染",
        "any": [{"metric": "aiu05.risk_score", "op": ">", "value": 0.8}],
    },
]


def condition_hit(condition: dict[str, Any], metrics: dict[str, Any]) -> bool:
    """单条件判定：metric 缺失（None）一律视为不命中，不抛错。"""
    value = metrics.get(condition.get("metric"))
    if value is None:
        return False
    compare = _CONDITION_OPS.get(str(condition.get("op", "")))
    if compare is None:
        return False
    try:
        return bool(compare(float(value), float(condition.get("value"))))
    except (TypeError, ValueError):
        return False


def rule_hit(rule: dict[str, Any], metrics: dict[str, Any]) -> bool:
    """一条门控规则判定：all 全命中 / any 任一命中 / 单条件直写。"""
    if "all" in rule:
        return all(condition_hit(c, metrics) for c in rule["all"])
    if "any" in rule:
        return any(condition_hit(c, metrics) for c in rule["any"])
    return condition_hit(rule, metrics)


def evaluate(rules: list[dict[str, Any]] | None, metrics: dict[str, Any]) -> list[dict[str, Any]]:
    """求值全部规则，返回命中规则的拷贝（写入 task.gate_hits / 报告 gate_hits）。"""
    hits: list[dict[str, Any]] = []
    for rule in rules or []:
        if rule_hit(rule, metrics):
            hits.append(dict(rule))
    return hits


def build_metrics(collect: dict[str, Any], results: list[dict[str, Any]]) -> dict[str, Any]:
    """把采集阶段命名输入与指标结果展开成门控可引用的扁平 metric 空间。

    results 元素形如 {"indicator_id": "TRU-04", "score": 0.9}；
    collect 结构见 pipeline._collect。None 值剔除， DSL 视缺失为不命中。
    """
    metrics: dict[str, Any] = {}

    cred = collect.get("credential_validity") or {}
    metrics["credential.total"] = cred.get("total")
    metrics["credential.invalid_count"] = cred.get("invalid")
    metrics["credential.valid_rate"] = cred.get("rate")

    lineage = collect.get("lineage_completeness") or {}
    metrics["lineage.completeness"] = lineage.get("score") if isinstance(lineage, dict) else lineage

    proof = collect.get("lineage_proof") or {}
    metrics["tru03.proof_missing_count"] = proof.get("missing")

    continuity = collect.get("continuity") or {}
    metrics["tru04.broken_count"] = continuity.get("broken")

    rel = collect.get("rel_check") or {}
    if rel:
        metrics["rel01.violation_error_count"] = rel.get("error")
        metrics["rel01.violation_count"] = (rel.get("error") or 0) + (rel.get("warn") or 0)

    repro = collect.get("repro_snapshot") or {}
    metrics["repro.completeness"] = repro.get("completeness")

    aiu = collect.get("aiu") or {}
    contamination = aiu.get("contamination_check") or {}
    if isinstance(contamination, dict):
        summary = contamination.get("summary") or {}
        metrics["aiu05.risk_score"] = summary.get("risk_score") if isinstance(summary, dict) else None

    for row in results or []:
        indicator = row.get("indicator_id")
        if indicator:
            metrics[f"{indicator}.score"] = row.get("score")

    return {k: v for k, v in metrics.items() if v is not None}
