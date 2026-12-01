"""自有沙箱执行器（mateval/sandbox-runner）接入口径。

这些用例只覆盖 MateVal 侧的映射：控制面选择、镜像选择、执行器回执到
`ReproTaskReport` 的翻译。执行器自身的容器边界与幂等由
`mateval/sandbox-runner/tests` 覆盖。
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.config import get_settings
from app.modules.repro import sandbox


class _Resp:
    def __init__(self, status_code: int, payload=None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _Client:
    """记录请求的 httpx.AsyncClient 替身。"""

    def __init__(self, response: _Resp | Exception) -> None:
        self.response = response
        self.requests: list[tuple[str, dict, dict]] = []

    async def post(self, url: str, *, json=None, headers=None):
        self.requests.append((url, json or {}, headers or {}))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _package(**overrides) -> dict:
    package = {
        "task_id": "mev.reprotask.runner-1",
        "timeout_minutes": 10,
        "snapshot": {
            "snapshot_id": "mev.reprosnap.1",
            "image_ref": None,
            "elements": {"scripts_code": {"uri": "memory://run.py"}},
        },
    }
    package.update(overrides)
    return package


@pytest.fixture()
def runner_settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "repro_runner_url", "http://sandbox-runner.test:8041")
    monkeypatch.setattr(settings, "repro_runner_token", "runner-token")
    monkeypatch.setattr(settings, "repro_runner_image", "mateval-repro-python:3.12.7-r1")
    monkeypatch.setattr(settings, "provisioner_url", "")
    return settings


# ── 控制面选择 ─────────────────────────────────────────────────────────────


def test_runner_needs_url_and_token(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "provisioner_url", "")
    monkeypatch.setattr(settings, "repro_runner_url", "http://sandbox-runner.test:8041")
    monkeypatch.setattr(settings, "repro_runner_token", "")

    # 令牌缺失不猜默认值：半配置按未启用处理，避免派发到一个必然 401 的执行器。
    assert sandbox._mode() == "none"


def test_provisioner_is_fallback_when_runner_absent(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "repro_runner_url", "")
    monkeypatch.setattr(settings, "repro_runner_token", "")
    monkeypatch.setattr(settings, "provisioner_url", "http://provisioner.test:8002")

    assert sandbox._mode() == "provisioner"
    assert sandbox.executor_ref("task-1").startswith("mev-")


def test_runner_takes_precedence_over_provisioner(runner_settings, monkeypatch):
    monkeypatch.setattr(runner_settings, "provisioner_url", "http://provisioner.test:8002")

    assert sandbox._mode() == "runner"
    assert sandbox.executor_ref("task-1") == "task-1"


def test_no_control_plane_is_unavailable(runner_settings, monkeypatch):
    monkeypatch.setattr(runner_settings, "repro_runner_url", "")

    assert sandbox._mode() == "none"


# ── 镜像选择 ───────────────────────────────────────────────────────────────


def test_declared_image_wins(runner_settings):
    package = _package()
    package["snapshot"]["image_ref"] = "registry.local/materials-python:2.1.0"

    assert sandbox.runner_image(package) == "registry.local/materials-python:2.1.0"


def test_digest_is_evidence_not_an_image_name(runner_settings):
    package = _package()
    package["snapshot"]["image_ref"] = "sha256:" + "a" * 64

    # digest 用于证据口径，不能直接拿去做白名单匹配；实际镜像取部署侧固定值。
    assert sandbox.runner_image(package) == "mateval-repro-python:3.12.7-r1"


def test_missing_image_is_reported(runner_settings, monkeypatch):
    monkeypatch.setattr(runner_settings, "repro_runner_image", "")

    result = asyncio.run(sandbox._execute_runner(_Client(_Resp(200, {})), _package(), b"print(1)", timeout_minutes=5))

    assert result["success"] is False
    assert result["failure_taxonomy"] == ["env_not_restorable"]


# ── 回执映射 ───────────────────────────────────────────────────────────────


def test_successful_run_returns_result(runner_settings):
    result_payload = {
        "success": True,
        "deviations": [{"metric": "yield", "original_value": 1.0, "reproduced_value": 1.0}],
    }
    client = _Client(_Resp(200, {"status": "succeeded", "result": result_payload, "exit_code": 0}))

    result = asyncio.run(sandbox._execute_runner(client, _package(), b"print(1)", timeout_minutes=7))

    assert result == result_payload
    url, body, headers = client.requests[0]
    assert url == "http://sandbox-runner.test:8041/api/runs"
    assert body["run_id"] == "mev.reprotask.runner-1"
    assert body["timeout_seconds"] == 420
    assert body["image"] == "mateval-repro-python:3.12.7-r1"
    assert headers["X-Internal-Auth"] == "runner-token"


def test_timeout_maps_to_not_evaluable(runner_settings):
    client = _Client(_Resp(200, {"status": "timeout", "timed_out": True, "exit_code": 137}))

    result = asyncio.run(sandbox._execute_runner(client, _package(), b"sleep(900)", timeout_minutes=5))

    assert result["success"] is False
    assert result["failure_taxonomy"] == ["timeout"]


def test_failed_run_carries_exit_code_and_stderr(runner_settings):
    client = _Client(_Resp(200, {"status": "failed", "exit_code": 3, "stderr": "Traceback: boom"}))

    result = asyncio.run(sandbox._execute_runner(client, _package(), b"raise", timeout_minutes=5))

    assert result["success"] is False
    assert "exit_code=3" in result["failure_reason"]
    assert "boom" in result["failure_reason"]
    assert "failure_taxonomy" not in result


def test_succeeded_without_result_is_failed(runner_settings):
    client = _Client(_Resp(200, {"status": "succeeded", "result": None}))

    result = asyncio.run(sandbox._execute_runner(client, _package(), b"print(1)", timeout_minutes=5))

    assert result["success"] is False
    assert "result.json" in result["failure_reason"]


def test_rejected_image_is_not_restorable(runner_settings):
    client = _Client(_Resp(403, {"code": "MEV-SBX-40301", "message": "镜像 alpine:latest 不在白名单内"}))

    result = asyncio.run(sandbox._execute_runner(client, _package(), b"print(1)", timeout_minutes=5))

    assert result["success"] is False
    assert result["failure_taxonomy"] == ["env_not_restorable"]
    assert "不在白名单" in result["failure_reason"]


def test_busy_executor_is_reported_without_taxonomy(runner_settings):
    client = _Client(_Resp(429, {"code": "MEV-SBX-42901", "message": "执行器并发已满"}))

    result = asyncio.run(sandbox._execute_runner(client, _package(), b"print(1)", timeout_minutes=5))

    # 并发满属于基础设施临时状态，不归因为"环境不可还原"，更不判数据不合格。
    assert result["success"] is False
    assert "failure_taxonomy" not in result


def test_unreachable_executor_raises(runner_settings):
    client = _Client(httpx.ConnectError("boom"))

    with pytest.raises(sandbox.SandboxUnavailable):
        asyncio.run(sandbox._execute_runner(client, _package(), b"print(1)", timeout_minutes=5))


# ── 入口分发 ───────────────────────────────────────────────────────────────


def test_execute_dispatches_to_runner(runner_settings, monkeypatch):
    async def fake_runner(client, package, script, *, timeout_minutes):
        return {"success": True, "deviations": [], "runner_saw": (script, timeout_minutes)}

    async def fake_script(uri):
        return b"print(1)"

    monkeypatch.setattr(sandbox, "_execute_runner", fake_runner)
    monkeypatch.setattr(sandbox, "_load_script", fake_script)

    result = asyncio.run(sandbox._execute(_package()))

    assert result["runner_saw"] == (b"print(1)", 10)


def test_execute_dispatches_to_provisioner_when_runner_absent(runner_settings, monkeypatch):
    monkeypatch.setattr(runner_settings, "repro_runner_token", "")
    monkeypatch.setattr(runner_settings, "provisioner_url", "http://provisioner.test:8002")

    async def fake_provisioner(client, package, script, *, timeout_minutes):
        return {"success": True, "deviations": [], "plane": "provisioner"}

    async def fake_script(uri):
        return b"print(1)"

    monkeypatch.setattr(sandbox, "_execute_provisioner", fake_provisioner)
    monkeypatch.setattr(sandbox, "_load_script", fake_script)

    result = asyncio.run(sandbox._execute(_package()))

    assert result["plane"] == "provisioner"


def test_missing_script_is_env_not_restorable(runner_settings):
    result = asyncio.run(sandbox._execute({"task_id": "t-1", "snapshot": {"elements": {}}}))

    assert result["success"] is False
    assert result["failure_taxonomy"] == ["env_not_restorable"]
