"""存证锚定与签名（§7.1）：Merkle 根确定性、锚定批次创建、核验结论与签名口径。

- 锚定区间缺省为「上次锚定之后到链尾」；锚定后回填行的 anchor_id；
- 未配置签名密钥时签名留空并标注 missing，不把未签名当已验；
- 配置密钥时 Ed25519 签名可被验签，篡改 Merkle 根后验签失败。
"""

from __future__ import annotations

import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.common import proof, signing


def _register_dataset(client, headers) -> str:
    node = f"an-{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/api/v1/ops/nodes",
        json={"node_id": node, "name": "锚定用例节点", "kind": "node", "domains": ["前沿材料"]},
        headers=headers,
    )
    assert created.status_code in (200, 201), created.text
    resp = client.post(
        "/api/v1/trace/datasets",
        json={
            "node_id": node,
            "domain": "frontier",
            "title": "锚定用例数据集",
            "data_class": "internal",
            "fingerprint": "sha256:" + uuid.uuid4().hex * 2,
        },
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["data"]["dataset_id"]


def test_merkle_root_is_deterministic():
    rows = ["sha256:" + "a" * 64, "sha256:" + "b" * 64, "sha256:" + "c" * 64]
    root = proof.merkle_root(rows)
    assert root == proof.merkle_root(list(rows))
    assert root.startswith("sha256:")
    assert proof.merkle_root(rows[:1]) != root
    assert proof.merkle_root(rows) != proof.merkle_root([*rows, "sha256:" + "d" * 64])


def test_anchor_then_verify_passes(client, auth_headers):
    # 前置数据集让目标区间不是从链首开始，覆盖「区间首行 prev_hash 非空」的边界
    _register_dataset(client, auth_headers)
    dataset_id = _register_dataset(client, auth_headers)

    created = client.post("/api/v1/trace/anchors", json={}, headers=auth_headers)
    assert created.status_code in (200, 201), created.text
    anchor = created.json()["data"]
    assert anchor["first_seq"] >= 1
    assert anchor["last_seq"] >= anchor["first_seq"]
    assert anchor["row_count"] == anchor["last_seq"] - anchor["first_seq"] + 1
    assert anchor["merkle_root"].startswith("sha256:")
    # 测试环境未配置 MATEVAL_SIGNING_KEY_FILE → 诚实标注签名待补
    assert anchor["signature_alg"] == "none"
    assert anchor["signature"] is None
    assert anchor["signature_status"] == "missing"

    verified = client.post(
        "/api/v1/trace/proofs/verify",
        json={"target_type": "dataset", "target_id": dataset_id},
        headers=auth_headers,
    )
    assert verified.status_code == 200, verified.text
    body = verified.json()["data"]
    assert body["verified"] is True, body

    detail = client.get(f"/api/v1/trace/proofs/{body['proof_id']}", headers=auth_headers)
    assert detail.status_code == 200, detail.text
    bundle = detail.json()["data"]
    assert bundle["signature_status"] == "missing"
    assert bundle["bundle"]["chain_verified"] is True
    assert bundle["bundle"]["head_hash_ok"] is True
    assert bundle["merkle_verified"] is True
    assert bundle["bundle"]["merkle_verified"] is True
    assert bundle["bundle"]["signature_status"] == "missing"
    assert len(bundle["bundle"]["anchors"]) >= 1
    assert bundle["bundle"]["anchors"][0]["signature_ok"] is None
    assert bundle["bundle"]["anchors"][0]["merkle_ok"] is True

    # 区间已锚定到链尾：再次缺省锚定没有新行 → 422
    again = client.post("/api/v1/trace/anchors", json={}, headers=auth_headers)
    assert again.status_code == 422


def test_anchor_range_validation(client, auth_headers):
    _register_dataset(client, auth_headers)
    bad = client.post("/api/v1/trace/anchors", json={"from_seq": 5, "to_seq": 2}, headers=auth_headers)
    assert bad.status_code == 422


def test_ed25519_sign_and_verify(monkeypatch):
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(signing, "load_private_key", lambda: key)

    alg, signature = signing.sign("sha256:" + "d" * 64)
    assert alg == "ed25519"
    assert signature
    assert signing.verify_signature("sha256:" + "d" * 64, signature, "ed25519") is True
    assert signing.verify_signature("sha256:" + "e" * 64, signature, "ed25519") is False
    # 未签名或算法不符 → 未知，不当作失败
    assert signing.verify_signature("sha256:" + "d" * 64, None, "none") is None
    assert signing.verify_signature("sha256:" + "d" * 64, signature, "sm2") is None
