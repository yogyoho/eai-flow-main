"""审计视图：统计条、追踪号筛选、CSV 导出与窗口链式摘要。

审计记录由业务操作自动写入；用例通过建参考值产生审计行，再验证聚合与导出。
"""

from __future__ import annotations

import uuid

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _create_reference(client, suffix: str) -> None:
    resp = client.post(
        "/api/v1/rel/reference-values",
        headers=H,
        json={
            "domain": "frontier",
            "material_system": f"AUD-{suffix} 高温合金",
            "property": "持久寿命",
            "value": 30.0,
            "unit": "h",
            "conditions": {"temperature": "900℃"},
            "source_type": "standard",
            "source_ref": f"GB/T AUD-{suffix}",
        },
    )
    assert resp.status_code in (200, 201), resp.text[:300]


class TestAuditViews:
    def test_stats_has_today_and_window(self, client):
        suffix = uuid.uuid4().hex[:8]
        _create_reference(client, suffix)
        resp = client.get("/api/v1/ops/audit-logs/stats", headers=H)
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["all"] >= 1
        assert data["today"] >= 1
        assert data["last_7d"] >= data["today"]
        assert len(data["chain_tip"]) == 64
        assert data["chain_window"]["checked"] >= 1
        assert data["by_action"].get("rel.reference_value.create", 0) >= 1

    def test_trace_filter_narrows(self, client):
        resp = client.get("/api/v1/ops/audit-logs", params={"trace_id": "no-such-trace-xyz"}, headers=H)
        assert resp.status_code == 200
        assert resp.json()["data"]["total"] == 0

    def test_export_csv_has_digest_column(self, client):
        suffix = uuid.uuid4().hex[:8]
        _create_reference(client, suffix)
        resp = client.get("/api/v1/ops/audit-logs/export", params={"format": "csv"}, headers=H)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/csv")
        lines = resp.content.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("记录号,时间,操作人")
        assert lines[0].endswith("详情,记录摘要")
        assert len(lines) > 1

    def test_verify_chain_matches_self(self, client):
        # 钉住窗口上界：同一窗口内两次重算必须得到同一 tip（避免并发写入使 tip 前移的假失败）
        from datetime import UTC, datetime

        window = {"occurred_to": datetime.now(UTC).isoformat()}
        first = client.post("/api/v1/ops/audit-logs/verify-chain", json=window, headers=H).json()["data"]
        again = client.post(
            "/api/v1/ops/audit-logs/verify-chain",
            json={**window, "expected_tip": first["tip_hash"]},
            headers=H,
        ).json()["data"]
        assert again["checked"] == first["checked"]
        assert again["matched"] is True

    def test_verify_chain_detects_mismatch(self, client):
        resp = client.post(
            "/api/v1/ops/audit-logs/verify-chain",
            json={"expected_tip": "0" * 64},
            headers=H,
        )
        data = resp.json()["data"]
        assert data["matched"] is False
