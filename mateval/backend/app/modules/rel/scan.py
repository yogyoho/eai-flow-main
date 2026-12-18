"""REL 表格扫描（二期设计 §5.1）：按规则包对数据快照的样本行做列式校验。

一期用复现偏差做降级证据；二期数据快照接入后，优先按规则包扫描表格样本，
违规明细仍写 `mev_rel_violation`（事实表只追加，更正走补偿行）。

支持的规则 kind（与 `VALID_CHECK_KINDS` 对齐）：
- `constraint`：required/not_null/unique；
- `range`：between / gte / lte；
- `reference_dev`：对字段做 median ± sigma·MAD 稳健离群判定（reference=mad）；
- `outlier`：median ± sigma·1.4826·MAD 稳健离群判定（与 REL-04 指标同一口径）；
- `internal_consistency`：equals_field（带容差）；
- `unit_norm`：字段单位与规则声明不一致（单位先经本体/本地别名表归一，
   `MPa`/`Mpa`/`兆帕` 视为同一单位；归一来源见 REL check 的 `unit_source`）；
- `replicate_agreement`：按 group_by 分组的相对极差。

文件末尾的 `*_metric` 函数把同一套扫描口径复算成指标分（REL-02~06 算子使用）：
分母按校核类型各自计算（单位字段数 / 有效数值条数 / 平行样对数 / 关键字段记录数），
不可判定时返回 `score=None` + 原因，绝不把「未知」算作「违规」。
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from app.common.hashing import canonical_json
from app.common.ontology import units_equal


@dataclass
class ScanViolation:
    rule_id: str
    severity: str
    field_path: str | None
    record_fingerprint: str | None
    observed: dict[str, Any]
    expected: dict[str, Any]
    message: str


@dataclass
class ScanResult:
    total: int
    checked: int
    violations: list[ScanViolation] = field(default_factory=list)
    applied_rule_ids: list[str] = field(default_factory=list)
    skipped_rule_ids: list[str] = field(default_factory=list)

    @property
    def error_count(self) -> int:
        return sum(1 for v in self.violations if v.severity == "error")

    @property
    def warn_count(self) -> int:
        return sum(1 for v in self.violations if v.severity == "warn")


def record_fingerprint(record: dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(record).encode("utf-8")).hexdigest()


def _get(record: dict[str, Any], path: str) -> Any:
    if path in record:
        return record[path]
    cur: Any = record
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _median(xs: list[float]) -> float:
    ordered = sorted(xs)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def _mad(xs: list[float]) -> float:
    med = _median(xs)
    return _median([abs(x - med) for x in xs])


def _stdev(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _violation(
    rule: dict[str, Any],
    *,
    field_path: str | None,
    record: dict[str, Any] | None,
    observed: dict[str, Any],
    expected: dict[str, Any],
    message: str,
) -> ScanViolation:
    # 规则包用 warning/info 措辞；库内 CHECK 只允许 error/warn
    raw_severity = str(rule.get("severity") or "warn").lower()
    severity = "error" if raw_severity == "error" else "warn"
    return ScanViolation(
        rule_id=str(rule.get("id") or rule.get("rule_id") or "unknown"),
        severity=severity,
        field_path=field_path,
        record_fingerprint=record_fingerprint(record) if record is not None else None,
        observed=observed,
        expected=expected,
        message=message,
    )


def _scan_range(rule: dict[str, Any], records: list[dict[str, Any]], cond: dict[str, Any]) -> list[ScanViolation]:
    field_path = str(rule.get("field") or "")
    op = str(cond.get("op") or "between")
    lo, hi = _num(cond.get("min")), _num(cond.get("max"))
    out: list[ScanViolation] = []
    for index, record in enumerate(records):
        value = _num(_get(record, field_path))
        if value is None:
            continue
        bad = False
        if op == "between":
            bad = (lo is not None and value < lo) or (hi is not None and value > hi)
        elif op == "gte":
            bad = lo is not None and value < lo
        elif op == "lte":
            bad = hi is not None and value > hi
        if bad:
            out.append(
                _violation(
                    rule,
                    field_path=field_path,
                    record=record,
                    observed={"value": value, "row": index},
                    expected={"op": op, "min": lo, "max": hi, "unit": cond.get("unit")},
                    message=f"{field_path} 超出规则区间",
                )
            )
    return out


def _scan_reference_dev(
    rule: dict[str, Any], records: list[dict[str, Any]], cond: dict[str, Any]
) -> list[ScanViolation]:
    field_path = str(rule.get("field") or "")
    sigma = _num(cond.get("sigma")) or 3.0
    values = [v for v in (_num(_get(r, field_path)) for r in records) if v is not None]
    if len(values) < 3:
        return []
    med = _median(values)
    spread = _mad(values) * 1.4826
    if spread <= 0:
        spread = _stdev(values)
    if spread <= 0:
        return []
    out: list[ScanViolation] = []
    for index, record in enumerate(records):
        value = _num(_get(record, field_path))
        if value is None:
            continue
        if abs(value - med) > sigma * spread:
            out.append(
                _violation(
                    rule,
                    field_path=field_path,
                    record=record,
                    observed={"value": value, "row": index},
                    expected={"median": round(med, 6), "sigma": sigma, "robust_spread": round(spread, 6)},
                    message=f"{field_path} 偏离稳健参考区间（>{sigma}σ）",
                )
            )
    return out


def _scan_constraint(rule: dict[str, Any], records: list[dict[str, Any]], cond: dict[str, Any]) -> list[ScanViolation]:
    field_path = str(rule.get("field") or "")
    op = str(cond.get("op") or "required")
    out: list[ScanViolation] = []
    if op in ("required", "not_null"):
        for index, record in enumerate(records):
            if _get(record, field_path) in (None, ""):
                out.append(
                    _violation(
                        rule,
                        field_path=field_path,
                        record=record,
                        observed={"value": None, "row": index},
                        expected={"op": op},
                        message=f"{field_path} 缺失",
                    )
                )
    elif op == "unique":
        seen: dict[str, int] = {}
        for index, record in enumerate(records):
            key = canonical_json(_get(record, field_path))
            if key in seen:
                out.append(
                    _violation(
                        rule,
                        field_path=field_path,
                        record=record,
                        observed={"value": _get(record, field_path), "row": index},
                        expected={"op": op, "first_row": seen[key]},
                        message=f"{field_path} 重复",
                    )
                )
            else:
                seen[key] = index
    return out


def _scan_outlier(rule: dict[str, Any], records: list[dict[str, Any]], cond: dict[str, Any]) -> list[ScanViolation]:
    field_path = str(rule.get("field") or "")
    sigma = _num(cond.get("sigma")) or 3.0
    values = [v for v in (_num(_get(r, field_path)) for r in records) if v is not None]
    if len(values) < 3:
        return []
    # 与 REL-04 指标同一口径：稳健 MAD（1.4826 缩放），无离散或无 MAD 时退回标准差。
    med = _median(values)
    spread = _mad(values) * 1.4826
    if spread <= 0:
        spread = _stdev(values)
    if spread <= 0:
        return []
    out: list[ScanViolation] = []
    for index, record in enumerate(records):
        value = _num(_get(record, field_path))
        if value is None:
            continue
        deviation = abs(value - med) / spread
        if deviation > sigma:
            out.append(
                _violation(
                    rule,
                    field_path=field_path,
                    record=record,
                    observed={"value": value, "robust_z": round(deviation, 4), "row": index},
                    expected={"median": round(med, 6), "robust_spread": round(spread, 6), "sigma": sigma},
                    message=f"{field_path} 为稳健离群点（>{sigma}σ）",
                )
            )
    return out


def _scan_internal_consistency(
    rule: dict[str, Any], records: list[dict[str, Any]], cond: dict[str, Any]
) -> list[ScanViolation]:
    field_path = str(rule.get("field") or "")
    other = cond.get("other_field")
    if not isinstance(other, str):
        return []
    tolerance = _num(cond.get("tolerance")) or 0.0
    out: list[ScanViolation] = []
    for index, record in enumerate(records):
        a, b = _num(_get(record, field_path)), _num(_get(record, other))
        if a is None or b is None:
            continue
        if abs(a - b) > tolerance:
            out.append(
                _violation(
                    rule,
                    field_path=field_path,
                    record=record,
                    observed={"value": a, "other": b, "row": index},
                    expected={"other_field": other, "tolerance": tolerance},
                    message=f"{field_path} 与 {other} 内部不一致",
                )
            )
    return out


def _scan_unit_norm(
    rule: dict[str, Any], records: list[dict[str, Any]], cond: dict[str, Any], *, unit_map: dict[str, str] | None = None
) -> list[ScanViolation]:
    field_path = str(rule.get("field") or "")
    expected_unit = cond.get("unit")
    if not expected_unit:
        return []
    out: list[ScanViolation] = []
    for index, record in enumerate(records):
        unit = record.get(f"{field_path}_unit") or record.get("unit")
        # unit_map 由调用方（REL service）用本体/本地别名表预先归一；
        # 未给则退回折叠比较（大小写与空白不敏感），不会因书写差异误报。
        if unit is not None and not units_equal(str(unit), str(expected_unit), unit_map):
            out.append(
                _violation(
                    rule,
                    field_path=field_path,
                    record=record,
                    observed={"unit": unit, "row": index},
                    expected={"unit": expected_unit},
                    message=f"{field_path} 单位不规范",
                )
            )
    return out


def _scan_replicate_agreement(
    rule: dict[str, Any], records: list[dict[str, Any]], cond: dict[str, Any]
) -> list[ScanViolation]:
    field_path = str(rule.get("field") or "")
    group_by = cond.get("group_by")
    limit = _num(cond.get("spread_lt")) or 0.05
    if not isinstance(group_by, str):
        return []
    groups: dict[str, list[float]] = {}
    for record in records:
        key = canonical_json(_get(record, group_by))
        value = _num(_get(record, field_path))
        if value is not None:
            groups.setdefault(key, []).append(value)
    out: list[ScanViolation] = []
    for key, values in groups.items():
        if len(values) < 2:
            continue
        mean = abs(sum(values) / len(values))
        spread = (max(values) - min(values)) / mean if mean else float("inf")
        if spread > limit:
            out.append(
                _violation(
                    rule,
                    field_path=field_path,
                    record=None,
                    observed={"group": key, "values": values, "spread": round(spread, 6)},
                    expected={"spread_lt": limit},
                    message=f"同组平行样相对极差超过 {limit}",
                )
            )
    return out


_DISPATCH = {
    "range": _scan_range,
    "reference_dev": _scan_reference_dev,
    "constraint": _scan_constraint,
    "outlier": _scan_outlier,
    "internal_consistency": _scan_internal_consistency,
    "unit_norm": _scan_unit_norm,
    "replicate_agreement": _scan_replicate_agreement,
}

# 规则包 kind → 接口 checks 取值（range 属值域约束，归 constraint）
_RULE_TO_CHECK = {"range": "constraint"}


def collect_unit_values(records: list[dict[str, Any]], rules: list[dict[str, Any]]) -> list[str]:
    """收集本次扫描涉及的单位（规则期望 + 样本观测），交给本体/本地别名表一次性归一。

    先收集再归一，避免每条规则、每一行各打一次本体：REL check 的单次耗时从 O(行数)
    次远端调用降到 O(不同单位数) 次（上限由 `ontology._MAX_TERM_LOOKUPS` 兜住）。
    """
    values: list[str] = []
    seen: set[str] = set()

    def _add(value: Any) -> None:
        if value is None:
            return
        text = str(value)
        if text and text not in seen:
            seen.add(text)
            values.append(text)

    for rule in rules:
        if str(rule.get("kind") or "") != "unit_norm":
            continue
        cond = rule.get("condition") or {}
        _add(cond.get("unit"))
        field_path = str(rule.get("field") or "")
        for record in records:
            _add(record.get(f"{field_path}_unit") or record.get("unit"))
    return values


def scan_records(
    records: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    checks: list[str],
    *,
    unit_map: dict[str, str] | None = None,
) -> ScanResult:
    """按启用的校核类型执行规则；未匹配到实现或规则的规则 id 记 skipped。"""
    result = ScanResult(total=len(records), checked=len(records))
    wanted = set(checks)
    for rule in rules:
        kind = str(rule.get("kind") or "")
        rule_id = str(rule.get("id") or rule.get("rule_id") or "")
        handler = _DISPATCH.get(kind)
        check_kind = _RULE_TO_CHECK.get(kind, kind)
        if check_kind not in wanted or handler is None:
            if rule_id:
                result.skipped_rule_ids.append(rule_id)
            continue
        if rule_id:
            result.applied_rule_ids.append(rule_id)
        if kind == "unit_norm":
            result.violations.extend(handler(rule, records, rule.get("condition") or {}, unit_map=unit_map))
        else:
            result.violations.extend(handler(rule, records, rule.get("condition") or {}))
    return result


# ── 指标口径（REL-02~05 算子） ──────────────────────────────────────────────
#
# 校核任务（mev_rel_check）只落「违规明细」，没有各校核类型的独立分母；而指标卡
# 要的是通过率/一致率，分母必须按校核类型各自计算（单位字段数、有效数值条数、
# 平行样对数）。因此算子读取最近表格快照与规则包后，在内存里按同一套扫描口径
# 复算指标分，不把「未知/不可判定」算成违规，也不拿统计值冒充参考值。

# 指标卡 na_rule：记录数 < 8 时不做离群判定（详细设计 §5.3）
MIN_OUTLIER_RECORDS = 8

REL_KIND_BY_INDICATOR = {
    "REL-03": "replicate_agreement",
    "REL-04": "outlier",
    "REL-05": "unit_norm",
}

# REL-01 只统计约束族违规；偏离/离群/单位类分别归 REL-02/04/05，避免维度内重复扣分。
CONSTRAINT_KINDS = frozenset({"constraint", "range", "internal_consistency"})


@dataclass
class MetricOutcome:
    """单指标的扫描结论：score=None 即不可评（绝不伪造分数）。"""

    indicator_id: str
    score: float | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None
    hits: list[str] = field(default_factory=list)


def rule_kind_map(rules: list[dict[str, Any]]) -> dict[str, str]:
    """rule_id → kind；用于把违规明细按校核类型归到对应指标。"""
    out: dict[str, str] = {}
    for rule in rules:
        rule_id = str(rule.get("id") or rule.get("rule_id") or "")
        if rule_id:
            out[rule_id] = str(rule.get("kind") or "")
    return out


def rules_of_kind(rules: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [r for r in rules if str(r.get("kind") or "") == kind]


def replicate_agreement_metric(records: list[dict[str, Any]], rules: list[dict[str, Any]]) -> MetricOutcome:
    """REL-03：组内任意两平行样落在重复性限内的比例 = within_pairs / total_pairs。"""
    kind_rules = rules_of_kind(rules, "replicate_agreement")
    if not kind_rules:
        return MetricOutcome("REL-03", reason="规则包未定义重复测量规则（补配置即可评）")
    total_pairs = 0
    within_pairs = 0
    used: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for rule in kind_rules:
        field_path = str(rule.get("field") or "")
        cond = rule.get("condition") or {}
        group_by = cond.get("group_by")
        limit = _num(cond.get("spread_lt")) or 0.05
        if not isinstance(group_by, str) or not group_by:
            skipped.append({"rule_id": rule.get("id"), "reason": "未声明 group_by"})
            continue
        groups: dict[str, list[float]] = {}
        missing_group = 0
        for record in records:
            value = _num(_get(record, field_path))
            if value is None:
                continue
            group_value = _get(record, group_by)
            # 缺分组值的记录不能与别的记录凑成一对（否则 null 会被当成一个组）
            if group_value is None or (isinstance(group_value, str) and not group_value.strip()):
                missing_group += 1
                continue
            groups.setdefault(canonical_json(group_value), []).append(value)
        group_count = 0
        for values in groups.values():
            if len(values) < 2:
                continue
            group_count += 1
            for a, b in combinations(values, 2):
                total_pairs += 1
                base = (abs(a) + abs(b)) / 2
                spread = abs(a - b) / base if base else float("inf")
                if spread <= limit:
                    within_pairs += 1
        used.append(
            {
                "rule_id": rule.get("id"),
                "field": field_path,
                "group_by": group_by,
                "spread_lt": limit,
                "groups": group_count,
                "missing_group": missing_group,
            }
        )
    detail = {"rules": used, "skipped": skipped, "total_pairs": total_pairs, "within_pairs": within_pairs}
    if total_pairs <= 0:
        return MetricOutcome("REL-03", detail=detail, reason="无重复测量记录（同组少于 2 条）")
    return MetricOutcome("REL-03", within_pairs / total_pairs, detail=detail)


def outlier_metric(records: list[dict[str, Any]], rules: list[dict[str, Any]]) -> MetricOutcome:
    """REL-04：稳健离群（median ± sigma·1.4826·MAD）标记比例，得分 = 1 − 离群率。"""
    kind_rules = rules_of_kind(rules, "outlier")
    if not kind_rules:
        return MetricOutcome("REL-04", reason="规则包未定义离群检测规则（补配置即可评）")
    total = 0
    flagged = 0
    used: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for rule in kind_rules:
        field_path = str(rule.get("field") or "")
        cond = rule.get("condition") or {}
        sigma = _num(cond.get("sigma")) or 3.0
        values = [v for v in (_num(_get(r, field_path)) for r in records) if v is not None]
        if len(values) < MIN_OUTLIER_RECORDS:
            skipped.append(
                {"rule_id": rule.get("id"), "reason": f"有效数值不足 {MIN_OUTLIER_RECORDS} 条，不做离群判定"}
            )
            continue
        med = _median(values)
        spread = _mad(values) * 1.4826
        if spread <= 0:
            spread = _stdev(values)
        if spread <= 0:
            skipped.append({"rule_id": rule.get("id"), "reason": "数值无离散度，无法判定离群"})
            continue
        bad = sum(1 for v in values if abs(v - med) > sigma * spread)
        total += len(values)
        flagged += bad
        used.append(
            {
                "rule_id": rule.get("id"),
                "field": field_path,
                "sigma": sigma,
                "median": round(med, 6),
                "robust_spread": round(spread, 6),
                "evaluated": len(values),
                "flagged": bad,
            }
        )
    detail = {"rules": used, "skipped": skipped, "evaluated": total, "outliers": flagged}
    if total <= 0:
        return MetricOutcome("REL-04", detail=detail, reason="有效数值记录不足，无法判定离群")
    hits = [f"outlier:{flagged}"] if flagged else []
    return MetricOutcome("REL-04", 1.0 - flagged / total, detail=detail, hits=hits)


def unit_norm_metric(
    records: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    *,
    unit_map: dict[str, str] | None = None,
) -> MetricOutcome:
    """REL-05：单位可解析且等于规则声明单位的字段比例（术语归一随后续词表扩展）。"""
    kind_rules = rules_of_kind(rules, "unit_norm")
    if not kind_rules:
        return MetricOutcome("REL-05", reason="规则包未定义单位规范规则（补配置即可评）")
    total = 0
    violations = 0
    used: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for rule in kind_rules:
        field_path = str(rule.get("field") or "")
        expected_unit = (rule.get("condition") or {}).get("unit")
        if not expected_unit:
            skipped.append({"rule_id": rule.get("id"), "reason": "未声明期望单位"})
            continue
        field_total = 0
        field_bad = 0
        for record in records:
            unit = record.get(f"{field_path}_unit") or record.get("unit")
            if unit is None or str(unit).strip() == "":
                continue
            field_total += 1
            if not units_equal(str(unit), str(expected_unit), unit_map):
                field_bad += 1
        total += field_total
        violations += field_bad
        used.append(
            {
                "rule_id": rule.get("id"),
                "field": field_path,
                "unit": expected_unit,
                "evaluated": field_total,
                "violations": field_bad,
            }
        )
    detail = {"rules": used, "skipped": skipped, "evaluated": total, "violations": violations}
    if total <= 0:
        return MetricOutcome("REL-05", detail=detail, reason="无数值型字段的单位可校验（模板未声明单位）")
    hits = [f"unit_violation:{violations}"] if violations else []
    return MetricOutcome("REL-05", 1.0 - violations / total, detail=detail, hits=hits)


def key_field_metric(records: list[dict[str, Any]], rules: list[dict[str, Any]]) -> MetricOutcome:
    """REL-06：关键字段完整性 = 关键字段（required/not_null 约束字段）全部非空的记录比例。

    关键字段集合来自规则包的 constraint 族声明（op ∈ required/not_null）；规则包没有
    声明任何关键字段时判不可评（补配置即可评），绝不把「没声明」当成「全部完整」。
    """
    if not records:
        return MetricOutcome("REL-06", reason="数据快照未接入")
    fields: list[str] = []
    for rule in rules:
        if str(rule.get("kind") or "") != "constraint":
            continue
        op = str((rule.get("condition") or {}).get("op") or "required")
        field_path = str(rule.get("field") or "")
        if op in ("required", "not_null") and field_path and field_path not in fields:
            fields.append(field_path)
    if not fields:
        return MetricOutcome("REL-06", reason="规则包未定义关键字段约束（required/not_null），补配置即可评")

    def _blank(value: Any) -> bool:
        if value is None:
            return True
        if isinstance(value, str):
            return not value.strip()
        if isinstance(value, (list, dict)):
            return len(value) == 0
        return False

    total = len(records)
    complete = 0
    missing_counts: dict[str, int] = {f: 0 for f in fields}
    for record in records:
        missing = [f for f in fields if _blank(_get(record, f))]
        if not missing:
            complete += 1
        else:
            for f in missing:
                missing_counts[f] += 1
    detail = {"fields": fields, "complete_records": complete, "total_records": total, "missing_counts": missing_counts}
    if complete == total:
        return MetricOutcome("REL-06", 1.0, detail=detail)
    incomplete = total - complete
    hits = [f"key_field_missing:{incomplete}"]
    return MetricOutcome("REL-06", complete / total, detail=detail, hits=hits)


def reference_value_metric(
    records: list[dict[str, Any]],
    references: list[dict[str, Any]],
    *,
    unit_map: dict[str, str] | None = None,
) -> MetricOutcome:
    """REL-02：与标准参考值库的归一化平均绝对偏差 MAD_norm，score = 1 / (1 + MAD_norm)。

    σ_ref 取参考值的标准不确定度；缺不确定度的参考值**跳过**而不是当 0（否则偏差恒
    为无穷大）。单位不可换算、试验条件不匹配同样跳过，并在 detail 里如实披露。
    """
    if not records:
        return MetricOutcome("REL-02", reason="数据快照未接入")
    if not references:
        return MetricOutcome("REL-02", reason="参考值库无对应牌号/属性（补录参考值即可评）")
    deviations: list[float] = []
    used: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    unit_skipped = 0
    for ref in references:
        field_path = str(ref.get("template_field") or ref.get("property") or "")
        ref_value = _num(ref.get("value"))
        sigma = _num(ref.get("uncertainty"))
        if not field_path or ref_value is None:
            skipped.append({"reference_id": ref.get("id"), "reason": "缺匹配字段或参考值"})
            continue
        if sigma is None or sigma <= 0:
            skipped.append({"reference_id": ref.get("id"), "reason": "缺标准不确定度，无法归一化偏差"})
            continue
        ref_unit = ref.get("unit")
        conditions = ref.get("conditions") or {}
        samples = 0
        local_devs: list[float] = []
        for record in records:
            # 参考值的试验条件必须与记录一致（子集匹配，与参考值查询口径一致）
            if conditions and any(k in record and record.get(k) != v for k, v in conditions.items()):
                continue
            value = _num(_get(record, field_path))
            if value is None:
                continue
            if ref_unit:
                record_unit = record.get(f"{field_path}_unit") or record.get("unit")
                if record_unit is not None and str(record_unit).strip():
                    if not units_equal(str(record_unit), str(ref_unit), unit_map):
                        unit_skipped += 1
                        continue
            local_devs.append(abs(value - ref_value) / sigma)
            samples += 1
        if samples:
            deviations.extend(local_devs)
            used.append(
                {
                    "reference_id": ref.get("id"),
                    "field": field_path,
                    "reference_value": ref_value,
                    "uncertainty": sigma,
                    "unit": ref_unit,
                    "samples": samples,
                }
            )
    detail = {
        "references": used,
        "skipped": skipped,
        "samples": len(deviations),
        "unit_mismatch_skipped": unit_skipped,
    }
    if not deviations:
        return MetricOutcome(
            "REL-02",
            detail=detail,
            reason="参考值无可比样本（缺字段、单位不一致或缺不确定度；补齐即可评）",
        )
    mad_norm = sum(deviations) / len(deviations)
    detail["mad_norm"] = round(mad_norm, 6)
    # 命中口径：平均偏差超过 1 倍标准不确定度时记一条，供报告下钻；明细始终在 detail。
    hits = [f"reference_deviation:{mad_norm:.4f}"] if mad_norm > 1.0 else []
    return MetricOutcome("REL-02", 1.0 / (1.0 + mad_norm), detail=detail, hits=hits)
