"""通用分类数据字典：列表/增改删/未知分类校验（生产口径与 SQLite 一致）。"""

from __future__ import annotations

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
    # 种子：5 领域 / 3 分级 / 4 等级，label 为中文
    assert len(by_type["domain"]) == 5
    assert by_type["domain"][0]["item_label"] == "钢铁"
    assert [i["item_label"] for i in by_type["data_class"]] == ["公开", "内部", "高值"]
    assert by_type["grade"][0]["item_label"].startswith("A 级")
    # 单分类过滤
    only = client.get("/api/v1/dict-items?dict_type=grade", headers=H).json()["data"]
    assert all(i["dict_type"] == "grade" for i in only["items"])


def test_create_update_disable_delete(client):
    created = _post(
        client,
        "/api/v1/dict-items",
        {
            "dict_type": "domain",
            "item_code": "polymer",
            "item_label": "聚合物",
            "sort_no": 60,
            "remark": "QA",
        },
    )
    assert created["item_label"] == "聚合物"
    # 重复 → 409
    dup = client.post(
        "/api/v1/dict-items",
        json={
            "dict_type": "domain",
            "item_code": "polymer",
            "item_label": "重复",
        },
        headers=H,
    )
    assert dup.status_code == 409
    # 更新 label
    upd = client.put("/api/v1/dict-items/domain/polymer", json={"item_label": "聚合物材料"}, headers=H)
    assert upd.status_code == 200 and upd.json()["data"]["item_label"] == "聚合物材料"
    # 停用后默认列表不含、include_disabled 含
    client.put("/api/v1/dict-items/domain/polymer", json={"enabled": False}, headers=H)
    visible = client.get("/api/v1/dict-items?dict_type=domain", headers=H).json()["data"]
    assert all(i["item_code"] != "polymer" for i in visible["items"])
    all_rows = client.get("/api/v1/dict-items?dict_type=domain&include_disabled=true", headers=H).json()["data"]
    assert any(i["item_code"] == "polymer" for i in all_rows["items"])
    # 删除
    deleted = client.delete("/api/v1/dict-items/domain/polymer", headers=H)
    assert deleted.status_code == 200
    gone = client.get("/api/v1/dict-items?dict_type=domain&include_disabled=true", headers=H).json()["data"]
    assert all(i["item_code"] != "polymer" for i in gone["items"])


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
