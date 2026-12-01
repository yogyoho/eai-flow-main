"""OntoStudio 本体适配（详细设计 §10.4）：术语归一与单位/量纲约束。

MatEval 不自己维护材料域语义：OntoStudio `materials` 域提供
材料体系 / 性能指标 / 试验标准 / 单位 / 仪器 五类实体与六种关系，MatEval 通过
MCP（`POST {ONTOSTUDIO_BASE_URL}/mcp/ontology`，头 `X-Internal-Auth`）只读消费。
工具契约见 `ontostudio/backend/app/ontology/mcp.py`；本模块只用三个：
`describe_ontology` / `search_objects` / `list_objects`。

降级矩阵（二期 §12.2）：本体未配置 / 不可达 / 响应畸形时，单位归一退回本地
`_LOCAL_UNITS` 别名表（与 `scripts/materials_vocabulary.yaml` 同一口径，故意保持
两处一致的小集合），`source` 如实标注 `ontology|local|exact|unknown`，
不伪造命中，也不阻断 REL 扫描。指标-单位兼容性语义只能由本体判定，
本体不可用时返回 `None`（不可判定）而不是 `False`（误判为违规）。
"""

from __future__ import annotations

import json
import logging
import time
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import httpx

logger = logging.getLogger("mateval.ontology")

MATERIALS_OBJECT = "materials_entity"
MATERIALS_RELATION = "materials_relation"
_MCP_PATH = "/mcp/ontology"

# 本地单位别名表（fold 后的键 → 规范符号）。只收材料评价最常用的一小撮：
# 与 OntoStudio 词表重复是**有意**的——本体不可用时规则扫描仍需确定性结果。
_LOCAL_UNITS: dict[str, str] = {
    "mpa": "MPa",
    "兆帕": "MPa",
    "n/mm2": "MPa",
    "兆帕斯卡": "MPa",
    "gpa": "GPa",
    "吉帕": "GPa",
    "kpa": "kPa",
    "千帕": "kPa",
    "%": "%",
    "百分比": "%",
    "百分数": "%",
    "wt%": "wt%",
    "质量分数": "wt%",
    "质量百分比": "wt%",
    "at%": "at%",
    "原子分数": "at%",
    "原子百分比": "at%",
    "h": "h",
    "小时": "h",
    "hour": "h",
    "s": "s",
    "秒": "s",
    "℃": "℃",
    "°c": "℃",
    "摄氏度": "℃",
    "k": "K",
    "开尔文": "K",
    "μm": "μm",
    "um": "μm",
    "微米": "μm",
    "mm": "mm",
    "毫米": "mm",
    "g/cm3": "g/cm³",
    "g/cm³": "g/cm³",
    "hv": "HV",
    "维氏硬度": "HV",
    "hrc": "HRC",
    "级": "级",
    "grade": "级",
}

# 归一化检索命中数上限与单次调用的类型过滤
_MAX_TERM_LOOKUPS = 16


@dataclass(frozen=True)
class Term:
    """一条归一结果；`source` 决定调用方可信程度（本体 > 本地 > unknown）。"""

    canonical: str
    etype: str | None
    source: str
    entity_id: str | None = None
    confidence: float | None = None
    attrs: dict[str, Any] = field(default_factory=dict)


def _settings():
    from app.config import get_settings

    return get_settings()


def ontology_ready() -> bool:
    """本体适配是否启用（配置齐备即视为可用；可达性在调用时判定）。"""
    s = _settings()
    return bool(getattr(s, "ontology_enabled", True) and s.ontostudio_base_url)


def _base_url() -> str:
    return (_settings().ontostudio_base_url or "").rstrip("/")


def _timeout() -> float:
    return float(getattr(_settings(), "ontology_timeout_seconds", 3.0))


# ── 归一与本地回退（纯函数） ───────────────────────────────────────────────


def fold_unit(value: Any) -> str:
    """单位/术语折叠键：NFKC（全角→半角、µ→μ）+ 去空白 + 小写。"""
    text = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    return "".join(text.split())


def local_unit(value: Any) -> str | None:
    return _LOCAL_UNITS.get(fold_unit(value))


# ── MCP 传输 ──────────────────────────────────────────────────────────────


class OntologyUnavailable(Exception):
    """本体不可达 / 未配置 / 响应畸形。调用方按降级矩阵处理。"""


def _parse_tool_payload(body: dict[str, Any]) -> dict[str, Any] | None:
    """把 MCP `tools/call` 响应拆成工具自身的 JSON。

    工具层把业务结果编码在 `result.content[*].text`（`_ok`/`_err` 包装），
    业务失败以 `success:false` 表达而非 JSON-RPC error——两种都要判。
    """
    if not isinstance(body, dict):
        return None
    if body.get("error"):
        return None
    result = body.get("result")
    if not isinstance(result, dict):
        return None
    if result.get("isError"):
        return None
    content = result.get("content")
    if not isinstance(content, list) or not content:
        return None
    first = content[0]
    text = first.get("text") if isinstance(first, dict) else None
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    if not isinstance(payload, dict) or payload.get("success") is False:
        return None
    return payload


