"""P-01 六要素注册门禁。"""

from __future__ import annotations

import uuid

H = {"X-Internal-Auth": "mateval-test-internal-token"}
BASE = "/api/v1/trace/datasets"


def _body(**overrides):
    body = {
        "node_id": "missing-node",
        "domain": "frontier",
        "fingerprint": "sha256:" + uuid.uuid4().hex * 2,
    }
    body.update(overrides)
    return body


def test_six_elements_are_required_when_enabled(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("MATEVAL_REQUIRE_SIX_ELEMENTS", "1")
    get_settings.cache_clear()
    try:
        resp = client.post(BASE, json=_body(), headers=H)
        assert resp.status_code == 422, resp.text
        details = resp.json()["details"]
        fields = {item["field"] for item in details}
        assert {"source_subject", "sample_object", "instrument_software"} <= fields
        assert "generation_conditions" in fields

        complete = client.post(
            BASE,
            json=_body(
                source_subject="实验室 A",
                sample_object="GH4169 试样",
                instrument_software="TEM / VASP 6.4",
                generation_conditions="900C/200MPa/100h",
                raw_record_ref="LAB-2026-001",
                processing_version="pipe@1.2.0",
            ),
            headers=H,
        )
        # 六要素通过后才会检查节点；不存在的节点应为 404，而不是六要素 422。
        assert complete.status_code == 404, complete.text
    finally:
        get_settings.cache_clear()
