"""指标字典版本与卡片版本演进（2026.12.3：原型 P-18 的 23 张口径）。

字典发布即冻结：卡片一经纳入就按 pinned 版本加载，历史任务永远读它当时的字典。
本轮按原型 P-18 收敛为 23 张（TRU 6 / GEN 3 / REL 6 / REP 3 / AIU 3 / DOC 2），
冲突卡版本按补丁位递增（原型版本被既有行占用 → 1.0.1）。这里钉住五件事：
字典清单完整、卡片版本分配规则、审计级别映射、维度权重和为 1、
pinned 版本不被更新的卡片顶替、未发布卡片永远进不了评价任务。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.modules.evalconfig import seed_data

H = {"X-Internal-Auth": "mateval-test-internal-token"}

# 原型 P-18 的 23 张卡 → (算子@版本, 卡片版本)；冲突卡的卡片版本按补丁位递增。
PROTOTYPE_CARDS: dict[str, tuple[str, str, str]] = {
    "TRU-01": ("tru-lineage-completeness@1.4.0", "1.2.0", "0.25"),
    "TRU-02": ("tru-credential-coverage@1.2.1", "1.0.1", "0.20"),
    "TRU-03": ("tru-proof-completeness@1.2.0", "1.2.0", "0.20"),
    "TRU-04": ("tru-proof-verifiability@1.1.0", "1.1.0", "0.15"),
    "TRU-05": ("tru-fingerprint-continuity@1.2.0", "1.0.0", "0.10"),
    "TRU-06": ("tru-org-qualification@1.0.2", "1.0.0", "0.10"),
    "GEN-01": ("gen-declaration-completeness@1.1.0", "1.1.0", "0.40"),
    "GEN-02": ("gen-synthesis-transparency@1.0.2", "1.1.0", "0.35"),
    "GEN-03": ("gen-declaration-consistency@1.0.0", "1.0.1", "0.25"),
    "REL-01": ("rel-rule-violation@2.0.3", "1.1.0", "0.25"),
    "REL-02": ("rel-reference-deviation@2.1.0", "1.0.1", "0.20"),
    "REL-03": ("rel-consistency@1.1.4", "1.0.1", "0.15"),
    "REL-04": ("rel-outlier@1.0.3", "1.0.1", "0.15"),
    "REL-05": ("rel-unit-terminology@1.0.2", "1.0.1", "0.15"),
    "REL-06": ("rel-key-field-completeness@1.2.0", "1.0.1", "0.10"),
    "REP-01": ("repro-environment@1.5.0", "1.0.2", "0.40"),
    "REP-02": ("repro-element-coverage@1.3.0", "1.1.0", "0.35"),
    "REP-03": ("repro-success-rate@1.6.0", "1.1.0", "0.25"),
    "AIU-01": ("aiu-gen-detection@2.2.0", "1.2.0", "0.50"),
    "AIU-02": ("aiu-annotation-quality@0.9.4", "1.1.0", "0.30"),
    "AIU-03": ("aiu-evidence-consistency@1.1.0", "1.0.1", "0.20"),
    "DOC-01": ("doc-basic-info@1.0.0", "1.0.1", "0.50"),
    "DOC-02": ("doc-content-coverage@1.0.0", "1.0.1", "0.50"),
}


def test_default_dict_release_contains_every_published_card(client):
    resp = client.get("/api/v1/dict-releases", params={"page_size": 100}, headers=H)
    assert resp.status_code == 200
    items = {row["dict_ver"]: row for row in resp.json()["data"]["items"]}

    release = items[seed_data.DICT_VERSION]
    refs = {(c["indicator_id"], c["version"]) for c in release["cards"]}
    assert len(refs) == 23
    assert refs == {(indicator, card[1]) for indicator, card in PROTOTYPE_CARDS.items()}
    assert all(version for _, version in refs), "字典必须点名卡片版本，不能只写指标号"


def test_seed_cards_match_prototype_catalog():
    """23 张卡按原型 P-18 落库：ID/名称集合、算子绑定、卡片版本、权重、审计级别。"""
    cards = {card["indicator_id"]: card for card in seed_data.indicator_cards()}

    assert len(cards) == 23
    assert set(cards) == set(PROTOTYPE_CARDS)
    by_dim: dict[str, int] = {}
    for card in cards.values():
        by_dim[card["dim_l1"]] = by_dim.get(card["dim_l1"], 0) + 1
    assert by_dim == {"TRU": 6, "GEN": 3, "REL": 6, "REP": 3, "AIU": 3, "DOC": 2}

    for indicator, (operator_ref, version, weight) in PROTOTYPE_CARDS.items():
        card = cards[indicator]
        op_id, op_ver = operator_ref.split("@")
        assert card["version"] == version, indicator
        assert card["operator_id"] == op_id, indicator
        assert card["operator_version"] == op_ver, indicator
        assert f"{float(card['default_weight']):.2f}" == weight, indicator


def test_audit_levels_match_prototype_mapping():
    """强制 → mandatory、抽样 → sampled、无 → none；DOC 门槛不是审计级别（none）。"""
    cards = {card["indicator_id"]: card for card in seed_data.indicator_cards()}

    mandatory = {"TRU-02", "TRU-03", "GEN-01", "GEN-03", "REL-02", "REL-06", "REP-02", "AIU-01", "AIU-03"}
    sampled = {
        "TRU-01",
        "TRU-04",
        "TRU-05",
        "TRU-06",
        "GEN-02",
        "REL-01",
        "REL-04",
        "REL-05",
        "REP-01",
        "REP-03",
        "AIU-02",
    }
    for indicator, card in cards.items():
        expected = "mandatory" if indicator in mandatory else "sampled" if indicator in sampled else "none"
        assert card["audit_level"] == expected, indicator
    assert cards["DOC-01"]["audit_level"] == "none"
    assert cards["DOC-02"]["audit_level"] == "none"


def test_gen03_card_is_published_with_operator(client):
    resp = client.get("/api/v1/indicators", params={"keyword": "GEN-03", "page_size": 100}, headers=H)
    rows = [row for row in resp.json()["data"]["items"] if row["indicator_id"] == "GEN-03"]

    assert len(rows) == 1
    card = rows[0]
    assert card["version"] == "1.0.1"
    assert card["status"] == "published"
    assert card["operator_id"] == "gen-declaration-consistency"
    assert card["operator_version"] == "1.0.0"


def test_card_versions_follow_conflict_bump_rule():
    """版本分配规则：原型版本可用则沿用，冲突卡按补丁位递增（全部显式写 card_version）。"""
    cards = {card["indicator_id"]: card for card in seed_data.indicator_cards()}

    assert cards["TRU-01"]["version"] == "1.2.0"  # 原型版本空闲，沿用（1.2.0 为口径升级版本）
    assert cards["TRU-06"]["version"] == "1.0.0"  # 新卡 ID，沿用原型版本
    assert cards["GEN-03"]["version"] == "1.0.1"  # 原型 1.0.0 被历史草稿行占用
    assert cards["REL-02"]["version"] == "1.0.1"  # 与已发布旧行冲突
    assert cards["DOC-02"]["version"] == "1.0.1"
    defaults = {i for i, c in cards.items() if c["version"] == seed_data.INDICATOR_CARD_VERSION}
    assert defaults == {"TRU-05", "TRU-06"}, "其余 21 张卡都显式写 card_version（冲突递增或沿用原型版本）"


def test_each_dimension_indicator_weights_sum_to_one():
    """维度内指标建议权重和为 1：新增/下线指标时必须同步复核，否则维度分被暗中缩放。

    DOC 0.5/0.5 只保持种子校验口径；报告聚合中 DOC 不参与总分加权（报告级门槛）。
    """
    totals: dict[str, float] = {}
    for card in seed_data.indicator_cards():
        totals[card["dim_l1"]] = totals.get(card["dim_l1"], 0.0) + float(card["default_weight"])

    assert totals == {"TRU": 1.0, "GEN": 1.0, "REL": 1.0, "REP": 1.0, "AIU": 1.0, "DOC": 1.0}


# ── 加载口径（pinned 版本 / 未发布卡 / DOC 门槛维度恒加载）──────────────────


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

    cards = _load_cards([{"indicator_id": "TRU-01", "version": "1.2.0"}], ["TRU"])

    assert len(cards) == 1
    assert cards[0].version == "1.2.0"


def test_draft_card_never_loads_even_when_newest(client):
    _insert_card(client, "TRU-02", "9.9.9", "draft")

    cards = _load_cards([{"indicator_id": "TRU-02"}], ["TRU"])

    assert len(cards) == 1
    assert cards[0].version == "1.0.1"
    assert cards[0].indicator_id == "TRU-02"


def test_release_scope_limits_loaded_cards(client):
    cards = _load_cards(seed_data.dict_cards(), ["GEN"])

    assert {card.dim_l1 for card in cards} == {"GEN", "DOC"}, "DOC 门槛维度恒加载，业务维度按 scope 过滤"
    assert {card.indicator_id for card in cards if card.dim_l1 == "GEN"} == {"GEN-01", "GEN-02", "GEN-03"}


def test_doc_cards_load_regardless_of_task_scope(client):
    """DOC 是报告级门槛维度：任务 scope 不含 DOC 也要加载（不进五维加权）。"""
    cards = _load_cards(seed_data.dict_cards(), ["TRU"])

    assert {card.dim_l1 for card in cards} == {"TRU", "DOC"}
    assert {card.indicator_id for card in cards if card.dim_l1 == "DOC"} == {"DOC-01", "DOC-02"}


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
