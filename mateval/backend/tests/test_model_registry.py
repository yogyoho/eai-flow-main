"""P-27 模型注册：指纹唯一、ECE 联动使用模式、发布冻结与退役。"""

from __future__ import annotations

import uuid

H = {"X-Internal-Auth": "mateval-test-internal-token"}
BASE = "/api/v1/models"


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _body(model_id: str, **overrides):
    body = {
        "model_id": model_id,
        "version": "3.1.1",
        "name": "mpformer-base",
        "kind": "Transformer",
        "training_job_ref": "tr-2026-1201",
        "test_split_id": "split-strength-2026Q4-test",
        "artifact_uri": f"mev/models/{model_id}-3.1.1.bin",
        "artifact_digest": "sha256:" + uuid.uuid4().hex + uuid.uuid4().hex,
        "metrics": {"mae": 0.079, "accuracy": 0.793, "f1": 0.751, "auc": 0.918},
    }
    body.update(overrides)
    return body


def _register(client, model_id: str, **overrides) -> None:
    resp = client.post(BASE, json=_body(model_id, **overrides), headers=H)
    assert resp.status_code == 201, resp.text


class TestModelRegistry:
    def test_bad_digest_rejected(self, client):
        resp = client.post(BASE, json=_body(f"m-{_uid()}", artifact_digest="md5:abc"), headers=H)
        assert resp.status_code == 422, resp.text
        assert "MEV-EVL-42261" in resp.text

    def test_duplicate_digest_rejected(self, client):
        digest = "sha256:" + uuid.uuid4().hex + uuid.uuid4().hex
        model_a = f"m-{_uid()}"
        _register(client, model_a, artifact_digest=digest)
        dup = client.post(BASE, json=_body(f"m-{_uid()}", artifact_digest=digest), headers=H)
        assert dup.status_code == 409, dup.text
        assert "MEV-EVL-40901" in dup.text

    def test_ece_controls_usage_mode(self, client):
        model_id = f"m-{_uid()}"
        _register(client, model_id)
        evaluated = client.post(
            f"{BASE}/{model_id}/3.1.1/evaluate",
            json={
                "test_split_id": "split-strength-2026Q4-test",
                "metrics": {"mae": 0.079, "accuracy": 0.793},
                "ece": 0.058,
                "brier": 0.112,
                "rule_consistency": 0.982,
            },
            headers=H,
        )
        assert evaluated.status_code == 200, evaluated.text
        data = evaluated.json()["data"]
        assert data["usage_mode"] == "primary"
        assert data["status"] == "evaluated"

        poor_id = f"m-{_uid()}"
        _register(client, poor_id, artifact_digest="sha256:" + uuid.uuid4().hex + uuid.uuid4().hex)
        poor = client.post(
            f"{BASE}/{poor_id}/3.1.1/evaluate",
            json={"ece": 0.104, "brier": 0.164, "rule_consistency": 0.969},
            headers=H,
        )
        assert poor.status_code == 200, poor.text
        assert poor.json()["data"]["usage_mode"] == "assistant"

        blocked = client.post(f"{BASE}/{poor_id}/3.1.1/mode", json={"usage_mode": "primary"}, headers=H)
        assert blocked.status_code == 422, blocked.text
        assert "MEV-EVL-42262" in blocked.text

    def test_publish_freezes_and_retire(self, client):
        model_id = f"m-{_uid()}"
        _register(client, model_id)
        assert client.post(f"{BASE}/{model_id}/3.1.1/evaluate", json={"ece": 0.06}, headers=H).status_code == 200
        published = client.post(f"{BASE}/{model_id}/3.1.1/publish", headers=H)
        assert published.status_code == 200, published.text
        assert published.json()["data"]["status"] == "published"

        frozen = client.post(f"{BASE}/{model_id}/3.1.1/evaluate", json={"ece": 0.05}, headers=H)
        assert frozen.status_code == 422, frozen.text
        assert "MEV-EVL-42263" in frozen.text

        retired = client.post(f"{BASE}/{model_id}/3.1.1/retire", json={"reason": "被新版本替代"}, headers=H)
        assert retired.status_code == 200, retired.text
        assert retired.json()["data"]["status"] == "retired"

    def test_stats_and_export(self, client):
        stats = client.get(f"{BASE}/stats", headers=H)
        assert stats.status_code == 200, stats.text
        data = stats.json()["data"]
        assert data["all"] == sum(data["by_status"].values())
        assert data["by_mode"]["primary"] + data["by_mode"]["assistant"] <= data["all"]
        assert data["thresholds"]["ece_max"] == 0.08
        export = client.get(f"{BASE}/export", headers=H)
        assert export.status_code == 200
        assert export.content.decode("utf-8-sig").splitlines()[0].startswith("模型,版本,架构")

    def test_detail_includes_evals(self, client):
        model_id = f"m-{_uid()}"
        _register(client, model_id)
        assert client.post(f"{BASE}/{model_id}/3.1.1/evaluate", json={"ece": 0.07}, headers=H).status_code == 200
        detail = client.get(f"{BASE}/{model_id}/3.1.1", headers=H)
        assert detail.status_code == 200, detail.text
        assert len(detail.json()["data"]["evals"]) == 1
