"""P-20 抽样方案：样本量公式、分层分配、状态机与任务绑定。

契约见 `docs/designs/2026-12-16-mateval-p20-sampling-plan-contract.md`。
"""

from __future__ import annotations

import asyncio
import uuid

H = {"X-Internal-Auth": "mateval-test-internal-token"}
BASE = "/api/v1/meta/sampling-plans"

STRATA = [
    {"key": "Q690D / B03", "population": 3420},
    {"key": "Q690D / B05", "population": 2880},
    {"key": "Q690D / B06", "population": 2140},
    {"key": "Q550D / B01", "population": 620},
    {"key": "Q550D / B02", "population": 310},
    {"key": "Q460D / B09", "population": 9052},
]

BODY = {
    "name": "测试抽样方案",
    "domain": "steel",
    "sampling_method": "stratified_random",
    "round_no": "第 1 轮",
    "population_size": 18422,
    "confidence": 0.95,
    "margin": 0.022,
    "min_per_stratum": 30,
    "extra_samples": 50,
    "strata_dimensions": ["label", "batch", "source"],
    "strata": STRATA,
    "key_items": [
        {"item": "单位齐备", "field": "composition.*.unit", "rule": "RULE-STL-UNIT-07", "weight": 1.0, "required": True}
    ],
}


def _uid() -> str:
    return uuid.uuid4().hex[:8]


class TestPreview:
    def test_formula_matches_design_numbers(self, client):
        resp = client.post(f"{BASE}/preview", json=BODY, headers=H)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["n0"] == 1984.3
        assert data["sample_size"] == 1792
        assert data["total_samples"] == 1842
        assert sum(item["allocated"] for item in data["strata"]) == 1792
        assert data["ratio"] is not None and 0.09 < data["ratio"] < 0.11
        assert data["warnings"] == []

    def test_invalid_confidence(self, client):
        resp = client.post(f"{BASE}/preview", json={**BODY, "confidence": 0.8}, headers=H)
        assert resp.status_code == 422, resp.text
        assert "MEV-EVL-42231" in resp.text

    def test_invalid_margin(self, client):
        resp = client.post(f"{BASE}/preview", json={**BODY, "margin": 0.8}, headers=H)
        assert resp.status_code == 422, resp.text
        assert "MEV-EVL-42231" in resp.text

    def test_strata_requires_dimensions(self, client):
        resp = client.post(f"{BASE}/preview", json={**BODY, "strata_dimensions": []}, headers=H)
        assert resp.status_code == 422, resp.text
        assert "MEV-EVL-42231" in resp.text

    def test_shortfall_stratum_flagged(self, client):
        body = {
            **BODY,
            "population_size": 10010,
            "strata": [
                {"key": "big", "population": 10000},
                {"key": "tiny", "population": 10},
            ],
        }
        resp = client.post(f"{BASE}/preview", json=body, headers=H)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        tiny = next(item for item in data["strata"] if item["key"] == "tiny")
        assert tiny["allocated"] < tiny["min_required"]
        assert tiny["sufficient"] is False
        assert any("低于最小要求" in warning for warning in data["warnings"])


