"""REL 表格扫描（二期设计 §5.1）：按规则包对数据快照的样本行做列式校验。

一期用复现偏差做降级证据；二期数据快照接入后，优先按规则包扫描表格样本，
违规明细仍写 `mev_rel_violation`（事实表只追加，更正走补偿行）。

支持的规则 kind（与 `VALID_CHECK_KINDS` 对齐）：
- `constraint`：required/not_null/unique；
- `range`：between / gte / lte；
- `reference_dev`：对字段做 median ± sigma·MAD 稳健离群判定（reference=mad）；
- `outlier`：zscore_gt；
- `internal_consistency`：equals_field（带容差）；
- `unit_norm`：字段单位与规则声明不一致（单位先经本体/本地别名表归一，
   `MPa`/`Mpa`/`兆帕` 视为同一单位；归一来源见 REL check 的 `unit_source`）；
- `replicate_agreement`：按 group_by 分组的相对极差。
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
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
    mean = sum(values) / len(values)
    sd = _stdev(values)
    if sd <= 0:
        return []
    out: list[ScanViolation] = []
    for index, record in enumerate(records):
        value = _num(_get(record, field_path))
        if value is None:
            continue
        z = abs(value - mean) / sd
        if z > sigma:
            out.append(
                _violation(
                    rule,
                    field_path=field_path,
                    record=record,
                    observed={"value": value, "zscore": round(z, 4), "row": index},
                    expected={"mean": round(mean, 6), "stdev": round(sd, 6), "sigma": sigma},
                    message=f"{field_path} 为统计离群点（z>{sigma}）",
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
