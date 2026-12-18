"""P-19 标准条款台账：种子覆盖率、pending 锁定、映射/核对状态机、导入导出。

契约见 `docs/designs/2026-12-16-mateval-p19-clause-registry-contract.md`。
"""

from __future__ import annotations

import uuid

H = {"X-Internal-Auth": "mateval-test-internal-token"}
STD = {"standard_id": "TC609-5-2025-04", "standard_version": "2025-04"}
BASE = "/api/v1/meta/clauses"


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _new_clause(client, *, dimension: str = "data_quality") -> str:
    clause_id = f"TC609-T{_uid()}"
    resp = client.post(
        BASE,
        json={
            "clause_id": clause_id,
            "standard_id": "TC609-5-2025-04",
            "standard_version": "2025-04",
            "dimension": dimension,
            "sub_indicator": "测试子指标",
            "intent": "测试检查意图",
        },
        headers=H,
    )
    assert resp.status_code in (200, 201), resp.text
    assert resp.json()["data"]["status"] == "pending"
    return clause_id


class TestClauseSeed:
    def test_stats_and_coverage(self, client):
        stats = client.get(f"{BASE}/stats", params=STD, headers=H)
        assert stats.status_code == 200, stats.text
        data = stats.json()["data"]
        assert data["all"] >= 17
        assert data["by_status"]["pending"] >= 2
        assert data["by_status"]["mapped"] >= 15
        assert data["by_status"]["verified"] == 0, "种子不得预置 verified"
        assert sum(data["by_status"].values()) == data["all"]
        assert sum(data["by_dimension"].values()) == data["all"]

        coverage = client.get(f"{BASE}/coverage", params=STD, headers=H)
        assert coverage.status_code == 200, coverage.text
        cov = coverage.json()["data"]
        assert cov["pending"] == data["by_status"]["pending"]
        assert "TC609-Q7" in cov["pending_clauses"]
        assert "TC609-Q8" in cov["pending_clauses"]
        assert cov["coverage_rate"] == round((cov["mapped"] + cov["verified"]) / (cov["total"] - cov["deprecated"]), 4)
        assert "DOC-04" in cov["unregistered_indicators"], "未建卡的文档子指标须如实披露"
        assert "VAL-01" in cov["unregistered_indicators"], "价值维度的条款引用不在 23 张指标卡内，如实披露"

    def test_standards_selector(self, client):
        resp = client.get(f"{BASE}/standards", headers=H)
        assert resp.status_code == 200, resp.text
        rows = resp.json()["data"]
        assert any(r["standard_id"] == "TC609-5-2025-04" and r["standard_version"] == "2025-04" for r in rows)

    def test_export_csv(self, client):
        resp = client.get(f"{BASE}/export", params=STD, headers=H)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/csv")
        lines = resp.content.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("条款码,标准号,版本,所属维度")
        assert len(lines) > 17


