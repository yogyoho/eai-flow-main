"""一次 run 的编排：建容器 → 注入脚本与任务包 → 启动 → 等退出 → 取回结果 → 删容器。

边界口径（写进镜像与 HostConfig，不靠脚本自觉）：
- `NetworkMode=none`：复现不许联网，避免"结果取决于当天能不能下载依赖"；
- `CapDrop=ALL` + `no-new-privileges` + 非 root（65534）：容器内拿不到额外权限；
- 内存 / CPU / pids 上限：脚本跑飞不拖垮宿主；
- 超时 SIGKILL 后按 `timeout` 回传，不伪装成"数据不合格"。

镜像白名单在这里校验（执行器是唯一持有 docker socket 的进程），空白名单 = 谁都不许跑。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import OrderedDict
from typing import Any

from app.archive import tar_first_member, tar_with_files
from app.config import Settings, get_settings
from app.docker_api import DockerAPI, DockerAPIError
from app.schemas import RunRequest

logger = logging.getLogger("mateval.sandbox")

SANDBOX_USER = "65534:65534"


class ImageNotAllowed(RuntimeError):
    """镜像不在白名单（或白名单为空）。"""


class ImageMissing(RuntimeError):
    """宿主上没有该镜像。执行器不隐式拉取：内网部署要求镜像由部署侧预置。"""


def container_name(run_id: str) -> str:
    digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:20]
    return f"mev-run-{digest}"


def _truncate(text: str, limit: int) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    head = text[: int(limit * 0.6)]
    tail = text[-int(limit * 0.4) :]
    return f"{head}\n…（截断 {len(text) - limit} 字符）…\n{tail}"


def _host_config(settings: Settings, *, memory_mb: int, cpus: float, pids: int) -> dict[str, Any]:
    """主运行与环境探针共用的容器边界（无网络、降权、资源限额）。"""
    return {
        "NetworkMode": settings.network_mode,
        "CapDrop": ["ALL"],
        "SecurityOpt": ["no-new-privileges:true"],
        "Memory": int(memory_mb) * 1024 * 1024,
        "NanoCpus": int(float(cpus) * 1_000_000_000),
        "PidsLimit": int(pids),
        "Privileged": False,
        "AutoRemove": False,
        "Init": True,
    }


def _base_spec(image: str, cmd: list[str], settings: Settings, *, label: str) -> dict[str, Any]:
    return {
        "Image": image,
        "Cmd": cmd,
        "WorkingDir": settings.work_dir,
        "User": SANDBOX_USER,
        "Env": [
            "PYTHONUNBUFFERED=1",
            "PYTHONDONTWRITEBYTECODE=1",
            "PYTHONIOENCODING=utf-8",
            f"HOME={settings.work_dir}",
            "TMPDIR=/tmp",
        ],
        "AttachStdout": True,
        "AttachStderr": True,
        "Tty": False,
        "NetworkDisabled": settings.network_mode == "none",
        "StopSignal": "SIGKILL",
        "Labels": {"meval.sandbox": label},
        "HostConfig": _host_config(
            settings,
            memory_mb=settings.default_memory_mb,
            cpus=settings.default_cpus,
            pids=settings.default_pids_limit,
        ),
    }


def build_container_spec(request: RunRequest, settings: Settings) -> dict[str, Any]:
    limits = request.limits
    memory_mb = limits.memory_mb if limits and limits.memory_mb else settings.default_memory_mb
    cpus = limits.cpus if limits and limits.cpus else settings.default_cpus
    pids = limits.pids_limit if limits and limits.pids_limit else settings.default_pids_limit
    work = settings.work_dir
    spec = _base_spec(request.image, ["python3", "run.py"], settings, label="run")
    spec["Env"] += [
        f"MATEVAL_TASK_JSON={work}/task.json",
        f"MATEVAL_RUN_ID={request.run_id}",
    ]
    spec["HostConfig"] = _host_config(settings, memory_mb=memory_mb, cpus=cpus, pids=pids)
    return spec


ENV_FINGERPRINT_TIMEOUT_SECONDS = 60.0


def build_probe_spec(image: str, settings: Settings) -> dict[str, Any]:
    """环境探针容器：同一镜像跑 `pip freeze --all`，输出经 sha256 即实际环境指纹。

    与主运行同边界（NetworkMode=none、非 root、CapDrop=ALL），只是不注入脚本。
    """
    return _base_spec(image, ["python3", "-m", "pip", "freeze", "--all"], settings, label="env-probe")


async def env_fingerprint(
    docker: DockerAPI, image: str, settings: Settings, *, run_id: str
) -> str | None:
    """sha256(pip freeze --all)；best-effort：任何失败/超时返回 None（如实缺省，不编指纹）。"""
    spec = build_probe_spec(image, settings)
    try:
        container_id = await docker.create_container(spec, name=container_name(f"{run_id}:env-probe"))
    except DockerAPIError:
        return None
    try:
        await docker.start(container_id)
        try:
            exit_code = await docker.wait(container_id, timeout=ENV_FINGERPRINT_TIMEOUT_SECONDS)
        except (TimeoutError, DockerAPIError):
            await docker.kill(container_id)
            return None
        stdout, _stderr = await docker.logs(container_id)
        if exit_code not in (0, None) or not stdout.strip():
            return None
        return "sha256:" + hashlib.sha256(stdout.encode("utf-8")).hexdigest()
    except DockerAPIError:
        return None
    finally:
        try:
            await docker.remove(container_id)
        except DockerAPIError as exc:  # 回收失败不影响结论，但要留痕
            logger.warning("回收环境探针容器失败（%s）：%s", container_id, exc)


async def _read_result(docker: DockerAPI, container_id: str, settings: Settings) -> tuple[Any, str | None]:
    """取 /work/result.json；返回 (对象, 错误说明)。"""
    raw = await docker.get_archive(container_id, f"{settings.work_dir}/result.json")
    if raw is None:
        return None, "沙箱未产出 result.json"
    content = tar_first_member(raw)
    if content is None:
        return None, "result.json 不是普通文件"
    if len(content) > settings.max_result_bytes:
        return None, f"result.json 超过 {settings.max_result_bytes} 字节"
    try:
        parsed = json.loads(content.decode("utf-8", "replace"))
    except ValueError:
        return None, "沙箱未产出合法 result.json"
    if not isinstance(parsed, dict):
        return None, "result.json 不是对象"
    return parsed, None


async def execute(
    request: RunRequest,
    *,
    docker: DockerAPI | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """跑一次复现；返回结构化结果（不抛业务异常，失败也回传原因）。"""
    settings = settings or get_settings()
    docker = docker or DockerAPI(settings.docker_socket)

    allowlist = settings.image_allowlist()
    if not allowlist:
        raise ImageNotAllowed("未配置镜像白名单（MATEVAL_SANDBOX_ALLOWED_IMAGES），拒绝执行")
    if request.image not in allowlist:
        raise ImageNotAllowed(f"镜像 {request.image} 不在白名单内")

    script_bytes = request.script.encode("utf-8")
    if len(script_bytes) > settings.max_script_bytes:
        raise ValueError(f"脚本超过 {settings.max_script_bytes} 字节")

    digest = await docker.image_digest(request.image)
    if digest is None:
        raise ImageMissing(f"宿主上没有镜像 {request.image}，请先预置（执行器不隐式拉取）")

    timeout_seconds = min(int(request.timeout_seconds), int(settings.max_timeout_seconds))
    spec = build_container_spec(request, settings)
    package_bytes = json.dumps(request.package, ensure_ascii=False, default=str).encode("utf-8")

    started = time.monotonic()
    container_id = await docker.create_container(spec, name=container_name(request.run_id))
    timed_out = False
    exit_code = 0
    try:
        await docker.put_archive(
            container_id,
            settings.work_dir,
            tar_with_files({"run.py": script_bytes, "task.json": package_bytes}),
        )
        await docker.start(container_id)
        try:
            exit_code = await docker.wait(container_id, timeout=timeout_seconds)
        except TimeoutError:
            timed_out = True
            await docker.kill(container_id)
            try:
                exit_code = await docker.wait(container_id, timeout=30)
            except (TimeoutError, DockerAPIError):
                exit_code = 137
        stdout, stderr = await docker.logs(container_id)
        result, result_error = await _read_result(docker, container_id, settings)
    finally:
        try:
            await docker.remove(container_id)
        except DockerAPIError as exc:  # 回收失败不影响结论，但要留痕
            logger.warning("回收容器失败（%s）：%s", container_id, exc)

    if timed_out:
        status = "timeout"
    elif exit_code not in (0, None) or result is None:
        status = "failed"
    else:
        status = "succeeded"

    env_fp = None
    if status == "succeeded":
        # REP-01 强校验：主运行成功才做环境探针（失败/超时的环境与"复现成功"无关），
        # best-effort——探针失败如实缺省，不阻断回传。
        env_fp = await env_fingerprint(docker, request.image, settings, run_id=request.run_id)

    return {
        "run_id": request.run_id,
        "status": status,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "result": result,
        "result_error": result_error,
        "stdout": _truncate(stdout, settings.max_output_chars),
        "stderr": _truncate(stderr, settings.max_output_chars),
        "image": request.image,
        "image_digest": digest,
        "env_fingerprint": env_fp,
        "timeout_seconds": timeout_seconds,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }


class RunRegistry:
    """按 run_id 记住首次结果：重试/超时重投不会跑第二遍。"""

    def __init__(self, max_entries: int = 512) -> None:
        self._entries: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._max = max_entries
        self._lock = asyncio.Lock()

    async def get(self, run_id: str) -> dict[str, Any] | None:
        async with self._lock:
            entry = self._entries.get(run_id)
            if entry is not None:
                self._entries.move_to_end(run_id)
            return entry

    async def put(self, run_id: str, value: dict[str, Any]) -> None:
        async with self._lock:
            self._entries[run_id] = value
            self._entries.move_to_end(run_id)
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)
