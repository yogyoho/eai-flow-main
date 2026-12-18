"""GEN 痕迹检测器：纯探针单测 + 融合分档 + 鉴定接口集成（成功/降级）。

数值检测器样本源为复现回传偏差（MevReproDeviation）——一期唯一真实数值样本面；
集成场景沿 e2e 冒烟的建数路径（节点 → 数据集 → 复现快照 → 任务 → 回传）。
"""

from __future__ import annotations

import asyncio
import uuid

import pytest

from app.modules.gen import detectors as det

# ── 纯探针 ──────────────────────────────────────────────────────────────────


def _synthetic_like(n: int = 40) -> list[float]:
    """合成感数据：等差递增、统一两位小数、高重复。"""
    return [round(100.0 + i * 1.5, 2) for i in range(n)]


def _natural_like(n: int = 40) -> list[float]:
    """真实感数据：基础值 + 伪随机扰动（LCG），小数位自然参差。"""
    seed = 7
    out = []
    for _ in range(n):
        seed = (seed * 1103515245 + 12345) % (2**31)
        jitter = (seed / 2**31 - 0.5) * 12.0
        out.append(round(100.0 + jitter, 4))
    return out


class TestDistributionProbe:
    def test_synthetic_like_scores_high(self):
        score = det.probe_distribution(_synthetic_like())
        assert score is not None and score >= 0.5, f"合成感数据应高分，got {score}"

    def test_natural_like_scores_low(self):
        score = det.probe_distribution(_natural_like())
        assert score is not None and score <= 0.5, f"真实感数据应低分，got {score}"

    def test_insufficient_samples_not_evaluable(self):
        assert det.probe_distribution([1.0, 2.0, 3.0]) is None


class TestSimulationProbe:
    def test_monotonic_uniform_scores_high(self):
        score = det.probe_simulation_signature([100.0 + i * 2.0 for i in range(30)])
        assert score is not None and score >= 0.5

    def test_fluctuating_scores_low(self):
        score = det.probe_simulation_signature(_natural_like())
        assert score is not None and score <= 0.5

    def test_insufficient_samples_not_evaluable(self):
        assert det.probe_simulation_signature([1.0] * 4) is None


class TestReproConsistencyProbe:
    def test_good_repro_low_suspicion(self):
        assert det.probe_repro_consistency(0.97) <= 0.15

    def test_bad_repro_high_suspicion(self):
        assert det.probe_repro_consistency(0.4) >= 0.6

    def test_missing_repro_not_evaluable(self):
        assert det.probe_repro_consistency(None) is None


# ── 融合与分档 ──────────────────────────────────────────────────────────────


class TestFuseAndVerdict:
    def _outcome(self, score: float, category: str = "statistical") -> det.DetectorOutcome:
        return det.DetectorOutcome("d", "numeric", category, available=True, score=score)

    def test_single_detector_preserves_score(self):
        # 单检测器：logit→sigmoid 往返应还原原分（截断域内）
        assert det.fuse([self._outcome(0.3)]) == pytest.approx(0.3, abs=0.001)

    def test_identical_scores_unchanged_by_count(self):
        one = det.fuse([self._outcome(0.3)])
        many = det.fuse([self._outcome(0.3), self._outcome(0.3), self._outcome(0.3)])
        assert one == pytest.approx(many, abs=0.001)

    def test_higher_scores_push_fusion_up(self):
        low = det.fuse([self._outcome(0.2), self._outcome(0.3)])
        high = det.fuse([self._outcome(0.7), self._outcome(0.8)])
        assert high > low

    def test_unavailable_detectors_excluded(self):
        unavailable = det.DetectorOutcome("d", "numeric", "statistical", available=False)
        assert det.fuse([unavailable]) is None

    def test_verdict_bands(self):
        assert det.verdict_of(0.10) == "no_sign"
        assert det.verdict_of(0.45) == "suspected"
        assert det.verdict_of(0.70) == "likely"
        assert det.verdict_of(0.90) == "generated"
        assert det.verdict_of(None) == "not_evaluable"

    def test_wilson_interval(self):
        lo, hi = det.wilson_interval(0, 40)
        assert lo == 0.0 and hi < 0.1
        lo, hi = det.wilson_interval(40, 40)
        assert lo > 0.9 and hi == 1.0
        assert det.wilson_interval(1, 0) == (0.0, 0.0)


# ── 鉴定接口集成（client 夹具 = 完整 lifespan + 种子） ─────────────────────

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _post(client, url, body=None, headers=None):
    resp = client.post(url, json=body, headers=headers)
    assert resp.status_code in (200, 201, 202), f"{url} → {resp.status_code}: {resp.text[:300]}"
    return resp.json()["data"]


