"""P-29 考核指标：真实口径、N/A 不伪造、快照与导出。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from decimal import Decimal

H = {"X-Internal-Auth": "mateval-test-internal-token"}
BASE = "/api/v1/ops/metrics"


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
                name=f"指标节点 {node_id}",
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
                title="指标数据集",
                data_class="internal",
                status="active",
                eval_lock="none",
                current_version_no=1,
                current_fingerprint="sha256:" + "cd" * 32,
                registered_at=now,
                updated_at=now,
            )
        )
        session.add(
            MevEvalReport(
                report_id=report_id,
                task_id=f"task-{_uid()}",
                dataset_id=dataset_id,
                dataset_fingerprint="sha256:" + "cd" * 32,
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
                integrity_verdict="pass",
                status="published",
                signed_by=uuid.uuid4(),
                published_at=now,
                created_at=now,
            )
        )
        await session.commit()


def _report(client) -> str:
    suffix = _uid()
    dataset_id = f"urn:mat:ds:kpi-{suffix}:frontier:000001"
    report_id = f"mev.evalreport.kpi-{suffix}@v1"
    asyncio.run(_seed_report(node_id=f"kpi-{suffix}", dataset_id=dataset_id, report_id=report_id))
    return dataset_id


class TestAcceptance:
    def test_cards_are_traceable_and_pending_source_is_honest(self, client):
        _report(client)
        resp = client.get(f"{BASE}/acceptance", headers=H)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        cards = {card["metric_key"]: card for card in data["cards"]}
        assert set(cards) == {
            "availability_rate",
            "coverage_rate",
            "adoption_rate",
            "review_kappa",
            "avg_turnaround_hours",
        }
        assert cards["review_kappa"]["status"] == "pending_source"
        assert cards["review_kappa"]["value"] is None
        assert cards["review_kappa"]["source_sql"]
        assert cards["availability_rate"]["definition"]
        assert cards["availability_rate"]["target"] == 0.9
        assert cards["availability_rate"]["confirmed"] is False
        assert data["window"]["from"] and data["window"]["to"]
        assert data["met"] + data["missed"] + data["pending"] == 5

    def test_snapshot_and_daily_history(self, client):
        client.get(f"{BASE}/acceptance", headers=H)
        snap = client.post(f"{BASE}/snapshot", headers=H)
        assert snap.status_code == 200, snap.text
        assert snap.json()["data"]["inserted"] == 5

        daily = client.get(f"{BASE}/daily", params={"metric_key": "availability_rate"}, headers=H)
        assert daily.status_code == 200, daily.text
        rows = daily.json()["data"]
        assert rows, "写入快照后应能读回趋势"
        assert rows[-1]["metric_key"] == "availability_rate"

    def test_export_package_has_source_and_owner(self, client):
        export = client.get(f"{BASE}/export-package", headers=H)
        assert export.status_code == 200
        lines = export.content.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("指标,窗口起,窗口止")
        assert "来源表" in lines[0] and "统计SQL/来源说明" in lines[0]
        assert len(lines) == 6
