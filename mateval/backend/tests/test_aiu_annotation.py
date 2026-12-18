"""标注质量：卡片口径、来源形态兼容与算子接线（详细设计 §7.6）。

2026.12.3 口径下该卡为 AIU-02（旧字典 2026.12.1/2026.12.2 中是 AIU-03，算子不变）；
分发按 operator_id（aiu-annotation-quality），历史卡按旧算子绑定复算。
指标卡公式是「一致样本 ÷ 抽检样本」；来源可能只给准确率/F1，因此算子的证据顺序是
计数一致率 → 准确率与 F1 加权 → 单项可评（披露缺项）→ 全缺 N/A。
判不了就给 N/A，不拿 0/1 分冒充。
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.modules.aiu.service import normalize_summary

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _post(client, url: str, body: dict) -> dict:
    resp = client.post(url, json=body, headers=H)
    assert resp.status_code in (200, 201, 202), f"{url} → {resp.status_code}: {resp.text[:400]}"
    return resp.json()["data"]


def _dataset(client) -> dict:
    suffix = uuid.uuid4().hex[:10]
    node = _post(
        client,
        "/api/v1/ops/nodes",
        {"node_id": f"aiu03-node-{suffix}", "name": "标注质量节点", "kind": "node", "domains": ["前沿材料"]},
    )
    return _post(
        client,
        "/api/v1/trace/datasets",
        {
            "node_id": node["node_id"],
            "domain": "frontier",
            "title": f"标注质量数据集 {suffix}",
            "data_class": "internal",
            "fingerprint": "sha256:" + f"{suffix:<0{64}}"[:64],
            "record_count": 200,
        },
    )


def _report_audit(client, ds: dict, payload: dict, ref: str | None = None) -> dict:
    return _post(
        client,
        "/api/v1/aiu/dependencies",
        {
            "dataset_id": ds["dataset_id"],
            "dataset_fingerprint": ds["current_fingerprint"],
            "kind": "annotation_audit",
            "source_system": "aiu03-test",
            "source_version": "1.0.0",
            "external_ref": ref or f"ref-{uuid.uuid4().hex[:8]}",
            "payload": payload,
        },
    )


def _run_operator(dataset_id: str, fingerprint: str, indicator: str = "AIU-02"):
    import asyncio

    from app.db.engine import new_session
    from app.modules.engine import operators

    async def _run():
        async with new_session() as session:
            ctx = {
                "dataset_id": dataset_id,
                "dataset_fingerprint": fingerprint,
                "dict_ver": "test",
                "dataset": {},
            }
            card = SimpleNamespace(indicator_id=indicator, version="1.1.0", operator_id="aiu-annotation-quality")
            return await operators.run_operator(session, ctx, card, {})

    return asyncio.run(_run())


# ── 归一化器 ───────────────────────────────────────────────────────────────


def test_normalize_annotation_audit_derives_accuracy_from_counts():
    normalized = normalize_summary("annotation_audit", {"sampled_items": 200, "agreed_samples": 184})

    summary = normalized["summary"]
    assert summary["agreement_rate"] == pytest.approx(0.92)
    assert summary["accuracy"] == pytest.approx(0.92)
    assert summary["sampled_items"] == 200
    assert normalized["missing"] == ["f1"]


def test_normalize_annotation_audit_keeps_declared_accuracy_over_counts():
    normalized = normalize_summary(
        "annotation_audit", {"sampled_items": 200, "agreed_samples": 184, "accuracy": 0.9, "f1": 0.87}
    )

    assert normalized["summary"]["accuracy"] == pytest.approx(0.9)
    assert normalized["summary"]["agreement_rate"] == pytest.approx(0.92)
    assert normalized["missing"] == []


def test_normalize_annotation_audit_without_evidence_lists_missing():
    normalized = normalize_summary("annotation_audit", {})

    assert normalized["summary"] == {}
    assert normalized["missing"] == ["accuracy", "f1"]


def test_normalize_annotation_audit_ignores_zero_sample_count():
    """0 条抽检是「没抽检」，不能算出 0/0 或拿 0 分。"""
    normalized = normalize_summary("annotation_audit", {"sampled_items": 0, "agreed_samples": 0})

    assert "agreement_rate" not in normalized["summary"]
    assert normalized["missing"] == ["accuracy", "f1"]


# ── 算子接线 ───────────────────────────────────────────────────────────────


def test_operator_aiu03_uses_card_agreement_formula(client):
    ds = _dataset(client)
    _report_audit(client, ds, {"sampled_items": 200, "agreed_samples": 190, "f1": 0.9})

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score == pytest.approx(0.95)
    assert result.na_flag is False
    assert result.raw_value["formula"] == "agreed_samples / sampled_items"
    assert result.raw_value["agreement_rate"] == pytest.approx(0.95)
    assert result.rule_hits == ["annotation_disagreement:10"]


def test_operator_aiu03_full_agreement_has_no_hit(client):
    ds = _dataset(client)
    _report_audit(client, ds, {"sampled_items": 50, "agreed_samples": 50})

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score == pytest.approx(1.0)
    assert result.rule_hits == []


def test_operator_aiu03_blends_accuracy_and_f1(client):
    ds = _dataset(client)
    _report_audit(client, ds, {"accuracy": 0.9, "f1": 0.8})

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score == pytest.approx(0.85)
    assert result.raw_value["accuracy"] == pytest.approx(0.9)
    assert result.raw_value["f1"] == pytest.approx(0.8)


def test_operator_aiu03_single_component_discloses_missing(client):
    ds = _dataset(client)
    _report_audit(client, ds, {"accuracy": 0.88})

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score == pytest.approx(0.88)
    assert result.raw_value["missing_component"] == "f1"


def test_operator_aiu03_zero_accuracy_is_scored_not_na(client):
    """0 分是有效结论（全不一致），不能被当成缺失判不可评。"""
    ds = _dataset(client)
    _report_audit(client, ds, {"accuracy": 0.0, "f1": 0.0})

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score == pytest.approx(0.0)
    assert result.na_flag is False


def test_operator_aiu03_without_dependency_is_not_evaluable(client):
    ds = _dataset(client)

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score is None
    assert result.na_flag is True
    assert "标注审计产物" in (result.na_reason or "")


def test_operator_aiu03_without_evidence_is_not_evaluable(client):
    ds = _dataset(client)
    _report_audit(client, ds, {"notes": "只有备注，没有准确率/F1"})

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score is None
    assert result.na_flag is True
    assert "准确率/F1" in (result.na_reason or "")


def test_operator_aiu03_ignores_dependency_of_other_fingerprint(client):
    """指纹不匹配的抽检产物不算「已上报」，按等待上报处理。"""
    ds = _dataset(client)
    _report_audit(client, ds, {"accuracy": 0.99, "f1": 0.99})
    new_fp = "sha256:" + uuid.uuid4().hex + uuid.uuid4().hex
    _post(
        client,
        f"/api/v1/trace/datasets/{ds['dataset_id']}/versions",
        {"fingerprint": new_fp, "record_count": 260, "change_note": "补充样本"},
    )

    result = _run_operator(ds["dataset_id"], new_fp)

    assert result.score is None
    assert result.na_flag is True
