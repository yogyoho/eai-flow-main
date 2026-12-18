"""二期集成面：Workflow 仲裁、RAGFlow 引用、LLM gateway 回退、只读 MCP 服务（设计 §6）。"""

from __future__ import annotations

import asyncio
import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _uid() -> str:
    return uuid.uuid4().hex


def _headers(user_id: str | None = None) -> dict[str, str]:
    headers = dict(H)
    if user_id:
        headers["X-On-Behalf-Of-User-Id"] = user_id
    return headers


async def _seed_report(*, node_id: str, dataset_id: str, report_id: str, status: str = "published") -> None:
    from app.db.engine import new_session
    from app.models import MevDataset, MevEvalReport, MevNodeRegistry

    now = datetime.now(UTC)
    published = status == "published"
    async with new_session() as session:
        session.add(
            MevNodeRegistry(
                node_id=node_id,
                name=f"集成面节点 {node_id}",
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
                title="集成面数据集",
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
                task_id=f"task-{_uid()[:8]}",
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
                improvement_plan={"actions": [{"action": "补充断口照片"}]},
                status=status,
                signed_by=uuid.uuid4() if published else None,
                published_at=now if published else None,
                created_at=now,
            )
        )
        await session.commit()


async def _seed_dispute(
    *, report_id: str, dataset_id: str, dispute_id: str, workflow_instance_id: str, status: str = "arbitrating"
) -> None:
    from app.db.engine import new_session
    from app.models import MevDispute

    now = datetime.now(UTC)
    async with new_session() as session:
        session.add(
            MevDispute(
                dispute_id=dispute_id,
                report_id=report_id,
                scope="report",
                applicant_id=uuid.uuid4(),
                reason="工作流仲裁用例。",
                requested_action="recompute",
                evidence_uris=[],
                status=status,
                workflow_instance_id=workflow_instance_id,
                workflow_status="running",
                sla_hours=120,
                sla_due_at=now + timedelta(hours=120),
                created_at=now,
            )
        )
        await session.commit()


def _dispute_body(report_id: str) -> dict:
    return {
        "report_id": report_id,
        "scope": "report",
        "reason": "参考值口径与报告不一致，申请复核。",
        "requested_action": "rule_review",
        "evidence_uris": [],
    }


