"""运营视图补充端点：节点统计/导出、贡献汇总与导出、申诉统计/导出/证据包。

数据由 ORM 直接播种（评价链路另见 test_smoke_e2e），这里只验证聚合口径与导出格式。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _uid() -> str:
    return uuid.uuid4().hex


async def _seed_ops_data(
    *,
    node_id: str,
    dataset_id: str,
    report_id: str,
    dispute_id: str,
    contribution_rows: list[tuple[date, float]],
) -> None:
    from app.db.engine import new_session
    from app.models import MevContribution, MevDataset, MevDispute, MevEvalReport, MevNodeRegistry

    now = datetime.now(UTC)
    applicant = uuid.uuid4()
    async with new_session() as session:
        session.add(
            MevNodeRegistry(
                node_id=node_id,
                name=f"用例节点 {node_id}",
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
                title="用例数据集",
                data_class="internal",
                status="active",
                eval_lock="none",
                current_version_no=1,
                current_fingerprint="sha256:" + "ab" * 32,
                registered_at=now,
                updated_at=now,
            )
        )
        session.add(
            MevEvalReport(
                report_id=report_id,
                task_id=f"task-{_uid()[:8]}",
                dataset_id=dataset_id,
                dataset_fingerprint="sha256:" + "ab" * 32,
                dict_ver="v1",
                weight_profile_id="profile-default",
                weight_profile_version="1.0.0",
                operator_set_hash="hash",
                total_score=Decimal("0.9200"),
                confidence=Decimal("0.900"),
                coverage=Decimal("0.950"),
                grade="A",
                limited=False,
                dim_scores={},
                gate_hits=[],
                blocked=False,
                evidence_complete=True,
                improvement_plan={},
                status="in_review",
                created_at=now,
            )
        )
        session.add(
            MevDispute(
                dispute_id=dispute_id,
                report_id=report_id,
                scope="report",
                applicant_id=applicant,
                applicant_node_id=node_id,
                reason="参考值口径与报告不一致，申请复核。",
                requested_action="rule_review",
                evidence_uris=["oss://mateval/evidence/case.pdf"],
                status="open",
                sla_hours=120,
                sla_due_at=now + timedelta(hours=120),
                created_at=now,
            )
        )
        for period, score in contribution_rows:
            session.add(
                MevContribution(
                    node_id=node_id,
                    dataset_id=dataset_id,
                    period=period,
                    reuse_cnt=1,
                    cite_cnt=2,
                    download_cnt=3,
                    score=Decimal(str(score)),
                    computed_at=now,
                )
            )
        await session.commit()


class TestOpsViews:
    def test_node_stats_and_export(self, client):
        node_id = f"node-{_uid()[:8]}"
        asyncio.run(
            _seed_ops_data(
                node_id=node_id,
                dataset_id=f"urn:mat:ds:{node_id}:frontier:000001",
                report_id=f"mev.evalreport.{_uid()}@v1",
                dispute_id=f"disp-{_uid()[:8]}",
                contribution_rows=[],
            )
        )
        stats = client.get("/api/v1/ops/nodes/stats", headers=H).json()["data"]
        assert stats["all"] >= 1
        assert stats["datasets"] >= 1
        assert "published_reports" in stats
        assert "stale" in stats

        export = client.get("/api/v1/ops/nodes/export", params={"keyword": node_id}, headers=H)
        assert export.status_code == 200
        assert export.headers["content-type"].startswith("text/csv")
        lines = export.content.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("节点标识,名称,类型,状态,领域,数据集数")
        assert any(node_id in line for line in lines[1:])

    def test_contributions_summary_uses_latest_period_and_change(self, client):
        node_id = f"cnode-{_uid()[:8]}"
        dataset_id = f"urn:mat:ds:{node_id}:frontier:000001"
        asyncio.run(
            _seed_ops_data(
                node_id=node_id,
                dataset_id=dataset_id,
                report_id=f"mev.evalreport.{_uid()}@v1",
                dispute_id=f"disp-{_uid()[:8]}",
                contribution_rows=[(date(2026, 5, 1), 40.0), (date(2026, 6, 1), 60.0)],
            )
        )
        data = client.get("/api/v1/ops/contributions/summary", params={"node_id": node_id}, headers=H).json()["data"]
        assert data["period"] == "2026-06"
        assert data["total_score"] == 60.0
        assert data["nodes"] == 1
        assert data["datasets"] == 1
        assert data["previous"] == {"period": "2026-05", "total_score": 40.0}
        assert data["change_pct"] == 50.0
        assert data["top_node"]["node_id"] == node_id

    def test_contributions_export_csv(self, client):
        node_id = f"xnode-{_uid()[:8]}"
        asyncio.run(
            _seed_ops_data(
                node_id=node_id,
                dataset_id=f"urn:mat:ds:{node_id}:frontier:000001",
                report_id=f"mev.evalreport.{_uid()}@v1",
                dispute_id=f"disp-{_uid()[:8]}",
                contribution_rows=[(date(2026, 6, 1), 12.5)],
            )
        )
        export = client.get("/api/v1/ops/contributions/export", params={"node_id": node_id}, headers=H)
        assert export.status_code == 200
        lines = export.content.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("周期,节点,数据集,复用次数")
        assert any(str(12.5) in line for line in lines[1:])

    def test_dispute_stats_export_and_bundle(self, client):
        node_id = f"dnode-{_uid()[:8]}"
        report_id = f"mev.evalreport.{_uid()}@v1"
        dispute_id = f"disp-{_uid()[:8]}"
        asyncio.run(
            _seed_ops_data(
                node_id=node_id,
                dataset_id=f"urn:mat:ds:{node_id}:frontier:000001",
                report_id=report_id,
                dispute_id=dispute_id,
                contribution_rows=[],
            )
        )
        stats = client.get("/api/v1/ops/disputes/stats", headers=H).json()["data"]
        assert stats["all"] >= 1
        assert stats["open"] >= 1

        listing = client.get(
            "/api/v1/ops/disputes", params={"node_id": node_id, "requested_action": "rule_review"}, headers=H
        ).json()["data"]
        assert listing["total"] == 1
        assert listing["items"][0]["dataset_title"] == "用例数据集"

        export = client.get("/api/v1/ops/disputes/export", params={"node_id": node_id}, headers=H)
        assert export.status_code == 200
        lines = export.content.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("申诉号,报告,数据集,节点")
        assert any(dispute_id in line for line in lines[1:])

        bundle = client.get(f"/api/v1/ops/disputes/{dispute_id}/bundle", headers=H).json()["data"]
        assert bundle["schema"] == "mateval.dispute-bundle.v1"
        assert bundle["dispute"]["dispute_id"] == dispute_id
        assert bundle["dispute"]["dataset_title"] == "用例数据集"
        assert bundle["counts"]["evidence"] == 1
        assert isinstance(bundle["audit_trail"], list)
