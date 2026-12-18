"""用途受控声明完备度（旧字典 GEN-03 卡，算子 gen-usage-compliance）：契约口径与接线。

2026.12.3 口径下 GEN-03 换为「生成声明一致性」（gen-declaration-consistency），
用途受控卡仅存于旧字典 2026.12.1/2026.12.2，算子保留供历史复算（分发按 operator_id）。
必需项是「允许用途 / 禁用场景 / 隔离存储要求」三项，声明随数据快照 metadata 上报并绑定
指纹。要求触发缺省为高值数据（`data_class=high_value`），快照只能加严不能放行；
不要求、无快照都判 N/A，高值数据有快照但没声明是真实 0 分（不是"未知"）。
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from app.modules.gen import usage

H = {"X-Internal-Auth": "mateval-test-internal-token"}


# ── 纯口径 ─────────────────────────────────────────────────────────────────


def test_read_declaration_prefers_nested_block():
    declaration = usage.read_declaration(
        {
            "usage_declaration": {
                "allowed_purposes": ["材料性能预测"],
                "prohibited_scenarios": ["对外再分发"],
            },
            "isolation_requirement": "tenant",
        }
    )

    assert declaration == {
        "allowed_purposes": ["材料性能预测"],
        "prohibited_scenarios": ["对外再分发"],
        "isolation_requirement": "tenant",
    }


def test_read_declaration_accepts_flat_fields():
    declaration = usage.read_declaration({"allowed_purposes": " 工艺优化 ", "isolation_requirement": "none"})

    assert declaration == {"allowed_purposes": "工艺优化", "isolation_requirement": "none"}


def test_read_declaration_ignores_blank_and_wrong_types():
    declaration = usage.read_declaration(
        {
            "allowed_purposes": "   ",
            "prohibited_scenarios": ["", "  "],
            "isolation_requirement": {"mode": "tenant"},
        }
    )

    assert declaration == {}


def test_is_required_only_tightens():
    assert usage.is_required("high_value", None) == (True, "data_class")
    assert usage.is_required("high_value", False) == (True, "data_class")  # 不能借声明放行
    assert usage.is_required("internal", True) == (True, "snapshot_metadata")
    assert usage.is_required("internal", None) == (False, "none")
    assert usage.is_required("public", False) == (False, "none")


def test_usage_metric_not_required_is_not_evaluable():
    outcome = usage.usage_metric({}, required=False)

    assert outcome.score is None
    assert "未纳入用途声明要求" in (outcome.reason or "")


def test_usage_metric_without_snapshot_is_not_evaluable():
    outcome = usage.usage_metric(None, required=True, requirement_source="data_class")

    assert outcome.score is None
    assert "未接入数据快照" in (outcome.reason or "")


def test_usage_metric_full_declaration_scores_one():
    outcome = usage.usage_metric(
        {
            "allowed_purposes": ["材料性能预测"],
            "prohibited_scenarios": ["对外再分发"],
            "isolation_requirement": "tenant",
        },
        required=True,
        requirement_source="data_class",
    )

    assert outcome.score == pytest.approx(1.0)
    assert outcome.hits == []
    assert outcome.detail["declared_count"] == 3


def test_usage_metric_partial_declaration_flags_missing_fields():
    outcome = usage.usage_metric({"allowed_purposes": ["材料性能预测"]}, required=True)

    assert outcome.score == pytest.approx(1 / 3)
    assert outcome.detail["missing_fields"] == ["prohibited_scenarios", "isolation_requirement"]
    assert outcome.hits == [
        "usage_field_missing:prohibited_scenarios",
        "usage_field_missing:isolation_requirement",
    ]


def test_usage_metric_empty_declaration_scores_zero():
    """有快照但一项未声明 = 完备度 0（真实不合格），不是"未知"。"""
    outcome = usage.usage_metric({}, required=True, snapshot_id="snap-1")

    assert outcome.score == pytest.approx(0.0)
    assert outcome.detail["declared_fields"] == []
    assert len(outcome.hits) == 3


# ── 算子接线 ───────────────────────────────────────────────────────────────


def _post(client, url: str, body: dict) -> dict:
    resp = client.post(url, json=body, headers=H)
    assert resp.status_code in (200, 201, 202), f"{url} → {resp.status_code}: {resp.text[:400]}"
    return resp.json()["data"]


def _dataset(client, data_class: str = "internal") -> dict:
    suffix = uuid.uuid4().hex[:10]
    node = _post(
        client,
        "/api/v1/ops/nodes",
        {"node_id": f"gen03-node-{suffix}", "name": "用途受控节点", "kind": "node", "domains": ["前沿材料"]},
    )
    return _post(
        client,
        "/api/v1/trace/datasets",
        {
            "node_id": node["node_id"],
            "domain": "frontier",
            "title": f"用途受控数据集 {suffix}",
            "data_class": data_class,
            "fingerprint": "sha256:" + f"{suffix:<0{64}}"[:64],
            "record_count": 20,
        },
    )


def _upload_snapshot(client, ds: dict, metadata: dict | None = None) -> dict:
    payload: dict = {
        "dataset_id": ds["dataset_id"],
        "modality": "tabular",
        "records": [{"strength": 900.0 + i} for i in range(5)],
    }
    if metadata is not None:
        payload["metadata"] = metadata
    return _post(client, "/api/v1/data/snapshots", payload)


def _run_operator(dataset_id: str, fingerprint: str, dataset_ctx: dict | None = None):
    from app.db.engine import new_session
    from app.modules.engine import operators

    async def _run():
        async with new_session() as session:
            ctx = {
                "dataset_id": dataset_id,
                "dataset_fingerprint": fingerprint,
                "dict_ver": "test",
                "dataset": dataset_ctx or {},
            }
            card = SimpleNamespace(indicator_id="GEN-03", version="1.1.0", operator_id="gen-usage-compliance")
            return await operators.run_operator(session, ctx, card, {})

    return asyncio.run(_run())


def test_operator_gen03_scores_complete_declaration(client):
    ds = _dataset(client, "high_value")
    _upload_snapshot(
        client,
        ds,
        {
            "usage_declaration": {
                "allowed_purposes": ["材料性能预测", "工艺优化"],
                "prohibited_scenarios": ["对外再分发"],
                "isolation_requirement": "tenant",
            }
        },
    )

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score == pytest.approx(1.0)
    assert result.na_flag is False
    assert result.raw_value["data_class"] == "high_value"
    assert result.raw_value["detail"]["requirement_source"] == "data_class"


def test_operator_gen03_partial_declaration(client):
    ds = _dataset(client, "high_value")
    _upload_snapshot(client, ds, {"allowed_purposes": ["材料性能预测"], "isolation_requirement": "none"})

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score == pytest.approx(2 / 3)
    assert result.rule_hits == ["usage_field_missing:prohibited_scenarios"]


def test_operator_gen03_high_value_without_declaration_scores_zero(client):
    ds = _dataset(client, "high_value")
    _upload_snapshot(client, ds, {"source_note": "只有来源备注"})

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score == pytest.approx(0.0)
    assert result.na_flag is False
    assert len(result.rule_hits) == 3


def test_operator_gen03_not_required_is_not_evaluable(client):
    ds = _dataset(client, "internal")
    _upload_snapshot(client, ds, {})

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score is None
    assert "未纳入用途声明要求" in (result.na_reason or "")


def test_operator_gen03_snapshot_flag_tightens_requirement(client):
    """非高值数据也能被快照声明成「要求用途声明」，这是加严不是放行。"""
    ds = _dataset(client, "internal")
    _upload_snapshot(
        client,
        ds,
        {
            "usage_declaration_required": True,
            "prohibited_scenarios": ["对外再分发"],
        },
    )

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score == pytest.approx(1 / 3)
    assert result.raw_value["detail"]["requirement_source"] == "snapshot_metadata"


def test_operator_gen03_without_snapshot_is_not_evaluable(client):
    ds = _dataset(client, "high_value")

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"])

    assert result.score is None
    assert "未接入数据快照" in (result.na_reason or "")


def test_operator_gen03_uses_dataset_context_without_db_lookup(client):
    """评价任务上下文已带 data_class 时不必再查库（pipeline 正常路径）。"""
    ds = _dataset(client, "high_value")
    _upload_snapshot(client, ds, {"allowed_purposes": ["材料性能预测"]})

    result = _run_operator(
        ds["dataset_id"],
        ds["current_fingerprint"],
        {"data_class": "high_value", "record_count": 20},
    )

    assert result.score == pytest.approx(1 / 3)
    assert result.raw_value["data_class"] == "high_value"


def test_operator_gen03_ignores_declaration_of_other_fingerprint(client):
    """改版后旧版本的声明不算数：用途声明只对当次数据版本有效。"""
    ds = _dataset(client, "high_value")
    _upload_snapshot(
        client,
        ds,
        {
            "allowed_purposes": ["材料性能预测"],
            "prohibited_scenarios": ["对外再分发"],
            "isolation_requirement": "tenant",
        },
    )
    new_fp = "sha256:" + uuid.uuid4().hex + uuid.uuid4().hex
    _post(
        client,
        f"/api/v1/trace/datasets/{ds['dataset_id']}/versions",
        {"fingerprint": new_fp, "record_count": 26, "change_note": "补充样本"},
    )

    result = _run_operator(ds["dataset_id"], new_fp)

    assert result.score is None
    assert "未接入数据快照" in (result.na_reason or "")
