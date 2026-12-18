"""P-21 插件管理：manifest 校验、审核、回归门禁、发布与退役。

契约见 `docs/designs/2026-12-16-mateval-p21-plugin-registry-contract.md`。
平台不执行插件代码，回归结果由执行方回传。
"""

from __future__ import annotations

import uuid

H = {"X-Internal-Auth": "mateval-test-internal-token"}
BASE = "/api/v1/meta/plugins"

MANIFEST = {
    "entrypoint": "plugin_xrd.parser:parse",
    "kind": "parser",
    "permissions": {"network": False},
}


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _body(plugin_id: str, **overrides):
    body = {
        "plugin_id": plugin_id,
        "version": "1.0.0",
        "name": "XRD 解析器",
        "kind": "parser",
        "generated_by": "human",
        "author": "陈立",
        "manifest": MANIFEST,
        "code_uri": "mev/plugins/xrd-parser-1.0.0.zip",
        "code_digest": "sha256:" + "a" * 64,
        "sandbox": {"network": False, "filesystem": "readonly:/work", "cpu": 2, "memory_gb": 2, "timeout_seconds": 60},
    }
    body.update(overrides)
    return body


def _create(client, plugin_id: str, **overrides) -> None:
    resp = client.post(BASE, json=_body(plugin_id, **overrides), headers=H)
    assert resp.status_code == 201, resp.text


class TestRegistration:
    def test_manifest_requires_entrypoint(self, client):
        body = _body(f"plugin-bad-{_uid()}", manifest={"kind": "parser"})
        resp = client.post(BASE, json=body, headers=H)
        assert resp.status_code == 422, resp.text
        assert "MEV-EVL-42241" in resp.text

    def test_manifest_kind_mismatch(self, client):
        body = _body(f"plugin-bad-{_uid()}", manifest={**MANIFEST, "kind": "detector"})
        resp = client.post(BASE, json=body, headers=H)
        assert resp.status_code == 422, resp.text
        assert "MEV-EVL-42241" in resp.text

    def test_duplicate_version_conflict(self, client):
        plugin_id = f"plugin-dup-{_uid()}"
        _create(client, plugin_id)
        dup = client.post(BASE, json=_body(plugin_id), headers=H)
        assert dup.status_code == 409, dup.text
        assert "MEV-EVL-40901" in dup.text

    def test_stats_and_export(self, client):
        stats = client.get(f"{BASE}/stats", headers=H)
        assert stats.status_code == 200, stats.text
        data = stats.json()["data"]
        assert data["all"] >= 0
        assert sum(data["by_status"].values()) == data["all"]
        assert sum(data["by_kind"].values()) == data["all"]
        assert sum(data["by_source"].values()) == data["all"]
        assert "llm_pending_review" in data

        export = client.get(f"{BASE}/export", headers=H)
        assert export.status_code == 200
        assert export.content.decode("utf-8-sig").splitlines()[0].startswith("插件标识,版本,名称")


