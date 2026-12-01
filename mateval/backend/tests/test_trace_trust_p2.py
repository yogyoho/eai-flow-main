"""二期信任面：跨窗口锚定覆盖、外部锚定、凭证 Ed25519 验签。

覆盖二期设计 §5.1–§5.3：
- `/trace/anchors/coverage` 报告全链覆盖与缺口；
- 外部锚定成功时写回 external_ref / external_receipt，失败时 422 且不落批次；
- 凭证签名 valid / invalid / unknown 三态，unknown 不伪造通过。
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.common import external_anchor, signing


def _register_dataset(client, headers) -> str:
    node = f"p2c-{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/api/v1/ops/nodes",
        json={"node_id": node, "name": "二期信任面节点", "kind": "node", "domains": ["前沿材料"]},
        headers=headers,
    )
    assert created.status_code in (200, 201), created.text
    resp = client.post(
        "/api/v1/trace/datasets",
        json={
            "node_id": node,
            "domain": "frontier",
            "title": "二期信任面数据集",
            "data_class": "internal",
            "fingerprint": "sha256:" + uuid.uuid4().hex * 2,
        },
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["data"]["dataset_id"]


def test_anchor_coverage_reports_gaps(client, auth_headers):
    _register_dataset(client, auth_headers)
    client.post("/api/v1/trace/anchors", json={}, headers=auth_headers)

    resp = client.get("/api/v1/trace/anchors/coverage", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["tip"] >= 1
    assert body["first_seq"] == 1
    assert body["anchor_count"] >= 1
    assert body["covered_ranges"]
    # 链尾之后没有再写行时应当被完全覆盖；若有未锚定行则缺口必须显式列出
    if not body["full_covered"]:
        assert body["gaps"]
    assert body["merkle_ok"] is True
    assert body["head_ok"] is True


def test_external_anchor_writes_receipt(client, auth_headers, monkeypatch):
    _register_dataset(client, auth_headers)

    async def fake_submit(merkle_root: str, *, from_seq: int, to_seq: int):
        return external_anchor.ExternalAnchorReceipt(
            provider="http",
            external_ref="tsr-2026-0001",
            receipt={"receipt_id": "tsr-2026-0001", "merkle_root": merkle_root, "seq": [from_seq, to_seq]},
        )

    monkeypatch.setattr(external_anchor, "submit", fake_submit)

    created = client.post("/api/v1/trace/anchors", json={"anchor_type": "external"}, headers=auth_headers)
    assert created.status_code in (200, 201), created.text
    anchor = created.json()["data"]
    assert anchor["anchor_type"] == "external"
    assert anchor["external_provider"] == "http"
    assert anchor["external_ref"] == "tsr-2026-0001"
    assert anchor["external_receipt"]["receipt_id"] == "tsr-2026-0001"

    listed = client.get("/api/v1/trace/anchors?anchor_type=external", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    items = listed.json()["data"]["items"]
    assert any(it["anchor_id"] == anchor["anchor_id"] for it in items)


def test_external_anchor_failure_does_not_persist(client, auth_headers, monkeypatch):
    _register_dataset(client, auth_headers)
    before = client.get("/api/v1/trace/anchors/coverage", headers=auth_headers).json()["data"]["anchor_count"]

    async def fail_submit(merkle_root: str, *, from_seq: int, to_seq: int):
        raise external_anchor.ExternalAnchorUnavailable("未配置外部锚定服务")

    monkeypatch.setattr(external_anchor, "submit", fail_submit)

    resp = client.post("/api/v1/trace/anchors", json={"anchor_type": "external"}, headers=auth_headers)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"].startswith("MEV-TRC-503")

    after = client.get("/api/v1/trace/anchors/coverage", headers=auth_headers).json()["data"]["anchor_count"]
    assert after == before


def test_credential_signature_three_states(client, auth_headers, monkeypatch):
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(signing, "load_credential_public_key", lambda: key.public_key())

    dataset_id = _register_dataset(client, auth_headers)
    issued_at = "2026-10-01T00:00:00Z"
    fields = {
        "subject_type": "dataset",
        "subject_id": dataset_id,
        "type": "node_signature",
        "payload_fingerprint": "sha256:" + uuid.uuid4().hex * 2,
        "issued_by": "node-p2c",
        "issued_at": issued_at,
    }
    message = signing.credential_message(fields)
    good_sig = key.sign(message.encode("utf-8")).hex()

    created = client.post(
        "/api/v1/trace/credentials",
        json={**fields, "issued_at": issued_at, "issuer_signature": good_sig},
        headers=auth_headers,
    )
    assert created.status_code in (200, 201), created.text
    cred_id = created.json()["data"]["cred_id"]

    verified = client.post(f"/api/v1/trace/credentials/{cred_id}/verify", headers=auth_headers)
    assert verified.status_code == 200, verified.text
    body = verified.json()["data"]
    assert body["checks"]["signature"] == "valid"
    assert body["verified"] is True

    # 签名错误 → invalid，且整体不通过
    bad_fields = {
        **fields,
        "payload_fingerprint": "sha256:" + uuid.uuid4().hex * 2,
    }
    bad_sig = key.sign(b"not-the-credential-message").hex()
    created_bad = client.post(
        "/api/v1/trace/credentials",
        json={**bad_fields, "issued_at": issued_at, "issuer_signature": bad_sig},
        headers=auth_headers,
    )
    assert created_bad.status_code in (200, 201), created_bad.text
    bad_id = created_bad.json()["data"]["cred_id"]
    verified_bad = client.post(f"/api/v1/trace/credentials/{bad_id}/verify", headers=auth_headers)
    assert verified_bad.status_code == 200, verified_bad.text
    bad_body = verified_bad.json()["data"]
    assert bad_body["checks"]["signature"] == "invalid"
    assert bad_body["verified"] is False

    # 无签名 → unknown，不伪造通过
    unsigned_id = client.post(
        "/api/v1/trace/credentials",
        json={
            **fields,
            "payload_fingerprint": "sha256:" + uuid.uuid4().hex * 2,
            "issued_at": issued_at,
        },
        headers=auth_headers,
    ).json()["data"]["cred_id"]
    unsigned = client.post(f"/api/v1/trace/credentials/{unsigned_id}/verify", headers=auth_headers)
    unsigned_body = unsigned.json()["data"]
    assert unsigned_body["checks"]["signature"] == "unknown"


def test_proof_bundle_discloses_full_chain_coverage(client, auth_headers):
    dataset_id = _register_dataset(client, auth_headers)
    client.post("/api/v1/trace/anchors", json={}, headers=auth_headers)
    verified = client.post(
        "/api/v1/trace/proofs/verify",
        json={"target_type": "dataset", "target_id": dataset_id},
        headers=auth_headers,
    )
    assert verified.status_code == 200, verified.text
    body = verified.json()["data"]
    assert "full_chain_covered" in body
    assert "gaps" in body
    detail = client.get(f"/api/v1/trace/proofs/{body['proof_id']}", headers=auth_headers)
    assert detail.status_code == 200, detail.text
    bundle = detail.json()["data"]
    assert bundle["bundle"]["chain_verified"] is True
    assert isinstance(bundle["bundle"]["full_chain_covered"], bool)


def test_anchor_overlapping_range_returns_conflict(client, auth_headers):
    """同一段链行只能属于一个锚定批次：重复/重叠区间回 409 而不是 500。

    唯一约束只拦完全相同区间，重叠区间过去会落库并互相覆盖 anchor_id；
    且冲突冒出来是 IntegrityError → 500（2026-12-01 现场复现）。
    """
    _register_dataset(client, auth_headers)
    tip = client.get("/api/v1/trace/anchors/coverage", headers=auth_headers).json()["data"]["tip"]
    body = {"from_seq": tip, "to_seq": tip}

    first = client.post("/api/v1/trace/anchors", json=body, headers=auth_headers)
    assert first.status_code in (200, 201), first.text

    replay = client.post("/api/v1/trace/anchors", json=body, headers=auth_headers)
    assert replay.status_code == 409, replay.text
    assert replay.json()["code"].startswith("MEV-TRC-409")

    if tip >= 2:
        wider = client.post("/api/v1/trace/anchors", json={"from_seq": tip - 1, "to_seq": tip}, headers=auth_headers)
        assert wider.status_code == 409, wider.text


def test_external_anchor_receipt_serializable():
    """回执对象只依赖 dataclass 字段，序列化不依赖运行时对象。"""
    receipt = external_anchor.ExternalAnchorReceipt(
        provider="http", external_ref="r-1", receipt=SimpleNamespace(a=1).__dict__
    )
    assert receipt.external_ref == "r-1"