def test_dispute_workflow_mode_records_instance(client, monkeypatch):
    from app.common import workflow as workflow_client
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "dispute_flow_mode", "workflow")

    async def fake_create(payload):
        assert payload["flow"] == "mateval.dispute.arbitration"
        assert payload["payload"]["report_id"].startswith("mev.evalreport.")
        return {"instance_id": "wf-inst-001", "status": "running"}

    monkeypatch.setattr(workflow_client, "create_instance", fake_create)

    suffix = _uid()[:8]
    node_id = f"wfnode-{suffix}"
    dataset_id = f"urn:mat:ds:{node_id}:frontier:000001"
    report_id = f"mev.evalreport.{_uid()}@v1"
    asyncio.run(_seed_report(node_id=node_id, dataset_id=dataset_id, report_id=report_id))

    resp = client.post(
        "/api/v1/ops/disputes",
        json=_dispute_body(report_id),
        headers=_headers(str(uuid.uuid4())),
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()["data"]
    assert data["status"] == "evidence_review"
    assert data["workflow_instance_id"] == "wf-inst-001"
    assert data["workflow_status"] == "running"


def test_dispute_workflow_unreachable_still_accepts(client, monkeypatch):
    from app.common import workflow as workflow_client
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "dispute_flow_mode", "workflow")

    async def fake_create(payload):
        raise workflow_client.WorkflowUnavailable("连接被拒绝")

    monkeypatch.setattr(workflow_client, "create_instance", fake_create)

    suffix = _uid()[:8]
    node_id = f"wfun-{suffix}"
    dataset_id = f"urn:mat:ds:{node_id}:frontier:000001"
    report_id = f"mev.evalreport.{_uid()}@v1"
    asyncio.run(_seed_report(node_id=node_id, dataset_id=dataset_id, report_id=report_id))

    resp = client.post(
        "/api/v1/ops/disputes",
        json=_dispute_body(report_id),
        headers=_headers(str(uuid.uuid4())),
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()["data"]
    assert data["status"] == "evidence_review"
    assert data["workflow_instance_id"] is None
    assert data["workflow_status"] == "unreachable"


def test_sync_workflow_disputes_applies_terminal_result(client, monkeypatch):
    from app.common import workflow as workflow_client
    from app.modules.ops import service as ops_service

    suffix = _uid()[:8]
    node_id = f"wfsync-{suffix}"
    dataset_id = f"urn:mat:ds:{node_id}:frontier:000001"
    report_id = f"mev.evalreport.{_uid()}@v1"
    dispute_id = f"disp-{_uid()[:8]}"
    asyncio.run(_seed_report(node_id=node_id, dataset_id=dataset_id, report_id=report_id))
    asyncio.run(
        _seed_dispute(
            report_id=report_id,
            dataset_id=dataset_id,
            dispute_id=dispute_id,
            workflow_instance_id="wf-inst-002",
        )
    )

    async def fake_get(instance_id):
        # 库里可能还有其它用例留下的工作流实例（会话共享），统一返回终态即可
        assert instance_id
        return {
            "status": "completed",
            "upheld": True,
            "recompute_indicators": ["TRU-01"],
            "note": "参考值口径有误",
        }

    class StubTask:
        task_id = "task-from-workflow"

    async def fake_engine(*args, **kwargs):
        assert kwargs["trigger_type"] == "appeal"
        assert kwargs["targeted_indicators"] == ["TRU-01"]
        return StubTask()

    monkeypatch.setattr(workflow_client, "get_instance", fake_get)
    monkeypatch.setattr(ops_service, "engine_create_task", fake_engine)

    async def _run():
        from app.db.engine import new_session

        async with new_session() as session:
            return await ops_service.sync_workflow_disputes(session)

    result = asyncio.run(_run())
    assert result["checked"] >= 1
    assert result["updated"] >= 1

    detail = client.get(f"/api/v1/ops/disputes/{dispute_id}", headers=H).json()["data"]
    assert detail["status"] == "resolved"
    assert detail["workflow_status"] == "completed"
    assert detail["arbitration_result"]["source"] == "workflow"
    assert detail["recompute_task_id"] == "task-from-workflow"


def test_record_results_ab_semantics_and_immutability(client):
    node = f"rr-{_uid()[:8]}"
    created = client.post(
        "/api/v1/ops/nodes",
        json={"node_id": node, "name": "记录级节点", "kind": "node", "domains": ["前沿材料"]},
        headers=H,
    )
    assert created.status_code in (200, 201), created.text
    dataset = client.post(
        "/api/v1/trace/datasets",
        json={
            "node_id": node,
            "domain": "frontier",
            "title": "记录级结果数据集",
            "data_class": "internal",
            "fingerprint": "sha256:" + _uid() * 2,
        },
        headers=H,
    )
    assert dataset.status_code in (200, 201), dataset.text
    dataset_id = dataset.json()["data"]["dataset_id"]
    task = client.post("/api/v1/eval/tasks", json={"dataset_id": dataset_id}, headers=H)
    assert task.status_code in (200, 202), task.text
    task_id = task.json()["data"]["task_id"]

    body = {
        "indicator_id": "REL-02",
        "indicator_version": "1.1.0",
        "source": "pipeline",
        "records": [
            {"record_key": "r-pass", "field_path": "a", "score": 0.9, "verdict": "pass"},
            {"record_key": "r-pass", "field_path": "b", "score": 0.8, "verdict": "pass"},
            {"record_key": "r-abnormal", "field_path": "x", "score": 0.4, "verdict": "abnormal", "rule_id": "R-1"},
            {"record_key": "r-key", "field_path": "unit", "verdict": "key_missing", "rule_id": "R-2"},
            {"record_key": "r-insufficient", "verdict": "insufficient"},
        ],
    }
    idem = {**H, "Idempotency-Key": f"records-{_uid()}"}
    created_rows = client.post(f"/api/v1/eval/tasks/{task_id}/records", json=body, headers=idem)
    assert created_rows.status_code == 201, created_rows.text
    assert created_rows.json()["data"]["inserted"] == 5

    # 同幂等键回放：仍返回首次结果，不触发重复 409
    replay = client.post(f"/api/v1/eval/tasks/{task_id}/records", json=body, headers=idem)
    assert replay.status_code == 201, replay.text
    assert replay.json()["data"]["inserted"] == 5

    listed = client.get(f"/api/v1/eval/tasks/{task_id}/records?indicator_id=REL-02", headers=H)
    assert listed.status_code == 200, listed.text
    data = listed.json()["data"]
    counts = data["counts"]
    assert counts["total_records"] == 4
    assert counts["denominator_records"] == 3
    assert counts["numerator_records"] == 1
    assert counts["pass_rate"] == 0.333333
    assert counts["abnormal_records"] == 1
    assert counts["key_missing_records"] == 1
    assert counts["insufficient_records"] == 1
    assert data["key_downgrade"] is True
    assert data["total"] == 3  # 默认只列非 pass

    only_abnormal = client.get(
        f"/api/v1/eval/tasks/{task_id}/records?indicator_id=REL-02&exception_type=abnormal", headers=H
    )
    assert only_abnormal.status_code == 200, only_abnormal.text
    abnormal_data = only_abnormal.json()["data"]
    assert abnormal_data["total"] == 1
    assert abnormal_data["items"][0]["exception_type"] == "abnormal"

    pass_detail = client.get(f"/api/v1/eval/tasks/{task_id}/records/r-pass?indicator_id=REL-02", headers=H)
    assert pass_detail.status_code == 200, pass_detail.text
    assert pass_detail.json()["data"]["record_pass"] is True
    assert len(pass_detail.json()["data"]["items"]) == 2

    insufficient = client.get(f"/api/v1/eval/tasks/{task_id}/records/r-insufficient?indicator_id=REL-02", headers=H)
    assert insufficient.status_code == 200, insufficient.text
    assert insufficient.json()["data"]["excluded_from_denominator"] is True

    duplicate = client.post(
        f"/api/v1/eval/tasks/{task_id}/records",
        json={**body, "records": [body["records"][0]]},
        headers=H,
    )
    assert duplicate.status_code == 409, duplicate.text


def test_repro_template_completeness_and_snapshot_list(client):
    node = f"p16-{_uid()[:8]}"
    assert client.post(
        "/api/v1/ops/nodes",
        json={"node_id": node, "name": "P16 节点", "kind": "node", "domains": ["前沿材料"]},
        headers=H,
    ).status_code in (200, 201)
    dataset = client.post(
        "/api/v1/trace/datasets",
        json={
            "node_id": node,
            "domain": "frontier",
            "title": "P16 复现要素数据集",
            "data_class": "internal",
            "fingerprint": "sha256:" + _uid() * 2,
        },
        headers=H,
    )
    assert dataset.status_code in (200, 201), dataset.text
    dataset_id = dataset.json()["data"]["dataset_id"]

    general = {
        key: {"present": True, "uri": f"mev/repro/{key}"}
        for key in (
            "composition",
            "process_parameters",
            "test_standard",
            "instrument_calibration",
            "scripts_code",
            "random_seed",
            "software_versions",
            "data_snapshot",
        )
    }
    vasp = {
        **general,
        "vasp_encut": {"present": True, "value": "520"},
        "vasp_kpoints": {"present": True, "value": "6 6 6"},
        "vasp_pseudopotential": {"present": True, "value": "PAW-PBE.54"},
        "vasp_ediff": {"present": True, "value": "1E-6"},
        "vasp_imaginary_frequency": {"present": True, "value": "none"},
    }
    created = client.post(
        "/api/v1/repro/snapshots",
        json={"dataset_id": dataset_id, "template_ref": "vasp@2.1", "elements": vasp},
        headers={**H, "Idempotency-Key": f"p16-{_uid()}"},
    )
    assert created.status_code in (200, 201), created.text
    snapshot = created.json()["data"]
    assert snapshot["template_ref"] == "vasp@2.1"
    assert snapshot["completeness"] == 0.59
    assert "vasp_command" in snapshot["missing_elements"]
    # 元数据 8 项由服务端/客户端申报回填：前 6 项事实成立，image_ref/env_uri 未报
    assert "meta_owner" in snapshot["elements"] and snapshot["elements"]["meta_owner"]["present"] is True
    assert snapshot["missing_elements"] == ["meta_image_ref", "meta_env_uri", "vasp_command"]

    completeness = client.get(f"/api/v1/repro/snapshots/{snapshot['snapshot_id']}/completeness", headers=H)
    assert completeness.status_code == 200, completeness.text
    body = completeness.json()["data"]
    assert body["template_ref"] == "vasp@2.1"
    assert len(body["required_elements"]) == 22
    assert body["required_elements"][:8] == [
        "composition",
        "process_parameters",
        "test_standard",
        "instrument_calibration",
        "scripts_code",
        "random_seed",
        "software_versions",
        "data_snapshot",
    ]
    assert body["required_elements"][8:16] == [
        "meta_dataset_id",
        "meta_dataset_fingerprint",
        "meta_template_ref",
        "meta_data_class",
        "meta_bundle_fingerprint",
        "meta_owner",
        "meta_image_ref",
        "meta_env_uri",
    ]
    assert "vasp_command" in body["required_elements"]
    assert body["evaluable"] is False

    listed = client.get(f"/api/v1/repro/snapshots?dataset_id={dataset_id}&page=1&page_size=10", headers=H)
    assert listed.status_code == 200, listed.text
    listed_body = listed.json()["data"]
    assert listed_body["total"] == 1
    assert listed_body["items"][0]["snapshot_id"] == snapshot["snapshot_id"]

    general_created = client.post(
        "/api/v1/repro/snapshots",
        json={"dataset_id": dataset_id, "template_ref": "general@1.0", "elements": general},
        headers={**H, "Idempotency-Key": f"p16-g-{_uid()}"},
    )
    assert general_created.status_code in (200, 201), general_created.text
    # 通用模板必填 16 项（通用八要素 + 元数据）；image_ref/env_uri 未报 → 14/16
    assert general_created.json()["data"]["completeness"] == 0.875
    assert general_created.json()["data"]["missing_elements"] == ["meta_image_ref", "meta_env_uri"]

    # 客户端伪造元数据不生效：服务端事实覆盖，image_ref/env_uri 齐全时 16/16
    image_ref = "sha256:" + _uid() * 2
    spoofed = client.post(
        "/api/v1/repro/snapshots",
        json={
            "dataset_id": dataset_id,
            "template_ref": "general@1.0",
            "image_ref": image_ref,
            "env_uri": "mev/repro/env.yaml",
            "elements": {
                **general,
                "data_snapshot": {"present": True, "uri": "mev/repro/data-v2.parquet"},
                "meta_owner": {"present": False, "value": "forged"},
                "meta_dataset_id": {"present": False},
                "meta_image_ref": {"present": False},
            },
        },
        headers={**H, "Idempotency-Key": f"p16-m-{_uid()}"},
    )
    assert spoofed.status_code in (200, 201), spoofed.text
    spoofed_body = spoofed.json()["data"]
    assert spoofed_body["completeness"] == 1.0
    assert spoofed_body["missing_elements"] == []
    assert spoofed_body["elements"]["meta_dataset_id"] == {"present": True, "value": dataset_id}
    assert spoofed_body["elements"]["meta_image_ref"] == {"present": True, "value": image_ref}
    assert spoofed_body["elements"]["meta_owner"]["value"] != "forged"
    generic = client.post(
        "/api/v1/repro/snapshots",
        json={"dataset_id": dataset_id, "template_ref": "general@1.0", "elements": general},
        headers={**H, "Idempotency-Key": f"p16-req-{_uid()}"},
    )
    assert generic.status_code == 409, generic.text
    gen_complete = client.get(
        f"/api/v1/repro/snapshots/{general_created.json()['data']['snapshot_id']}/completeness", headers=H
    )
    assert gen_complete.status_code == 200, gen_complete.text
    assert len(gen_complete.json()["data"]["required_elements"]) == 16


def test_explain_with_citations_disabled(client):
    suffix = _uid()[:8]
    node_id = f"exp-{suffix}"
    dataset_id = f"urn:mat:ds:{node_id}:frontier:000001"
    report_id = f"mev.evalreport.{_uid()}@v1"
    asyncio.run(_seed_report(node_id=node_id, dataset_id=dataset_id, report_id=report_id))

    resp = client.post(
        f"/api/v1/eval/reports/{report_id}/explain",
        params={"with_citations": "true"},
        headers=H,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]["explanation"]
    assert data["summary"]
    assert data["citations"] == []
    assert data["citations_status"] == "disabled"
    assert data["channel_used"].startswith("builtin")


def test_explain_with_citations_ok(client, monkeypatch):
    from app.common import ragflow

    async def fake_retrieve(question, *, limit=5):
        assert limit == 5
        assert question
        return (
            [
                {
                    "doc": "GB-T 2039-2012.pdf",
                    "page": 12,
                    "snippet": "持久寿命试验方法……",
                    "score": 0.87,
                }
            ],
            "ok",
        )

    monkeypatch.setattr(ragflow, "retrieve", fake_retrieve)

    suffix = _uid()[:8]
    node_id = f"expc-{suffix}"
    dataset_id = f"urn:mat:ds:{node_id}:frontier:000001"
    report_id = f"mev.evalreport.{_uid()}@v1"
    asyncio.run(_seed_report(node_id=node_id, dataset_id=dataset_id, report_id=report_id))

    resp = client.post(
        f"/api/v1/eval/reports/{report_id}/explain",
        params={"with_citations": "true"},
        headers=H,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]["explanation"]
    assert data["citations_status"] == "ok"
    assert data["citations"][0]["page"] == 12
    assert data["citations"][0]["doc"].endswith(".pdf")


def test_report_double_verdicts_read_history_null_and_hard_gate(client):
    """PATCH P0：报告双层判定字段读写、完整性→真实性硬约束、历史 NULL 可读、发布后不可改。"""
    suffix = _uid()[:8]
    node_id = f"dv-{suffix}"
    dataset_id = f"urn:mat:ds:{node_id}:frontier:000001"
    draft_id = f"mev.evalreport.{_uid()}@v1"
    asyncio.run(_seed_report(node_id=node_id, dataset_id=dataset_id, report_id=draft_id, status="draft"))

    # 历史/新报告未写判定时字段为 NULL，读取不报错
    got = client.get(f"/api/v1/eval/reports/{draft_id}", headers=H)
    assert got.status_code == 200, got.text
    report = got.json()["data"]["report"]
    for field in (
        "file_integrity",
        "integrity_verdict",
        "authenticity_verdict",
        "evidence_sufficiency",
        "content_consistency",
        "applicability",
        "clause_refs",
        "feature_contribution",
        "llm_report_uri",
    ):
        assert report[field] is None, field

    # 完整性 fail 时显式给 authenticity=pass → 422（不静默改写）
    bad = client.post(
        f"/api/v1/eval/reports/{draft_id}/verdicts",
        json={"integrity_verdict": "fail", "authenticity_verdict": "pass"},
        headers=H,
    )
    assert bad.status_code == 422, bad.text

    # 只给 integrity=fail → 真实性强制 na
    forced = client.post(
        f"/api/v1/eval/reports/{draft_id}/verdicts",
        json={"integrity_verdict": "fail"},
        headers=H,
    )
    assert forced.status_code == 200, forced.text
    assert forced.json()["data"]["integrity_verdict"] == "fail"
    assert forced.json()["data"]["authenticity_verdict"] == "na"

    # 其余新字段写入；条款引用去重；完整性仍由已存 fail 推导
    updated = client.post(
        f"/api/v1/eval/reports/{draft_id}/verdicts",
        json={
            "file_integrity": "pass",
            "evidence_sufficiency": "partial",
            "content_consistency": "consistent",
            "applicability": {"material": "GH4169", "condition": "900C/持久"},
            "clause_refs": ["GB-T 2039-2012", " GB-T 2039-2012 ", "HB 5150-1996"],
            "feature_contribution": {"TRU": 0.42},
            "llm_report_uri": "oss://reports/llm/draft.md",
        },
        headers=H,
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()["data"]
    assert body["evidence_sufficiency"] == "partial"
    assert body["clause_refs"] == ["GB-T 2039-2012", "HB 5150-1996"]
    assert body["feature_contribution"] == {"TRU": 0.42}
    assert body["authenticity_verdict"] == "na"

    # 已发布报告不可改判定（纠错走新版本）
    published_id = f"mev.evalreport.{_uid()}@v1"
    asyncio.run(
        _seed_report(
            node_id=f"dvp-{suffix}",
            dataset_id=f"urn:mat:ds:dvp-{suffix}:frontier:000001",
            report_id=published_id,
        )
    )
    locked = client.post(
        f"/api/v1/eval/reports/{published_id}/verdicts",
        json={"integrity_verdict": "pass"},
        headers=H,
    )
    assert locked.status_code == 409, locked.text


def test_llm_gateway_falls_back_to_direct(client, monkeypatch):
    from app.common import llm
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "llm_mode", "gateway")
    monkeypatch.setattr(settings, "llm_base_url", "http://llm.local/v1")
    monkeypatch.setattr(settings, "llm_model", "test-model")

    async def broken_gateway(*args, **kwargs):
        raise llm.LlmUnavailable("网关不可用")

    async def fake_direct(messages, **kwargs):
        return {"content": "直连结果", "logprobs": None, "model": "test-model"}

    monkeypatch.setattr(llm, "_gateway_chat", broken_gateway)
    monkeypatch.setattr(llm, "_direct_chat", fake_direct)

    entry = asyncio.run(llm.chat([{"role": "user", "content": "你好"}]))
    assert entry["content"] == "直连结果"
    assert entry["channel"] == "direct-fallback"


def _load_mcp_server():
    path = Path(__file__).resolve().parents[2] / "mcp" / "server.py"
    spec = importlib.util.spec_from_file_location("mateval_mcp_server", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_mcp_initialize_and_list_tools():
    server = _load_mcp_server()
    init = server.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "mateval"
    tools = server.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {t["name"] for t in tools["result"]["tools"]}
    assert names == {
        "mateval.query_dataset_trust",
        "mateval.list_datasets",
        "mateval.get_report",
        "mateval.query_reference_value",
    }


def test_mcp_tool_call_reads_api(monkeypatch):
    import json

    server = _load_mcp_server()

    def fake_request(method, path, *, params=None, body=None):
        assert method == "GET"
        assert path == "/eval/reports"
        assert params == {"dataset_id": "urn:mat:ds:x", "status": "published"}
        return {
            "items": [
                {"report_id": "old", "superseded_by": "new"},
                {"report_id": "new", "total_score": 0.9, "grade": "A", "gate_hits": [], "published_at": "2026-06-01"},
            ]
        }

    monkeypatch.setattr(server, "_request", fake_request)
    response = server.handle_rpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "mateval.query_dataset_trust",
                "arguments": {"dataset_id": "urn:mat:ds:x"},
            },
        }
    )
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["report_id"] == "new"
    assert payload["grade"] == "A"


def test_mcp_unknown_tool_is_error():
    server = _load_mcp_server()
    response = server.handle_rpc(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "mateval.nope", "arguments": {}},
        }
    )
    assert response["error"]["code"] == -32601
