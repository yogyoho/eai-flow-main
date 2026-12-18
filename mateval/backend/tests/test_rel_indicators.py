"""REL-02~05 指标算子：扫描口径、降级与接线（详细设计 §7.5）。

指标分从最近表格快照 + 规则包现算，分母按校核类型各自计算：
重复测量按平行样对数、离群按有效数值条数、单位按声明了单位的字段数、
参考值按「字段 + 不确定度 + 单位 + 条件」都可比的样本数。判不了就 N/A，
不把「缺少依据」算成「不合格」。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.modules.rel import scan

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _uid() -> str:
    return uuid.uuid4().hex[:10]


# ── 纯扫描口径 ─────────────────────────────────────────────────────────────


def test_replicate_metric_counts_pairs_and_flags_spread():
    records = [
        {"batch": "a", "strength": 100.0},
        {"batch": "a", "strength": 101.0},
        {"batch": "a", "strength": 102.0},
        {"batch": "b", "strength": 100.0},
        {"batch": "b", "strength": 120.0},
    ]
    rules = [
        {
            "id": "R-03",
            "kind": "replicate_agreement",
            "field": "strength",
            "condition": {"group_by": "batch", "spread_lt": 0.05},
        }
    ]

    outcome = scan.replicate_agreement_metric(records, rules)

    # a 组 3 对全部在限内；b 组 1 对超限（相对极差 0.1818）。
    assert outcome.score == pytest.approx(0.75)
    assert outcome.detail["total_pairs"] == 4
    assert outcome.detail["within_pairs"] == 3


def test_replicate_metric_without_pairs_is_not_evaluable():
    outcome = scan.replicate_agreement_metric(
        [{"batch": "a", "strength": 100.0}, {"batch": "b", "strength": 101.0}],
        [{"id": "R-03", "kind": "replicate_agreement", "field": "strength", "condition": {"group_by": "batch"}}],
    )

    assert outcome.score is None
    assert "无重复测量记录" in (outcome.reason or "")


def test_replicate_metric_without_rule_is_not_evaluable():
    outcome = scan.replicate_agreement_metric([{"x": 1.0}], [])

    assert outcome.score is None
    assert "规则包未定义" in (outcome.reason or "")


def test_replicate_metric_does_not_group_missing_values():
    """缺分组值的记录不得被当作同一组凑对（否则 null 会混成一组）。"""
    records = [
        {"strength": 100.0},
        {"strength": 200.0},
        {"batch": "a", "strength": 100.0},
        {"batch": "a", "strength": 101.0},
    ]
    rules = [{"id": "R-03", "kind": "replicate_agreement", "field": "strength", "condition": {"group_by": "batch"}}]

    outcome = scan.replicate_agreement_metric(records, rules)

    assert outcome.detail["total_pairs"] == 1
    assert outcome.detail["rules"][0]["missing_group"] == 2
    assert outcome.score == pytest.approx(1.0)


def test_outlier_metric_requires_minimum_samples():
    records = [{"x": float(i)} for i in range(5)]
    outcome = scan.outlier_metric(records, [{"id": "R-04", "kind": "outlier", "field": "x"}])

    assert outcome.score is None
    assert outcome.detail["skipped"][0]["reason"].startswith("有效数值不足")


def test_outlier_metric_flags_extreme_value():
    records = [{"x": float(i)} for i in range(1, 10)] + [{"x": 100.0}]
    outcome = scan.outlier_metric(records, [{"id": "R-04", "kind": "outlier", "field": "x"}])

    assert outcome.score == pytest.approx(0.9)
    assert outcome.detail["evaluated"] == 10
    assert outcome.detail["outliers"] == 1


def test_outlier_metric_constant_column_is_not_evaluable():
    records = [{"x": 5.0} for _ in range(10)]
    outcome = scan.outlier_metric(records, [{"id": "R-04", "kind": "outlier", "field": "x"}])

    assert outcome.score is None
    assert "无离散度" in outcome.detail["skipped"][0]["reason"]


def test_unit_metric_treats_aliases_as_equal():
    records = [
        {"strength": 900.0, "strength_unit": "MPa"},
        {"strength": 900.0, "strength_unit": "Mpa"},
        {"strength": 900.0, "strength_unit": "兆帕"},
        {"strength": 900.0, "strength_unit": "psi"},
    ]
    rules = [{"id": "R-05", "kind": "unit_norm", "field": "strength", "condition": {"unit": "MPa"}}]

    outcome = scan.unit_norm_metric(
        records,
        rules,
        unit_map={"MPa": "MPa", "Mpa": "MPa", "兆帕": "MPa", "psi": "psi"},
    )

    assert outcome.score == pytest.approx(0.75)
    assert outcome.detail["evaluated"] == 4
    assert outcome.detail["violations"] == 1


def test_unit_metric_without_units_is_not_evaluable():
    outcome = scan.unit_norm_metric(
        [{"strength": 900.0}],
        [{"id": "R-05", "kind": "unit_norm", "field": "strength", "condition": {"unit": "MPa"}}],
    )

    assert outcome.score is None
    assert "无数值型字段的单位可校验" in (outcome.reason or "")


def test_reference_metric_uses_standard_uncertainty():
    records = [{"stress_rupture.life_h": 30.0}, {"stress_rupture.life_h": 34.0}]
    references = [
        {
            "id": 1,
            "template_field": "stress_rupture.life_h",
            "property": "持久寿命",
            "value": 32.0,
            "uncertainty": 2.0,
            "unit": "h",
            "conditions": {},
        }
    ]

    outcome = scan.reference_value_metric(records, references)

    # |30−32|/2 = 1，|34−32|/2 = 1 → MAD_norm = 1 → 1/(1+1) = 0.5
    assert outcome.score == pytest.approx(0.5)
    assert outcome.detail["samples"] == 2
    assert outcome.detail["mad_norm"] == pytest.approx(1.0)


def test_reference_metric_skips_missing_uncertainty():
    outcome = scan.reference_value_metric(
        [{"life_h": 30.0}],
        [{"id": 1, "template_field": "life_h", "value": 32.0, "uncertainty": None, "unit": "h"}],
    )

    assert outcome.score is None
    assert outcome.detail["skipped"][0]["reason"].startswith("缺标准不确定度")


def test_reference_metric_skips_unit_mismatch():
    outcome = scan.reference_value_metric(
        [{"life_h": 30.0, "life_h_unit": "MPa"}],
        [{"id": 1, "template_field": "life_h", "value": 32.0, "uncertainty": 2.0, "unit": "h"}],
    )

    assert outcome.score is None
    assert outcome.detail["unit_mismatch_skipped"] == 1
    assert "无可比样本" in (outcome.reason or "")


def test_reference_metric_requires_matching_conditions():
    outcome = scan.reference_value_metric(
        [{"life_h": 30.0, "temperature": "900℃"}],
        [
            {
                "id": 1,
                "template_field": "life_h",
                "value": 32.0,
                "uncertainty": 2.0,
                "unit": "h",
                "conditions": {"temperature": "980℃"},
            }
        ],
    )

    assert outcome.score is None
    assert "无可比样本" in (outcome.reason or "")


# ── 算子接线（真实快照 + 规则包 + 参考值） ─────────────────────────────────


def _post(client, url: str, body: dict, headers: dict | None = None) -> dict:
    resp = client.post(url, json=body, headers=headers or H)
    assert resp.status_code in (200, 201, 202), f"{url} → {resp.status_code}: {resp.text[:400]}"
    return resp.json()["data"]


def _dataset(client, domain: str) -> str:
    suffix = _uid()
    node = _post(
        client,
        "/api/v1/ops/nodes",
        {"node_id": f"rel-ind-{suffix}", "name": "REL 指标节点", "kind": "node", "domains": [domain]},
    )
    ds = _post(
        client,
        "/api/v1/trace/datasets",
        {
            "node_id": node["node_id"],
            "domain": domain,
            "title": f"REL 指标数据集 {suffix}",
            "data_class": "internal",
            "fingerprint": "sha256:" + f"{suffix:<0{64}}"[:64],
            "record_count": 12,
        },
    )
    return ds["dataset_id"]


def _upload(client, dataset_id: str, records: list[dict]) -> dict:
    return _post(
        client,
        "/api/v1/data/snapshots",
        {
            "dataset_id": dataset_id,
            "modality": "tabular",
            "records": records,
            "schema": [{"name": "strength", "type": "number", "unit": "MPa"}],
        },
    )


def _seed_rule_pack(domain: str, rules: list[dict], profile_id: str) -> None:
    """直接落一份已发布规则包（审批字段满足库内 CHECK）。"""
    import asyncio

    from app.common.hashing import sha256_of
    from app.db.engine import new_session
    from app.models.meta import MevConfigProfile

    async def _run() -> None:
        now = datetime.now(UTC)
        async with new_session() as session:
            session.add(
                MevConfigProfile(
                    profile_type="rule_set",
                    profile_id=profile_id,
                    version="1.0.0",
                    domain=domain,
                    scenario=None,
                    payload={"rules": rules},
                    payload_hash=sha256_of({"rules": rules}),
                    change_note="REL 指标测试规则包",
                    status="published",
                    created_by=uuid.uuid4(),
                    submitted_by=uuid.uuid4(),
                    submitted_at=now,
                    approved_by=uuid.uuid4(),
                    approved_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            await session.commit()

    asyncio.run(_run())


_REL_OPERATOR_IDS = {
    "REL-01": "rel-rule-violation",
    "REL-02": "rel-reference-deviation",
    "REL-03": "rel-consistency",
    "REL-04": "rel-outlier",
    "REL-05": "rel-unit-terminology",
    "REL-06": "rel-key-field-completeness",
}


def _run_operator(dataset_id: str, indicator: str):
    import asyncio

    from app.db.engine import new_session
    from app.modules.engine import operators

    async def _run():
        async with new_session() as session:
            ctx = {
                "dataset_id": dataset_id,
                "dataset_fingerprint": "sha256:" + "aa" * 32,
                "dict_ver": "test",
                "dataset": {"domain": "test"},
            }
            card = SimpleNamespace(
                indicator_id=indicator, version="1.0.0", operator_id=_REL_OPERATOR_IDS.get(indicator)
            )
            return await operators.run_operator(session, ctx, card, {})

    return asyncio.run(_run())


def test_operator_rel05_scores_normalized_units(client):
    domain = f"rel-unit-{_uid()}"
    dataset_id = _dataset(client, domain)
    _upload(
        client,
        dataset_id,
        [
            {"strength": 900.0, "strength_unit": "MPa"},
            {"strength": 905.0, "strength_unit": "Mpa"},
            {"strength": 910.0, "strength_unit": "兆帕"},
        ],
    )
    _seed_rule_pack(
        domain,
        [{"id": "R-05", "kind": "unit_norm", "field": "strength", "condition": {"unit": "MPa"}}],
        f"rel.unit.{_uid()}",
    )

    result = _run_operator(dataset_id, "REL-05")

    assert result.score == pytest.approx(1.0)
    assert result.na_flag is False
    assert result.raw_value["unit_source"] in ("local", "exact", "ontology")
    assert result.raw_value["detail"]["evaluated"] == 3


def test_operator_rel04_uses_robust_outlier_check(client):
    domain = f"rel-out-{_uid()}"
    dataset_id = _dataset(client, domain)
    _upload(client, dataset_id, [{"x": float(i)} for i in range(1, 10)] + [{"x": 100.0}])
    _seed_rule_pack(
        domain,
        [{"id": "R-04", "kind": "outlier", "field": "x", "condition": {"sigma": 3.0}}],
        f"rel.outlier.{_uid()}",
    )

    result = _run_operator(dataset_id, "REL-04")

    assert result.score == pytest.approx(0.9)
    assert result.raw_value["detail"]["outliers"] == 1


def test_operator_rel03_groups_by_batch(client):
    domain = f"rel-rep-{_uid()}"
    dataset_id = _dataset(client, domain)
    _upload(
        client,
        dataset_id,
        [
            {"batch": "a", "strength": 100.0},
            {"batch": "a", "strength": 101.0},
            {"batch": "b", "strength": 100.0},
            {"batch": "b", "strength": 120.0},
        ],
    )
    _seed_rule_pack(
        domain,
        [
            {
                "id": "R-03",
                "kind": "replicate_agreement",
                "field": "strength",
                "condition": {"group_by": "batch", "spread_lt": 0.05},
            }
        ],
        f"rel.replicate.{_uid()}",
    )

    result = _run_operator(dataset_id, "REL-03")

    assert result.score == pytest.approx(0.5)
    assert result.raw_value["detail"]["total_pairs"] == 2


def test_operator_rel02_uses_reference_value_library(client):
    domain = f"rel-ref-{_uid()}"
    dataset_id = _dataset(client, domain)
    suffix = _uid()
    _post(
        client,
        "/api/v1/rel/reference-values",
        {
            "domain": domain,
            "material_system": "GH4169",
            "property": "持久寿命",
            "value": 32.0,
            "uncertainty": 2.0,
            "unit": "h",
            "conditions": {},
            "template_field": "life_h",
            "source_type": "standard",
            "source_ref": f"GB/T 2039-{suffix}",
        },
    )
    _upload(
        client,
        dataset_id,
        [{"life_h": 30.0, "life_h_unit": "h"}, {"life_h": 34.0, "life_h_unit": "h"}],
    )

    result = _run_operator(dataset_id, "REL-02")

    assert result.score == pytest.approx(0.5)
    assert result.raw_value["detail"]["samples"] == 2


def test_operator_rel02_without_snapshot_is_not_evaluable(client):
    domain = f"rel-ref-empty-{_uid()}"
    dataset_id = _dataset(client, domain)

    result = _run_operator(dataset_id, "REL-02")

    assert result.score is None
    assert result.na_flag is True
    assert result.na_reason == "数据快照未接入"


def test_rule_pack_selection_prefers_domain_scoped_over_generic(client):
    """同域已发布规则包优先于 domain=null 的通用包。"""
    import asyncio

    from app.db.engine import new_session
    from app.modules.rel.service import select_rule_pack

    domain = f"rel-select-{_uid()}"
    dataset_id = _dataset(client, domain)
    generic_id = f"rel.generic.{_uid()}"
    scoped_id = f"rel.scoped.{_uid()}"
    _seed_rule_pack(None, [{"id": "G", "kind": "unit_norm", "field": "x", "condition": {"unit": "MPa"}}], generic_id)
    _seed_rule_pack(domain, [{"id": "S", "kind": "unit_norm", "field": "x", "condition": {"unit": "MPa"}}], scoped_id)

    async def _run():
        async with new_session() as session:
            row = await select_rule_pack(session, dataset_id=dataset_id, domain=domain)
            return row.profile_id if row is not None else None

    assert asyncio.run(_run()) == scoped_id


def test_rule_kinds_of_check_maps_rule_ids(client):
    import asyncio

    from app.db.engine import new_session
    from app.models.rel import MevRelCheck
    from app.modules.rel.service import rule_kinds_of_check

    check = MevRelCheck(
        check_id=f"relcheck-{_uid()}",
        dataset_id="urn:mat:ds:test:x:000001",
        dataset_fingerprint="sha256:" + "bb" * 32,
        rule_set_id="mat.rulepack.superalloy",
        rule_set_version="1.3.0",
        checks=["constraint", "reference_dev"],
        status="succeeded",
        snapshot_id="snap",
    )

    async def _run():
        async with new_session() as session:
            return await rule_kinds_of_check(session, check)

    kinds = asyncio.run(_run())
    assert kinds["R-REL-01-07"] == "range"
    assert kinds["R-REL-02-03"] == "reference_dev"


def test_rel01_excludes_non_constraint_kinds(client):
    """REL-01 只统计约束族；reference_dev 违规留给 REL-02，不重复扣分。"""
    import asyncio

    from app.db.engine import new_session
    from app.models.rel import MevRelCheck, MevRelViolation

    domain = f"rel-one-{_uid()}"
    dataset_id = _dataset(client, domain)
    check_id = f"relcheck-{_uid()}"
    now = datetime.now(UTC)

    async def _seed():
        async with new_session() as session:
            from sqlalchemy import func

            base = (await session.execute(select(func.max(MevRelViolation.violation_id)))).scalar() or 0
            session.add(
                MevRelCheck(
                    check_id=check_id,
                    dataset_id=dataset_id,
                    dataset_fingerprint="sha256:" + "cc" * 32,
                    rule_set_id="mat.rulepack.superalloy",
                    rule_set_version="1.3.0",
                    checks=["constraint", "reference_dev"],
                    status="succeeded",
                    total_records=10,
                    checked_records=10,
                    snapshot_id="snap",
                    violation_count_error=1,
                    violation_count_warn=1,
                    created_at=now,
                )
            )
            for seq, (rule_id, severity) in enumerate([("R-REL-01-07", "error"), ("R-REL-02-03", "warn")], start=1):
                session.add(
                    MevRelViolation(
                        violation_id=int(base) + seq,
                        check_id=check_id,
                        dataset_id=dataset_id,
                        rule_id=rule_id,
                        rule_set_version="1.3.0",
                        severity=severity,
                        occurred_at=now,
                    )
                )
            await session.commit()

    asyncio.run(_seed())

    result = _run_operator(dataset_id, "REL-01")

    assert result.score == pytest.approx(0.9)
    assert result.raw_value["violation_scope"] == "constraint_rules"
    assert result.raw_value["check_violation_total"] == 2


def test_rel_inputs_loaded_once_per_task_context(monkeypatch):
    """REL-02~05 共用输入面：同一任务上下文只加载一次快照/规则包/参考值。"""
    import asyncio

    from app.modules.engine import operators

    calls = {"n": 0}
    payload = {
        "records": [],
        "rules": [],
        "references": [],
        "unit_map": {},
        "unit_source": "local",
        "snapshot_id": None,
        "rule_set": None,
    }

    async def fake_loader(session, dataset_id):
        calls["n"] += 1
        return payload

    monkeypatch.setattr("app.modules.rel.service.load_rel_indicator_inputs", fake_loader)
    ctx = {"dataset_id": "urn:mat:ds:test:cache:000001"}

    async def _go():
        return await operators._rel_inputs(None, ctx), await operators._rel_inputs(None, ctx)

    first, second = asyncio.run(_go())
    assert first is second
    assert calls["n"] == 1
