"""规则治理视图：指标卡与算子的统计条、关键字筛选与字典导出。

对应原型 config-indicators / config-operators 的工具栏（共 N 张 · 已发布/草稿/已弃用、
维度计数、导出字典）。指标卡发布后冻结，导出为只读快照。
"""

from __future__ import annotations

H = {"X-Internal-Auth": "mateval-test-internal-token"}


class TestIndicatorViews:
    def test_stats_counts_by_status_and_dim(self, client):
        resp = client.get("/api/v1/indicators/stats", headers=H)
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["all"] >= 1
        assert set(data["by_status"]) <= {"draft", "published", "deprecated"}
        assert set(data["by_dim"]) <= {"TRU", "GEN", "REL", "REP", "AIU", "DOC"}
        assert sum(data["by_status"].values()) == data["all"]
        assert sum(data["by_dim"].values()) == data["all"]

    def test_keyword_searches_id_name_and_operator(self, client):
        resp = client.get("/api/v1/indicators", params={"keyword": "TRU-01", "page_size": 100}, headers=H)
        assert resp.status_code == 200
        items = resp.json()["data"]["items"]
        assert items, "种子指标卡应包含 TRU-01"
        assert all("TRU-01" in (row["indicator_id"] or "") for row in items)

    def test_keyword_no_match_returns_empty(self, client):
        resp = client.get("/api/v1/indicators", params={"keyword": "no-such-indicator-xyz"}, headers=H)
        assert resp.json()["data"]["total"] == 0

    def test_export_csv_header_and_rows(self, client):
        resp = client.get("/api/v1/indicators/export", headers=H)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/csv")
        text = resp.content.decode("utf-8-sig")
        lines = text.splitlines()
        assert lines[0].startswith("指标号,版本,名称,一级维度")
        # 种子指标卡至少一条数据行
        assert len(lines) > 1

    def test_operator_stats_present(self, client):
        resp = client.get("/api/v1/operators/stats", headers=H)
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["all"] >= 1
        assert sum(data["by_status"].values()) == data["all"]

    def test_operator_export_csv_header(self, client):
        resp = client.get("/api/v1/operators/export", headers=H)
        assert resp.status_code == 200
        assert resp.content.decode("utf-8-sig").splitlines()[0].startswith("算子标识,版本,名称")

    def test_profile_stats_counts(self, client):
        resp = client.get("/api/v1/config-profiles/stats", headers=H)
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["all"] >= 0
        assert sum(data["by_status"].values()) == data["all"]
        assert sum(data["by_type"].values()) == data["all"]

    def test_profile_export_csv_header(self, client):
        resp = client.get("/api/v1/config-profiles/export", headers=H)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/csv")
        assert resp.content.decode("utf-8-sig").splitlines()[0].startswith("配置集标识,版本,类型")

    def test_profile_keyword_filters(self, client):
        miss = client.get("/api/v1/config-profiles", params={"keyword": "no-such-profile-xyz"}, headers=H)
        assert miss.json()["data"]["total"] == 0
