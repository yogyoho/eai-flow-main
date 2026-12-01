"""指标字典版本与卡片版本演进（GEN-03 收录）。

字典发布即冻结：卡片一经纳入就按 pinned 版本加载，历史任务永远读它当时的字典。
本轮把 GEN-03 从草稿卡推进到 1.1.0 并纳入字典 2026.12.1，这里钉住四件事：
字典清单完整、卡片版本按需单独演进、pinned 版本不被更新的卡片顶替、
未发布卡片永远进不了评价任务。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.modules.evalconfig import seed_data

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def test_default_dict_release_contains_every_published_card(client):
    resp = client.get("/api/v1/dict-releases", params={"page_size": 100}, headers=H)
    assert resp.status_code == 200
    items = {row["dict_ver"]: row for row in resp.json()["data"]["items"]}

    release = items[seed_data.DICT_VERSION]
    refs = {(c["indicator_id"], c["version"]) for c in release["cards"]}
    assert len(refs) == 22
    assert ("GEN-03", "1.1.0") in refs
    assert all(version for _, version in refs), "字典必须点名卡片版本，不能只写指标号"


def test_gen03_card_is_published_with_operator(client):
    resp = client.get("/api/v1/indicators", params={"keyword": "GEN-03", "page_size": 100}, headers=H)
    rows = [row for row in resp.json()["data"]["items"] if row["indicator_id"] == "GEN-03"]

    assert len(rows) == 1
    card = rows[0]
    assert card["version"] == "1.1.0"
    assert card["status"] == "published"
    assert card["operator_id"] == "gen-usage-compliance"
    assert card["operator_version"] == "1.0.0"


def test_card_version_can_advance_per_indicator():
    """单张卡写 card_version 时不影响其余卡的版本（避免整表复制）。"""
    cards = {card["indicator_id"]: card for card in seed_data.indicator_cards()}

    assert cards["GEN-03"]["version"] == "1.1.0"
    assert cards["TRU-01"]["version"] == seed_data.INDICATOR_CARD_VERSION
    assert cards["AIU-03"]["version"] == seed_data.INDICATOR_CARD_VERSION


def test_each_dimension_indicator_weights_sum_to_one():
    """维度内指标建议权重和为 1：新增/下线指标时必须同步复核，否则维度分被暗中缩放。"""
    totals: dict[str, float] = {}
    for card in seed_data.indicator_cards():
        totals[card["dim_l1"]] = totals.get(card["dim_l1"], 0.0) + float(card["default_weight"])

    assert totals == {"TRU": 1.0, "GEN": 1.0, "REL": 1.0, "REP": 1.0, "AIU": 1.0}


# ── 加载口径（pinned 版本 / 未发布卡）────────────────────────────────────────


def _dataset(client) -> str:
    suffix = "dict-" + __import__("uuid").uuid4().hex[:8]
    node = client.post(
        "/api/v1/ops/nodes",
        json={"node_id": f"{suffix}-node", "name": "字典测试节点", "kind": "node", "domains": ["前沿材料"]},
        headers=H,
    ).json()["data"]
    ds = client.post(
        "/api/v1/trace/datasets",
        json={
            "node_id": node["node_id"],
            "domain": "frontier",
            "title": f"字典测试数据集 {suffix}",
            "data_class": "internal",
            "fingerprint": "sha256:" + f"{suffix:<0{64}}"[:64],
            "record_count": 3,
        },
        headers=H,
    ).json()["data"]
    return ds["dataset_id"]


def _load_cards(dict_cards: list[dict], scope: list[str] | None = None):
    from app.db.engine import new_session
    from app.models.meta import MevDictRelease
    from app.modules.engine.pipeline import _load_cards as load

    async def _run():
        async with new_session() as session:
            row = MevDictRelease(dict_ver="test-release", cards=dict_cards, cards_hash="x", status="published")
            task = SimpleNamespace(scope=scope or ["TRU", "GEN", "REL", "REP", "AIU"])
            return await load(session, task, row)

    return asyncio.run(_run())


def _insert_card(client, indicator_id: str, version: str, status: str) -> None:
    import uuid
    from datetime import UTC, datetime

    from app.db.engine import new_session
    from app.models.meta import MevIndicatorCard

    async def _seed() -> None:
        async with new_session() as session:
            session.add(
                MevIndicatorCard(
                    indicator_id=indicator_id,
                    version=version,
                    dim_l1="TRU",
                    dim_l2="测试",
                    name="版本测试卡",
                    definition="仅用于版本解析测试",
                    formula="score = 1",
                    operator_id="tru-lineage-completeness",
                    operator_version="1.4.0",
                    inputs=[],
                    value_domain={"type": "range", "min": 0, "max": 1},
                    thresholds={"excellent": 1.0, "good": 0.9, "pass": 0.8},
                    na_rule="测试",
                    default_weight=0.1,
                    audit_level="none",
                    status=status,
                    published_at=datetime.now(UTC) if status == "published" else None,
                    created_by=uuid.uuid4(),
                )
            )
            await session.commit()

    asyncio.run(_seed())


def test_pinned_card_version_is_not_replaced_by_newer_published_one(client):
    _insert_card(client, "TRU-01", "9.9.9", "published")

    cards = _load_cards([{"indicator_id": "TRU-01", "version": seed_data.INDICATOR_CARD_VERSION}], ["TRU"])

    assert len(cards) == 1
    assert cards[0].version == seed_data.INDICATOR_CARD_VERSION


def test_draft_card_never_loads_even_when_newest(client):
    _insert_card(client, "TRU-02", "9.9.9", "draft")

    cards = _load_cards([{"indicator_id": "TRU-02"}], ["TRU"])

    assert len(cards) == 1
    assert cards[0].version == seed_data.INDICATOR_CARD_VERSION
    assert cards[0].indicator_id == "TRU-02"


def test_release_scope_limits_loaded_cards(client):
    cards = _load_cards(seed_data.dict_cards(), ["GEN"])

    assert {card.dim_l1 for card in cards} == {"GEN"}
    assert {card.indicator_id for card in cards} == {"GEN-01", "GEN-02", "GEN-03"}


def test_dict_release_cannot_include_unpublished_card(client):
    """字典发布校验：未发布卡片不能进字典（否则冻结快照指向一张不可用卡）。"""
    _insert_card(client, "TRU-03", "7.7.7", "draft")

    resp = client.post(
        "/api/v1/dict-releases",
        json={"dict_ver": "2099.1.1", "cards": [{"indicator_id": "TRU-03", "version": "7.7.7"}]},
        headers={**H, "Idempotency-Key": "dict-unpublished-1", "X-CSRF-Token": "test"},
    )

    assert resp.status_code == 422, resp.text[:300]
    assert "未发布" in resp.json()["message"]


def test_unknown_card_reference_is_rejected(client):
    resp = client.post(
        "/api/v1/dict-releases",
        json={"dict_ver": "2099.1.2", "cards": [{"indicator_id": "XXX-99", "version": "1.0.0"}]},
        headers={**H, "Idempotency-Key": "dict-missing-1", "X-CSRF-Token": "test"},
    )

    assert resp.status_code == 404, resp.text[:300]
