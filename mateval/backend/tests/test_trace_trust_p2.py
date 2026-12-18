"""二期信任面：跨窗口锚定覆盖、外部锚定、凭证 Ed25519 验签、P0 溯源数据级存证。

覆盖二期设计 §5.1–§5.3 与 PATCH P0：
- `/trace/anchors/coverage` 报告全链覆盖与缺口；
- 外部锚定成功时写回 external_ref / external_receipt，失败时 422 且不落批次；
- 凭证签名 valid / invalid / unknown 三态，unknown 不伪造通过；
- `/lineage/*` 版本谱系、结构化存证（Merkle 复算/凭证校验/幂等）、交叉核验。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.common import external_anchor, proof, signing


def _register_dataset(client, headers, data_class: str = "internal") -> str:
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
            "data_class": data_class,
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


# ── PATCH P0：lineage 版本谱系 / 数据级存证 / 交叉核验 ──────────────────────


def _signer_credential(client, headers, signer_id: str) -> None:
    resp = client.post(
        "/api/v1/trace/credentials",
        json={
            "subject_type": "node",
            "subject_id": signer_id,
            "type": "node_signature",
            "payload_uri": f"urn:mat:test:{signer_id}",
            "payload_fingerprint": "sha256:" + uuid.uuid4().hex * 2,
            "issued_by": "lineage-test",
            "issued_at": "2026-01-01T00:00:00Z",
        },
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text


def test_lineage_events_accept_eleven_event_types_and_sub_type(client, auth_headers):
    dataset_id = _register_dataset(client, auth_headers)
    event_types = (
        "collect",
        "extract",
        "clean",
        "crop",
        "denoise",
        "parse",
        "transform",
        "annotate",
        "evaluate",
        "authorize",
        "publish",
    )
    events = []
    for idx, event_type in enumerate(event_types):
        events.append(
            {
                "edge_id": f"e-{uuid.uuid4().hex[:8]}-{idx}",
                "dataset_id": dataset_id,
                "event_type": event_type,
                "sub_type": "wavelet" if event_type == "denoise" else None,
                "from_ref": f"doc:{idx}",
                "to_ref": f"doc:{idx + 1}",
                "operator": "op-test",
                "operator_version": "1.0.0",
                "actor": "tester",
                "source": "pipeline",
                "input_fingerprint": "sha256:" + uuid.uuid4().hex * 2,
                "output_fingerprint": "sha256:" + uuid.uuid4().hex * 2,
            }
        )
    resp = client.post("/api/v1/trace/lineage/events", json=events, headers=auth_headers)
    assert resp.status_code in (200, 201), resp.text
    body = resp.json()["data"]
    assert body["accepted"] == 11, body
    assert body["rejected"] == []

    listed = client.get(
        f"/api/v1/trace/lineage/events?dataset_id={dataset_id}&event_type=denoise", headers=auth_headers
    )
    assert listed.status_code == 200, listed.text
    items = listed.json()["data"]["items"]
    assert items and items[0]["sub_type"] == "wavelet"


def test_lineage_version_tree_and_validation(client, auth_headers):
    dataset_id = _register_dataset(client, auth_headers)
    created = client.post(
        f"/api/v1/lineage/datasets/{dataset_id}/versions",
        json={
            "parent_version_no": 1,
            "fingerprint": "sha256:" + uuid.uuid4().hex * 2,
            "hash_algo": "sha256",
            "change_summary": "追加第二批试样数据并保持字段口径",
            "change_type": "append",
        },
        headers={**auth_headers, "Idempotency-Key": f"ver-{uuid.uuid4().hex}"},
    )
    assert created.status_code == 201, created.text
    v = created.json()["data"]
    assert v["version_no"] == 2
    assert v["parent_version_no"] == 1
    assert v["change_summary"].startswith("追加第二批")

    short = client.post(
        f"/api/v1/lineage/datasets/{dataset_id}/versions",
        json={
            "fingerprint": "sha256:" + uuid.uuid4().hex * 2,
            "change_summary": "太短",
            "change_type": "append",
        },
        headers=auth_headers,
    )
    assert short.status_code == 422, short.text

    no_type = client.post(
        f"/api/v1/lineage/datasets/{dataset_id}/versions",
        json={
            "fingerprint": "sha256:" + uuid.uuid4().hex * 2,
            "change_summary": "缺少变更类型的合法摘要内容",
        },
        headers=auth_headers,
    )
    assert no_type.status_code == 422, no_type.text

    retract = client.post(
        f"/api/v1/lineage/datasets/{dataset_id}/versions",
        json={
            "fingerprint": "sha256:" + uuid.uuid4().hex * 2,
            "change_summary": "因争议撤回一个批次的数据",
            "change_type": "retract",
        },
        headers=auth_headers,
    )
    assert retract.status_code == 422, retract.text

    listed = client.get(f"/api/v1/lineage/datasets/{dataset_id}/versions", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    body = listed.json()["data"]
    assert body["current_version_no"] == 2
    assert [it["version_no"] for it in body["items"]] == [1, 2]
    assert body["tree"][0]["version_no"] == 1
    assert body["tree"][0]["children"][0]["version_no"] == 2


def test_lineage_proof_merkle_credential_idempotency_and_verify(client, auth_headers):
    dataset_id = _register_dataset(client, auth_headers)
    signer_id = f"node-{uuid.uuid4().hex[:8]}"
    _signer_credential(client, auth_headers, signer_id)

    leaves = ["sha256:" + uuid.uuid4().hex * 2 for _ in range(3)]
    root = proof.dataset_merkle_root(leaves)
    payload = {
        "dataset_id": dataset_id,
        "dataset_version_no": 1,
        "merkle_root": root,
        "leaf_count": 3,
        "leaf_hashes": leaves,
        "proof_path": {"record_key": "r-88", "path": ["sha256:" + "1" * 64]},
        "signature": "base64:test-signature",
        "signer_id": signer_id,
        "notarized_by": "测试存证单位",
        "notarized_at": datetime.now(UTC).isoformat(),
    }

    created = client.post(
        "/api/v1/lineage/proofs",
        json=payload,
        headers={**auth_headers, "Idempotency-Key": f"pf-{uuid.uuid4().hex}"},
    )
    assert created.status_code == 201, created.text
    row = created.json()["data"]
    assert row["proof_id"].startswith("pf-")
    assert row["verify_status"] == "unverified"
    assert row["verify_detail"] == {"hash": False, "sig": False, "ts": False, "ver": False}

    # 同 dataset + merkle_root 幂等回放（200）
    replay = client.post("/api/v1/lineage/proofs", json=payload, headers=auth_headers)
    assert replay.status_code == 200, replay.text
    assert replay.json()["data"]["proof_id"] == row["proof_id"]

    # Merkle 根不一致 → MAT-LINEAGE-42101
    bad_root = client.post(
        "/api/v1/lineage/proofs",
        json={**payload, "merkle_root": "sha256:" + "f" * 64},
        headers=auth_headers,
    )
    assert bad_root.status_code == 422, bad_root.text
    assert bad_root.json()["code"] == "MAT-LINEAGE-42101"

    # 签名凭证缺失 → MAT-LINEAGE-42102
    extra_leaves = leaves + ["sha256:" + "a" * 64]
    bad_signer = client.post(
        "/api/v1/lineage/proofs",
        json={
            **payload,
            "merkle_root": proof.dataset_merkle_root(extra_leaves),
            "leaf_count": 4,
            "leaf_hashes": extra_leaves,
            "signer_id": f"missing-{uuid.uuid4().hex[:8]}",
        },
        headers=auth_headers,
    )
    assert bad_signer.status_code == 422, bad_signer.text
    assert bad_signer.json()["code"] == "MAT-LINEAGE-42102"

    # 验签：TSA 未接入不得伪造 pass，如实 unverified
    verified = client.post(f"/api/v1/lineage/proofs/{row['proof_id']}/verify", json={}, headers=auth_headers)
    assert verified.status_code == 200, verified.text
    vb = verified.json()["data"]
    assert vb["verify_status"] == "unverified"
    assert vb["verify_detail"] == {"hash": True, "sig": True, "ts": False, "ver": True}
    assert vb["verified_at"] is not None
    assert any(f["stage"] == "ts" for f in vb["failures"])

    wrong_expected = client.post(
        f"/api/v1/lineage/proofs/{row['proof_id']}/verify",
        json={"expected_root": "sha256:" + "0" * 64},
        headers=auth_headers,
    )
    assert wrong_expected.status_code == 200, wrong_expected.text
    assert wrong_expected.json()["data"]["verify_status"] == "fail"

    detail = client.get(f"/api/v1/lineage/proofs/{row['proof_id']}", headers=auth_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["dataset"]["dataset_id"] == dataset_id

    listed = client.get(f"/api/v1/lineage/proofs?dataset_id={dataset_id}", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    assert any(it["proof_id"] == row["proof_id"] for it in listed.json()["data"]["items"])


def test_lineage_cross_check_rules_and_unique(client, auth_headers):
    dataset_id = _register_dataset(client, auth_headers)
    occurred = "2026-12-15T03:40:00Z"
    base = {
        "dataset_id": dataset_id,
        "record_key": "r-000812",
        "evidence_kind": "literature",
        "evidence_ref": "10.1016/j.actmat.2024.1",
        "compared_field": "yield_strength_MPa",
        "observed": {"value": 742.5, "unit": "MPa"},
        "expected": {"value": 745.0, "unit": "MPa"},
        "tolerance_profile_ver": "mat.tolerance.strength@1.4",
        "verdict": "consistent",
        "evidence_uri": "oss://cc/0117/87.zip",
        "checked_by": "op-cross-check@2.0.1",
        "occurred_at": occurred,
    }

    # 文献类缺 rag_hits → 422
    missing_hits = client.post("/api/v1/lineage/cross-checks", json=base, headers=auth_headers)
    assert missing_hits.status_code == 422, missing_hits.text

    created = client.post(
        "/api/v1/lineage/cross-checks",
        json={**base, "rag_hits": [{"doc": "标准", "score": 0.87}]},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    row = created.json()["data"]
    assert row["deviation"] == 0.0034
    assert row["matched"] is True
    assert row["check_id"].startswith("cc-")

    # 唯一约束冲突回 409
    dup = client.post(
        "/api/v1/lineage/cross-checks",
        json={**base, "rag_hits": [{"doc": "标准", "score": 0.87}]},
        headers=auth_headers,
    )
    assert dup.status_code == 409, dup.text

    # latest 被拒绝、客户端不得传 matched
    latest = client.post(
        "/api/v1/lineage/cross-checks",
        json={**base, "occurred_at": "2026-12-15T03:41:00Z", "rag_hits": [], "tolerance_profile_ver": "latest"},
        headers=auth_headers,
    )
    assert latest.status_code == 422, latest.text
    forged = client.post(
        "/api/v1/lineage/cross-checks",
        json={**base, "occurred_at": "2026-12-15T03:42:00Z", "rag_hits": [], "matched": True},
        headers=auth_headers,
    )
    assert forged.status_code == 422, forged.text

    # 单位不一致 → 服务端 matched=False，必须带 mismatch_detail
    unit_mismatch = {
        **base,
        "evidence_kind": "exp_record",
        "occurred_at": "2026-12-15T03:43:00Z",
        "observed": {"value": 742.5, "unit": "MPa"},
        "expected": {"value": 107.7, "unit": "ksi"},
    }
    no_detail = client.post("/api/v1/lineage/cross-checks", json=unit_mismatch, headers=auth_headers)
    assert no_detail.status_code == 422, no_detail.text
    with_detail = client.post(
        "/api/v1/lineage/cross-checks",
        json={**unit_mismatch, "mismatch_detail": {"field": "unit", "ds": "MPa", "src": "ksi"}},
        headers=auth_headers,
    )
    assert with_detail.status_code == 201, with_detail.text
    assert with_detail.json()["data"]["matched"] is False
    assert with_detail.json()["data"]["deviation"] is None

    listed = client.get(
        f"/api/v1/lineage/cross-checks?dataset_id={dataset_id}&evidence_kind=exp_record", headers=auth_headers
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["total"] >= 1
    paged = client.get(f"/api/v1/lineage/cross-checks?dataset_id={dataset_id}&page=1&page_size=1", headers=auth_headers)
    assert paged.status_code == 200, paged.text
    assert len(paged.json()["data"]["items"]) == 1
    assert paged.json()["data"]["total"] >= 2


def test_lineage_proof_uri_only_and_leaf_count_mismatch(client, auth_headers):
    dataset_id = _register_dataset(client, auth_headers)

    # 叶哈希数 ≠ leaf_count：录入前就拒绝
    leaves = ["sha256:" + uuid.uuid4().hex * 2 for _ in range(3)]
    mismatch = client.post(
        "/api/v1/lineage/proofs",
        json={
            "dataset_id": dataset_id,
            "merkle_root": proof.dataset_merkle_root(leaves),
            "leaf_count": 2,
            "leaf_hashes": leaves,
            "proof_path": {},
            "signature": "base64:test",
            "signer_id": "not-checked-yet",
            "notarized_by": "测试存证单位",
            "notarized_at": datetime.now(UTC).isoformat(),
        },
        headers=auth_headers,
    )
    assert mismatch.status_code == 422, mismatch.text

    # 只有叶哈希 URI：根无法本地复算，验签如实 unverified（hash=false）
    signer_id = f"node-{uuid.uuid4().hex[:8]}"
    _signer_credential(client, auth_headers, signer_id)
    uri_only = client.post(
        "/api/v1/lineage/proofs",
        json={
            "dataset_id": dataset_id,
            "merkle_root": "sha256:" + "b" * 64,
            "leaf_count": 18422,
            "leaf_hashes_uri": "oss://pf/leaves.bin",
            "proof_path": {"record_key": "r-1", "path": []},
            "signature": "base64:test",
            "signer_id": signer_id,
            "notarized_by": "测试存证单位",
            "notarized_at": datetime.now(UTC).isoformat(),
        },
        headers=auth_headers,
    )
    assert uri_only.status_code == 201, uri_only.text
    proof_id = uri_only.json()["data"]["proof_id"]
    verified = client.post(f"/api/v1/lineage/proofs/{proof_id}/verify", json={}, headers=auth_headers)
    assert verified.status_code == 200, verified.text
    body = verified.json()["data"]
    assert body["verify_status"] == "unverified"
    assert body["verify_detail"]["hash"] is False
    assert body["verify_detail"]["ts"] is False
    assert any(f["code"] == "PROOF_LEAVES_UNAVAILABLE" for f in body["failures"])


def test_dataset_register_accepts_mapping_ref(client, auth_headers):
    node = f"map-{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/api/v1/ops/nodes",
        json={"node_id": node, "name": "映射登记节点", "kind": "node", "domains": ["前沿材料"]},
        headers=auth_headers,
    )
    assert created.status_code in (200, 201), created.text
    resp = client.post(
        "/api/v1/trace/datasets",
        json={
            "node_id": node,
            "domain": "frontier",
            "title": "带字段映射的数据集",
            "template_ref": "mat.steel.tpl.mechanical@1.2.0",
            "mapping_ref": "mat.mapping.steel.mechanical@1.0",
            "data_class": "internal",
            "fingerprint": "sha256:" + uuid.uuid4().hex * 2,
            "source_system": "task2-validator",
        },
        headers=auth_headers,
    )
    assert resp.status_code in (200, 201), resp.text
    body = resp.json()["data"]
    assert body["mapping_ref"] == "mat.mapping.steel.mechanical@1.0"
    assert body["source_system"] == "task2-validator"

    detail = client.get(f"/api/v1/trace/datasets/{body['dataset_id']}", headers=auth_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["dataset"]["mapping_ref"] == "mat.mapping.steel.mechanical@1.0"


def test_cross_check_summary_requires_three_evidence_kinds(client, auth_headers):
    dataset_id = _register_dataset(client, auth_headers)
    occurred = "2026-12-15T05:10:00Z"
    base = {
        "dataset_id": dataset_id,
        "record_key": "r-sum-1",
        "compared_field": "yield_strength_MPa",
        "observed": {"value": 742.5, "unit": "MPa"},
        "expected": {"value": 745.0, "unit": "MPa"},
        "tolerance_profile_ver": "mat.tolerance.strength@1.4",
        "verdict": "consistent",
        "evidence_uri": "oss://cc/summary/1.zip",
        "checked_by": "op-cross-check@2.0.1",
        "occurred_at": occurred,
    }

    for kind, ref in (("exp_record", "lab-record-1"), ("calc_log", "vasp-run-1")):
        created = client.post(
            "/api/v1/lineage/cross-checks",
            json={**base, "evidence_kind": kind, "evidence_ref": ref},
            headers=auth_headers,
        )
        assert created.status_code == 201, created.text

    partial = client.get(f"/api/v1/lineage/datasets/{dataset_id}/cross-check-summary", headers=auth_headers)
    assert partial.status_code == 200, partial.text
    data = partial.json()["data"]
    assert data["total_records"] == 1
    assert data["incomplete_records"] == 1
    item = data["items"][0]
    assert item["complete"] is False
    assert item["missing_kinds"] == ["literature"]
    assert item["verdict"] == "insufficient"

    literature = client.post(
        "/api/v1/lineage/cross-checks",
        json={
            **base,
            "evidence_kind": "literature",
            "evidence_ref": "10.1016/j.actmat.2024.1",
            "rag_hits": [{"doc": "GB-T 2039-2012", "score": 0.88}],
        },
        headers=auth_headers,
    )
    assert literature.status_code == 201, literature.text

    complete = client.get(f"/api/v1/lineage/datasets/{dataset_id}/cross-check-summary", headers=auth_headers)
    assert complete.status_code == 200, complete.text
    body = complete.json()["data"]
    assert body["complete_records"] == 1
    assert body["incomplete_records"] == 0
    assert body["items"][0]["missing_kinds"] == []
    assert body["items"][0]["verdict"] == "consistent"
    assert body["items"][0]["matched"] is True

    # 另一条记录只有实验记录 → 单独计入不齐备，不污染上一条
    single = client.post(
        "/api/v1/lineage/cross-checks",
        json={
            **base,
            "record_key": "r-sum-2",
            "evidence_kind": "exp_record",
            "evidence_ref": "lab-record-2",
        },
        headers=auth_headers,
    )
    assert single.status_code == 201, single.text
    mixed = client.get(f"/api/v1/lineage/datasets/{dataset_id}/cross-check-summary", headers=auth_headers).json()[
        "data"
    ]
    assert mixed["total_records"] == 2
    assert mixed["complete_records"] == 1
    assert mixed["incomplete_records"] == 1


def test_lineage_proof_merkle_path_computed_and_stored(client, auth_headers):
    dataset_id = _register_dataset(client, auth_headers)
    signer_id = f"node-{uuid.uuid4().hex[:8]}"
    _signer_credential(client, auth_headers, signer_id)
    leaves = ["sha256:" + uuid.uuid4().hex * 2 for _ in range(3)]
    root = proof.dataset_merkle_root(leaves)
    stored_path = ["sha256:" + "1" * 64, "sha256:" + "2" * 64]

    created = client.post(
        "/api/v1/lineage/proofs",
        json={
            "dataset_id": dataset_id,
            "dataset_version_no": 1,
            "merkle_root": root,
            "leaf_count": 3,
            "leaf_hashes": leaves,
            "proof_path": {"record_key": "r-path-1", "path": stored_path},
            "signature": "base64:test",
            "signer_id": signer_id,
            "notarized_by": "测试存证单位",
            "notarized_at": datetime.now(UTC).isoformat(),
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    proof_id = created.json()["data"]["proof_id"]

    computed = client.get(f"/api/v1/lineage/proofs/{proof_id}/merkle-path?leaf_index=1", headers=auth_headers)
    assert computed.status_code == 200, computed.text
    body = computed.json()["data"]
    assert body["path_source"] == "computed"
    assert body["leaf_hash"] == leaves[1]
    assert body["root_matches"] is True
    assert len(body["path"]) == 2

    invalid = client.get(f"/api/v1/lineage/proofs/{proof_id}/merkle-path?leaf_index=9", headers=auth_headers)
    assert invalid.status_code == 422, invalid.text

    stored = client.get(f"/api/v1/lineage/proofs/{proof_id}/merkle-path?record_key=r-path-1", headers=auth_headers)
    assert stored.status_code == 200, stored.text
    stored_body = stored.json()["data"]
    assert stored_body["path_source"] == "stored"
    assert stored_body["path"] == stored_path
    assert stored_body["root_matches"] is None

    mismatch = client.get(f"/api/v1/lineage/proofs/{proof_id}/merkle-path?record_key=r-other", headers=auth_headers)
    assert mismatch.status_code == 422, mismatch.text


def test_lineage_scope_excludes_other_node_datasets(client, auth_headers, monkeypatch):
    from app.auth.core import RequestContext
    from app.common.errors import BizError
    from app.db.engine import new_session
    from app.modules.lineage import service as lineage_service

    dataset_id = _register_dataset(client, auth_headers)

    async def _other_scope(_request, _ctx):
        return ["node-somewhere-else"]

    monkeypatch.setattr("app.modules.trace.service.dataset_scope", _other_scope)

    async def _attempt() -> None:
        async with new_session() as session:
            ctx = RequestContext(
                user_id="u-scope",
                username="plain",
                permissions=["mateval:read", "mateval:trace"],
                is_admin=False,
            )
            await lineage_service.list_versions(session, None, ctx, dataset_id)

    with pytest.raises(BizError) as excinfo:
        asyncio.run(_attempt())
    assert excinfo.value.status_code == 404


def test_lineage_high_value_dataset_requires_permission(client, auth_headers, monkeypatch):
    from app.auth.core import RequestContext
    from app.common.errors import BizError
    from app.db.engine import new_session
    from app.modules.lineage import service as lineage_service
    from app.modules.lineage.schemas import ProofCreateIn

    async def _allow_all(_request, _ctx):
        return None

    monkeypatch.setattr("app.modules.trace.service.dataset_scope", _allow_all)

    dataset_id = _register_dataset(client, auth_headers, data_class="high_value")
    leaf = "sha256:" + uuid.uuid4().hex * 2

    async def _attempt() -> None:
        async with new_session() as session:
            ctx = RequestContext(
                user_id="u-high",
                username="plain",
                permissions=["mateval:trace"],
                is_admin=False,
            )
            payload = ProofCreateIn(
                dataset_id=dataset_id,
                merkle_root=proof.dataset_merkle_root([leaf]),
                leaf_count=1,
                leaf_hashes=[leaf],
                proof_path={},
                signature="base64:test",
                signer_id="node-x",
                notarized_by="测试存证单位",
                notarized_at=datetime.now(UTC),
            )
            await lineage_service.create_proof(session, None, ctx, payload)

    with pytest.raises(BizError) as excinfo:
        asyncio.run(_attempt())
    assert excinfo.value.status_code == 403


def test_legacy_dataset_version_endpoint_accepts_change_note(client, auth_headers):
    dataset_id = _register_dataset(client, auth_headers)
    resp = client.post(
        f"/api/v1/trace/datasets/{dataset_id}/versions",
        json={
            "fingerprint": "sha256:" + uuid.uuid4().hex * 2,
            "change_note": "旧客户端沿用 change_note 描述本次变更",
        },
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    version = resp.json()["data"]
    assert version["version_no"] == 2
    assert version["parent_version_no"] == 1
    assert version["change_summary"] == "旧客户端沿用 change_note 描述本次变更"
    assert version["change_type"] is None

    bad_parent = client.post(
        f"/api/v1/trace/datasets/{dataset_id}/versions",
        json={"fingerprint": "sha256:" + uuid.uuid4().hex * 2, "parent_version_no": 99},
        headers=auth_headers,
    )
    assert bad_parent.status_code == 422, bad_parent.text
