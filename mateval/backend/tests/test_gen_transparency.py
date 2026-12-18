"""GEN-02 合成占比透明度：申报占比读数、原型公式与证据驱动切换。

口径（GEN-02@1.1.0）：快照声明 `declared_synthesis_ratio` + 鉴定检出
`synthetic_ratio` 齐备 → 原型公式 `1 − min(1, |d−r| / max(d, 0.01))`；
无申报 → 融合分档代理（一期口径）；都没有 → N/A。公式切换由证据驱动，
不按卡版本分叉，旧数据集历史复算自然走代理口径。
"""

from __future__ import annotations

import uuid

import pytest

from app.modules.gen.transparency import (
    DECLARED_RATIO_KEY,
    declared_vs_detected_score,
    read_declared_ratio,
)

H = {"X-Internal-Auth": "mateval-test-internal-token"}


# ── 纯口径 ─────────────────────────────────────────────────────────────────


def test_read_declared_ratio_accepts_valid_range():
    assert read_declared_ratio({DECLARED_RATIO_KEY: 0.3}) == pytest.approx(0.3)
    assert read_declared_ratio({DECLARED_RATIO_KEY: 0}) == 0.0
    assert read_declared_ratio({DECLARED_RATIO_KEY: 1}) == 1.0


def test_read_declared_ratio_rejects_invalid_or_missing():
    assert read_declared_ratio({DECLARED_RATIO_KEY: 1.5}) is None, "越界视为未声明"
    assert read_declared_ratio({DECLARED_RATIO_KEY: -0.1}) is None
    assert read_declared_ratio({DECLARED_RATIO_KEY: "0.3"}) is None, "字符串不算申报"
    assert read_declared_ratio({DECLARED_RATIO_KEY: True}) is None, "布尔不算申报"
    assert read_declared_ratio({}) is None
    assert read_declared_ratio(None) is None


def test_declared_vs_detected_score_matches_prototype_formula():
    assert declared_vs_detected_score(0.5, 0.5) == pytest.approx(1.0), "申报=检出 → 满分"
    assert declared_vs_detected_score(0.5, 0.6) == pytest.approx(0.8), "|0.5-0.6|/0.5 = 0.2"
    assert declared_vs_detected_score(0.01, 0.9) == pytest.approx(0.0), "分母下限 0.01，偏差封顶"
    assert declared_vs_detected_score(0.005, 0.9) == pytest.approx(0.0), "申报低于下限按下限计"


# ── 算子接线 ───────────────────────────────────────────────────────────────


def _post(client, url: str, body: dict) -> dict:
    resp = client.post(url, json=body, headers=H)
    assert resp.status_code in (200, 201, 202), f"{url} → {resp.status_code}: {resp.text[:400]}"
    return resp.json()["data"]


def _dataset(client) -> dict:
    suffix = uuid.uuid4().hex[:12]
    node = _post(
        client,
        "/api/v1/ops/nodes",
        {"node_id": f"gen2-{suffix}-node", "name": "透明度节点", "kind": "node", "domains": ["前沿材料"]},
    )
    return _post(
        client,
        "/api/v1/trace/datasets",
        {
            "node_id": node["node_id"],
            "domain": "frontier",
            "title": f"透明度数据集 {suffix}",
            "data_class": "internal",
            "fingerprint": "sha256:" + suffix.ljust(64, "0"),
            "record_count": 10,
        },
    )


def _upload_snapshot(client, ds: dict, metadata: dict | None) -> None:
    payload: dict = {"dataset_id": ds["dataset_id"], "modality": "tabular", "records": [{"v": 1}]}
    if metadata is not None:
        payload["metadata"] = metadata
    resp = client.post("/api/v1/data/snapshots", json=payload, headers=H)
    assert resp.status_code == 201, resp.text