class TestLifecycle:
    def test_full_pipeline_with_regression_gate(self, client):
        plugin_id = f"plugin-xrd-{_uid()}"
        _create(client, plugin_id)

        submitted = client.post(f"{BASE}/{plugin_id}/1.0.0/submit", json={}, headers=H)
        assert submitted.status_code == 200, submitted.text
        assert submitted.json()["data"]["status"] == "in_review"

        reviewed = client.post(
            f"{BASE}/{plugin_id}/1.0.0/review",
            json={"approve": True, "note": "契约与沙箱约束符合"},
            headers=H,
        )
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()["data"]["status"] == "reviewed"

        failed = client.post(
            f"{BASE}/{plugin_id}/1.0.0/regression",
            json={
                "suite_id": "parser-fixtures@2026-11",
                "total": 50,
                "passed": 48,
                "duration_seconds": 41,
                "detail": [
                    {
                        "case": "tc-014",
                        "input": "xrd_baseline_03.txt",
                        "expected": "3",
                        "actual": "5",
                        "result": "fail",
                    },
                    {
                        "case": "tc-027",
                        "input": "xrd_noisy_11.txt",
                        "expected": ">=20",
                        "actual": "18.4",
                        "result": "fail",
                    },
                ],
            },
            headers=H,
        )
        assert failed.status_code == 200, failed.text
        failed_data = failed.json()["data"]
        assert failed_data["status"] == "regression_failed"
        assert failed_data["latest_regression"]["passed_rate"] == 0.96

        blocked = client.post(f"{BASE}/{plugin_id}/1.0.0/publish", headers=H)
        assert blocked.status_code == 422, blocked.text
        assert "MEV-EVL-42243" in blocked.text

        passed = client.post(
            f"{BASE}/{plugin_id}/1.0.0/regression",
            json={"suite_id": "parser-fixtures@2026-11", "total": 50, "passed": 50, "duration_seconds": 39},
            headers=H,
        )
        assert passed.status_code == 200, passed.text
        assert passed.json()["data"]["status"] == "regression_passed"

        published = client.post(f"{BASE}/{plugin_id}/1.0.0/publish", headers=H)
        assert published.status_code == 200, published.text
        assert published.json()["data"]["status"] == "published"
        assert published.json()["data"]["published_at"] is not None

        retired = client.post(f"{BASE}/{plugin_id}/1.0.0/retire", json={"reason": "部署验证完成"}, headers=H)
        assert retired.status_code == 200, retired.text
        assert retired.json()["data"]["status"] == "retired"
        again = client.post(f"{BASE}/{plugin_id}/1.0.0/retire", json={"reason": "再次"}, headers=H)
        assert again.status_code == 422, again.text
        assert "MEV-EVL-42244" in again.text

    def test_publish_requires_code_uri(self, client):
        plugin_id = f"plugin-nocode-{_uid()}"
        _create(client, plugin_id, code_uri=None)
        assert client.post(f"{BASE}/{plugin_id}/1.0.0/submit", json={}, headers=H).status_code == 200
        assert client.post(f"{BASE}/{plugin_id}/1.0.0/review", json={"approve": True}, headers=H).status_code == 200
        assert (
            client.post(
                f"{BASE}/{plugin_id}/1.0.0/regression",
                json={"suite_id": "suite", "total": 1, "passed": 1},
                headers=H,
            ).status_code
            == 200
        )
        blocked = client.post(f"{BASE}/{plugin_id}/1.0.0/publish", headers=H)
        assert blocked.status_code == 422, blocked.text
        assert "MEV-EVL-42245" in blocked.text

    def test_reject_requires_note(self, client):
        plugin_id = f"plugin-rej-{_uid()}"
        _create(client, plugin_id, generated_by="llm", manifest={**MANIFEST, "permissions": {"network": False}})
        assert client.post(f"{BASE}/{plugin_id}/1.0.0/submit", json={}, headers=H).status_code == 200
        blocked = client.post(f"{BASE}/{plugin_id}/1.0.0/review", json={"approve": False}, headers=H)
        assert blocked.status_code == 422, blocked.text
        assert "MEV-EVL-42241" in blocked.text
        rejected = client.post(
            f"{BASE}/{plugin_id}/1.0.0/review",
            json={"approve": False, "note": "依赖版本未锁定"},
            headers=H,
        )
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["data"]["status"] == "rejected"

    def test_llm_cannot_skip_review(self, client):
        plugin_id = f"plugin-llm-{_uid()}"
        _create(client, plugin_id, generated_by="llm")
        blocked = client.post(
            f"{BASE}/{plugin_id}/1.0.0/regression",
            json={"suite_id": "suite", "total": 1, "passed": 1},
            headers=H,
        )
        assert blocked.status_code == 422, blocked.text
        assert "MEV-EVL-42244" in blocked.text

    def test_regression_counts_must_match(self, client):
        plugin_id = f"plugin-count-{_uid()}"
        _create(client, plugin_id)
        assert client.post(f"{BASE}/{plugin_id}/1.0.0/submit", json={}, headers=H).status_code == 200
        assert client.post(f"{BASE}/{plugin_id}/1.0.0/review", json={"approve": True}, headers=H).status_code == 200
        bad = client.post(
            f"{BASE}/{plugin_id}/1.0.0/regression",
            json={"suite_id": "suite", "total": 10, "passed": 7, "failed": 4},
            headers=H,
        )
        assert bad.status_code == 422, bad.text
        assert "MEV-EVL-42241" in bad.text
