"""二期数据面：数据快照、GEN 文本/图像检测器、REL 表格扫描（设计 §4–§5）。"""

from __future__ import annotations

import base64
import struct
import uuid
import zlib

import pytest

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _uid() -> str:
    return uuid.uuid4().hex[:10]


def _post(client, url: str, body: dict | None = None, headers: dict | None = None) -> dict:
    resp = client.post(url, json=body, headers=headers or H)
    assert resp.status_code in (200, 201, 202), f"{url} → {resp.status_code}: {resp.text[:400]}"
    return resp.json()["data"]


def _dataset(client, data_class: str = "internal", node_id: str | None = None) -> str:
    suffix = _uid()
    if node_id is None:
        node = _post(
            client,
            "/api/v1/ops/nodes",
            {"node_id": f"p2b-node-{suffix}", "name": "数据面节点", "kind": "node", "domains": ["前沿材料"]},
        )
        node_id = node["node_id"]
    ds = _post(
        client,
        "/api/v1/trace/datasets",
        {
            "node_id": node_id,
            "domain": "frontier",
            "title": f"数据面数据集 {suffix}",
            "data_class": data_class,
            "fingerprint": "sha256:" + f"{suffix:<0{64}}"[:64],
            "record_count": 12,
        },
    )
    return ds["dataset_id"]


def _chunk(ctype: bytes, data: bytes) -> bytes:
    return len(data).to_bytes(4, "big") + ctype + data + (zlib.crc32(ctype + data) & 0xFFFFFFFF).to_bytes(4, "big")


def _png_b64(text_meta: dict[str, str] | None = None, width: int = 16, height: int = 16) -> str:
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter: none
        for x in range(width):
            rows.extend((x * 16 % 256, y * 16 % 256, 128))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    data = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
    for key, value in (text_meta or {}).items():
        data += _chunk(b"tEXt", key.encode("latin-1") + b"\x00" + value.encode("latin-1"))
    data += _chunk(b"IDAT", zlib.compress(bytes(rows))) + _chunk(b"IEND", b"")
    return base64.b64encode(data).decode()


def _upload(client, dataset_id: str, modality: str, records: list[dict], schema=None) -> dict:
    payload: dict = {"dataset_id": dataset_id, "modality": modality, "records": records}
    if schema is not None:
        payload["schema"] = schema
    return _post(client, "/api/v1/data/snapshots", payload)


def test_snapshot_upload_list_and_get(client):
    dataset_id = _dataset(client)
    snap = _upload(
        client,
        dataset_id,
        "text",
        [{"text": "900℃ 持久寿命 320 h，断口为沿晶。"}, {"text": "950℃ 持久寿命 180 h，断口韧窝。"}],
        schema=[{"name": "text", "type": "string"}],
    )
    assert snap["sample_count"] == 2
    assert snap["storage_key"].startswith("mev/data-snapshot/")

    listed = client.get(f"/api/v1/data/snapshots?dataset_id={dataset_id}", headers=H)
    assert listed.status_code == 200, listed.text
    body = listed.json()["data"]
    assert body["total"] == 1
    assert body["items"][0]["snapshot_id"] == snap["snapshot_id"]

    detail = client.get(f"/api/v1/data/snapshots/{snap['snapshot_id']}", headers=H)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["download_url"].startswith("/api/v1/files/")
    assert data["schema"][0]["name"] == "text"


def test_snapshot_sync_channel_accepts_service_token(client):
    dataset_id = _dataset(client)
    snap = _post(
        client,
        "/api/v1/data/snapshots/sync",
        {
            "dataset_id": dataset_id,
            "modality": "tabular",
            "records": [{"composition.total": 100.0}],
            "source": "data-integration",
        },
    )
    assert snap["sample_count"] == 1
    assert snap["modality"] == "tabular"


def test_snapshot_record_limit_413(client, monkeypatch):
    from app.config import get_settings

    dataset_id = _dataset(client)
    monkeypatch.setattr(get_settings(), "data_snapshot_max_records", 1)
    resp = client.post(
        "/api/v1/data/snapshots",
        json={
            "dataset_id": dataset_id,
            "modality": "text",
            "records": [{"text": "a"}, {"text": "b"}],
        },
        headers=H,
    )
    assert resp.status_code == 413, resp.text
    assert resp.json()["code"].startswith("MEV-DAT-413")


def test_high_value_snapshot_requires_permission(client):
    import asyncio

    from app.auth.core import RequestContext
    from app.common.errors import BizError
    from app.db.engine import new_session
    from app.modules.data import service as data_service
    from app.modules.data.schemas import SnapshotUploadIn

    dataset_id = _dataset(client, data_class="high_value")

    async def _attempt() -> None:
        async with new_session() as session:
            ctx = RequestContext(user_id="", username="plain", permissions=["mateval:evaluate"])
            body = SnapshotUploadIn(dataset_id=dataset_id, modality="text", records=[{"text": "x"}])
            await data_service.create_snapshot(session, ctx=ctx, body=body)

    with pytest.raises(BizError) as excinfo:
        asyncio.run(_attempt())
    assert excinfo.value.status_code == 403


