"""OntoStudio 本体适配单测（详细设计 §10.4）。

覆盖三件事：
① MCP 传输：请求形状/鉴权头/畸形与不可达的降级（返回 None，不抛）；
② 术语归一：本体命中 → 本地别名表 → unknown 的降级链与 `source` 标注；
③ 接线：单位等价判定让 `MPa`/`Mpa`/`兆帕` 不再误报，指标-单位不兼容才报。

本体不可达时**不得**把「未知」判成「违规」——`metric_unit_compatible` 返回 None。
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.common import ontology
from app.modules.rel import scan as rel_scan

BASE = "http://onto.test:8005"


@pytest.fixture(autouse=True)
def _clean_cache():
    ontology.clear_cache()
    yield
    ontology.clear_cache()


@pytest.fixture()
def online(monkeypatch):
    """配置齐备的 Settings（可达性由各用例的 call_tool 桩决定）。"""

    settings = ontology._settings()
    monkeypatch.setattr(settings, "ontostudio_base_url", BASE)
    monkeypatch.setattr(settings, "ontostudio_internal_token", "internal-test-token")
    monkeypatch.setattr(settings, "ontology_enabled", True)
    monkeypatch.setattr(settings, "ontology_cache_ttl_seconds", 300)
    return settings


def _entity(**kw):
    row = {
        "id": kw.get("id", "11111111-1111-1111-1111-111111111111"),
        "domain": "materials",
        "etype": kw.get("etype", "unit"),
        "canonicalName": kw.get("canonical", "MPa"),
        "normName": kw.get("norm", "mpa 兆帕"),
        "attrs": kw.get("attrs") or {},
        "confidence": 1.0,
        "status": "active",
    }
    return row


# ── ① 传输层 ──────────────────────────────────────────────────────────────


def test_parse_tool_payload_handles_envelopes():
    def envelope(payload: dict, *, is_error: bool = False) -> dict:
        return {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"isError": is_error, "content": [{"type": "text", "text": json.dumps(payload)}]},
        }

    assert ontology._parse_tool_payload(envelope({"success": True, "data": []})) == {"success": True, "data": []}
    # 业务失败以 success:false 表达——同样按不可用处理，避免调用方把空结果当命中
    assert ontology._parse_tool_payload(envelope({"success": False, "message": "未找到"})) is None
    assert ontology._parse_tool_payload(envelope({"success": True}, is_error=True)) is None
    assert ontology._parse_tool_payload({"error": {"code": -32601}}) is None
    assert ontology._parse_tool_payload({"result": {"content": [{"type": "text", "text": "not-json"}]}}) is None


async def test_call_tool_request_shape_and_auth_header(online, monkeypatch):
    captured: dict = {}

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"success": True, "object_type_count": 9})}]
                },
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            captured.update(url=url, json=json, headers=headers)
            return FakeResponse()

    monkeypatch.setattr(ontology.httpx, "AsyncClient", FakeClient)
    payload = await ontology.call_tool("describe_ontology", {})

    assert payload == {"success": True, "object_type_count": 9}
    assert captured["url"] == f"{BASE}/mcp/ontology"
    assert captured["headers"]["X-Internal-Auth"] == "internal-test-token"
    assert captured["json"]["method"] == "tools/call"
    assert captured["json"]["params"] == {"name": "describe_ontology", "arguments": {}}


async def test_call_tool_unreachable_returns_none(online, monkeypatch):
    class BrokenClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(ontology.httpx, "AsyncClient", BrokenClient)
    assert await ontology.call_tool("describe_ontology", {}) is None
    status = await ontology.describe_status()
    assert status["enabled"] is True and status["reachable"] is False


async def test_call_tool_skipped_when_not_configured(monkeypatch):
    settings = ontology._settings()
    monkeypatch.setattr(settings, "ontostudio_base_url", "")
    called = False

    async def fail(*args, **kwargs):  # pragma: no cover - 不应被调用
        nonlocal called
        called = True
        raise AssertionError("未配置时不得发请求")

    monkeypatch.setattr(ontology.httpx, "AsyncClient", fail)
    assert await ontology.call_tool("describe_ontology", {}) is None
    assert called is False
    status = await ontology.describe_status()
    assert status["enabled"] is False


# ── ② 归一与降级 ──────────────────────────────────────────────────────────


def test_fold_unit_normalizes_fullwidth_and_spaces():
    assert ontology.fold_unit(" ＭＰa ") == "mpa"  # 全角 + 大小写 + 空格
    assert ontology.fold_unit("N / mm2") == "n/mm2"
    assert ontology.fold_unit(None) == ""


async def test_canonicalize_units_local_fallback(online, monkeypatch):
    """本体不可达：常用单位仍由本地别名表归一，source=local（不阻断扫描）。"""

    async def unavailable(*args, **kwargs):
        return None

    monkeypatch.setattr(ontology, "call_tool", unavailable)
    unit_map, source = await ontology.canonicalize_units(["MPa", "Mpa", "兆帕", "psi"])

    assert source == "local"
    assert unit_map == {"MPa": "MPa", "Mpa": "MPa", "兆帕": "MPa", "psi": "psi"}
    assert ontology.units_equal("Mpa", "兆帕", unit_map) is True
    assert ontology.units_equal("psi", "MPa", unit_map) is False


async def test_canonicalize_units_when_disabled_never_calls_ontology(online, monkeypatch):
    """总开关关闭：一次远端调用都不发，仍能用本地表归一。"""

    monkeypatch.setattr(online, "ontology_enabled", False)

    async def fail(*args, **kwargs):  # pragma: no cover - 不应被调用
        raise AssertionError("关闭本体后不得发请求")

    monkeypatch.setattr(ontology, "call_tool", fail)
    unit_map, source = await ontology.canonicalize_units(["GPa", "unknown-unit"])

    assert ontology.ontology_ready() is False
    assert source == "local"
    assert unit_map["GPa"] == "GPa" and unit_map["unknown-unit"] == "unknown-unit"


async def test_canonicalize_units_prefers_ontology(online, monkeypatch):
    """本体命中优先于本地表；source=ontology 表明判定依据来自语义层。"""

    async def fake_call(name, arguments, *, timeout=None):
        assert name == "search_objects"
        assert arguments["object_type"] == ontology.MATERIALS_OBJECT
        return {"success": True, "data": [_entity(canonical="MPa", norm="mpa 兆帕 牛每平方毫米")]}

    monkeypatch.setattr(ontology, "call_tool", fake_call)
    unit_map, source = await ontology.canonicalize_units(["牛每平方毫米"])

    assert source == "ontology"
    assert unit_map["牛每平方毫米"] == "MPa"


async def test_lookup_term_marks_unknown(online, monkeypatch):
    async def empty(*args, **kwargs):
        return {"success": True, "data": []}

    monkeypatch.setattr(ontology, "call_tool", empty)
    term = await ontology.lookup_term("完全没登记的单位", etype="unit")
    assert term is None
    terms, source = await ontology.lookup_terms("完全没登记的单位", etype="unit")
    assert terms == [] and source == "unknown"


async def test_metric_unit_compatible_three_states(online, monkeypatch):
    metric = _entity(id="metric-1", etype="property_metric", canonical="抗拉强度", norm="抗拉强度 tensile_strength")
    unit = _entity(id="unit-1", canonical="MPa", norm="mpa 兆帕")
    other_unit = _entity(id="unit-2", canonical="h", norm="h 小时", etype="unit")

    async def compatible(name, arguments, *, timeout=None):
        if name == "search_objects":
            q = arguments["q"]
            if "抗拉" in q:
                return {"success": True, "data": [metric]}
            if q in ("h", "小时"):
                return {"success": True, "data": [other_unit]}
            return {"success": True, "data": [unit]}
        if name == "list_objects":
            return {"success": True, "data": [{"objectId": "unit-1", "predicate": "measured_by_unit"}]}
        if name == "get_object":
            return {"success": True, "data": unit if arguments["pk"] == "unit-1" else other_unit}
        raise AssertionError(name)

    monkeypatch.setattr(ontology, "call_tool", compatible)
    verdict, basis = await ontology.metric_unit_compatible("抗拉强度", "兆帕")
    assert verdict is True and basis == "ontology"

    verdict, basis = await ontology.metric_unit_compatible("抗拉强度", "h")
    assert verdict is False and basis == "ontology"


async def test_metric_unit_compatible_unavailable_is_unknown(online, monkeypatch):
    """本体不可达 → None（不可判定），调用方不得当作违规。"""

    async def unavailable(*args, **kwargs):
        return None

    monkeypatch.setattr(ontology, "call_tool", unavailable)
    assert await ontology.metric_unit_compatible("抗拉强度", "MPa") == (None, "metric_not_found")

    monkeypatch.setattr(ontology, "ontology_ready", lambda: False)
    assert await ontology.metric_unit_compatible("抗拉强度", "MPa") == (None, "ontology_disabled")


# ── ③ REL 扫描接线 ────────────────────────────────────────────────────────


def test_collect_unit_values_dedupes_rule_and_record_units():
    records = [{"strength_unit": "MPa"}, {"strength_unit": "兆帕"}, {"strength_unit": None}]
    rules = [
        {"id": "R-1", "kind": "unit_norm", "field": "strength", "condition": {"unit": "MPa"}},
        {"id": "R-2", "kind": "range", "field": "strength", "condition": {"unit": "ignored"}},
    ]
    assert rel_scan.collect_unit_values(records, rules) == ["MPa", "兆帕"]


def test_scan_unit_norm_uses_normalized_units():
    records = [
        {"strength": 900, "strength_unit": "Mpa"},
        {"strength": 800, "strength_unit": "兆帕"},
        {"strength": 1, "strength_unit": "h"},
    ]
    rules = [
        {"id": "R-UNIT", "kind": "unit_norm", "severity": "warning", "field": "strength", "condition": {"unit": "MPa"}}
    ]
    unit_map = {"Mpa": "MPa", "兆帕": "MPa"}

    scanned = rel_scan.scan_records(records, rules, ["unit_norm"], unit_map=unit_map)

    assert scanned.applied_rule_ids == ["R-UNIT"]
    assert scanned.warn_count == 1  # 只有 h 不规范；Mpa/兆帕 经归一后等价
    assert scanned.violations[0].observed["unit"] == "h"


def test_scan_unit_norm_without_unit_map_falls_back_to_folded_compare():
    """未做归一（本体禁用且调用方未给映射）时：折叠大小写/空格仍等价，异写不再误报为灾难。"""
    records = [{"strength_unit": " MPa "}]
    rules = [{"id": "R-UNIT", "kind": "unit_norm", "field": "strength", "condition": {"unit": "MPa"}}]
    assert rel_scan.scan_records(records, rules, ["unit_norm"]).violations == []
