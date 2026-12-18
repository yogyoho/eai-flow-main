"""P-18 DOC 维度：报告级门槛、权重排除、卡片登记。"""

from __future__ import annotations

from app.modules.engine.aggregate import ScoredItem, evaluate_report

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _item(indicator_id: str, dim: str, score: float | None, weight: float = 0.5) -> ScoredItem:
    return ScoredItem(
        indicator_id=indicator_id,
        dim=dim,
        weight=weight,
        score=score,
        chain_complete=True,
        na_reason=None,
        label=indicator_id,
    )


class TestDocAggregate:
    def test_no_doc_items_means_not_determined(self):
        result = evaluate_report([_item("TRU-01", "TRU", 0.9, 1.0)], {"TRU": 1.0})
        assert result["doc_score"] is None
        assert result["limited"] is False

    def test_doc_below_threshold_limits_report(self):
        result = evaluate_report(
            [_item("TRU-01", "TRU", 0.9, 1.0), _item("DOC-01", "DOC", 0.55), _item("DOC-02", "DOC", 0.55)],
            {"TRU": 1.0},
        )
        assert result["doc_score"] == 0.55
        assert result["limited"] is True
        assert "DOC" not in result["dim_scores"], "DOC 不参与总分加权"

    def test_doc_above_threshold_does_not_limit(self):
        result = evaluate_report(
            [_item("TRU-01", "TRU", 0.9, 1.0), _item("DOC-01", "DOC", 0.8), _item("DOC-02", "DOC", 0.8)],
            {"TRU": 1.0},
        )
        assert result["doc_score"] == 0.8
        assert result["limited"] is False


class TestDocApi:
    def test_doc_indicator_cards_are_published_with_operators(self, client):
        resp = client.get("/api/v1/indicators", params={"dim_l1": "DOC", "page_size": 50}, headers=H)
        assert resp.status_code == 200, resp.text
        items = resp.json()["data"]["items"]
        ids = {item["indicator_id"] for item in items}
        assert {"DOC-01", "DOC-02"} <= ids
        assert all(item["status"] == "published" for item in items)
        assert all(item["operator_id"] in ("doc-basic-info", "doc-content-coverage") for item in items)

    def test_create_doc_card_allowed(self, client):
        resp = client.post(
            "/api/v1/indicators",
            json={
                "indicator_id": "DOC-T1",
                "version": "0.1.0",
                "dim_l1": "DOC",
                "dim_l2": "文档",
                "name": "DOC 测试卡",
                "definition": "文档维度测试",
                "default_weight": 0.5,
            },
            headers=H,
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["data"]["dim_l1"] == "DOC"

    def test_doc_key_forbidden_in_weight_profile(self, client):
        created = client.post(
            "/api/v1/config-profiles",
            json={
                "profile_type": "weight",
                "profile_id": "mev.weight.doc-test",
                "version": "1.0.0",
                "payload": {"TRU": 0.2, "GEN": 0.2, "REL": 0.2, "REP": 0.2, "AIU": 0.2, "DOC": 0.0},
            },
            headers=H,
        )
        assert created.status_code == 201, created.text
        assert (
            client.post("/api/v1/config-profiles/mev.weight.doc-test/1.0.0/submit", json={}, headers=H).status_code
            == 200
        )
        approved = client.post("/api/v1/config-profiles/mev.weight.doc-test/1.0.0/approve", json={}, headers=H)
        assert approved.status_code == 422, approved.text
        assert "MEV-EVL-42206" in approved.text
