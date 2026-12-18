"""P-28 报告留痕：特征贡献、段落锚点、人工修改与发布门禁。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from decimal import Decimal

H = {"X-Internal-Auth": "mateval-test-internal-token"}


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
                name=f"留痕节点 {node_id}",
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
                title="留痕数据集",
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
                task_id=f"task-{_uid()}",
                dataset_id=dataset_id,
                dataset_fingerprint="sha256:" + "ab" * 32,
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
                status="publishable",
                created_at=now,
            )
        )
        await session.commit()


def _report(client) -> str:
    suffix = _uid()
    dataset_id = f"urn:mat:ds:prov-{suffix}:frontier:000001"
    report_id = f"mev.evalreport.prov-{suffix}@v1"
    asyncio.run(_seed_report(node_id=f"prov-{suffix}", dataset_id=dataset_id, report_id=report_id))
    return report_id


class TestProvenance:
    def test_features_and_sections_anchor_gate(self, client):
        report_id = _report(client)

        empty = client.get(f"/api/v1/eval/reports/{report_id}/provenance", headers=H)
        assert empty.status_code == 200, empty.text
        assert empty.json()["data"]["features"] == []
        assert empty.json()["data"]["sections"] == []

        features = client.post(
            f"/api/v1/eval/reports/{report_id}/feature-attrs",
            json={
                "items": [
                    {
                        "feature": "关键字段完整性",
                        "indicator_id": "REL-02",
                        "contribution": 0.092,
                        "direction": "positive",
                        "rank": 1,
                    },
                    {
                        "feature": "复现要素完备率",
                        "indicator_id": "REP-02",
                        "contribution": -0.038,
                        "direction": "negative",
                        "rank": 2,
                    },
                    {
                        "feature": "生成声明",
                        "indicator_id": "GEN-03",
                        "contribution": None,
                        "direction": "na",
                        "rank": 3,
                    },
                ]
            },
            headers=H,
        )
        assert features.status_code == 201, features.text
        assert features.json()["data"]["inserted"] == 3

        sections = client.post(
            f"/api/v1/eval/reports/{report_id}/llm-sections",
            json={
                "items": [
                    {
                        "section_no": 1,
                        "title": "总体结论",
                        "text": "该数据集综合可信度 0.812（B 级）。",
                        "anchors": [{"type": "indicator", "ref": "REL-02"}, {"type": "clause", "ref": "TC609-Q3"}],
                    },
                    {"section_no": 2, "title": "风险提示", "text": "DOC 维度为主要拖累项。", "anchors": []},
                ]
            },
            headers=H,
        )
        assert sections.status_code == 201, sections.text

        provenance = client.get(f"/api/v1/eval/reports/{report_id}/provenance", headers=H)
        body = provenance.json()["data"]
        assert body["no_anchor_sections"] == [2]
        assert body["anchor_coverage"] == 0.5
        assert body["features"][0]["direction"] == "positive"

        blocked = client.post(f"/api/v1/eval/reports/{report_id}/publish", headers=H)
        assert blocked.status_code == 422, blocked.text
        assert "MEV-EVL-42271" in blocked.text

        edited = client.post(
            f"/api/v1/eval/reports/{report_id}/llm-sections/2/edit",
            json={
                "title": "风险提示",
                "text": "DOC 维度为主要拖累项，已列治理任务。",
                "anchors": [{"type": "indicator", "ref": "DOC-02"}],
                "edit_note": "补充 DOC-02 锚点",
            },
            headers=H,
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["data"]["version_no"] == 2

        after = client.get(f"/api/v1/eval/reports/{report_id}/provenance", headers=H).json()["data"]
        assert after["no_anchor_sections"] == []
        assert after["anchor_coverage"] == 1.0
        assert after["edited_sections"] == 1

        user_headers = {**H, "X-On-Behalf-Of-User-Id": str(uuid.uuid4())}
        published = client.post(f"/api/v1/eval/reports/{report_id}/publish", headers=user_headers)
        assert published.status_code == 200, published.text

    def test_edit_requires_note(self, client):
        report_id = _report(client)
        client.post(
            f"/api/v1/eval/reports/{report_id}/llm-sections",
            json={"items": [{"section_no": 1, "text": "段落", "anchors": []}]},
            headers=H,
        )
        blocked = client.post(
            f"/api/v1/eval/reports/{report_id}/llm-sections/1/edit",
            json={"text": "修改", "anchors": [], "edit_note": ""},
            headers=H,
        )
        assert blocked.status_code == 422, blocked.text

    def test_export_csv(self, client):
        report_id = _report(client)
        client.post(
            f"/api/v1/eval/reports/{report_id}/feature-attrs",
            json={
                "items": [
                    {"feature": "存证完整性", "indicator_id": "TRU-03", "contribution": 0.074, "direction": "positive"}
                ]
            },
            headers=H,
        )
        client.post(
            f"/api/v1/eval/reports/{report_id}/llm-sections",
            json={"items": [{"section_no": 1, "text": "结论", "anchors": [{"type": "indicator", "ref": "TRU-03"}]}]},
            headers=H,
        )
        export = client.get(f"/api/v1/eval/reports/{report_id}/provenance/export", headers=H)
        assert export.status_code == 200
        lines = export.content.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("类型,名称/段落")
        assert len(lines) == 3