class TestLifecycle:
    def test_stats_expose_seed_draft(self, client):
        resp = client.get(f"{BASE}/stats", headers=H)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["all"] >= 1
        assert data["by_status"]["draft"] >= 1
        assert sum(data["by_status"].values()) == data["all"]
        assert sum(data["by_method"].values()) == data["all"]

    def test_create_submit_publish_and_freeze(self, client):
        plan_id = f"sp-test-{_uid()}"
        created = client.post(BASE, json={**BODY, "plan_id": plan_id, "version": "v1"}, headers=H)
        assert created.status_code == 201, created.text
        assert created.json()["data"]["status"] == "draft"

        dup = client.post(BASE, json={**BODY, "plan_id": plan_id, "version": "v1"}, headers=H)
        assert dup.status_code == 409, dup.text
        assert "MEV-EVL-40901" in dup.text

        submitted = client.post(f"{BASE}/{plan_id}/v1/submit", json={}, headers=H)
        assert submitted.status_code == 200, submitted.text
        assert submitted.json()["data"]["status"] == "in_review"

        published = client.post(f"{BASE}/{plan_id}/v1/review", json={"approve": True, "note": "通过"}, headers=H)
        assert published.status_code == 200, published.text
        assert published.json()["data"]["status"] == "published"

        frozen = client.post(f"{BASE}/{plan_id}/v1/update", json=BODY, headers=H)
        assert frozen.status_code == 422, frozen.text
        assert "MEV-EVL-42233" in frozen.text

        listed = client.get(f"{BASE}/published", headers=H)
        assert listed.status_code == 200, listed.text
        assert any(item["plan_id"] == plan_id for item in listed.json()["data"])

    def test_submit_requires_exception_for_shortfall(self, client):
        plan_id = f"sp-test-{_uid()}"
        body = {
            **BODY,
            "plan_id": plan_id,
            "version": "v1",
            "population_size": 10010,
            "strata": [
                {"key": "big", "population": 10000},
                {"key": "tiny", "population": 10},
            ],
        }
        assert client.post(BASE, json=body, headers=H).status_code == 201
        blocked = client.post(f"{BASE}/{plan_id}/v1/submit", json={}, headers=H)
        assert blocked.status_code == 422, blocked.text
        assert "MEV-EVL-42231" in blocked.text

        patched = {
            **body,
            "strata": [
                {"key": "big", "population": 10000},
                {"key": "tiny", "population": 10, "exception_note": "该层总量仅 10 条，全量抽检"},
            ],
        }
        updated = client.post(f"{BASE}/{plan_id}/v1/update", json=patched, headers=H)
        assert updated.status_code == 200, updated.text
        submitted = client.post(f"{BASE}/{plan_id}/v1/submit", json={}, headers=H)
        assert submitted.status_code == 200, submitted.text

    def test_reject_requires_note_and_can_resubmit(self, client):
        plan_id = f"sp-test-{_uid()}"
        assert client.post(BASE, json={**BODY, "plan_id": plan_id, "version": "v1"}, headers=H).status_code == 201
        assert client.post(f"{BASE}/{plan_id}/v1/submit", json={}, headers=H).status_code == 200
        blocked = client.post(f"{BASE}/{plan_id}/v1/review", json={"approve": False}, headers=H)
        assert blocked.status_code == 422, blocked.text
        rejected = client.post(f"{BASE}/{plan_id}/v1/review", json={"approve": False, "note": "参数需复核"}, headers=H)
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["data"]["status"] == "rejected"
        assert client.post(f"{BASE}/{plan_id}/v1/submit", json={}, headers=H).status_code == 200


class TestExecute:
    def _dataset(self, client) -> str:
        node = f"p20x-{_uid()}"
        assert client.post(
            "/api/v1/ops/nodes",
            json={"node_id": node, "name": "P20 执行节点", "kind": "node", "domains": ["前沿材料"]},
            headers=H,
        ).status_code in (200, 201)
        created = client.post(
            "/api/v1/trace/datasets",
            json={
                "node_id": node,
                "domain": "frontier",
                "title": "P20 抽样执行数据集",
                "data_class": "internal",
                "fingerprint": "sha256:" + uuid.uuid4().hex + uuid.uuid4().hex,
            },
            headers=H,
        )
        assert created.status_code in (200, 201), created.text
        return created.json()["data"]["dataset_id"]

    def test_execute_selects_records_and_checks_key_items(self, client):
        dataset_id = self._dataset(client)
        snapshot = client.post(
            "/api/v1/data/snapshots",
            json={
                "dataset_id": dataset_id,
                "modality": "tabular",
                "records": [
                    {"record_key": "r1", "batch": "A", "composition": {"unit": "MPa"}},
                    {"record_key": "r2", "batch": "A", "composition": {"unit": "MPa"}},
                    {"record_key": "r3", "batch": "B", "composition": {}},
                ],
            },
            headers=H,
        )
        assert snapshot.status_code == 201, snapshot.text

        plan_id = f"sp-exec-{_uid()}"
        body = {
            "plan_id": plan_id,
            "version": "v1",
            "name": "抽样执行测试",
            "domain": "frontier",
            "sampling_method": "stratified_random",
            "population_size": 3,
            "confidence": 0.95,
            "margin": 0.1,
            "min_per_stratum": 1,
            "strata_dimensions": ["batch"],
            "strata": [{"key": "A", "population": 2}, {"key": "B", "population": 1}],
            "key_items": [{"item": "单位", "field": "composition.unit", "required": True}],
        }
        assert client.post(BASE, json=body, headers=H).status_code == 201
        assert client.post(f"{BASE}/{plan_id}/v1/submit", json={}, headers=H).status_code == 200
        assert client.post(f"{BASE}/{plan_id}/v1/review", json={"approve": True}, headers=H).status_code == 200

        executed = client.post(
            f"{BASE}/{plan_id}/v1/execute",
            json={"dataset_id": dataset_id},
            headers=H,
        )
        assert executed.status_code == 201, executed.text
        data = executed.json()["data"]
        assert data["sample_size"] == 3
        assert len(data["selected_keys"]) == 3
        assert data["key_item_results"][0]["checked"] == 3
        assert data["key_item_results"][0]["passed"] == 2
        assert data["key_item_results"][0]["passed_rate"] == 0.6667


