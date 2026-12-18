"""P-07/P-08/P-10/P-12/P-13/P-14 交付页接口测试。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.models.aiops import MevGenSplit, MevGenSplitGroup

H = {"X-Internal-Auth": "mateval-test-internal-token"}
BASE = "/api/v1/aiops"


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _corpus(client) -> str:
    corpus = f"corpus-{_uid()}"
    body = {
        "corpus_id": corpus,
        "samples": [
            {
                "sample_id": f"img-{corpus}-1",
                "modality": "image",
                "category": "real",
                "source": "实验室采集",
                "batch": "2026Q4",
                "license": "open",
                "group_key": "grp:a",
            },
            {
                "sample_id": f"img-{corpus}-2",
                "modality": "image",
                "category": "ai_generated",
                "source": "生成模型",
                "batch": "2026Q4",
                "license": "open",
                "group_key": "grp:b",
            },
            {
                "sample_id": f"tab-{corpus}-3",
                "modality": "tabular",
                "category": "partially_synthetic",
                "source": "局部合成",
                "batch": "2026Q4",
                "license": "internal_only",
                "group_key": "grp:c",
            },
            {
                "sample_id": f"txt-{corpus}-4",
                "modality": "text",
                "category": "processed",
                "source": "文献抽取",
                "batch": "2026Q3",
                "license": "restricted",
                "group_key": "grp:d",
            },
        ],
    }
    resp = client.post(f"{BASE}/corpus/samples", json=body, headers=H)
    assert resp.status_code == 201, resp.text
    assert resp.json()["data"]["inserted"] == 4
    return corpus


class TestCorpus:
    def test_summary_and_filter(self, client):
        corpus = _corpus(client)
        summary = client.get(f"{BASE}/corpus/summary", params={"corpus_id": corpus}, headers=H)
        assert summary.status_code == 200, summary.text
        data = summary.json()["data"]
        assert data["total"] == 4
        assert data["categories"]["real"] == 1
        assert data["modalities"]["image"] == 2
        assert data["licenses"]["restricted"] == 1
        assert data["blocked"] == 2

        listed = client.get(
            f"{BASE}/corpus/samples",
            params={"corpus_id": corpus, "license": "open"},
            headers=H,
        )
        assert listed.status_code == 200, listed.text
        assert listed.json()["data"]["total"] == 2


class TestSplit:
    def test_generate_check_and_freeze(self, client):
        corpus = _corpus(client)
        generated = client.post(
            f"{BASE}/splits/generate",
            json={
                "corpus_id": corpus,
                "group_keys": ["batch"],
                "ratios": {"train": 0.7, "calib": 0.15, "test": 0.15},
                "seed": "20261215",
                "min_per_stratum": 1,
            },
            headers=H,
        )
        assert generated.status_code == 201, generated.text
        split = generated.json()["data"]
        assert split["version"] == 1
        assert split["excluded_restricted"] == 1
        assert split["check_result"]["violation_count"] == 0

        checked = client.post(f"{BASE}/splits/{split['split_id']}/check", headers=H)
        assert checked.status_code == 200, checked.text
        assert checked.json()["data"]["check_result"]["violation_count"] == 0

        frozen = client.post(
            f"{BASE}/splits/{split['split_id']}/freeze",
            json={"proof_no": "LV-TEST-001"},
            headers=H,
        )
        assert frozen.status_code == 200, frozen.text
        assert frozen.json()["data"]["status"] == "frozen"

    def test_freeze_blocked_by_cross_split_group(self, client):
        corpus = _corpus(client)
        split_id = f"LV-test-{_uid()}"
        # 直接造一条跨集违规，验证冻结必须被阻断。
        from app.db.engine import new_session

        async def seed() -> None:
            async with new_session() as session:
                now = datetime.now(UTC)
                session.add(
                    MevGenSplit(
                        split_id=split_id,
                        corpus_id=corpus,
                        version=99,
                        status="draft",
                        group_keys=["batch"],
                        ratios={"train": 0.7, "calib": 0.15, "test": 0.15},
                        seed="1",
                        min_per_stratum=1,
                        sample_count=2,
                        excluded_restricted=0,
                        merged_duplicates=0,
                        check_result={},
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.add(
                    MevGenSplitGroup(
                        split_id=split_id, group_key="grp:a", split_type="train", sample_count=1, sample_ids=["a"]
                    )
                )
                session.add(
                    MevGenSplitGroup(
                        split_id=split_id, group_key="grp:a", split_type="test", sample_count=1, sample_ids=["b"]
                    )
                )
                await session.commit()

        import asyncio

        asyncio.run(seed())
        checked = client.post(f"{BASE}/splits/{split_id}/check", headers=H)
        assert checked.status_code == 200, checked.text
        assert checked.json()["data"]["check_result"]["violation_count"] == 1

        blocked = client.post(f"{BASE}/splits/{split_id}/freeze", json={"proof_no": "LV-X"}, headers=H)
        assert blocked.status_code == 409, blocked.text


class TestAnomalyConsistencyTrainingRobustness:
    def test_anomaly_regions(self, client):
        sample = f"img-{_uid()}"
        resp = client.post(
            f"{BASE}/anomalies",
            json={
                "sample_key": sample,
                "assay_id": "assay-test",
                "regions": [
                    {
                        "region_type": "patch",
                        "score": 0.96,
                        "area_ratio": 0.032,
                        "x": 10,
                        "y": 10,
                        "w": 20,
                        "h": 20,
                        "description": "纹理过均匀",
                    },
                    {"region_type": "bbox", "score": 0.71, "area_ratio": 0.009, "x": 40, "y": 40, "w": 10, "h": 10},
                ],
            },
            headers=H,
        )
        assert resp.status_code == 201, resp.text
        detail = client.get(f"{BASE}/anomalies/samples/{sample}", headers=H)
        assert detail.status_code == 200, detail.text
        data = detail.json()["data"]
        assert data["summary"]["region_count"] == 2
        assert data["summary"]["high"] == 1

        reviewed = client.post(
            f"{BASE}/anomalies/samples/{sample}/review",
            json={"note": "rg-0001 纹理周期性明显", "decision": "confirm"},
            headers=H,
        )
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()["data"]["status"] == "decided"

    def test_consistency_requires_three_columns(self, client):
        resp = client.post(
            f"{BASE}/consistency",
            json={
                "dataset_id": "urn:mat:ds:test",
                "declaration": {"model": "m1"},
                "run_log": {},
                "evidence": {"uri": "s3://x"},
                "verdict": "consistent",
            },
            headers=H,
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        assert data["verdict"] == "insufficient"
        confirmed = client.post(f"{BASE}/consistency/{data['check_id']}/confirm", headers=H)
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["data"]["status"] == "confirmed"

    def test_training_job_and_artifact(self, client):
        created = client.post(
            f"{BASE}/training-jobs",
            json={"model_ref": "mpformer-base@3.1.0", "dataset_id": "urn:mat:ds:test", "gpu_count": 8},
            headers=H,
        )
        assert created.status_code == 201, created.text
        job = created.json()["data"]
        assert job["status"] == "queued"

        artifact = client.post(
            f"{BASE}/training-jobs/{job['job_id']}/artifact",
            json={
                "artifact_uri": "s3://models/x",
                "artifact_fingerprint": "sha256:" + "a" * 64,
                "metrics": {"val_mae": 0.08},
            },
            headers=H,
        )
        assert artifact.status_code == 200, artifact.text
        assert artifact.json()["data"]["artifact_fingerprint"].startswith("sha256:")

        summary = client.get(f"{BASE}/training-jobs/summary", headers=H)
        assert summary.status_code == 200, summary.text
        assert "counts" in summary.json()["data"]

    def test_robustness_report_and_confirm(self, client):
        created = client.post(
            f"{BASE}/robustness",
            json={
                "model_ref": "mpformer-base@3.1.0",
                "test_split_id": "split-test",
                "rows": [
                    {
                        "perturbation": "无扰动（基线）",
                        "auc": 0.912,
                        "f1": 0.884,
                        "accuracy": 0.879,
                        "status": "stable",
                    },
                    {"perturbation": "高斯噪声", "strength": "σ=0.08", "auc": 0.781, "status": "severe"},
                    {"perturbation": "频域低通滤波", "strength": "cut=0.4", "auc": None, "status": "uncovered"},
                ],
            },
            headers=H,
        )
        assert created.status_code == 201, created.text
        report = created.json()["data"]
        assert report["status"] == "coverage_incomplete"
        assert report["worst_auc"] == 0.781
        assert report["coverage"]["gaps"]

        confirmed = client.post(f"{BASE}/robustness/{report['report_id']}/confirm", headers=H)
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["data"]["status"] == "confirmed"