def _dataset_with_repro(client) -> str:
    """建数据集并回传一份成功复现（含逐记录偏差 → 数值样本面）。返回 dataset_id。"""
    suffix = uuid.uuid4().hex[:8]  # 同会话共享 DB：节点/指纹必须按测试隔离
    node = _post(
        client,
        "/api/v1/ops/nodes",
        {
            "node_id": f"gen-node-{suffix}",
            "name": "鉴定测试节点",
            "kind": "node",
            "domains": ["前沿材料"],
        },
        headers=H,
    )
    ds = _post(
        client,
        "/api/v1/trace/datasets",
        {
            "node_id": node["node_id"],
            "domain": "frontier",
            "title": "鉴定测试数据集",
            "data_class": "high_value",
            "fingerprint": "sha256:" + f"{suffix:<0{64}}",
            "record_count": 100,
        },
        headers=H,
    )
    snap = _post(
        client,
        "/api/v1/repro/snapshots",
        {
            "dataset_id": ds["dataset_id"],
            "elements": {
                k: {"present": True, "uri": f"mev/repro/{k}"}
                for k in (
                    "composition",
                    "process_parameters",
                    "test_standard",
                    "instrument_calibration",
                    "scripts_code",
                    "random_seed",
                    "software_versions",
                    "data_snapshot",
                )
            },
        },
        headers=H,
    )
    task = _post(
        client,
        "/api/v1/repro/tasks",
        {
            "snapshot_id": snap["snapshot_id"],
            "executor": "offline",
            "tolerance_profile_id": "mat.tolerance.mech",
            "tolerance_profile_version": "1.1",
            "sample_ratio": 1.0,
        },
        headers=H,
    )
    _post(
        client,
        f"/api/v1/repro/tasks/{task['task_id']}/report",
        {
            "status": "succeeded",
            "success_rate": 0.95,
            "deviation_mean": 1.8,
            "deviations": [
                {
                    "record_fingerprint": "sha256:" + f"{i:064x}",
                    "metric": "life_h",
                    "original_value": round(320.0 + i * 0.13, 4) * (1 + (i % 3) * 0.01),
                    "reproduced_value": 320.0 + i * 0.13,
                    "tolerance": 5,
                    "within_tolerance": True,
                }
                for i in range(12)
            ],
        },
        headers=H,
    )
    return ds["dataset_id"]


class TestAssayIntegration:
    def test_numeric_assay_succeeds_with_fusion(self, client):
        dataset_id = _dataset_with_repro(client)
        assay = _post(
            client,
            "/api/v1/gen/assays",
            {
                "dataset_id": dataset_id,
                "modalities": ["numeric"],
                "sample_size": 12,
            },
            headers=H,
        )
        assert assay["status"] == "succeeded"
        assert assay["fusion_score"] is not None
        assert assay["verdict"] in ("no_sign", "suspected", "likely", "generated")
        # 复现一致性 0.95+ → 数值检测器结论整体偏可信
        assert assay["verdict"] in ("no_sign", "suspected")
        # 检测器明细：三个数值探针全部产出；请求只含 numeric → 无文本探针降级项
        scores = assay["detector_scores"]
        assert set(scores["detectors"]) >= {
            "numeric-distribution-anomaly",
            "numeric-simulation-signature",
            "numeric-repro-consistency",
        }
        assert scores["degraded"] == []
        # mixed 模态 → 文本探针进入 outcomes；无文本样本面 → 不可评并给原因
        mixed = _post(
            client,
            "/api/v1/gen/assays",
            {
                "dataset_id": dataset_id,
                "modalities": ["mixed"],
                "sample_size": 12,
            },
            headers=H,
        )
        degraded_ids = {d["detector_id"] for d in mixed["detector_scores"]["degraded"]}
        assert {"text-style-probe", "text-perplexity-probe"} <= degraded_ids
        # 样本明细按检测器粒度落库
        samples = client.get(f"/api/v1/gen/assays/{assay['assay_id']}/samples", headers=H).json()["data"]
        assert samples["total"] >= 3

    def test_all_detectors_unavailable_fails_with_50301(self, client):
        # 无复现回传（无数值样本）+ 无 LLM（文本不可评）→ MEV-GEN-50301
        suffix = uuid.uuid4().hex[:8]
        node = _post(
            client,
            "/api/v1/ops/nodes",
            {
                "node_id": f"gen-node2-{suffix}",
                "name": "空样本节点",
                "kind": "node",
                "domains": ["前沿材料"],
            },
            headers=H,
        )
        ds = _post(
            client,
            "/api/v1/trace/datasets",
            {
                "node_id": node["node_id"],
                "domain": "frontier",
                "title": "无样本数据集",
                "data_class": "high_value",
                "fingerprint": "sha256:" + f"{suffix:<0{64}}",
                "record_count": 10,
            },
            headers=H,
        )
        resp = client.post(
            "/api/v1/gen/assays",
            json={
                "dataset_id": ds["dataset_id"],
                "modalities": ["numeric"],
                "sample_size": 5,
            },
            headers=H,
        )
        assert resp.status_code == 201
        body = resp.json()["data"]
        assert body["status"] == "failed"
        assert body["detector_scores"]["error_code"] == "MEV-GEN-50301"
        assert body["detector_scores"]["degraded"], "失败时必须给出 degraded 清单"

    def test_detector_registry_reflects_llm_state(self, client):
        rows = client.get("/api/v1/gen/detectors", headers=H).json()["data"]
        by_id = {r["detector_id"]: r for r in rows}
        # 测试环境无 LLM 配置 → 文本探针如实标不可用；数值探针 builtin
        assert by_id["numeric-distribution-anomaly"]["status"] == "builtin"
        assert by_id["text-style-probe"]["status"] == "not_integrated"
        assert by_id["text-watermark-verify"]["status"] == "not_integrated"

    def test_gen02_operator_maps_fusion_bands(self, client):
        dataset_id = _dataset_with_repro(client)
        assay = _post(
            client,
            "/api/v1/gen/assays",
            {
                "dataset_id": dataset_id,
                "modalities": ["numeric"],
                "sample_size": 12,
            },
            headers=H,
        )
        import os

        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from app.modules.engine.operators import REGISTRY

        fn = REGISTRY["gen-synthesis-transparency"]

        async def _run():
            # 独立 engine：不与 TestClient 事件循环共享连接池（aiosqlite 连接绑定循环）
            engine = create_async_engine(os.environ["MATEVAL_DATABASE_URL"])
            maker = async_sessionmaker(engine, expire_on_commit=False)
            try:
                async with maker() as session:
                    card = type("C", (), {"indicator_id": "GEN-02", "operator_id": "gen-synthesis-transparency"})()
                    return await fn(session, {"dataset_id": dataset_id}, card, {})
            finally:
                await engine.dispose()

        result = asyncio.run(_run())
        assert result.score is not None, f"GEN-02 应可评：{result.na_reason}"
        assert 0.0 <= result.score <= 1.0
        assert result.raw_value["assay_id"] == assay["assay_id"]