def _insert_assay(ds: dict, **fields) -> None:
    from datetime import UTC, datetime

    from app.db.engine import new_session
    from app.models.gen import MevGenAssay

    async def _seed() -> None:
        async with new_session() as session:
            session.add(
                MevGenAssay(
                    assay_id=f"mev.genassay.{uuid.uuid4()}",
                    dataset_id=ds["dataset_id"],
                    dataset_fingerprint=ds["current_fingerprint"],
                    modalities=["numeric"],
                    sample_size=5,
                    random_seed=1,
                    label_check={"compliance": 1.0},
                    created_at=datetime.now(UTC),
                    **fields,
                )
            )
            await session.commit()

    import asyncio

    asyncio.run(_seed())


def _run_gen02(ds: dict) -> object:
    import asyncio
    from types import SimpleNamespace

    from app.db.engine import new_session
    from app.modules.engine import operators

    card = SimpleNamespace(indicator_id="GEN-02", version="1.1.0", operator_id="gen-synthesis-transparency")

    async def _run():
        async with new_session() as session:
            ctx = {
                "dataset_id": ds["dataset_id"],
                "dataset_fingerprint": ds["current_fingerprint"],
                "dict_ver": "test",
                "dataset": {},
            }
            return await operators.run_operator(session, ctx, card, {})

    return asyncio.run(_run())


def test_operator_uses_prototype_formula_when_declared_and_detected(client):
    ds = _dataset(client)
    _upload_snapshot(client, ds, {"declared_synthesis_ratio": 0.5})
    _insert_assay(ds, fusion_score=0.1, synthetic_ratio=0.6, verdict="no_sign", status="succeeded")

    result = _run_gen02(ds)

    assert result.score == pytest.approx(0.8), "|0.5−0.6|/0.5 = 0.2"
    assert result.raw_value["formula"] == "declared_vs_detected"
    assert result.raw_value["declared_synthesis_ratio"] == pytest.approx(0.5)


def test_operator_falls_back_to_proxy_without_declaration(client):
    ds = _dataset(client)
    _insert_assay(ds, fusion_score=0.1, synthetic_ratio=0.6, verdict="no_sign", status="succeeded")

    result = _run_gen02(ds)

    assert result.score == pytest.approx(0.95), "无申报 → 融合分档代理"
    assert result.raw_value["formula"] == "fusion_band_proxy"


def test_operator_invalid_declaration_ignored(client):
    ds = _dataset(client)
    _upload_snapshot(client, ds, {"declared_synthesis_ratio": 1.5})
    _insert_assay(ds, fusion_score=0.1, verdict="no_sign", status="succeeded")

    result = _run_gen02(ds)

    assert result.score == pytest.approx(0.95), "越界申报视为未声明，走代理口径"
    assert result.raw_value["formula"] == "fusion_band_proxy"


def test_operator_declared_without_detected_ratio_falls_back_to_proxy(client):
    """有申报但检出无 synthetic_ratio：缺对账面，回退融合分档代理（不伪造公式结果）。"""
    ds = _dataset(client)
    _upload_snapshot(client, ds, {"declared_synthesis_ratio": 0.5})
    _insert_assay(ds, fusion_score=0.1, verdict="no_sign", status="succeeded")

    result = _run_gen02(ds)

    assert result.score == pytest.approx(0.95)
    assert result.raw_value["formula"] == "fusion_band_proxy"


def test_declared_ratio_reader_reads_latest_snapshot(client):
    ds = _dataset(client)
    _upload_snapshot(client, ds, {"declared_synthesis_ratio": 0.4})
    _upload_snapshot(client, ds, {"declared_synthesis_ratio": 0.7})

    import asyncio

    from app.db.engine import new_session
    from app.modules.engine.operators import _declared_synthesis_ratio

    async def _run():
        async with new_session() as session:
            return await _declared_synthesis_ratio(session, ds["dataset_id"])

    assert asyncio.run(_run()) == pytest.approx(0.7), "取最近一份快照的申报值"
