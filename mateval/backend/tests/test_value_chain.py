"""P-23～P-26 价值链路：权重预演、四臂预检/贡献结论、重跑一致性。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from decimal import Decimal

H = {"X-Internal-Auth": "mateval-test-internal-token"}
ARMS = ("before", "after", "same_size_ctrl", "quality_ctrl")


def _uid() -> str:
    return uuid.uuid4().hex[:8]


async def _seed_report(*, node_id: str, dataset_id: str, report_id: str) -> None:
    from app.db.engine import new_session
    from app.models import MevDataset, MevEvalReport, MevNodeRegistry

    now = datetime.now(UTC)
    async with new_session() as session:
        session.add(
            MevNodeRegistry(
                node_id=node_id,
                name=f"价值链路节点 {node_id}",
                kind="node",
                domains=[],
                status="active",
                registered_at=now,
                updated_at=now,
            )
        )
        session.add(
            MevDataset(
                dataset_id=dataset_id,
                node_id=node_id,
                domain="frontier",
                title="价值链路数据集",
                data_class="internal",
                status="active",
                eval_lock="none",
                current_version_no=1,
                current_fingerprint="sha256:" + "ef" * 32,
                registered_at=now,
                updated_at=now,
            )
        )
        session.add(
            MevEvalReport(
                report_id=report_id,
                task_id=f"task-{_uid()}",
                dataset_id=dataset_id,
                dataset_fingerprint="sha256:" + "ef" * 32,
                dict_ver="v1",
                weight_profile_id="profile-default",
                weight_profile_version="1.0.0",
                operator_set_hash="hash",
                total_score=Decimal("0.8800"),
                confidence=Decimal("0.900"),
                coverage=Decimal("0.940"),
                grade="B",
                limited=False,
                dim_scores={"TRU": {"score": 0.8, "coverage": 1.0}},
                gate_hits=[],
                blocked=False,
                evidence_complete=True,
                improvement_plan={"actions": []},
                status="published",
                signed_by=uuid.uuid4(),
                published_at=now,
                created_at=now,
            )
        )
        await session.commit()


def _dataset(client) -> tuple[str, str]:
    suffix = _uid()
    dataset_id = f"urn:mat:ds:val-{suffix}:frontier:000001"
    report_id = f"mev.evalreport.val-{suffix}@v1"
    asyncio.run(_seed_report(node_id=f"val-{suffix}", dataset_id=dataset_id, report_id=report_id))
    return dataset_id, report_id


def _assessment(client, dataset_id: str, report_id: str) -> str:
    resp = client.post(
        "/api/v1/value/assessments",
        json={"dataset_id": dataset_id, "quality_report_id": report_id, "scenario": "training"},
        headers=H,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["assess_id"]


def _benchmark_body(dataset_id: str, **overrides):
    body = {
        "dataset_id": dataset_id,
        "scenario": "training",
        "reference_model": "mpformer-base@3.1.0",
        "test_split_id": "split-e2e-test",
        "test_split_frozen": True,
        "test_split_note": "e2e：测试集冻结声明",
        "train_pipeline": "trainpipe-strength@2.4",
        "budget": {"gpu_h": 48, "hours": 6, "cost": 1800},
        "arms": {name: {"sample_size": 5000} for name in ARMS},
        "repeat_cnt": 5,
        "random_seed": "20261215",
        "metrics": ["MAE", "准确率", "F1", "方差", "空白格覆盖"],
    }
    body.update(overrides)
    return body


METRICS = [
    {
        "metric": "MAE",
        "direction": "lower_better",
        "before": 0.09,
        "after": 0.081,
        "same_size_ctrl": 0.086,
        "quality_ctrl": 0.095,
        "ci_low": -0.012,
        "ci_high": -0.006,
    },
    {
        "metric": "准确率",
        "direction": "higher_better",
        "before": 0.769,
        "after": 0.79,
        "same_size_ctrl": 0.781,
        "quality_ctrl": 0.77,
        "ci_low": 0.008,
        "ci_high": 0.034,
    },
    {
        "metric": "F1",
        "direction": "higher_better",
        "before": 0.741,
        "after": 0.748,
        "same_size_ctrl": 0.744,
        "quality_ctrl": 0.74,
        "ci_low": -0.002,
        "ci_high": 0.019,
    },
    {
        "metric": "方差",
        "direction": "lower_better",
        "before": 0.041,
        "after": 0.036,
        "same_size_ctrl": 0.04,
        "quality_ctrl": 0.042,
    },
    {
        "metric": "空白格覆盖",
        "direction": "higher_better",
        "before": 37,
        "after": 60,
        "same_size_ctrl": 37,
        "quality_ctrl": 37,
    },
]


class TestWeightPreview:
    def test_legacy_aliases_normalized(self, client):
        resp = client.post(
            "/api/v1/value/weights/preview",
            json={
                "weights": {
                    "scarcity": 0.10,
                    "demand": 0.15,
                    "coverage": 0.15,
                    "reuse": 0.10,
                    "enablement": 0.30,
                    "rights_clarity": 0.10,
                    "econ_ref": 0.10,
                }
            },
            headers=H,
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["weights"]["rights"] == 0.1
        assert data["weights"]["economy"] == 0.1
        assert abs(sum(data["weights"].values()) - 1.0) < 0.0001
        assert data["sample_size"] >= 0

    def test_invalid_weights_rejected(self, client):
        resp = client.post(
            "/api/v1/value/weights/preview",
            json={"weights": {"scarcity": 2}},
            headers=H,
        )
        assert resp.status_code == 422, resp.text


class TestBenchmark:
    def test_precheck_blocks_missing_arm(self, client):
        dataset_id, _ = _dataset(client)
        body = _benchmark_body(
            dataset_id,
            arms={"before": {"sample_size": 5000}, "after": {"sample_size": 5000}},
        )
        created = client.post("/api/v1/value/benchmark-runs", json=body, headers=H)
        assert created.status_code == 201, created.text
        data = created.json()["data"]
        assert data["status"] == "draft"
        assert data["check_result"]["passed"] is False
        assert set(data["check_result"]["missing_arms"]) == {"same_size_ctrl", "quality_ctrl"}

        started = client.post(f"/api/v1/value/benchmark-runs/{data['benchmark_id']}/start", headers=H)
        assert started.status_code == 422, started.text
        assert "MEV-VAL-42252" in started.text

    def test_full_run_writes_gated_contributions(self, client):
        dataset_id, _ = _dataset(client)
        created = client.post("/api/v1/value/benchmark-runs", json=_benchmark_body(dataset_id), headers=H)
        assert created.status_code == 201, created.text
        run = created.json()["data"]
        assert run["status"] == "checked"
        benchmark_id = run["benchmark_id"]

        started = client.post(f"/api/v1/value/benchmark-runs/{benchmark_id}/start", headers=H)
        assert started.status_code == 200, started.text
        assert started.json()["data"]["status"] == "running"

        completed = client.post(
            f"/api/v1/value/benchmark-runs/{benchmark_id}/complete",
            json={"metrics": METRICS},
            headers=H,
        )
        assert completed.status_code == 200, completed.text
        data = completed.json()["data"]
        assert data["status"] == "completed"
        contributions = {item["metric"]: item for item in data["contributions"]}
        assert len(contributions) == 5

        mae = contributions["MAE"]
        assert mae["delta"] == -0.009
        assert mae["net_contribution"] == -0.005, "净贡献只减同规模对照"
        assert mae["conclusion"] == "confirmed"
        assert mae["verified"] is True

        f1 = contributions["F1"]
        assert f1["conclusion"] == "uncertain", "CI 跨 0 不得确认增益"
        assert f1["verified"] is False

        assert contributions["方差"]["conclusion"] == "stable"
        assert contributions["空白格覆盖"]["conclusion"] == "coverage_added"

    def test_repeat_less_than_three_is_expected(self, client):
        dataset_id, _ = _dataset(client)
        created = client.post(
            "/api/v1/value/benchmark-runs",
            json=_benchmark_body(dataset_id, repeat_cnt=2),
            headers=H,
        )
        assert created.status_code == 201, created.text
        benchmark_id = created.json()["data"]["benchmark_id"]
        assert client.post(f"/api/v1/value/benchmark-runs/{benchmark_id}/start", headers=H).status_code == 200
        completed = client.post(
            f"/api/v1/value/benchmark-runs/{benchmark_id}/complete",
            json={"metrics": [METRICS[0]]},
            headers=H,
        )
        assert completed.status_code == 200, completed.text
        contribution = completed.json()["data"]["contributions"][0]
        assert contribution["conclusion"] == "expected"
        assert contribution["verified"] is False

    def test_duplicate_metric_rejected(self, client):
        dataset_id, _ = _dataset(client)
        created = client.post("/api/v1/value/benchmark-runs", json=_benchmark_body(dataset_id), headers=H)
        benchmark_id = created.json()["data"]["benchmark_id"]
        assert client.post(f"/api/v1/value/benchmark-runs/{benchmark_id}/start", headers=H).status_code == 200
        dup = client.post(
            f"/api/v1/value/benchmark-runs/{benchmark_id}/complete",
            json={"metrics": [METRICS[0], METRICS[0]]},
            headers=H,
        )
        assert dup.status_code == 422, dup.text
        assert "MEV-VAL-42251" in dup.text


class TestRerunStability:
    def _seed(self, client, scores: list[tuple[float, bool]]) -> str:
        dataset_id, report_id = _dataset(client)
        assess_id = _assessment(client, dataset_id, report_id)
        for index, (score, outlier) in enumerate(scores, start=1):
            resp = client.post(
                "/api/v1/value/rerun-stats",
                json={
                    "assess_id": assess_id,
                    "run_no": index,
                    "value_score": score,
                    "outlier": outlier,
                    "excluded_reason": "异常重跑，排除出均值" if outlier else None,
                },
                headers=H,
            )
            assert resp.status_code == 201, resp.text
        return assess_id

    def test_stable_when_all_effective_runs_agree(self, client):
        assess_id = self._seed(client, [(74.1, False), (74.6, False), (73.8, False), (68.7, True)])
        summary = client.get("/api/v1/value/rerun-stats/summary", params={"assess_id": assess_id}, headers=H)
        assert summary.status_code == 200, summary.text
        data = summary.json()["data"]
        assert data["total_runs"] == 4
        assert data["effective_runs"] == 3
        assert data["outlier_runs"] == 1
        assert data["grade_consistency"] == 1.0
        assert data["stability"] == "stable"
        assert data["conclusion_forced_uncertain"] is False

    def test_below_80_percent_forces_uncertain(self, client):
        scores = [(86.0, False)] * 4 + [(74.0, False)] * 6
        assess_id = self._seed(client, scores)
        summary = client.get("/api/v1/value/rerun-stats/summary", params={"assess_id": assess_id}, headers=H)
        assert summary.status_code == 200, summary.text
        data = summary.json()["data"]
        assert data["effective_runs"] == 10
        assert data["grade_consistency"] == 0.6
        assert data["stability"] == "unstable"
        assert data["conclusion_forced_uncertain"] is True

    def test_duplicate_run_no_conflict(self, client):
        dataset_id, report_id = _dataset(client)
        assess_id = _assessment(client, dataset_id, report_id)
        body = {"assess_id": assess_id, "run_no": 1, "value_score": 74.0}
        assert client.post("/api/v1/value/rerun-stats", json=body, headers=H).status_code == 201
        dup = client.post("/api/v1/value/rerun-stats", json=body, headers=H)
        assert dup.status_code == 409, dup.text
        assert "MEV-VAL-40901" in dup.text

    def test_export_csv(self, client):
        dataset_id, report_id = _dataset(client)
        assess_id = _assessment(client, dataset_id, report_id)
        client.post(
            "/api/v1/value/rerun-stats",
            json={"assess_id": assess_id, "run_no": 1, "value_score": 74.0},
            headers=H,
        )
        export = client.get("/api/v1/value/rerun-stats/export", params={"assess_id": assess_id}, headers=H)
        assert export.status_code == 200
        lines = export.content.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("重跑序号,价值分,等级")
        assert len(lines) == 2
