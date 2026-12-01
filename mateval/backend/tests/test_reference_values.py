"""参考值库：筛选、统计、导出与批量导入（原型 config-reference-values）。

参考值按 域/材料体系/指标/来源号/试验条件 去重；批量导入逐行复用单条入库，
重复或非法行按行回传，不阻塞其余行。
"""

from __future__ import annotations

import uuid

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _post(client, url, body=None):
    resp = client.post(url, json=body, headers=H)
    assert resp.status_code in (200, 201), f"{url} → {resp.status_code}: {resp.text[:300]}"
    return resp.json()["data"]


def _ref_body(suffix: str, **overrides) -> dict:
    body = {
        "domain": "frontier",
        "material_system": f"GH{suffix} 高温合金",
        "property": "持久寿命",
        "value": 32.0,
        "uncertainty": 2.1,
        "unit": "h",
        "conditions": {"temperature": "980℃", "stress": "120 MPa"},
        "template_field": "stress_rupture.life_h",
        "source_type": "standard",
        "source_ref": f"GB/T 2039-2012-{suffix}",
    }
    body.update(overrides)
    return body


class TestReferenceValues:
    def test_filter_by_source_type_and_keyword(self, client):
        suffix = uuid.uuid4().hex[:8]
        created = _post(client, "/api/v1/rel/reference-values", _ref_body(suffix))
        # 来源类型下推 SQL：命中刚建的行
        hit = client.get(
            "/api/v1/rel/reference-values",
            params={"source_type": "standard", "material_system": f"GH{suffix} 高温合金"},
            headers=H,
        ).json()["data"]
        assert created["id"] in {row["id"] for row in hit["items"]}
        # 关键字覆盖 材料体系/指标/来源号/模板字段
        by_keyword = client.get("/api/v1/rel/reference-values", params={"keyword": f"GH{suffix}"}, headers=H).json()[
            "data"
        ]
        assert created["id"] in {row["id"] for row in by_keyword["items"]}
        empty = client.get("/api/v1/rel/reference-values", params={"keyword": "no-such-ref-xyz"}, headers=H).json()[
            "data"
        ]
        assert empty["total"] == 0

    def test_stats_group_by_source(self, client):
        suffix = uuid.uuid4().hex[:8]
        _post(client, "/api/v1/rel/reference-values", _ref_body(suffix, source_type="literature"))
        stats = client.get("/api/v1/rel/reference-values/stats", headers=H).json()["data"]
        assert stats["all"] >= 1
        assert stats["by_source"].get("literature", 0) >= 1
        assert stats["source_labels"]["literature"] == "文献"
        assert stats["updated_at"] is not None

    def test_export_csv_contains_row(self, client):
        suffix = uuid.uuid4().hex[:8]
        _post(client, "/api/v1/rel/reference-values", _ref_body(suffix))
        resp = client.get("/api/v1/rel/reference-values/export", params={"keyword": f"GH{suffix}"}, headers=H)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/csv")
        text = resp.content.decode("utf-8-sig")
        assert text.splitlines()[0].startswith("领域,材料体系,性能指标")
        assert f"GH{suffix} 高温合金" in text

    def test_batch_import_partial_success(self, client):
        suffix = uuid.uuid4().hex[:8]
        first = _ref_body(suffix)
        duplicate = _ref_body(suffix)  # 同域/材料体系/指标/来源号/条件 → 拒绝
        other = _ref_body(suffix, material_system=f"TA15 {suffix} 钛合金", source_ref=f"HB 5143-{suffix}")
        result = _post(
            client,
            "/api/v1/rel/reference-values/batch",
            {"items": [first, duplicate, other]},
        )
        assert result["created"] == 2
        assert len(result["rejected"]) == 1
        assert result["rejected"][0]["row"] == 2
        assert result["rejected"][0]["code"].startswith("MEV-REL-409")

    def test_batch_rejects_empty_list(self, client):
        resp = client.post("/api/v1/rel/reference-values/batch", json={"items": []}, headers=H)
        assert resp.status_code == 422
