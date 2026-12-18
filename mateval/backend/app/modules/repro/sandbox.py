"""沙箱执行器（二期设计 §3.2）。

两种控制面，按配置二选一：

- `MATEVAL_REPRO_RUNNER_URL`：MateVal 自有执行器（`mateval/sandbox-runner`）。进程内
  只发一次 `POST /api/runs`，由执行器按任务起一次性容器（无网络、非 root、资源限额）
  跑复现脚本并回传 `result.json`。这是缺省推荐路径：不依赖平台供给器，也不把
  docker socket 暴露给 MatEval 本体。
- `PROVISIONER_URL`：平台供给器起 K8s 沙箱，再把脚本与任务包写进 AIO 沙箱执行
  （`/v1/file/write`、`/v1/bash/exec`、`/v1/file/read`），兼容既有部署。

两者都不可达时 `create_task` 已前置拒绝（422 MEV-REP-50051），本模块不伪造执行。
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
    """沙箱控制面未配置或不可达。"""


def _mode() -> str:
    """返回 sandbox 控制面类型：runner | provisioner | none。

    runner 需要 URL 与令牌同时在位：令牌是执行器的唯一鉴权，缺一半算未配置，
    避免"半配置"把任务派到一个必然拒绝请求的执行器上。
    """
    s = get_settings()
    if s.repro_runner_url and s.repro_runner_token:
        return "runner"
    if s.provisioner_url:
        return "provisioner"
    return "none"


# ── 平台供给器（兼容路径） ─────────────────────────────────────────────────


def _headers() -> dict[str, str]:
    s = get_settings()
    headers = {"Accept": "application/json"}
    if s.provisioner_api_key:
        headers["X-API-Key"] = s.provisioner_api_key
    return headers


def _sandbox_id(task_id: str) -> str:
    return "mev-" + uuid.uuid5(uuid.NAMESPACE_URL, task_id).hex[:24]


def executor_ref(task_id: str) -> str:
    """任务上的执行器句柄：runner 用 run_id，供给器用沙箱 id。"""
    return task_id if _mode() == "runner" else _sandbox_id(task_id)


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


async def _execute_provisioner(
    client: httpx.AsyncClient, package: dict[str, Any], script: bytes, *, timeout_minutes: int
) -> dict[str, Any]:
    task_id = str(package["task_id"])
    workdir = f"{_WORKDIR}/{task_id}"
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


# ── MateVal 自有执行器（缺省路径） ─────────────────────────────────────────


def _runner_headers() -> dict[str, str]:
    s = get_settings()
    headers = {"Accept": "application/json"}
    if s.repro_runner_token:
        headers["X-Internal-Auth"] = s.repro_runner_token
    return headers


def runner_image(package: dict[str, Any]) -> str:
    """选复算镜像：快照声明的镜像名优先，否则用部署侧钉死的镜像。

    快照 `image_ref` 按契约为 digest（证据口径），digest 不能拿去做白名单匹配，
    因此以 `sha256:` 开头的值只作证据，实际镜像取 `MATEVAL_REPRO_RUNNER_IMAGE`。
    """
    declared = str((package.get("snapshot") or {}).get("image_ref") or "").strip()
    if declared and not declared.startswith("sha256:"):
        return declared
    return get_settings().repro_runner_image.strip()


async def _execute_runner(
    client: httpx.AsyncClient, package: dict[str, Any], script: bytes, *, timeout_minutes: int
) -> dict[str, Any]:
    s = get_settings()
    base = s.repro_runner_url.rstrip("/")
    image = runner_image(package)
    if not image:
        return {
            "success": False,
            "failure_reason": "未配置复算镜像（MATEVAL_REPRO_RUNNER_IMAGE 或快照 image_ref）",
            "failure_taxonomy": ["env_not_restorable"],
        }

    payload = {
        "run_id": str(package["task_id"]),
        "image": image,
        "script": script.decode("utf-8", errors="replace"),
        "package": package,
        "timeout_seconds": timeout_minutes * 60,
    }
    try:
        resp = await client.post(f"{base}/api/runs", json=payload, headers=_runner_headers())
    except httpx.HTTPError as exc:
        raise SandboxUnavailable(f"沙箱执行器不可达：{type(exc).__name__}: {exc}") from exc

    if resp.status_code >= 400:
        try:
            body = resp.json()
        except ValueError:
            body = {}
        message = str((body or {}).get("message") or resp.text[:200])
        result: dict[str, Any] = {"success": False, "failure_reason": f"沙箱执行器 {resp.status_code}：{message}"}
        if resp.status_code in (403, 422):
            # 镜像不在白名单 / 宿主缺镜像：环境无法还原，按"未评"归因，不判数据不合格。
            result["failure_taxonomy"] = ["env_not_restorable"]
        return result

    try:
        body = resp.json()
    except ValueError:
        return {"success": False, "failure_reason": "沙箱执行器返回非 JSON"}
    if not isinstance(body, dict):
        return {"success": False, "failure_reason": "沙箱执行器返回非对象"}

    status = str(body.get("status") or "")
    if status == "timeout":
        return {"success": False, "failure_taxonomy": ["timeout"]}
    if status != "succeeded":
        detail = str(body.get("result_error") or body.get("stderr") or "").strip()
        exit_code = body.get("exit_code")
        reason = f"沙箱执行失败（status={status or 'unknown'}, exit_code={exit_code}）"
        return {"success": False, "failure_reason": f"{reason}：{detail[:300]}" if detail else reason}

    result = body.get("result")
    if not isinstance(result, dict):
        return {"success": False, "failure_reason": "沙箱未产出合法 result.json"}
    # REP-01 声明-实际强校验：执行器回执带实际运行的镜像 digest 与环境指纹
    # （env_fingerprint = sha256(pip freeze --all)），透传给回传体。
    actual_image = str(body.get("image_digest") or body.get("image") or "").strip()
    if actual_image:
        result["actual_image_ref"] = actual_image
    actual_env = str(body.get("env_fingerprint") or "").strip()
    if actual_env:
        result["actual_env_fingerprint"] = actual_env
    return result


# ── 公共入口 ──────────────────────────────────────────────────────────────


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

    mode = _mode()
    if mode == "none":
        raise SandboxUnavailable("未配置沙箱控制面（MATEVAL_REPRO_RUNNER_URL / PROVISIONER_URL）")

    read_timeout = timeout_minutes * 60 + 120
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, read=read_timeout)) as client:
        if mode == "runner":
            return await _execute_runner(client, package, script, timeout_minutes=timeout_minutes)
        return await _execute_provisioner(client, package, script, timeout_minutes=timeout_minutes)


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
            row.executor_ref = executor_ref(task_id)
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
    return {"mode": "sandbox", "control_plane": _mode(), "executor_ref": executor_ref(task_id)}
