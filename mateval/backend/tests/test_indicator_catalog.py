"""2026.12.3 指标卡目录（原型 P-18，23 张）：算子分发、新算子口径与 DOC 流水线接线。

- 分发：``resolve(card)`` 先按 ``card.operator_id``，缺省回退 ``card.indicator_id``；
  旧字典卡片（旧算子 ID）与新卡片各自命中各自实现，历史复算口径不漂移；
- 新算子（存证可验性 / 来源主体资质 / 生成声明一致性 / 关键字段完整性 /
  复现环境一致性 / AI 生成检测 / 三类证据一致性）：缺证据一律 N/A，不伪造分数；
- DOC 恒加载进评估链路：产出 doc_score 门槛（< 0.60 受限），不进五维加权。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.modules.rel.scan import key_field_metric

H = {"X-Internal-Auth": "mateval-test-internal-token"}


# ── 分发 ───────────────────────────────────────────────────────────────────


def test_new_cards_register_both_indicator_and_operator_keys():
    from app.modules.engine import operators

    pairs = {
        "TRU-01": "tru-lineage-completeness",
        "TRU-04": "tru-proof-verifiability",
        "TRU-06": "tru-org-qualification",
        "GEN-03": "gen-declaration-consistency",
        "REL-06": "rel-key-field-completeness",
        "REP-01": "repro-environment",
        "AIU-01": "aiu-gen-detection",
        "AIU-03": "aiu-evidence-consistency",
        "DOC-02": "doc-content-coverage",
    }
    for indicator, operator_id in pairs.items():
        assert indicator in operators.REGISTRY, indicator
        assert operator_id in operators.REGISTRY, operator_id
        assert operators.REGISTRY[operator_id] is operators.REGISTRY[indicator], indicator


def test_legacy_cards_keep_their_own_operator_impls():
    from app.modules.engine import operators

    assert "aiu-template-conformance" in operators.REGISTRY
    assert operators.REGISTRY["aiu-template-conformance"] is not operators.REGISTRY["AIU-01"], (
        "旧模板符合度卡与新 AI 生成检测卡不能共用实现"
    )
    assert operators.REGISTRY["gen-usage-compliance"] is not operators.REGISTRY["GEN-03"], (
        "旧用途受控卡与新声明一致性卡不能共用实现"
    )
    # 同语义演进：旧合并卡（存证覆盖）与新存证完整性卡共用同一覆盖口径实现。
    assert operators.REGISTRY["tru-proof-coverage"] is operators.REGISTRY["TRU-03"]
    assert operators.REGISTRY["repro-success-rate"] is operators.REGISTRY["REP-03"]


def test_resolve_prefers_operator_id_then_indicator_fallback():
    from app.modules.engine import operators

    old_card = SimpleNamespace(indicator_id="AIU-01", version="1.0.0", operator_id="aiu-template-conformance")
    assert operators.resolve(old_card) is operators.REGISTRY["aiu-template-conformance"]

    fallback_card = SimpleNamespace(indicator_id="TRU-05", version="1.0.0")
    assert operators.resolve(fallback_card) is operators.REGISTRY["TRU-05"]

    unknown_operator = SimpleNamespace(indicator_id="TRU-01", version="1.0.0", operator_id="no-such-operator")
    assert operators.resolve(unknown_operator) is operators.REGISTRY["TRU-01"]

    unknown_card = SimpleNamespace(indicator_id="XXX-99", version="1.0.0", operator_id="no-such-operator")
    assert operators.resolve(unknown_card) is None


def test_run_operator_unimplemented_returns_na():
    from app.db.engine import new_session
    from app.modules.engine import operators

    async def _run():
        async with new_session() as session:
            card = SimpleNamespace(indicator_id="XXX-99", version="1.0.0", operator_id="no-such-operator")
            return await operators.run_operator(session, {}, card, {})

    result = asyncio.run(_run())
    assert result.score is None
    assert result.na_reason == operators.NA_UNIMPLEMENTED


# ── 新算子：缺证据一律 N/A ─────────────────────────────────────────────────


def _post(client, url: str, body: dict) -> dict:
    resp = client.post(url, json=body, headers=H)
    assert resp.status_code in (200, 201, 202), f"{url} → {resp.status_code}: {resp.text[:400]}"
    return resp.json()["data"]


def _dataset(client, data_class: str = "internal") -> dict:
    suffix = uuid.uuid4().hex[:12]
    node = _post(
        client,
        "/api/v1/ops/nodes",
        {"node_id": f"cat-{suffix}-node", "name": "目录测试节点", "kind": "node", "domains": ["前沿材料"]},
    )
    return _post(
        client,
        "/api/v1/trace/datasets",
        {
            "node_id": node["node_id"],
            "domain": "frontier",
            "title": f"目录测试数据集 {suffix}",
            "data_class": data_class,
            "fingerprint": "sha256:" + suffix.ljust(64, "0"),
            "record_count": 10,
        },
    )


def _card(indicator: str, operator_id: str) -> SimpleNamespace:
    return SimpleNamespace(indicator_id=indicator, version="1.0.0", operator_id=operator_id)


def _run(client_card_dataset, indicator: str, operator_id: str, ctx_extra: dict | None = None):
    """在测试库上执行一个算子；dataset 是 /trace/datasets 的响应 dict。"""
    from app.db.engine import new_session
    from app.modules.engine import operators

    dataset = client_card_dataset

    async def _run_inner():
        async with new_session() as session:
            ctx = {
                "dataset_id": dataset["dataset_id"],
                "dataset_fingerprint": dataset["current_fingerprint"],
                "dict_ver": "test",
                "dataset": {"node_id": dataset.get("node_id"), "data_class": dataset.get("data_class")},
                **(ctx_extra or {}),
            }
            result = await operators.run_operator(session, ctx, _card(indicator, operator_id), {})
            await session.commit()  # 算子可能写通知（如 TRU-01 强制 0），提交后断言可见
            return result

    return asyncio.run(_run_inner())


def _insert_rows(builder) -> None:
    from app.db.engine import new_session

    async def _run() -> None:
        async with new_session() as session:
            builder(session)
            await session.commit()

    asyncio.run(_run())


class TestProofVerifiability:
    def test_without_proofs_is_not_evaluable(self, client):
        ds = _dataset(client)
        result = _run(ds, "TRU-04", "tru-proof-verifiability")
        assert result.score is None
        assert "存证" in (result.na_reason or "")

    def test_verified_share(self, client):
        from app.models.lineage import MevLineageProof

        ds = _dataset(client)

        def _seed(session) -> None:
            now = datetime.now(UTC)
            for index, status in enumerate(("pass", "unverified", "fail")):
                # ck_lineage_proof_verified：非 unverified 状态必须带 verified_at
                session.add(
                    MevLineageProof(
                        proof_id=f"mev.proof.{uuid.uuid4()}",
                        dataset_id=ds["dataset_id"],
                        merkle_root="root" + str(index),
                        leaf_count=1,
                        leaf_hashes=["h"],
                        proof_path=[],
                        signature="sig",
                        signer_id="tester",
                        notarized_by="tester",
                        notarized_at=now,
                        verify_status=status,
                        verified_at=now if status != "unverified" else None,
                        created_at=now,
                    )
                )

        _insert_rows(_seed)
        result = _run(ds, "TRU-04", "tru-proof-verifiability")
        assert result.score == pytest.approx(1 / 3)
        assert result.raw_value["verify_status_counts"] == {"pass": 1, "unverified": 1, "fail": 1}
        assert result.rule_hits == ["proof_verify_fail:1"]


class TestOrgQualification:
    def test_without_credentials_is_not_evaluable(self, client):
        ds = _dataset(client)
        result = _run(ds, "TRU-06", "tru-org-qualification")
        assert result.score is None
        assert "资质" in (result.na_reason or "")

    def test_valid_share_of_qualification_credentials(self, client):
        from app.models.lineage import MevCredential

        ds = _dataset(client)

        def _seed(session) -> None:
            now = datetime.now(UTC)
            session.add(
                MevCredential(
                    cred_id=f"mev.cred.{uuid.uuid4()}",
                    subject_type="dataset",
                    subject_id=ds["dataset_id"],
                    type="org_qualification",
                    payload_uri="test/cred-1",
                    payload_fingerprint="sha256:" + "1" * 64,
                    issued_by="测试机构",
                    issued_at=now,
                )
            )
            session.add(
                MevCredential(
                    cred_id=f"mev.cred.{uuid.uuid4()}",
                    subject_type="dataset",
                    subject_id=ds["dataset_id"],
                    type="org_qualification",
                    payload_uri="test/cred-2",
                    payload_fingerprint="sha256:" + "2" * 64,
                    issued_by="测试机构",
                    issued_at=now,
                    revoked=True,
                    revoked_at=now,
                    revocation_reason="过期换发",
                )
            )

        _insert_rows(_seed)
        result = _run(ds, "TRU-06", "tru-org-qualification")
        assert result.score == pytest.approx(0.5)
        assert result.rule_hits == ["qualification_invalid:1"]


class TestGenOperators:
    def _assay(self, session, ds, *, label_check: dict, fusion: float | None, verdict: str | None, status="succeeded"):
        from app.models.gen import MevGenAssay

        session.add(
            MevGenAssay(
                assay_id=f"mev.genassay.{uuid.uuid4()}",
                dataset_id=ds["dataset_id"],
                dataset_fingerprint=ds["current_fingerprint"],
                modalities=["numeric"],
                sample_size=5,
                random_seed=1,
                label_check=label_check,
                fusion_score=fusion,
                verdict=verdict,
                status=status,
            )
        )

    def test_aiu01_gen_detection_inverts_fusion(self, client):
        ds = _dataset(client)
        _insert_rows(lambda s: self._assay(s, ds, label_check={}, fusion=0.2, verdict="no_sign"))

        result = _run(ds, "AIU-01", "aiu-gen-detection")
        assert result.score == pytest.approx(0.8)
        assert result.raw_value["fusion_score"] == pytest.approx(0.2)

    def test_aiu01_conflict_is_not_evaluable(self, client):
        ds = _dataset(client)
        _insert_rows(lambda s: self._assay(s, ds, label_check={}, fusion=0.5, verdict="conflict"))

        result = _run(ds, "AIU-01", "aiu-gen-detection")
        assert result.score is None
        assert "冲突" in (result.na_reason or "")

    def test_aiu01_without_assay_is_not_evaluable(self, client):
        ds = _dataset(client)
        result = _run(ds, "AIU-01", "aiu-gen-detection")
        assert result.score is None
        assert result.na_reason == "鉴定未执行"

    def test_gen03_consistency_blends_both_sides(self, client):
        ds = _dataset(client)
        _insert_rows(lambda s: self._assay(s, ds, label_check={"compliance": 0.9}, fusion=0.1, verdict="no_sign"))

        result = _run(ds, "GEN-03", "gen-declaration-consistency")
        assert result.score == pytest.approx(0.2), "score = 1 − |0.9 − 0.1|：声明面与检出面背离"

    def test_gen03_conflict_scores_zero_with_hit(self, client):
        ds = _dataset(client)
        _insert_rows(lambda s: self._assay(s, ds, label_check={"compliance": 1.0}, fusion=0.9, verdict="conflict"))

        result = _run(ds, "GEN-03", "gen-declaration-consistency")
        assert result.score == pytest.approx(0.0)
        assert result.rule_hits == ["declaration_detection_conflict"]

    def test_gen03_missing_either_side_is_not_evaluable(self, client):
        ds = _dataset(client)
        _insert_rows(lambda s: self._assay(s, ds, label_check={}, fusion=0.1, verdict="no_sign"))

        result = _run(ds, "GEN-03", "gen-declaration-consistency")
        assert result.score is None
        assert "声明面" in (result.na_reason or "")


class TestEvidenceConsistency:
    def _cross_check(self, session, ds, index: int, verdict: str):
        from app.models.lineage import MevLineageCrossCheck

        session.add(
            MevLineageCrossCheck(
                check_id=f"mev.cc.{uuid.uuid4()}",
                dataset_id=ds["dataset_id"],
                evidence_kind="exp_record",
                evidence_ref=f"ref-{index}",
                observed={"value": 1},
                expected={"value": 1},
                verdict=verdict,
                evidence_uri="test/cc",
                checked_by="tester",
                occurred_at=datetime.now(UTC),
            )
        )

    def test_without_checks_is_not_evaluable(self, client):
        ds = _dataset(client)
        result = _run(ds, "AIU-03", "aiu-evidence-consistency")
        assert result.score is None

    def test_all_insufficient_is_not_evaluable(self, client):
        ds = _dataset(client)
        _insert_rows(lambda s: self._cross_check(s, ds, 1, "insufficient"))

        result = _run(ds, "AIU-03", "aiu-evidence-consistency")
        assert result.score is None
        assert "insufficient" in (result.na_reason or "")

    def test_partial_counts_half(self, client):
        ds = _dataset(client)
        _insert_rows(
            lambda s: (
                self._cross_check(s, ds, 1, "consistent"),
                self._cross_check(s, ds, 2, "partial"),
                self._cross_check(s, ds, 3, "inconsistent"),
                self._cross_check(s, ds, 4, "insufficient"),
            )
        )

        result = _run(ds, "AIU-03", "aiu-evidence-consistency")
        assert result.score == pytest.approx((1 + 0.5) / 3)
        assert result.raw_value["verdict_counts"]["insufficient"] == 1
        assert result.rule_hits == ["evidence_inconsistent:1"]


class TestReproEnvironment:
    TOLERANCE = {"tolerance_profile_id": "mat.tolerance.mech", "tolerance_profile_version": "1.1"}

    def _snapshot(self, session, ds, *, image_ref=None, env_uri=None, script_uri=None, random_seed=None, elements=None):
        from app.models.rel import MevReproSnapshot

        session.add(
            MevReproSnapshot(
                snapshot_id=f"mev.rsnap.{uuid.uuid4()}",
                dataset_id=ds["dataset_id"],
                dataset_fingerprint=ds["current_fingerprint"],
                elements=elements or {},
                completeness=0.5,
                missing_elements=[],
                bundle_fingerprint="sha256:" + uuid.uuid4().hex + uuid.uuid4().hex,
                image_ref=image_ref,
                env_uri=env_uri,
                script_uri=script_uri,
                random_seed=random_seed,
            )
        )

    def _task(self, ds, *, status="succeeded", actual_image_ref=None, actual_env_fingerprint=None):
        from app.models.rel import MevReproSnapshot, MevReproTask

        async def _latest_snap(s) -> str:
            from sqlalchemy import select

            row = (
                (
                    await s.execute(
                        select(MevReproSnapshot)
                        .where(MevReproSnapshot.dataset_id == ds["dataset_id"])
                        .order_by(MevReproSnapshot.created_at.desc())
                        .limit(1)
                    )
                )
                .scalars()
                .first()
            )
            return row.snapshot_id

        from app.db.engine import new_session

        async def _seed() -> str | None:
            async with new_session() as s:
                snapshot_id = await _latest_snap(s)
                if not snapshot_id:
                    return None
                s.add(
                    MevReproTask(
                        task_id=f"mev.reprotask.{uuid.uuid4()}",
                        snapshot_id=snapshot_id,
                        dataset_id=ds["dataset_id"],
                        tolerance_profile_id=self.TOLERANCE["tolerance_profile_id"],
                        tolerance_profile_version=self.TOLERANCE["tolerance_profile_version"],
                        executor="sandbox",
                        status=status,
                        actual_image_ref=actual_image_ref,
                        actual_env_fingerprint=actual_env_fingerprint,
                    )
                )
                await s.commit()
            return snapshot_id

        return asyncio.run(_seed())

    def test_without_snapshot_is_not_evaluable(self, client):
        ds = _dataset(client)
        result = _run(ds, "REP-01", "repro-environment")
        assert result.score is None
        assert "复现" in (result.na_reason or "")

    def test_declared_only_keeps_2026_12_3_semantics(self, client):
        """无任务/未回传画像时退回声明齐备率（2026.12.3 口径），如实披露 env_match。"""
        ds = _dataset(client)
        _insert_rows(lambda s: self._snapshot(s, ds, image_ref="sha256:img", env_uri="env.lock"))

        result = _run(ds, "REP-01", "repro-environment")
        assert result.score == pytest.approx(0.5)
        assert result.raw_value["detail"]["env_match"] == "not_available"
        assert result.rule_hits == ["env_element_missing:2"]

    def test_declared_and_matching_image_scores_full_half_bonus(self, client):
        ds = _dataset(client)
        env_fp = "sha256:" + "c" * 64
        _insert_rows(
            lambda s: self._snapshot(
                s,
                ds,
                image_ref="sha256:img",
                env_uri="env.lock",
                script_uri="run.py",
                random_seed="42",
                elements={"software_versions": {"fingerprint": env_fp}},
            )
        )
        self._task(ds, actual_image_ref="sha256:img", actual_env_fingerprint=env_fp)

        result = _run(ds, "REP-01", "repro-environment")
        # 声明齐备 4/4 = 1.0，一致率 2/2 = 1.0 → 0.5 + 0.5
        assert result.score == pytest.approx(1.0)
        assert result.raw_value["detail"]["env_match"] == "matched"

    def test_image_mismatch_is_penalized_and_disclosed(self, client):
        ds = _dataset(client)
        env_fp = "sha256:" + "c" * 64
        _insert_rows(
            lambda s: self._snapshot(
                s,
                ds,
                image_ref="sha256:declared",
                env_uri="env.lock",
                script_uri="run.py",
                random_seed="42",
                elements={"software_versions": {"fingerprint": env_fp}},
            )
        )
        self._task(ds, actual_image_ref="sha256:actual", actual_env_fingerprint=env_fp)

        result = _run(ds, "REP-01", "repro-environment")
        # 声明齐备 1.0，一致率 1/2 → 0.5 + 0.25
        assert result.score == pytest.approx(0.75)
        assert result.raw_value["detail"]["env_match"] == "mismatch"
        assert "env_mismatch:image" in result.rule_hits

    def test_task_without_actual_profile_falls_back_to_declared_rate(self, client):
        ds = _dataset(client)
        _insert_rows(lambda s: self._snapshot(s, ds, image_ref="sha256:img", env_uri="env.lock"))
        self._task(ds)  # succeeded 但未回传实际画像

        result = _run(ds, "REP-01", "repro-environment")
        assert result.score == pytest.approx(0.5)
        assert result.raw_value["detail"]["env_match"] == "not_available"
        assert "未回传" in result.raw_value["detail"]["env_match_reason"]

    def test_failed_task_does_not_compare(self, client):
        ds = _dataset(client)
        _insert_rows(lambda s: self._snapshot(s, ds, image_ref="sha256:img", env_uri="env.lock"))
        self._task(ds, status="failed", actual_image_ref="sha256:other")

        result = _run(ds, "REP-01", "repro-environment")
        assert result.score == pytest.approx(0.5)
        assert result.raw_value["detail"]["env_match"] == "not_available"


# ── REL-06 关键字段完整性（纯口径） ─────────────────────────────────────────


RULES = [
    {"id": "R-KEY-1", "kind": "constraint", "field": "meta.batch_no", "condition": {"op": "required"}},
    {"id": "R-KEY-2", "kind": "constraint", "field": "composition.unit", "condition": {"op": "not_null"}},
    {"id": "R-RANGE-1", "kind": "range", "field": "strength", "condition": {"op": "between", "min": 0, "max": 2000}},
]


def test_key_field_metric_counts_complete_records():
    records = [
        {"meta": {"batch_no": "B1"}, "composition": {"unit": "MPa"}, "strength": 900.0},
        {"meta": {"batch_no": "B2"}, "composition": {}, "strength": 910.0},
        {"meta": {}, "composition": {"unit": "MPa"}, "strength": 920.0},
    ]

    outcome = key_field_metric(records, RULES)

    assert outcome.score == pytest.approx(1 / 3)
    assert outcome.detail["fields"] == ["meta.batch_no", "composition.unit"]
    assert outcome.hits == ["key_field_missing:2"]


def test_key_field_metric_blank_values_count_as_missing():
    records = [
        {"meta": {"batch_no": "  "}, "composition": {"unit": "MPa"}},
        {"meta": {"batch_no": "B2"}, "composition": {"unit": []}},
    ]

    outcome = key_field_metric(records, RULES)

    assert outcome.score == pytest.approx(0.0)
    assert outcome.detail["missing_counts"]["meta.batch_no"] == 1
    assert outcome.detail["missing_counts"]["composition.unit"] == 1


def test_key_field_metric_without_rules_or_records_is_not_evaluable():
    assert key_field_metric([{"meta": {"batch_no": "B"}}], []).reason is not None
    assert key_field_metric([], RULES).reason is not None
    outcome = key_field_metric([{"strength": 1.0}], [RULES[2]])
    assert outcome.score is None and "补配置" in (outcome.reason or "")


# ── TRU-01 连续 N/A 强制 0 分（原型倒逼规则，TRU-01@1.2.0） ─────────────────


def _seed_na_history(ds: dict, rounds: int, *, carried: bool = False) -> None:
    """插入已完成评价的 TRU-01 N/A 结果行（carried=True 时先建源行、再建指向它的携带行）。"""
    from app.models.eval import MevEvalTask, MevIndicatorResult
    from app.modules.evalconfig.seed_data import DICT_VERSION

    def _seed(session) -> None:
        now = datetime.now(UTC)

        def _next_id() -> int:
            return int(uuid.uuid4().hex[:8], 16) % 900_000_000 + 1

        for _ in range(rounds):
            task_id = f"mev.evaltask.hist-{uuid.uuid4().hex[:12]}"
            session.add(
                MevEvalTask(
                    task_id=task_id,
                    dataset_id=ds["dataset_id"],
                    dataset_fingerprint=ds["current_fingerprint"],
                    scope=["TRU"],
                    trigger_type="manual",
                    weight_profile_id="mev.weight.general",
                    weight_profile_version="1.0.0",
                    dict_ver=DICT_VERSION,
                    priority="normal",
                    status="succeeded",
                    created_at=now,
                )
            )
            source_id = _next_id()
            session.add(
                MevIndicatorResult(
                    result_id=source_id,
                    task_id=task_id,
                    dataset_id=ds["dataset_id"],
                    indicator_id="TRU-01",
                    indicator_version="1.2.0",
                    operator_id="tru-lineage-completeness",
                    operator_version="1.4.0",
                    score=None,
                    verdict="not_evaluable",
                    na_flag=True,
                    na_reason="血缘数据不足：等待血缘事件上报补齐",
                    evidence_uri="test/na",
                    computed_at=now,
                )
            )
            if carried:
                carried_task = f"mev.evaltask.hist-{uuid.uuid4().hex[:12]}"
                session.add(
                    MevEvalTask(
                        task_id=carried_task,
                        dataset_id=ds["dataset_id"],
                        dataset_fingerprint=ds["current_fingerprint"],
                        scope=["TRU"],
                        trigger_type="recompute",
                        weight_profile_id="mev.weight.general",
                        weight_profile_version="1.0.0",
                        dict_ver=DICT_VERSION,
                        priority="normal",
                        status="succeeded",
                        created_at=now,
                    )
                )
                session.add(
                    MevIndicatorResult(
                        result_id=_next_id(),
                        task_id=carried_task,
                        dataset_id=ds["dataset_id"],
                        indicator_id="TRU-01",
                        indicator_version="1.2.0",
                        operator_id="tru-lineage-completeness",
                        operator_version="1.4.0",
                        score=None,
                        verdict="not_evaluable",
                        na_flag=True,
                        na_reason="血缘数据不足：等待血缘事件上报补齐",
                        evidence_uri="test/na",
                        carried_from_result_id=source_id,
                        computed_at=now,
                    )
                )

    _insert_rows(_seed)


class TestLineageForcedZero:
    def test_first_two_na_rounds_stay_na(self, client):
        ds = _dataset(client)
        _seed_na_history(ds, 1)

        result = _run(ds, "TRU-01", "tru-lineage-completeness")
        assert result.score is None, "只有一轮 N/A，本次仍记 N/A"
        assert result.raw_value.get("na_streak") == 1

    def test_third_consecutive_na_forces_zero(self, client):
        ds = _dataset(client)
        _seed_na_history(ds, 2)

        result = _run(ds, "TRU-01", "tru-lineage-completeness", ctx_extra={"task_id": "mev.evaltask.forced-test"})
        assert result.score == pytest.approx(0.0), "连续两轮 N/A，本次强制 0 分"
        assert result.na_flag is False
        assert result.raw_value["forced_zero"] is True
        assert result.rule_hits == ["lineage_forced_zero"]

        import asyncio

        from sqlalchemy import select

        from app.db.engine import new_session
        from app.models.ops import MevNotification

        async def _count() -> int:
            async with new_session() as session:
                rows = (
                    (
                        await session.execute(
                            select(MevNotification).where(MevNotification.kind == "indicator.forced_zero")
                        )
                    )
                    .scalars()
                    .all()
                )
                return len(rows)

        assert asyncio.run(_count()) >= 1, "强制 0 分须通知节点管理员（运维角色广播）"

    def test_scored_round_resets_streak(self, client):
        """有分（血缘已上报）时不触发；下一轮历史里含可评行也不会强制。"""
        ds = _dataset(client)
        _seed_na_history(ds, 1)

        from app.models.eval import MevEvalTask, MevIndicatorResult
        from app.modules.evalconfig.seed_data import DICT_VERSION

        def _seed_scored(session) -> None:
            now = datetime.now(UTC)
            task_id = f"mev.evaltask.hist-{uuid.uuid4().hex[:12]}"
            session.add(
                MevEvalTask(
                    task_id=task_id,
                    dataset_id=ds["dataset_id"],
                    dataset_fingerprint=ds["current_fingerprint"],
                    scope=["TRU"],
                    trigger_type="manual",
                    weight_profile_id="mev.weight.general",
                    weight_profile_version="1.0.0",
                    dict_ver=DICT_VERSION,
                    priority="normal",
                    status="succeeded",
                    created_at=now,
                )
            )
            session.add(
                MevIndicatorResult(
                    result_id=int(uuid.uuid4().hex[:8], 16) % 900_000_000 + 1,
                    task_id=task_id,
                    dataset_id=ds["dataset_id"],
                    indicator_id="TRU-01",
                    indicator_version="1.2.0",
                    operator_id="tru-lineage-completeness",
                    operator_version="1.4.0",
                    score=0.9,
                    verdict="excellent",
                    na_flag=False,
                    evidence_uri="test/ok",
                    input_fingerprint="sha256:" + "a" * 64,
                    chain_complete=True,
                    computed_at=now,
                )
            )

        _insert_rows(_seed_scored)
        result = _run(ds, "TRU-01", "tru-lineage-completeness")
        assert result.score is None, "一轮 N/A + 一轮有分 → 清零，本次仍 N/A"

    def test_carried_rows_do_not_count(self, client):
        ds = _dataset(client)
        # 只建 1 条真实 N/A + 1 条携带 N/A：若携带行被计入会误触发强制 0。
        _seed_na_history(ds, 1, carried=True)

        result = _run(ds, "TRU-01", "tru-lineage-completeness")
        assert result.score is None, "携带行不是本轮判定，不进连续计数"
        assert result.raw_value.get("na_streak") == 1


class TestAutoIntegrity:
    """报告完整性自动判定（硬门 fail / 证据链全齐 pass / 其余 na，真实性跟随）。"""

    def test_hard_gate_hit_yields_fail(self):
        from app.modules.engine.pipeline import _auto_integrity

        assert _auto_integrity([{"gate": "G1", "name": "凭证伪造"}], True) == "fail"
        assert _auto_integrity([{"gate": "G2", "name": "标识篡改"}], False) == "fail"

    def test_complete_evidence_yields_pass_and_incomplete_na(self):
        from app.modules.engine.pipeline import _auto_integrity

        assert _auto_integrity([], True) == "pass"
        assert _auto_integrity([], False) == "na"
        assert _auto_integrity(None, False) == "na"

    def test_gate_hit_report_records_fail_and_na_authenticity(self, client):
        """G1 命中（凭证伪造）→ 报告 integrity=fail、authenticity=na（守卫口径）。"""
        from app.models import MevDataset
        from app.modules.engine import pipeline

        ds_id = _dataset(client)["dataset_id"]

        async def _run() -> dict:
            async with pipeline._session() as session:
                dataset = await session.get(MevDataset, ds_id)
                task_id = await _seed_pipeline_task(ds_id, dataset.current_fingerprint)
            state: dict = {"task_id": task_id}
            await pipeline._prepare(task_id, state)
            state["gate_hits"] = [{"gate": "G1", "name": "凭证伪造", "detail": {}}]
            await pipeline._collect(task_id, state)
            await pipeline._compute(task_id, state)
            return await pipeline._aggregate(task_id, state)

        aggregate = asyncio.run(_run())
        assert aggregate["integrity_verdict"] == "fail"
        report = client.get(f"/api/v1/eval/reports/{aggregate['report_id']}", headers=H).json()["data"]["report"]
        assert report["integrity_verdict"] == "fail"
        assert report["authenticity_verdict"] == "na"


# ── DOC 流水线接线：恒加载、doc_score 门槛、不进五维加权 ─────────────────────


async def _seed_pipeline_task(dataset_id: str, fingerprint: str) -> str:
    from sqlalchemy import select

    from app.db.engine import new_session
    from app.models import MevConfigProfile, MevDictRelease, MevEvalTask

    task_id = f"doc-task-{uuid.uuid4().hex[:10]}"
    async with new_session() as session:
        release = (
            (
                await session.execute(
                    select(MevDictRelease)
                    .where(MevDictRelease.status == "published")
                    .order_by(MevDictRelease.published_at.desc())
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )
        profile = (
            (
                await session.execute(
                    select(MevConfigProfile)
                    .where(MevConfigProfile.profile_type == "weight", MevConfigProfile.status == "published")
                    .order_by(MevConfigProfile.created_at.desc())
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )
        session.add(
            MevEvalTask(
                task_id=task_id,
                dataset_id=dataset_id,
                dataset_fingerprint=fingerprint,
                scope=["TRU", "GEN", "REL", "REP", "AIU"],
                trigger_type="manual",
                weight_profile_id=profile.profile_id,
                weight_profile_version=profile.version,
                dict_ver=release.dict_ver,
                priority="normal",
                status="running",
            )
        )
        await session.commit()
    return task_id


def _pipeline_report(client, dataset_id: str, snapshot_metadata: dict | None) -> tuple[str, dict]:
    from app.modules.engine import pipeline

    payload: dict = {
        "dataset_id": dataset_id,
        "modality": "mixed",
        "records": [{"text": "文档测试"}],
    }
    if snapshot_metadata is not None:
        payload["metadata"] = snapshot_metadata
    snapshot = client.post("/api/v1/data/snapshots", json=payload, headers=H)
    assert snapshot.status_code == 201, snapshot.text

    async def _run() -> dict:
        from app.models import MevDataset

        async with pipeline._session() as session:
            dataset = await session.get(MevDataset, dataset_id)
            task_id = await _seed_pipeline_task(dataset_id, dataset.current_fingerprint)
        state: dict = {"task_id": task_id}
        await pipeline._prepare(task_id, state)
        await pipeline._collect(task_id, state)
        await pipeline._compute(task_id, state)
        aggregate = await pipeline._aggregate(task_id, state)
        return task_id, aggregate

    return asyncio.run(_run())


class TestDocPipeline:
    def test_doc_below_gate_limits_report(self, client):
        ds = _dataset(client)
        document_parse = {
            "basic": {"title": "测试报告", "material_system": "高温合金", "process": "热处理"},
            "content": {"composition": "成分", "process": "工艺"},
        }
        task_id, aggregate = _pipeline_report(client, ds["dataset_id"], {"document_parse": document_parse})

        assert aggregate["limited"] is True
        report = client.get(f"/api/v1/eval/reports/{aggregate['report_id']}", headers=H).json()["data"]["report"]
        assert report["doc_score"] == pytest.approx(0.5), "DOC-01 3/6 与 DOC-02 2/4 的维度分"
        assert report["integrity_verdict"] == "pass", "可评指标证据链全齐 → 自动判定 pass"
        assert report["authenticity_verdict"] is None
        assert "DOC" not in (report.get("dim_scores") or {}), "DOC 不参与五维加权"
        rows = client.get(f"/api/v1/eval/tasks/{task_id}/results", params={"page_size": 100}, headers=H).json()["data"][
            "items"
        ]
        doc_rows = {r["indicator_id"]: r for r in rows if r["indicator_id"].startswith("DOC-")}
        assert set(doc_rows) == {"DOC-01", "DOC-02"}
        assert doc_rows["DOC-01"]["operator_id"] == "doc-basic-info"
        assert doc_rows["DOC-02"]["score"] == pytest.approx(0.5)
        assert all(r["audit_required"] is False for r in rows if r["na_flag"]), (
            "N/A 指标没有可审结论，不落必审（audit_required 仅限可评指标）"
        )

    def test_doc_without_parse_is_na_and_not_limited_by_doc(self, client):
        ds = _dataset(client)
        task_id, aggregate = _pipeline_report(client, ds["dataset_id"], None)

        report = client.get(f"/api/v1/eval/reports/{aggregate['report_id']}", headers=H).json()["data"]["report"]
        assert report["doc_score"] is None, "解析产物未接入不可评（不伪造 0 分）"
        assert report["limited"] is True, "覆盖率不足照样受限（与 DOC 门槛无关）"
        plan = {item["indicator_id"] for item in report["improvement_plan"]}
        assert {"DOC-01", "DOC-02"} <= plan, "DOC N/A 进补齐计划"
