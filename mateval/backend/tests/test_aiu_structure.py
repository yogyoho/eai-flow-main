"""结构化率：口径、证据优先级与算子接线（详细设计 §7.6）。

结构化率是旧字典（2026.11.1～2026.12.2）的 AIU 卡片算子（aiu-structure-rate），
2026.12.3 收敛后不再有对应卡，实现保留供历史复算；分发按 operator_id。
结构化率的分母只取非结构化来源（text/image/mixed）；tabular 本就是结构化数据。
证据先看快照 `metadata.structured_records`，未声明时用同指纹的表格快照推导。
判不了就 N/A：没有非结构化来源、或没有任何解析/映射产物时不给 0/1 分。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.modules.aiu import structure

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _snap(snapshot_id: str, modality: str, count: int, metadata: dict | None = None) -> dict:
    return {
        "snapshot_id": snapshot_id,
        "modality": modality,
        "sample_count": count,
        "metadata": metadata or {},
        "created_at": datetime.now(UTC),
    }


# ── 纯口径 ─────────────────────────────────────────────────────────────────


def test_structure_metric_uses_declared_structured_records():
    outcome = structure.structure_metric(
        [
            _snap("s1", "text", 10, {"structured_records": 8}),
            _snap("s2", "image", 5, {"structured_records": 4}),
        ]
    )

    assert outcome.score == pytest.approx(0.8)
    assert outcome.detail["evidence"] == "snapshot_metadata"
    assert outcome.detail["total_records"] == 15
    assert outcome.detail["structured_records"] == 12
    assert outcome.hits == ["unstructured_records:3"]


def test_structure_metric_caps_declared_count_at_sample_count():
    """声明值超过样本数按样本数截断，脏数据不能把分数抬到 1 以上。"""
    outcome = structure.structure_metric([_snap("s1", "text", 3, {"structured_records": 10})])

    assert outcome.score == pytest.approx(1.0)
    assert outcome.detail["structured_records"] == 3
    assert outcome.hits == []


def test_structure_metric_ignores_undeclared_and_discloses_them():
    outcome = structure.structure_metric(
        [
            _snap("s1", "text", 10, {"structured_records": 8}),
            _snap("s2", "text", 6),
        ]
    )

    assert outcome.score == pytest.approx(0.8)
    assert outcome.detail["total_records"] == 10
    assert outcome.detail["unevaluable"] == ["s2"]


def test_structure_metric_without_unstructured_source_is_not_evaluable():
    outcome = structure.structure_metric([_snap("t1", "tabular", 100)])

    assert outcome.score is None
    assert "无非结构化来源" in (outcome.reason or "")


def test_structure_metric_without_evidence_is_not_evaluable():
    outcome = structure.structure_metric([_snap("s1", "text", 10)])

    assert outcome.score is None
    assert "解析/映射产物" in (outcome.reason or "")
    assert outcome.detail["evidence"] == "none"


def test_structure_metric_falls_back_to_tabular_product():
    outcome = structure.structure_metric(
        [
            _snap("t1", "tabular", 7),
            _snap("s1", "text", 10),
        ]
    )

    assert outcome.score == pytest.approx(0.7)
    assert outcome.detail["evidence"] == "parsed_snapshot"
    assert outcome.detail["tabular_snapshot_id"] == "t1"
    assert outcome.detail["assumed_parsed"] is True
    assert outcome.detail["structured_records"] == 7


def test_structure_metric_prefers_tabular_with_declared_derived_from():
    """表格快照声明 derived_from 时优先取它，并标注不是推断。"""
    outcome = structure.structure_metric(
        [
            _snap("t-new", "tabular", 10),
            _snap("t-old", "tabular", 6, {"derived_from": "s1"}),
            _snap("s1", "text", 10),
        ]
    )

    assert outcome.score == pytest.approx(0.6)
    assert outcome.detail["tabular_snapshot_id"] == "t-old"
    assert outcome.detail["assumed_parsed"] is False


def test_structure_metric_caps_tabular_product_at_unstructured_total():
    outcome = structure.structure_metric(
        [
            _snap("t1", "tabular", 50),
            _snap("s1", "text", 10),
        ]
    )

    assert outcome.score == pytest.approx(1.0)
    assert outcome.detail["structured_records"] == 10


# ── 算子接线 ───────────────────────────────────────────────────────────────


def _post(client, url: str, body: dict) -> dict:
    resp = client.post(url, json=body, headers=H)
    assert resp.status_code in (200, 201, 202), f"{url} → {resp.status_code}: {resp.text[:400]}"
    return resp.json()["data"]


def _dataset(client) -> dict:
    suffix = uuid.uuid4().hex[:10]
    node = _post(
        client,
        "/api/v1/ops/nodes",
        {"node_id": f"aiu02-node-{suffix}", "name": "结构化率节点", "kind": "node", "domains": ["前沿材料"]},
    )
    return _post(
        client,
        "/api/v1/trace/datasets",
        {
            "node_id": node["node_id"],
            "domain": "frontier",
            "title": f"结构化率数据集 {suffix}",
            "data_class": "internal",
            "fingerprint": "sha256:" + f"{suffix:<0{64}}"[:64],
            "record_count": 10,
        },
    )


def _upload(client, dataset_id: str, modality: str, records: list[dict], metadata: dict | None = None) -> dict:
    payload: dict = {"dataset_id": dataset_id, "modality": modality, "records": records}
    if metadata is not None:
        payload["metadata"] = metadata
    return _post(client, "/api/v1/data/snapshots", payload)


def _insert_snapshot(
    dataset_id: str,
    fingerprint: str,
    modality: str,
    count: int,
    metadata: dict,
) -> str:
    """绕过上传接口直接落一行（用于构造历史指纹快照）。"""
    from app.db.engine import new_session
    from app.models.data import MevDataSnapshot

    snapshot_id = f"mev.data.{uuid.uuid4()}"
    now = datetime.now(UTC)

    async def _seed() -> None:
        async with new_session() as session:
            session.add(
                MevDataSnapshot(
                    snapshot_id=snapshot_id,
                    dataset_id=dataset_id,
                    dataset_fingerprint=fingerprint,
                    modality=modality,
                    sample_count=count,
                    storage_key=f"test/{snapshot_id}",
                    storage_fingerprint="sha256:" + "0" * 64,
                    schema_json=None,
                    metadata_json=metadata,
                    created_at=now,
                )
            )
            await session.commit()

    asyncio.run(_seed())
    return snapshot_id


def _run_operator(dataset_id: str, fingerprint: str, indicator: str, operator_id: str):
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
            card = SimpleNamespace(indicator_id=indicator, version="1.0.0", operator_id=operator_id)
            return await operators.run_operator(session, ctx, card, {})

    return asyncio.run(_run())


def test_operator_aiu02_scores_declared_snapshot(client):
    ds = _dataset(client)
    _upload(
        client,
        ds["dataset_id"],
        "text",
        [{"text": f"样品 {i} 的持久寿命记录"} for i in range(10)],
        metadata={"structured_records": 8},
    )

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"], "AIU-02", "aiu-structure-rate")

    assert result.score == pytest.approx(0.8)
    assert result.na_flag is False
    assert result.raw_value["detail"]["evidence"] == "snapshot_metadata"


def test_operator_aiu02_without_unstructured_source_is_not_evaluable(client):
    ds = _dataset(client)
    _upload(client, ds["dataset_id"], "tabular", [{"strength": 900.0 + i} for i in range(5)])

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"], "AIU-02", "aiu-structure-rate")

    assert result.score is None
    assert result.na_flag is True
    assert "无非结构化来源" in (result.na_reason or "")


def test_operator_aiu02_ignores_snapshots_of_other_fingerprints(client):
    ds = _dataset(client)
    _upload(
        client,
        ds["dataset_id"],
        "text",
        [{"text": f"当前版本样品 {i}"} for i in range(10)],
        metadata={"structured_records": 9},
    )
    _insert_snapshot(
        ds["dataset_id"],
        "sha256:" + "f" * 64,
        "text",
        10,
        {"structured_records": 0},
    )

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"], "AIU-02", "aiu-structure-rate")

    assert result.score == pytest.approx(0.9)
    assert result.raw_value["detail"]["total_records"] == 10


def test_operator_aiu06_accepts_normalized_summary_keys(client):
    """回归：归一化器落 pair_ratio/pair_correct 且外层带 {"summary": ...} 包装。"""
    ds = _dataset(client)
    _post(
        client,
        "/api/v1/aiu/dependencies",
        {
            "dataset_id": ds["dataset_id"],
            "dataset_fingerprint": ds["current_fingerprint"],
            "kind": "modality_alignment",
            "source_system": "aiu02-test",
            "source_version": "1.0.0",
            "external_ref": f"ref-{uuid.uuid4().hex[:8]}",
            "payload": {"total_pairs": 100, "paired": 90, "pair_correct": 0.8},
        },
    )

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"], "AIU-06", "aiu-modality-alignment")

    assert result.score == pytest.approx(0.72)
    assert result.raw_value["pair_rate"] == pytest.approx(0.9)
    assert result.raw_value["correct_rate"] == pytest.approx(0.8)


def test_operator_aiu01_reads_wrapped_summary(client):
    """模板校验产物经归一化落 {"summary": {...}}，模板符合度算子仍能取到通过率。"""
    ds = _dataset(client)
    _post(
        client,
        "/api/v1/aiu/dependencies",
        {
            "dataset_id": ds["dataset_id"],
            "dataset_fingerprint": ds["current_fingerprint"],
            "kind": "template_validation",
            "source_system": "aiu02-test",
            "source_version": "1.0.0",
            "external_ref": f"ref-{uuid.uuid4().hex[:8]}",
            "payload": {"checked_instances": 100, "passed_instances": 95},
        },
    )

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"], "AIU-01", "aiu-template-conformance")

    assert result.score == pytest.approx(0.95)
    assert result.na_flag is False


def test_operator_aiu01_zero_pass_rate_is_scored_not_na(client):
    """0% 通过率是「有分数且为 0」，不能被 `or` 短路成不可评。"""
    ds = _dataset(client)
    _post(
        client,
        "/api/v1/aiu/dependencies",
        {
            "dataset_id": ds["dataset_id"],
            "dataset_fingerprint": ds["current_fingerprint"],
            "kind": "template_validation",
            "source_system": "aiu02-test",
            "source_version": "1.0.0",
            "external_ref": f"ref-{uuid.uuid4().hex[:8]}",
            "payload": {"checked_instances": 20, "passed_instances": 0},
        },
    )

    result = _run_operator(ds["dataset_id"], ds["current_fingerprint"], "AIU-01", "aiu-template-conformance")

    assert result.score == pytest.approx(0.0)
    assert result.na_flag is False
