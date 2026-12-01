"""沙箱执行器（二期设计 §3.2）。

经平台供给器起 K8s 沙箱，把复现脚本与任务包写入沙箱工作目录，执行后读回
`result.json`，按既有 `repro.report_task` 回填。供给器不可达 / 未配置时不派发；
调用方在 `create_task` 已按 `PROVISIONER_URL` 做前置校验（422 MEV-REP-50051）。

不依赖第三方 SDK：只使用供给器的 `/api/sandboxes` 与沙箱 AIO 的
`/v1/file/write`、`/v1/file/read`、`/v1/bash/exec` HTTP 契约。
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger("mateval.repro.sandbox")

_TASKS: dict[str, asyncio.Task] = {}
_WORKDIR = "/tmp/mateval"
_CREATE_TIMEOUT = 120.0
_POLL_INTERVAL = 2.0


class SandboxUnavailable(Exception):
    """供给器未配置或不可达。"""


def _headers() -> dict[str, str]:
    s = get_settings()
    headers = {"Accept": "application/json"}
    if s.provisioner_api_key:
        headers["X-API-Key"] = s.provisioner_api_key
    return headers


def _sandbox_id(task_id: str) -> str:
    return "mev-" + uuid.uuid5(uuid.NAMESPACE_URL, task_id).hex[:24]


async def _create_sandbox(client: httpx.AsyncClient, task_id: str) -> str:
    s = get_settings()
    base = s.provisioner_url.rstrip("/")
    if not base:
        raise SandboxUnavailable("未配置 PROVISIONER_URL")
    resp = await client.post(
        f"{base}/api/sandboxes",
        json={"sandbox_id": _sandbox_id(task_id), "thread_id": task_id, "user_id": "mateval"},
        headers=_headers(),
    )
    if resp.status_code >= 400:
        raise SandboxUnavailable(f"供给器返回 {resp.status_code}：{resp.text[:200]}")
    return str(resp.json().get("sandbox_id") or _sandbox_id(task_id))


async def _wait_ready(client: httpx.AsyncClient, sandbox_id: str) -> str:
    s = get_settings()
    base = s.provisioner_url.rstrip("/")
    waited = 0.0
    while waited < _CREATE_TIMEOUT:
        resp = await client.get(f"{base}/api/sandboxes/{sandbox_id}", headers=_headers())
        if resp.status_code < 400:
            body = resp.json()
            status = str(body.get("status") or "")
            url = body.get("sandbox_url")
            if status == "Running" and url:
                return str(url).rstrip("/")
            if status in {"Failed", "NotFound"}:
                raise SandboxUnavailable(f"沙箱状态 {status}")
        await asyncio.sleep(_POLL_INTERVAL)
        waited += _POLL_INTERVAL
    raise SandboxUnavailable("等待沙箱就绪超时")


async def _delete_sandbox(client: httpx.AsyncClient, sandbox_id: str) -> None:
    s = get_settings()
    base = s.provisioner_url.rstrip("/")
    try:
        await client.delete(f"{base}/api/sandboxes/{sandbox_id}", headers=_headers())
    except httpx.HTTPError as exc:  # 回收失败只记日志，不影响结论
        logger.warning("回收沙箱失败（%s）：%s", sandbox_id, exc)


async def _write_file(client: httpx.AsyncClient, url: str, path: str, content: str) -> None:
    resp = await client.post(
        f"{url}/v1/file/write",
        json={"file": path, "content": content, "encoding": "utf-8"},
    )
    if resp.status_code >= 400:
        raise SandboxUnavailable(f"写入沙箱文件失败（{path}）：{resp.status_code} {resp.text[:160]}")


async def _read_file(client: httpx.AsyncClient, url: str, path: str) -> str:
    resp = await client.post(f"{url}/v1/file/read", json={"file": path})
    if resp.status_code >= 400:
        raise SandboxUnavailable(f"读取沙箱文件失败（{path}）：{resp.status_code}")
    body = resp.json()
    if isinstance(body, dict):
        data = body.get("data")
        if isinstance(data, dict) and "content" in data:
            return str(data["content"])
        if "content" in body:
            return str(body["content"])
    return resp.text


async def _load_script(script_uri: str) -> bytes | None:
    if script_uri.startswith(("http://", "https://")):
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.get(script_uri)
            return resp.content if resp.status_code < 400 else None
    from app.common.objectstore import get_object_store

    store = get_object_store()
    try:
        if store.exists(script_uri):
            return store.read(script_uri)
    except Exception as exc:  # noqa: BLE001 —— 对象不可读按缺脚本处理，不派发
        logger.warning("读取复现脚本失败（%s）：%s", script_uri, exc)
    return None


async def _execute(package: dict[str, Any]) -> dict[str, Any]:
    """返回 `ReproTaskReport` 兼容 dict；异常信息以 failure_reason 表达。"""
    timeout_minutes = int(package.get("timeout_minutes") or 120)
    elements = (package.get("snapshot") or {}).get("elements") or {}
    script_uri = ((elements.get("scripts_code") or elements.get("script")) or {}).get("uri")
    script = await _load_script(script_uri) if script_uri else None
    if script is None:
        return {
            "success": False,
            "failure_reason": "快照未声明可执行脚本（elements.script.uri）或脚本不可读",
            "failure_taxonomy": ["env_not_restorable"],
        }

    task_id = str(package["task_id"])
    workdir = f"{_WORKDIR}/{task_id}"
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, read=timeout_minutes * 60 + 60)) as client:
        sandbox_id = await _create_sandbox(client, task_id)
        try:
            url = await _wait_ready(client, sandbox_id)
            await _write_file(client, url, f"{workdir}/task.json", json.dumps(package, ensure_ascii=False))
            await _write_file(client, url, f"{workdir}/run.py", script.decode("utf-8", errors="replace"))
            resp = await client.post(
                f"{url}/v1/bash/exec",
                json={
                    "command": "python3 run.py || python run.py",
                    "exec_dir": workdir,
                    "async_mode": False,
                    "timeout": timeout_minutes * 60,
                    "hard_timeout": timeout_minutes * 60,
                    "max_output_length": 20000,
                },
            )
            if resp.status_code >= 400:
                return {
                    "success": False,
                    "failure_reason": f"沙箱执行失败：HTTP {resp.status_code} {resp.text[:200]}",
                }
            exec_body = resp.json()
            data = exec_body.get("data") if isinstance(exec_body, dict) else None
            data = data if isinstance(data, dict) else exec_body
            status = str((data or {}).get("status") or "")
            if status in {"timed_out", "timeout", "running"}:
                return {"success": False, "failure_taxonomy": ["timeout"]}
            exit_code = data.get("exit_code") if isinstance(data, dict) else None
            if exit_code not in (0, None):
                return {
                    "success": False,
                    "failure_reason": f"脚本退出码 {exit_code}：{str((data or {}).get('stderr') or '')[:300]}",
                }
            try:
                raw = await _read_file(client, url, f"{workdir}/result.json")
            except SandboxUnavailable as exc:
                return {"success": False, "failure_reason": str(exc)}
            try:
                result = json.loads(raw)
            except ValueError:
                return {"success": False, "failure_reason": "沙箱未产出合法 result.json"}
            if not isinstance(result, dict):
                return {"success": False, "failure_reason": "result.json 不是对象"}
            return result
        finally:
            await _delete_sandbox(client, sandbox_id)


async def _run(task_id: str) -> None:
    from app.auth.core import RequestContext
    from app.db.engine import new_session
    from app.models.rel import MevReproTask
    from app.modules.repro import service
    from app.modules.repro.schemas import ReproTaskReport

    try:
        async with new_session() as session:
            row = await session.get(MevReproTask, task_id)
            if row is None:
                return
            package = await service.build_task_package(session, row)
            row.status = "running"
            row.executor_ref = _sandbox_id(task_id)
            row.started_at = row.started_at or service._now()
            row.heartbeat_at = service._now()
            await session.commit()

        result = await _execute(package)

        ctx = RequestContext(user_id="", username="sandbox-executor", actor_type="service", is_admin=True)
        async with new_session() as session:
            if not result.get("deviations") and "timeout" not in (result.get("failure_taxonomy") or []):
                result.setdefault("success", False)
            await service.report_task(session, ctx=ctx, task_id=task_id, body=ReproTaskReport(**result))
    except Exception as exc:  # noqa: BLE001 —— 后台执行失败写失败态，不让异常静默丢失
        logger.error("沙箱执行异常（task_id=%s）：%s: %s", task_id, type(exc).__name__, exc)
        try:
            ctx = RequestContext(user_id="", username="sandbox-executor", actor_type="service", is_admin=True)
            async with new_session() as session:
                await service.report_task(
                    session,
                    ctx=ctx,
                    task_id=task_id,
                    body=ReproTaskReport(success=False, failure_reason=f"沙箱执行器异常：{exc}"),
                )
        except Exception:  # noqa: BLE001
            logger.exception("沙箱失败态回填失败（task_id=%s）", task_id)


def start(task_id: str) -> dict[str, Any]:
    """后台派发（不阻塞请求）；返回句柄用于观测。"""
    task = asyncio.create_task(_run(task_id), name=f"mateval-sandbox-{task_id}")
    _TASKS[task_id] = task
    task.add_done_callback(lambda _t: _TASKS.pop(task_id, None))
    return {"mode": "sandbox", "executor_ref": _sandbox_id(task_id)}