async def call_tool(name: str, arguments: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any] | None:
    """调用 OntoStudio MCP 工具；不可达/畸形返回 None（不抛，便于调用方降级）。"""
    if not ontology_ready():
        return None
    s = _settings()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    token = getattr(s, "ontostudio_internal_token", "") or ""
    if token:
        headers["X-Internal-Auth"] = token
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    try:
        async with httpx.AsyncClient(timeout=timeout or _timeout()) as client:
            resp = await client.post(f"{_base_url()}{_MCP_PATH}", json=body, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("OntoStudio 不可达（%s）：%s", name, exc)
        return None
    if resp.status_code >= 400:
        logger.warning("OntoStudio 工具 %s 失败（HTTP %s）：%s", name, resp.status_code, resp.text[:200])
        return None
    return _parse_tool_payload(resp.json() or {})


async def describe_status() -> dict[str, Any]:
    """本体可用性快照（运维/前端用；不抛异常）。"""
    if not ontology_ready():
        return {"enabled": False, "reachable": False, "reason": "未配置 ONTOSTUDIO_BASE_URL"}
    payload = await call_tool("describe_ontology", {})
    if payload is None:
        return {"enabled": True, "reachable": False, "reason": "请求失败或响应畸形"}
    return {
        "enabled": True,
        "reachable": True,
        "registry_version": payload.get("registry_version"),
        "fingerprint": payload.get("fingerprint"),
        "object_type_count": payload.get("object_type_count"),
        "link_type_count": payload.get("link_type_count"),
    }


# ── 术语归一 ──────────────────────────────────────────────────────────────

_cache: dict[tuple[str, str | None], tuple[float, list[dict[str, Any]] | None]] = {}


def _cache_ttl() -> float:
    return float(getattr(_settings(), "ontology_cache_ttl_seconds", 300))


def _cache_get(key: tuple[str, str | None]) -> list[dict[str, Any]] | None:
    hit = _cache.get(key)
    if not hit:
        return None
    expires_at, rows = hit
    if expires_at < time.monotonic():
        _cache.pop(key, None)
        return None
    return rows


def _cache_put(key: tuple[str, str | None], rows: list[dict[str, Any]] | None) -> None:
    _cache[key] = (time.monotonic() + _cache_ttl(), rows)


def clear_cache() -> None:
    """测试与配置变更后清空（进程内缓存，无跨进程失效问题）。"""
    _cache.clear()


def _fold_text(value: Any) -> str:
    return fold_unit(value)


def _row_matches_term(row: dict[str, Any], term: str) -> int:
    """同义词检索是 ILIKE 子串匹配，这里再做一次精确度排序取最优（2=规范名精确）。"""
    folded = _fold_text(term)
    canon = _fold_text(row.get("canonicalName"))
    norm = _fold_text(row.get("normName"))
    if canon == folded:
        return 2
    if norm and folded and folded in norm:
        return 1
    return 0


async def search_terms(term: str, *, etype: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
    """按原始术语检索 materials 实体（本地缓存 TTL 内复用）。"""
    if not term:
        return []
    key = (_fold_text(term), etype)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    payload = await call_tool(
        "search_objects",
        {"object_type": MATERIALS_OBJECT, "q": str(term), "limit": max(limit, 8)},
    )
    if payload is None:
        _cache_put(key, None)
        return []
    rows = [row for row in payload.get("data") or [] if isinstance(row, dict)]
    if etype:
        rows = [row for row in rows if row.get("etype") == etype]
    rows.sort(key=lambda row: _row_matches_term(row, term), reverse=True)
    rows = rows[:limit]
    _cache_put(key, rows)
    return rows


def _term_from_row(row: dict[str, Any]) -> Term:
    confidence = row.get("confidence")
    return Term(
        canonical=str(row.get("canonicalName") or ""),
        etype=row.get("etype"),
        source="ontology",
        entity_id=str(row.get("id")) if row.get("id") else None,
        confidence=float(confidence) if isinstance(confidence, (int, float)) else None,
        attrs=row.get("attrs") if isinstance(row.get("attrs"), dict) else {},
    )


async def lookup_term(term: str, *, etype: str | None = None) -> Term | None:
    """术语归一：本体优先，单位回退本地别名表；都没有返回 None。"""
    if not term:
        return None
    rows = await search_terms(term, etype=etype)
    for row in rows:
        if row.get("canonicalName"):
            return _term_from_row(row)
    if etype in (None, "unit"):
        canonical = local_unit(term)
        if canonical:
            return Term(canonical=canonical, etype="unit", source="local")
    return None


async def lookup_terms(term: str, *, etype: str | None = None, limit: int = 8) -> tuple[list[Term], str]:
    """返回 (候选列表, source)：source = ontology|local|unknown。"""
    rows = await search_terms(term, etype=etype, limit=limit)
    terms = [_term_from_row(row) for row in rows if row.get("canonicalName")]
    if terms:
        return terms, "ontology"
    if etype in (None, "unit"):
        canonical = local_unit(term)
        if canonical:
            return [Term(canonical=canonical, etype="unit", source="local")], "local"
    return [], "unknown"


# ── 约束求值：单位归一与指标-单位兼容 ─────────────────────────────────────


async def canonicalize_units(values: Iterable[Any]) -> tuple[dict[str, str], str]:
    """把一组原始单位转成规范符号。

    返回 (raw → canonical, source)。`source` 取最强证据：
    `exact`（原样已是规范符号，无需求助）/ `local` / `ontology` / `unknown`。
    未解析的值映射为其折叠键，保证两侧比较口径一致（不会因大小写/空格误报）。
    """
    result: dict[str, str] = {}
    resolved: dict[str, str] = {}
    sources: set[str] = set()
    online = ontology_ready()
    for raw in values:
        if raw is None:
            continue
        text = str(raw)
        if text in result:
            continue
        folded = fold_unit(text)
        if not folded:
            result[text] = text
            sources.add("exact")
            continue
        if folded in resolved:
            result[text] = resolved[folded]
            continue
        if len(resolved) >= _MAX_TERM_LOOKUPS:
            result[text] = folded
            sources.add("unknown")
            continue
        term = await lookup_term(text, etype="unit") if online else None
        if term is not None and term.source == "ontology":
            resolved[folded] = term.canonical
            result[text] = term.canonical
            sources.add("ontology")
            continue
        local = local_unit(text)
        if local:
            resolved[folded] = local
            result[text] = local
            sources.add("local")
            continue
        resolved[folded] = folded
        result[text] = folded
        sources.add("unknown")
    if "ontology" in sources:
        source = "ontology"
    elif "local" in sources:
        source = "local"
    elif "unknown" in sources:
        source = "unknown"
    else:
        source = "exact"
    return result, source


def units_equal(left: str | None, right: str | None, unit_map: dict[str, str] | None) -> bool:
    """按 `canonicalize_units` 的结果比较两个单位是否等价（纯函数，供规则扫描调用）。"""
    a = fold_unit(left)
    b = fold_unit(right)
    if not a or not b:
        return a == b
    if unit_map:
        a = unit_map.get(str(left), a)
        b = unit_map.get(str(right), b)
        return fold_unit(a) == fold_unit(b)
    return a == b


async def unit_equivalent(left: str, right: str) -> tuple[bool, str]:
    """单位等价判定（本体 → 本地 → 折叠比较）。返回 (等价, source)。"""
    unit_map, source = await canonicalize_units([left, right])
    return units_equal(left, right, unit_map), source


async def metric_unit_compatible(metric: str, unit: str) -> tuple[bool | None, str]:
    """指标是否适用该单位：查 `metric --measured_by_unit--> unit` 关系。

    返回 (结论, 依据)。`None` 表示不可判定（本体不可达 / 指标或单位未登记），
    调用方不得当作违规处理——未知不等于不一致。
    """
    if not ontology_ready():
        return None, "ontology_disabled"
    rows = await search_terms(metric, etype="property_metric", limit=3)
    if not rows:
        return None, "metric_not_found"
    metric_row = rows[0]
    metric_id = metric_row.get("id")
    unit_term = await lookup_term(unit, etype="unit")
    if not metric_id or unit_term is None:
        return None, "unit_not_found"
    payload = await call_tool(
        "list_objects",
        {
            "object_type": MATERIALS_RELATION,
            "filters": [
                {"column": "subjectId", "op": "eq", "value": str(metric_id)},
                {"column": "predicate", "op": "eq", "value": "measured_by_unit"},
            ],
            "limit": 20,
        },
    )
    if payload is None:
        return None, "relation_query_failed"
    allowed: set[str] = set()
    for rel in payload.get("data") or []:
        if not isinstance(rel, dict) or not rel.get("objectId"):
            continue
        unit_payload = await call_tool("get_object", {"object_type": MATERIALS_OBJECT, "pk": str(rel["objectId"])})
        target = (unit_payload or {}).get("data")
        if isinstance(target, dict) and target.get("canonicalName"):
            allowed.add(fold_unit(target["canonicalName"]))
    if not allowed:
        return None, "no_declared_unit"
    return fold_unit(unit_term.canonical) in allowed, "ontology"