class TestClauseStateMachine:
    def test_pending_is_locked_for_mapping(self, client):
        detail = client.get(f"{BASE}/TC609-Q7", headers=H)
        assert detail.status_code == 200, detail.text
        assert detail.json()["data"]["status"] == "pending"
        assert detail.json()["data"]["primary"] == []

        blocked = client.post(
            f"{BASE}/TC609-Q7/map",
            json={"primary": [{"indicator_id": "REL-02"}], "supporting": []},
            headers=H,
        )
        assert blocked.status_code == 422, blocked.text
        assert "MEV-EVL-42211" in blocked.text

    def test_confirm_invalid_indicator_rejected(self, client):
        clause_id = _new_clause(client)
        resp = client.post(
            f"{BASE}/{clause_id}/confirm",
            json={"source_ref": "§6.3.2", "primary": [{"indicator_id": "bad-code"}], "supporting": []},
            headers=H,
        )
        assert resp.status_code == 422, resp.text
        assert "MEV-EVL-42212" in resp.text

    def test_confirm_verify_and_map_regression(self, client):
        clause_id = _new_clause(client, dimension="model_application")
        confirmed = client.post(
            f"{BASE}/{clause_id}/confirm",
            json={
                "source_ref": "TC609-5-2025-04 §7.2",
                "primary": [{"indicator_id": "REP-02"}],
                "supporting": [{"indicator_id": "REP-03"}],
                "note": "测试确认",
            },
            headers=H,
        )
        assert confirmed.status_code == 200, confirmed.text
        body = confirmed.json()["data"]
        assert body["status"] == "mapped"
        assert [m["indicator_id"] for m in body["primary"]] == ["REP-02"]
        assert [m["indicator_id"] for m in body["supporting"]] == ["REP-03"]

        verified = client.post(f"{BASE}/{clause_id}/verify", headers=H)
        assert verified.status_code == 200, verified.text
        verified_body = verified.json()["data"]
        assert verified_body["status"] == "verified"
        assert verified_body["verified_at"] is not None

        remapped = client.post(
            f"{BASE}/{clause_id}/map",
            json={"primary": [{"indicator_id": "REP-03"}], "supporting": []},
            headers=H,
        )
        assert remapped.status_code == 200, remapped.text
        regressed = remapped.json()["data"]
        assert regressed["status"] == "mapped"
        assert regressed["verified_at"] is None

    def test_update_regresses_to_pending(self, client):
        clause_id = _new_clause(client)
        client.post(
            f"{BASE}/{clause_id}/confirm",
            json={"source_ref": "§7.2", "primary": [{"indicator_id": "REL-02"}], "supporting": []},
            headers=H,
        )
        updated = client.post(
            f"{BASE}/{clause_id}/update",
            json={"intent": "修改后的检查意图"},
            headers=H,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["data"]["status"] == "pending"
        blocked = client.post(f"{BASE}/{clause_id}/verify", headers=H)
        assert blocked.status_code == 422, blocked.text

    def test_duplicate_clause_conflict(self, client):
        clause_id = _new_clause(client)
        dup = client.post(
            BASE,
            json={
                "clause_id": clause_id,
                "standard_id": "TC609-5-2025-04",
                "standard_version": "2025-04",
                "dimension": "data_quality",
                "sub_indicator": "重复",
                "intent": "重复登记",
            },
            headers=H,
        )
        assert dup.status_code == 409, dup.text
        assert "MEV-EVL-40901" in dup.text

    def test_deprecate_blocks_further_edit(self, client):
        clause_id = _new_clause(client)
        deprecated = client.post(f"{BASE}/{clause_id}/deprecate", json={"reason": "标准换版"}, headers=H)
        assert deprecated.status_code == 200, deprecated.text
        assert deprecated.json()["data"]["status"] == "deprecated"
        blocked = client.post(f"{BASE}/{clause_id}/update", json={"note": "x"}, headers=H)
        assert blocked.status_code == 422, blocked.text
        assert "MEV-EVL-42214" in blocked.text


class TestClauseImport:
    def test_csv_import_creates_pending_rows(self, client):
        suffix = _uid()
        csv_text = (
            "条款码,标准号,版本,所属维度,子指标,检查意图,主指标,辅助指标,状态,来源文本,核对备注\n"
            f"TC609-I{suffix},TC609-5-2025-04,2025-04,数据质量,导入指标,导入检查意图,REL-02,,verified,§9,备注\n"
        )
        resp = client.post(f"{BASE}/import", json={"content": csv_text}, headers=H)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["inserted"] == 1

        detail = client.get(f"{BASE}/TC609-I{suffix}", headers=H)
        assert detail.status_code == 200, detail.text
        body = detail.json()["data"]
        assert body["status"] == "pending", "导入行一律 pending，CSV 状态列不生效"
        assert body["primary"] == [], "导入不落映射"

    def test_csv_import_missing_column(self, client):
        resp = client.post(f"{BASE}/import", json={"content": "条款码,子指标\nTC609-X,基本信息\n"}, headers=H)
        assert resp.status_code == 422, resp.text
        assert "MEV-EVL-42215" in resp.text