class TestTaskBinding:
    def _dataset(self, client) -> str:
        node = f"p20-{_uid()}"
        assert client.post(
            "/api/v1/ops/nodes",
            json={"node_id": node, "name": "P20 节点", "kind": "node", "domains": ["前沿材料"]},
            headers=H,
        ).status_code in (200, 201)
        created = client.post(
            "/api/v1/trace/datasets",
            json={
                "node_id": node,
                "domain": "frontier",
                "title": "P20 抽样数据集",
                "data_class": "internal",
                "fingerprint": "sha256:" + uuid.uuid4().hex + uuid.uuid4().hex,
            },
            headers=H,
        )
        assert created.status_code in (200, 201), created.text
        return created.json()["data"]["dataset_id"]

    def test_unpublished_plan_cannot_bind(self, client):
        dataset_id = self._dataset(client)
        resp = client.post(
            "/api/v1/eval/tasks",
            json={
                "dataset_id": dataset_id,
                "sampling_plan_id": "sp-strength-2026-3",
                "sampling_plan_version": "v3",
            },
            headers=H,
        )
        assert resp.status_code == 422, resp.text
        assert "MEV-EVL-42232" in resp.text

    def test_published_plan_binds_and_locks_version(self, client):
        plan_id = f"sp-test-{_uid()}"
        assert client.post(BASE, json={**BODY, "plan_id": plan_id, "version": "v1"}, headers=H).status_code == 201
        assert client.post(f"{BASE}/{plan_id}/v1/submit", json={}, headers=H).status_code == 200
        assert client.post(f"{BASE}/{plan_id}/v1/review", json={"approve": True}, headers=H).status_code == 200
        dataset_id = self._dataset(client)
        created = client.post(
            "/api/v1/eval/tasks",
            json={
                "dataset_id": dataset_id,
                "sampling_plan_id": plan_id,
                "sampling_plan_version": "v1",
            },
            headers=H,
        )
        assert created.status_code in (200, 201, 202), created.text
        task_id = created.json()["data"]["task_id"]
        detail = client.get(f"/api/v1/eval/tasks/{task_id}", headers=H)
        assert detail.status_code == 200, detail.text
        task = detail.json()["data"]["task"]
        assert task["sampling_plan_id"] == plan_id
        assert task["sampling_plan_version"] == "v1"


EXEC_BODY = {
    "name": "pipeline 自动抽样方案",
    "domain": "frontier",
    "sampling_method": "stratified_random",
    "population_size": 3,
    "confidence": 0.95,
    "margin": 0.1,
    "min_per_stratum": 1,
    "strata_dimensions": ["batch"],
    "strata": [{"key": "A", "population": 2}, {"key": "B", "population": 1}],
    "key_items": [{"item": "单位", "field": "composition.unit", "required": True}],
}

EXEC_RECORDS = [
    {"record_key": "r1", "batch": "A", "composition": {"unit": "MPa"}},
    {"record_key": "r2", "batch": "A", "composition": {"unit": "MPa"}},
    {"record_key": "r3", "batch": "B", "composition": {}},
]


async def _seed_task(dataset_id: str, plan_id: str, version: str) -> str:
    from sqlalchemy import select

    from app.db.engine import new_session
    from app.models import MevConfigProfile, MevDataset, MevDictRelease, MevEvalTask

    task_id = f"p20-task-{uuid.uuid4().hex[:10]}"
    async with new_session() as session:
        dataset = await session.get(MevDataset, dataset_id)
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
                dataset_fingerprint=dataset.current_fingerprint,
                scope=["TRU", "GEN", "REL", "REP", "AIU"],
                trigger_type="manual",
                weight_profile_id=profile.profile_id,
                weight_profile_version=profile.version,
                dict_ver=release.dict_ver,
                sampling_plan_id=plan_id,
                sampling_plan_version=version,
                priority="normal",
                status="succeeded",
            )
        )
        await session.commit()
    return task_id


