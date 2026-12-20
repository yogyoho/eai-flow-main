"""通用分类数据字典：列表/增改删/未知分类校验（生产口径与 SQLite 一致）。"""

from __future__ import annotations

from app.bootstrap import DICT_ITEMS_SEED

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _post(client, url, body=None):
    resp = client.post(url, json=body, headers=H)
    assert resp.status_code in (200, 201, 202), f"{url} → {resp.status_code}: {resp.text[:200]}"
    return resp.json()["data"]


def test_list_returns_types_and_seeded_items(client):
    data = client.get("/api/v1/dict-items", headers=H).json()["data"]
    types = {t["type"] for t in data["types"]}
    assert {"domain", "data_class", "grade", "cred_type", "task_trigger"} <= types
    by_type = {}
    for item in data["items"]:
        by_type.setdefault(item["dict_type"], []).append(item)
    # 种子计数按 DICT_ITEMS_SEED 推导（材料语义词表收敛后 domain 扩到 12 项），
    # 避免 词表扩充 → 测试魔法数字失效 的回归；label 断言锁定种子内容口径。
    seeded_domain = [row for row in DICT_ITEMS_SEED if row[0] == "domain"]
    assert len(by_type["domain"]) == len(seeded_domain)
    assert by_type["domain"][0]["item_label"] == "钢铁"
    assert [i["item_label"] for i in by_type["data_class"]] == ["公开", "内部", "高值"]
    assert by_type["grade"][0]["item_label"].startswith("A 级")
    # 词表收敛新增 ref_property 分类（参考值库共用），登记即暴露
    assert "ref_property" in types
    # 单分类过滤
    only = client.get("/api/v1/dict-items?dict_type=grade", headers=H).json()["data"]
    assert all(i["dict_type"] == "grade" for i in only["items"])


def test_create_update_disable_delete(client):
    # 不能复用种子词表里的 code（如 polymer）：创建会 409，停用/删除会污染种子行。
    code = "qa-polymer"
    created = _post(
        client,
        "/api/v1/dict-items",
        {
            "dict_type": "domain",
            "item_code": code,
            "item_label": "聚合物（QA）",
            "sort_no": 130,
            "remark": "QA",
        },
    )
    assert created["item_label"] == "聚合物（QA）"
    # 重复 → 409
    dup = client.post(
        "/api/v1/dict-items",
        json={
            "dict_type": "domain",
            "item_code": code,
            "item_label": "重复",
        },
        headers=H,
    )
    assert dup.status_code == 409
    # 更新 label
    upd = client.put(f"/api/v1/dict-items/domain/{code}", json={"item_label": "聚合物材料"}, headers=H)
    assert upd.status_code == 200 and upd.json()["data"]["item_label"] == "聚合物材料"
    # 停用后默认列表不含、include_disabled 含
    client.put(f"/api/v1/dict-items/domain/{code}", json={"enabled": False}, headers=H)
    visible = client.get("/api/v1/dict-items?dict_type=domain", headers=H).json()["data"]
    assert all(i["item_code"] != code for i in visible["items"])
    all_rows = client.get("/api/v1/dict-items?dict_type=domain&include_disabled=true", headers=H).json()["data"]
    assert any(i["item_code"] == code for i in all_rows["items"])
    # 删除
    deleted = client.delete(f"/api/v1/dict-items/domain/{code}", headers=H)
    assert deleted.status_code == 200
    gone = client.get("/api/v1/dict-items?dict_type=domain&include_disabled=true", headers=H).json()["data"]
    assert all(i["item_code"] != code for i in gone["items"])


def test_unknown_type_rejected(client):
    resp = client.post(
        "/api/v1/dict-items",
        json={
            "dict_type": "no_such_type",
            "item_code": "x",
            "item_label": "X",
        },
        headers=H,
    )
    assert resp.status_code == 400
    resp2 = client.get("/api/v1/dict-items?dict_type=no_such_type", headers=H)
    assert resp2.status_code == 404