def test_gen_text_and_image_detectors_use_snapshot(client, monkeypatch):
    from app.common import llm

    async def fake_chat(messages, *, json_mode=False, logprobs=False, top_logprobs=0, **kwargs):
        if json_mode:
            return {"content": '{"synthetic_score": 0.82, "reason": "模板化表述"}'}
        if logprobs:
            return {"content": "复述", "logprobs": [{"logprob": -1.9}]}
        return {"content": ""}

    monkeypatch.setattr(llm, "chat", fake_chat)

    dataset_id = _dataset(client)
    _upload(client, dataset_id, "text", [{"text": "试样在 900℃ 下保温 100 h，测得持久寿命 320 h。"}])
    _upload(
        client,
        dataset_id,
        "image",
        [
            {
                "key": "img-1",
                "media_type": "image/png",
                "image_b64": _png_b64({"Software": "Stable Diffusion XL"}),
            }
        ],
    )

    assay = _post(
        client,
        "/api/v1/gen/assays",
        {"dataset_id": dataset_id, "modalities": ["text", "image"], "sample_size": 2},
    )
    assert assay["status"] == "succeeded", assay
    detectors = assay["detector_scores"]["detectors"]
    assert set(detectors) == {
        "text-style-probe",
        "text-perplexity-probe",
        "image-metadata-probe",
        "image-frequency-probe",
    }
    assert detectors["text-style-probe"]["score"] == pytest.approx(0.82)
    assert detectors["image-metadata-probe"]["score"] >= 0.8
    assert detectors["image-frequency-probe"]["score"] is not None
    assert assay["verdict"] in ("suspected", "likely", "generated", "conflict")
    assert assay["detector_scores"]["degraded"] == []


def test_gen_image_missing_snapshot_degrades(client):
    dataset_id = _dataset(client)
    assay = _post(
        client,
        "/api/v1/gen/assays",
        {"dataset_id": dataset_id, "modalities": ["image"], "sample_size": 1},
    )
    # 图像探针全不可评 → 失败并保留 degraded 原因（不伪造分数）
    assert assay["status"] == "failed"
    degraded = assay["detector_scores"]["degraded"]
    assert {d["detector_id"] for d in degraded} == {"image-metadata-probe", "image-frequency-probe"}


def test_rel_table_scan_uses_tabular_snapshot(client):
    dataset_id = _dataset(client)
    records = [{"composition.total": 100.0 + (i % 3) * 0.1, "tensile_strength": 800.0 + i} for i in range(10)]
    records[-1] = {"composition.total": 105.0, "tensile_strength": 1200.0}
    snap = _upload(
        client,
        dataset_id,
        "tabular",
        records,
        schema=[
            {"name": "composition.total", "type": "number", "unit": "wt%"},
            {"name": "tensile_strength", "type": "number", "unit": "MPa"},
        ],
    )

    check = _post(
        client,
        "/api/v1/rel/checks",
        {
            "dataset_id": dataset_id,
            "rule_set_id": "mat.rulepack.superalloy",
            "rule_set_version": "1.3.0",
            "checks": ["constraint", "reference_dev"],
        },
    )
    assert check["status"] == "succeeded"
    assert check["evidence_source"] == "data_snapshot"
    assert check["snapshot_id"] == snap["snapshot_id"]
    assert check["total_records"] == 10
    assert check["violation_count_error"] >= 1
    assert check["violation_count_warn"] >= 1
    assert set(check["applied_rule_ids"]) == {"R-REL-01-07", "R-REL-02-03"}

    detail = client.get(f"/api/v1/rel/checks/{check['check_id']}", headers=H)
    assert detail.status_code == 200, detail.text
    detail_data = detail.json()["data"]
    assert detail_data["evidence_source"] == "data_snapshot"
    assert detail_data["snapshot_id"] == snap["snapshot_id"]

    violations = client.get(f"/api/v1/rel/checks/{check['check_id']}/violations", headers=H)
    assert violations.status_code == 200, violations.text
    rules = {v["rule_id"] for v in violations.json()["data"]["items"]}
    assert rules == {"R-REL-01-07", "R-REL-02-03"}


def test_rel_check_idempotent_replay_keeps_datetime_fields(client):
    """幂等回放要把 datetime 序列化后再落库。

    校核响应自带 create_at/finished_at；JSON 列直接收 dict 会在 PG/SQLite 上抛
    ``Object of type datetime is not JSON serializable``（2026-12-01 现场复现）。
    """
    dataset_id = _dataset(client)
    _upload(
        client,
        dataset_id,
        "tabular",
        [{"tensile_strength": 810.0}, {"tensile_strength": 805.0}],
        schema=[{"name": "tensile_strength", "type": "number", "unit": "MPa"}],
    )
    body = {
        "dataset_id": dataset_id,
        "rule_set_id": "mat.rulepack.superalloy",
        "rule_set_version": "1.3.0",
        "checks": ["constraint"],
    }
    headers = {**H, "Idempotency-Key": f"p2b-idem-{_uid()}"}
    first = _post(client, "/api/v1/rel/checks", body, headers=headers)
    replay = _post(client, "/api/v1/rel/checks", body, headers=headers)
    assert replay["check_id"] == first["check_id"]
    assert replay["created_at"] == first["created_at"]
    assert replay["finished_at"] == first["finished_at"]