class TestPipelineAutoSampling:
    def _dataset_with_snapshot(self, client) -> str:
        node = f"p20p-{_uid()}"
        assert client.post(
            "/api/v1/ops/nodes",
            json={"node_id": node, "name": "P20 流水线节点", "kind": "node", "domains": ["前沿材料"]},
            headers=H,
        ).status_code in (200, 201)
        created = client.post(
            "/api/v1/trace/datasets",
            json={
                "node_id": node,
                "domain": "frontier",
                "title": "P20 流水线抽样数据集",
                "data_class": "internal",
                "fingerprint": "sha256:" + uuid.uuid4().hex + uuid.uuid4().hex,
            },
            headers=H,
        )
        assert created.status_code in (200, 201), created.text
        dataset_id = created.json()["data"]["dataset_id"]
        snapshot = client.post(
            "/api/v1/data/snapshots",
            json={"dataset_id": dataset_id, "modality": "tabular", "records": EXEC_RECORDS},
            headers=H,
        )
        assert snapshot.status_code == 201, snapshot.text
        return dataset_id

    def _publish_plan(self, client, dataset_id: str) -> str:
        plan_id = f"sp-pipe-{_uid()}"
        body = {**EXEC_BODY, "plan_id": plan_id, "version": "v1", "dataset_id": dataset_id}
        assert client.post(BASE, json=body, headers=H).status_code == 201
        assert client.post(f"{BASE}/{plan_id}/v1/submit", json={}, headers=H).status_code == 200
        assert client.post(f"{BASE}/{plan_id}/v1/review", json={"approve": True}, headers=H).status_code == 200
        return plan_id

    def test_pipeline_collect_and_aggregate_record_sampling(self, client):
        from app.modules.engine import pipeline

        dataset_id = self._dataset_with_snapshot(client)
        plan_id = self._publish_plan(client, dataset_id)
        task_id = asyncio.run(_seed_task(dataset_id, plan_id, "v1"))

        async def _run() -> dict:
            async with pipeline._session() as session:
                from app.models import MevDataset

                dataset = await session.get(MevDataset, dataset_id)
                state = {
                    "task_id": task_id,
                    "dataset_id": dataset_id,
                    "dataset_fingerprint": dataset.current_fingerprint,
                    "dict_ver": None,
                }
            await pipeline._collect(task_id, state)
            first_run = state["collect"]["sampling"]["run_id"]
            await pipeline._collect(task_id, state)
            assert state["collect"]["sampling"]["run_id"] == first_run, "同一任务重复采集须复用抽样运行"
            return await pipeline._aggregate(task_id, state)

        aggregate = asyncio.run(_run())
        runs = client.get("/api/v1/meta/sampling-plans/runs", params={"task_id": task_id}, headers=H)
        assert runs.status_code == 200, runs.text
        rows = runs.json()["data"]
        assert len(rows) == 1
        assert rows[0]["sample_size"] == 3
        assert rows[0]["key_item_results"][0]["passed"] == 2

        report = client.get(f"/api/v1/eval/reports/{aggregate['report_id']}", headers=H)
        assert report.status_code == 200, report.text
        data = report.json()["data"]["report"]
        assert data["sampling_plan_id"] == plan_id
        assert data["sampling_plan_version"] == "v1"
        assert data["sampling_run_id"] == rows[0]["run_id"]
        assert data["sample_size"] == 3
        coverage = data["sampling_coverage"]
        assert coverage["snapshot_id"] == rows[0]["snapshot_id"]
        assert sum(item["selected"] for item in coverage["strata_summary"]) == 3
        assert coverage["key_item_results"][0]["passed_rate"] == 0.6667

    def test_deprecated_bound_plan_fails_collect(self, client):
        from app.modules.engine import pipeline
        from app.modules.engine.pipeline import PipelineFailure

        dataset_id = self._dataset_with_snapshot(client)
        plan_id = self._publish_plan(client, dataset_id)
        task_id = asyncio.run(_seed_task(dataset_id, plan_id, "v1"))
        assert client.post(f"{BASE}/{plan_id}/v1/deprecate", json={"reason": "过期"}, headers=H).status_code == 200

        async def _run() -> None:
            async with pipeline._session() as session:
                from app.models import MevDataset

                dataset = await session.get(MevDataset, dataset_id)
                state = {
                    "task_id": task_id,
                    "dataset_id": dataset_id,
                    "dataset_fingerprint": dataset.current_fingerprint,
                }
            await pipeline._collect(task_id, state)

        try:
            asyncio.run(_run())
        except PipelineFailure as exc:
            assert exc.code == "MEV-EVL-42261"
        else:
            raise AssertionError("已弃用的抽样方案不应被流水线静默跳过")