class TestAssayViews:
    """鉴定列表页签计数与详情「误判率」页签（原型 gen-assays / gen-assay-detail）。"""

    def test_summary_counts_assays(self, client):
        dataset_id = _dataset_with_repro(client)
        assay = _post(
            client,
            "/api/v1/gen/assays",
            {"dataset_id": dataset_id, "modalities": ["numeric"], "sample_size": 12},
            headers=H,
        )
        before = client.get("/api/v1/gen/assays/summary", headers=H)
        assert before.status_code == 200
        summary = before.json()["data"]
        assert set(summary) == {"all", "pending_review", "conflict", "done"}
        assert summary["all"] >= 1
        # 成功鉴定计入「已完成」
        assert summary["done"] >= 1
        # 列表带数据集标题，供前端「鉴定编号 + 数据集」两行渲染
        rows = client.get("/api/v1/gen/assays", params={"page_size": 100}, headers=H).json()["data"]["items"]
        hit = next(r for r in rows if r["assay_id"] == assay["assay_id"])
        assert hit["dataset_title"] == "鉴定测试数据集"

    def test_list_filters_by_review_and_modality(self, client):
        dataset_id = _dataset_with_repro(client)
        assay = _post(
            client,
            "/api/v1/gen/assays",
            {"dataset_id": dataset_id, "modalities": ["numeric"], "sample_size": 12},
            headers=H,
        )
        by_review = client.get(
            "/api/v1/gen/assays", params={"review_status": assay["review_status"], "page_size": 100}, headers=H
        ).json()["data"]["items"]
        assert assay["assay_id"] in {r["assay_id"] for r in by_review}
        by_modality = client.get("/api/v1/gen/assays", params={"modality": "numeric", "page_size": 100}, headers=H)
        assert by_modality.status_code == 200
        assert assay["assay_id"] in {r["assay_id"] for r in by_modality.json()["data"]["items"]}

    def test_analysis_reports_confusion_and_rates(self, client):
        dataset_id = _dataset_with_repro(client)
        assay = _post(
            client,
            "/api/v1/gen/assays",
            {"dataset_id": dataset_id, "modalities": ["numeric"], "sample_size": 12},
            headers=H,
        )
        resp = client.get(f"/api/v1/gen/assays/{assay['assay_id']}/analysis", headers=H)
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["assay_id"] == assay["assay_id"]
        # 一期样本无人工结论 → 混淆矩阵全 0、比率不可算（返回 None 而非 0）
        assert set(data["confusion"]) == {"tp", "fp", "fn", "tn", "total"}
        assert data["confusion"]["total"] == 0
        assert data["rates"]["false_positive_rate"] is None
        assert data["rates"]["false_negative_rate"] is None
        # 误判率口径写在提示里，前端直接展示
        assert "FP" in data["note"] or "误判" in data["note"]

    def test_analysis_unknown_assay_404(self, client):
        resp = client.get("/api/v1/gen/assays/mev.genassay.not-exist/analysis", headers=H)
        assert resp.status_code == 404
