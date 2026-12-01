"""二期执行面：节点代理协议、租约回收、沙箱派发（设计 §3）。"""

from __future__ import annotations

import asyncio
import uuid

import pytest

from app.config import get_settings


def _uid() -> str:
    return uuid.uuid4().hex[:10]


def _register_node(client, headers) -> tuple[str, str]:
    node_id = f"p2a-node-{_uid()}"
    resp = client.post(
        "/api/v1/ops/nodes",
        json={"node_id": node_id, "name": "二期执行面节点", "kind": "node", "domains": ["前沿材料"]},
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return node_id, resp.json()["data"]["token"]


def _register_dataset(client, headers, node_id: str) -> str:
    resp = client.post(
        "/api/v1/trace/datasets",
        json={
            "node_id": node_id,
            "domain": "frontier",
            "title": "二期执行面数据集",
            "data_class": "internal",
            "fingerprint": "sha256:" + uuid.uuid4().hex * 2,
        },
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["data"]["dataset_id"]


def _snapshot(client, headers, dataset_id: str) -> str:
    resp = client.post(
        "/api/v1/repro/snapshots",
        json={
            "dataset_id": dataset_id,
            "elements": {
                "composition": {"present": True, "uri": "mev/repro/recipe.yaml"},
                "process_parameters": {"present": True, "uri": "mev/repro/process.yaml"},
                "test_standard": {"present": True, "uri": "mev/repro/gb2039.pdf"},
                "instrument_calibration": {"present": True, "uri": "mev/repro/calib.pdf"},
                "scripts_code": {"present": True, "uri": "mev/repro/run.py"},
                "random_seed": {"present": False, "note": "未记录"},
                "software_versions": {"present": True, "uri": "mev/repro/lock.txt"},
                "data_snapshot": {"present": True, "uri": "mev/repro/data.parquet"},
            },
        },
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["data"]["snapshot_id"]


def _node_task(client, headers, node_id: str) -> tuple[str, str]:
    dataset_id = _register_dataset(client, headers, node_id)
    snapshot_id = _snapshot(client, headers, dataset_id)
    resp = client.post(
        "/api/v1/repro/tasks",
        json={
            "snapshot_id": snapshot_id,
            "executor": "node",
            "node_id": node_id,
            "tolerance_profile_id": "mat.tolerance.mech",
            "tolerance_profile_version": "1.1",
            "sample_ratio": 0.3,
        },
        headers=headers,
    )
    assert resp.status_code in (200, 201, 202), resp.text
    return resp.json()["data"]["task_id"], snapshot_id


def test_node_heartbeat_and_poll_report(client, auth_headers):
    node_id, token = _register_node(client, auth_headers)
    task_id, _ = _node_task(client, auth_headers, node_id)
    node_headers = {"Authorization": f"Bearer {token}"}

    hb = client.post(
        "/api/v1/agent/heartbeat",
        json={"node_id": node_id, "capabilities": {"executors": ["node"], "cpu": 8}, "version": "1.0.0"},
        headers=node_headers,
    )
    assert hb.status_code == 200, hb.text
    body = hb.json()["data"]
    assert body["acknowledged"] is True
    assert body["queued"] >= 1
    assert body["lease_ttl_seconds"] > 0

    dashboard = client.get(f"/api/v1/ops/nodes/{node_id}/dashboard", headers=auth_headers)
    assert dashboard.status_code == 200, dashboard.text
    agent = dashboard.json()["data"]["agent"]
    assert agent["online"] is True
    assert agent["capabilities"]["executors"] == ["node"]

    poll = client.post("/api/v1/agent/tasks/poll", json={"node_id": node_id, "capacity": 1}, headers=node_headers)
    assert poll.status_code == 200, poll.text
    tasks = poll.json()["data"]["tasks"]
    assert len(tasks) == 1
    assert tasks[0]["task_id"] == task_id
    assert tasks[0]["snapshot"]["snapshot_id"]
    assert tasks[0]["lease_expires_at"]

    dashboard_after = client.get(f"/api/v1/ops/nodes/{node_id}/dashboard", headers=auth_headers)
    assert dashboard_after.json()["data"]["agent"]["inflight"] >= 1

    # 已被领取，第二次 poll 不应重复派发
    again = client.post("/api/v1/agent/tasks/poll", json={"node_id": node_id, "capacity": 1}, headers=node_headers)
    assert again.json()["data"]["tasks"] == []

    hb_task = client.post(
        f"/api/v1/agent/tasks/{task_id}/heartbeat",
        json={"progress": 40.0, "message": "复现进行中"},
        headers=node_headers,
    )
    assert hb_task.status_code == 200, hb_task.text

    report = client.post(
        f"/api/v1/agent/tasks/{task_id}/report",
        json={
            "deviations": [
                {
                    "record_fingerprint": "sha256:" + f"{i:064x}",
                    "metric": "life_h",
                    "original_value": 100.0,
                    "reproduced_value": 100.0 + i,
                    "tolerance": 5.0,
                    "within_tolerance": i < 1,
                }
                for i in range(2)
            ],
            "success_rate": 0.5,
        },
        headers=node_headers,
    )
    assert report.status_code == 200, report.text
    data = report.json()["data"]
    assert data["status"] == "succeeded"
    assert data["success_rate"] == pytest.approx(0.5)


def test_node_token_is_scoped_to_own_tasks(client, auth_headers):
    node_a, token_a = _register_node(client, auth_headers)
    node_b, _ = _register_node(client, auth_headers)
    task_b, _ = _node_task(client, auth_headers, node_b)

    cross = client.post(
        "/api/v1/agent/heartbeat",
        json={"node_id": node_b, "capabilities": {}, "version": ""},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert cross.status_code == 403, cross.text

    poll = client.post(
        "/api/v1/agent/tasks/poll",
        json={"node_id": node_b, "capacity": 1},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert poll.status_code == 403, poll.text

    report = client.post(
        f"/api/v1/agent/tasks/{task_b}/report",
        json={"success": True, "deviations": []},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert report.status_code == 403, report.text

    _ = node_a


def test_lease_reap_requeues_then_fails(client, auth_headers):
    from app.db.engine import new_session
    from app.models.rel import MevReproTask
    from app.modules.repro.lease import reap_expired

    node_id, token = _register_node(client, auth_headers)
    task_id, _ = _node_task(client, auth_headers, node_id)
    node_headers = {"Authorization": f"Bearer {token}"}
    claimed = client.post("/api/v1/agent/tasks/poll", json={"node_id": node_id, "capacity": 1}, headers=node_headers)
    assert [t["task_id"] for t in claimed.json()["data"]["tasks"]] == [task_id]

    async def expire_and_reap(renewals: int) -> dict:
        from datetime import UTC, datetime, timedelta

        async with new_session() as session:
            row = await session.get(MevReproTask, task_id)
            assert row is not None
            row.lease_expires_at = datetime.now(UTC) - timedelta(minutes=1)
            row.lease_renewals = renewals
            await session.commit()
        async with new_session() as session:
            return await reap_expired(session)

    first = asyncio.run(expire_and_reap(0))
    assert first["reclaimed"] == 1
    requeued = client.get(f"/api/v1/repro/tasks/{task_id}", headers=auth_headers)
    assert requeued.json()["data"]["status"] == "pending"

    # 重派后再超时一次 → 达到回收上限判失败（不判数据不合格）
    reclaimed_again = client.post(
        "/api/v1/agent/tasks/poll", json={"node_id": node_id, "capacity": 1}, headers=node_headers
    )
    assert [t["task_id"] for t in reclaimed_again.json()["data"]["tasks"]] == [task_id]
    second = asyncio.run(expire_and_reap(1))
    assert second["failed"] == 1
    failed = client.get(f"/api/v1/repro/tasks/{task_id}", headers=auth_headers)
    body = failed.json()["data"]
    assert body["status"] == "failed"
    assert body["verdict"] == "not_evaluable"


def test_sandbox_requires_provisioner(client, auth_headers):
    node_id, _ = _register_node(client, auth_headers)
    dataset_id = _register_dataset(client, auth_headers, node_id)
    snapshot_id = _snapshot(client, auth_headers, dataset_id)
    resp = client.post(
        "/api/v1/repro/tasks",
        json={
            "snapshot_id": snapshot_id,
            "executor": "sandbox",
            "tolerance_profile_id": "mat.tolerance.mech",
            "tolerance_profile_version": "1.1",
        },
        headers=auth_headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"].startswith("MEV-REP-50051")


def test_sandbox_dispatch_uses_runner(client, auth_headers, monkeypatch):
    from app.modules.repro import sandbox

    node_id, _ = _register_node(client, auth_headers)
    dataset_id = _register_dataset(client, auth_headers, node_id)
    snapshot_id = _snapshot(client, auth_headers, dataset_id)

    settings = get_settings()
    monkeypatch.setattr(settings, "provisioner_url", "")
    monkeypatch.setattr(settings, "repro_runner_url", "http://sandbox-runner.test:8041")
    monkeypatch.setattr(settings, "repro_runner_token", "runner-token")

    started: list[str] = []

    def fake_start(task_id: str) -> dict:
        started.append(task_id)
        return {"mode": "sandbox", "control_plane": "runner", "executor_ref": task_id}

    monkeypatch.setattr(sandbox, "start", fake_start)

    created = client.post(
        "/api/v1/repro/tasks",
        json={
            "snapshot_id": snapshot_id,
            "executor": "sandbox",
            "tolerance_profile_id": "mat.tolerance.mech",
            "tolerance_profile_version": "1.1",
        },
        headers=auth_headers,
    )

    assert created.status_code in (200, 201, 202), created.text
    body = created.json()["data"]
    assert body["dispatch_mode"] == "sandbox"
    assert started == [body["task_id"]]
    # runner 模式下执行器句柄就是 run_id（执行器按它做幂等重放）。
    assert body["executor_ref"] == body["task_id"]


def test_sandbox_dispatch_reports_deviations(client, auth_headers, monkeypatch):
    from app.modules.repro import sandbox

    node_id, _ = _register_node(client, auth_headers)
    dataset_id = _register_dataset(client, auth_headers, node_id)
    snapshot_id = _snapshot(client, auth_headers, dataset_id)

    settings = get_settings()
    monkeypatch.setattr(settings, "provisioner_url", "http://provisioner.test:8002")
    monkeypatch.setattr(sandbox, "start", lambda task_id: {"mode": "sandbox"})

    async def fake_execute(package):
        return {
            "deviations": [
                {
                    "record_fingerprint": "sha256:" + f"{i:064x}",
                    "metric": "life_h",
                    "original_value": 100.0,
                    "reproduced_value": 101.0,
                    "tolerance": 5.0,
                    "within_tolerance": True,
                }
                for i in range(3)
            ],
            "success_rate": 1.0,
            "result_uri": "mev/repro/results/out.json",
        }

    monkeypatch.setattr(sandbox, "_execute", fake_execute)
    created = client.post(
        "/api/v1/repro/tasks",
        json={
            "snapshot_id": snapshot_id,
            "executor": "sandbox",
            "tolerance_profile_id": "mat.tolerance.mech",
            "tolerance_profile_version": "1.1",
        },
        headers=auth_headers,
    )
    assert created.status_code in (200, 201, 202), created.text
    task_id = created.json()["data"]["task_id"]
    assert created.json()["data"]["dispatch_mode"] == "sandbox"

    asyncio.run(sandbox._run(task_id))

    detail = client.get(f"/api/v1/repro/tasks/{task_id}", headers=auth_headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()["data"]
    assert body["status"] == "succeeded"
    assert float(body["success_rate"]) == pytest.approx(1.0)


def test_sandbox_missing_script_is_not_evaluable():
    from app.modules.repro import sandbox

    result = asyncio.run(sandbox._execute({"task_id": "t-1", "snapshot": {"elements": {}}}))
    assert result["success"] is False
    assert result["failure_taxonomy"] == ["env_not_restorable"]
