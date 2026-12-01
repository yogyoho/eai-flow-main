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


async def _seed_report(*, node_id: str, dataset_id: str, report_id: str) -> None:
    from app.db.engine import new_session
    from app.models import MevDataset, MevEvalReport, MevNodeRegistry

    now = datetime.now(UTC)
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
                status="published",
                signed_by=uuid.uuid4(),
                published_at=now,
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
