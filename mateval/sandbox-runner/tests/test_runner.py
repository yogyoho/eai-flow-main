"""执行器编排口径：容器边界、超时、结果回传与幂等。

这些用例都不碰真 Docker：`execute()` 收的是 DockerAPI 的替身，所以跑得快，
也就能把「脚本跑飞/不产出 result/退出码非零」这些分支都覆盖住。
"""

from __future__ import annotations

import json

import pytest

from app.archive import tar_first_member, tar_with_files
from app.config import Settings
from app.docker_api import _demux
from app.runner import ImageMissing, ImageNotAllowed, RunRegistry, build_container_spec, container_name, execute
from app.schemas import RunLimits, RunRequest

IMAGE = "mateval-repro-python:3.12.7-r1"


def _settings(**overrides) -> Settings:
    base = {
        "internal_token": "t",
        "allowed_images": IMAGE,
        "docker_socket": "/nonexistent/docker.sock",
        "work_dir": "/work",
    }
    base.update(overrides)
    return Settings(**base)


class FakeDocker:
    """记录调用顺序的 DockerAPI 替身。

    `probe_exit` 控制环境探针容器的退出码（None 表示探针容器 wait 抛错）；
    主运行与探针共用同一 wait/logs 序列（探针只在主运行 succeeded 后发起）。
    """

    def __init__(
        self,
        *,
        result: dict | None = None,
        exit_code: int = 0,
        timeout: bool = False,
        logs=("out", "err"),
        probe_exit: int | None = 0,
        probe_logs: str = "package-a==1.0\npackage-b==2.0",
    ):
        self.result = result
        self.exit_code = exit_code
        self.timeout = timeout
        self.stdout, self.stderr = logs
        self.probe_exit = probe_exit
        self.probe_logs = probe_logs
        self.calls: list[str] = []
        self.created_specs: list[dict] = []
        self.put_files: list[str] = []
        self.removed: list[str] = []
        self._wait_calls = 0

    async def image_digest(self, image: str) -> str | None:
        self.calls.append("image_digest")
        return "sha256:" + "a" * 64

    async def create_container(self, spec, *, name):
        self.calls.append("create")
        self.created_specs.append(spec)
        return f"cid-{len(self.created_specs)}"

    async def put_archive(self, container_id, path, data):
        self.calls.append("put_archive")
        import io
        import tarfile

        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            self.put_files = archive.getnames()

    async def start(self, container_id):
        self.calls.append("start")

    async def wait(self, container_id, *, timeout):
        self.calls.append("wait")
        self._wait_calls += 1
        if self.timeout and "kill" not in self.calls:
            raise TimeoutError
        if self._wait_calls > 1:
            if self.probe_exit is None:
                raise TimeoutError
            return self.probe_exit
        return 137 if self.timeout else self.exit_code

    async def kill(self, container_id):
        self.calls.append("kill")

    async def logs(self, container_id):
        self.calls.append("logs")
        if self._wait_calls > 1:
            return self.probe_logs, ""
        return self.stdout, self.stderr

    async def get_archive(self, container_id, path):
        self.calls.append("get_archive")
        if self.result is None:
            return None
        return tar_with_files({"result.json": json.dumps(self.result).encode()})

    async def remove(self, container_id, *, force=True):
        self.calls.append("remove")
        self.removed.append(container_id)


def _request(**overrides) -> RunRequest:
    payload = {
        "run_id": "task-1",
        "image": IMAGE,
        "script": "print('hi')",
        "package": {"task_id": "task-1"},
        "timeout_seconds": 60,
    }
    payload.update(overrides)
    return RunRequest(**payload)


# ── 容器边界 ───────────────────────────────────────────────────────────────


def test_container_spec_locks_down_network_and_privileges():
    spec = build_container_spec(_request(), _settings())

    host = spec["HostConfig"]
    assert host["NetworkMode"] == "none"
    assert host["CapDrop"] == ["ALL"]
    assert "no-new-privileges:true" in host["SecurityOpt"]
    assert host["Privileged"] is False
    assert spec["NetworkDisabled"] is True
    assert spec["User"] == "65534:65534"


def test_container_spec_applies_resource_limits():
    spec = build_container_spec(
        _request(limits=RunLimits(memory_mb=512, cpus=0.5, pids_limit=64)),
        _settings(),
    )

    host = spec["HostConfig"]
    assert host["Memory"] == 512 * 1024 * 1024
    assert host["NanoCpus"] == 500_000_000
    assert host["PidsLimit"] == 64


def test_container_spec_falls_back_to_defaults():
    spec = build_container_spec(_request(), _settings(default_memory_mb=1024, default_cpus=1.5, default_pids_limit=128))

    host = spec["HostConfig"]
    assert host["Memory"] == 1024 * 1024 * 1024
    assert host["NanoCpus"] == 1_500_000_000
    assert host["PidsLimit"] == 128


def test_container_name_is_deterministic_and_dns_safe():
    name = container_name("mev.reprotask.0f0f")
    assert name == container_name("mev.reprotask.0f0f")
    assert name.startswith("mev-run-")
    assert len(name) <= 63
    assert name.replace("-", "").isalnum()


# ── 执行与回传 ─────────────────────────────────────────────────────────────


async def test_execute_returns_result_and_cleans_up():
    docker = FakeDocker(
        result={"success": True, "deviations": [{"metric": "yield", "reported": 1.0, "reproduced": 0.99}]}
    )

    outcome = await execute(_request(), docker=docker, settings=_settings())

    assert outcome["status"] == "succeeded"
    assert outcome["result"]["deviations"][0]["metric"] == "yield"
    assert outcome["image_digest"].startswith("sha256:")
    assert docker.put_files == ["run.py", "task.json"]
    assert docker.calls[-1] == "remove"
    assert docker.removed == ["cid-1", "cid-2"], "主运行容器与环境探针容器都要回收"
    assert outcome["env_fingerprint"].startswith("sha256:"), "主运行成功后回传 pip freeze 指纹"


async def test_execute_env_probe_failure_is_best_effort():
    """探针失败不阻断回传，env_fingerprint 如实为 None。"""
    docker = FakeDocker(result={"success": True, "deviations": []}, probe_exit=1)

    outcome = await execute(_request(), docker=docker, settings=_settings())

    assert outcome["status"] == "succeeded"
    assert outcome["env_fingerprint"] is None


async def test_execute_skips_env_probe_on_timeout():
    docker = FakeDocker(timeout=True)

    outcome = await execute(_request(timeout_seconds=5), docker=docker, settings=_settings())

    assert outcome["status"] == "timeout"
    assert outcome["env_fingerprint"] is None
    assert docker.calls.count("create") == 1, "超时不做环境探针"


def test_probe_spec_locks_down_like_main_run():
    from app.runner import build_probe_spec

    spec = build_probe_spec(IMAGE, _settings())

    host = spec["HostConfig"]
    assert host["NetworkMode"] == "none"
    assert host["CapDrop"] == ["ALL"]
    assert spec["User"] == "65534:65534"
    assert spec["Labels"] == {"meval.sandbox": "env-probe"}
    assert spec["Cmd"] == ["python3", "-m", "pip", "freeze", "--all"]


async def test_execute_reports_timeout_without_pretending_it_ran():
    docker = FakeDocker(timeout=True)

    outcome = await execute(_request(timeout_seconds=5), docker=docker, settings=_settings())

    assert outcome["status"] == "timeout"
    assert outcome["timed_out"] is True
    assert "kill" in docker.calls
    assert docker.calls[-1] == "remove"


async def test_execute_reports_nonzero_exit():
    docker = FakeDocker(result=None, exit_code=2, logs=("", "Traceback: boom"))

    outcome = await execute(_request(), docker=docker, settings=_settings())

    assert outcome["status"] == "failed"
    assert outcome["exit_code"] == 2
    assert "boom" in outcome["stderr"]
    assert docker.calls[-1] == "remove"


async def test_execute_missing_result_file_is_failure():
    docker = FakeDocker(result=None, exit_code=0)

    outcome = await execute(_request(), docker=docker, settings=_settings())

    assert outcome["status"] == "failed"
    assert outcome["result"] is None
    assert "result.json" in (outcome["result_error"] or "")


async def test_execute_timeout_is_capped_by_settings():
    docker = FakeDocker(result={"success": True})

    outcome = await execute(_request(timeout_seconds=99999), docker=docker, settings=_settings(max_timeout_seconds=120))

    assert outcome["timeout_seconds"] == 120


async def test_execute_truncates_huge_output():
    docker = FakeDocker(result={"success": True}, logs=("x" * 5000, ""))

    outcome = await execute(_request(), docker=docker, settings=_settings(max_output_chars=100))

    assert len(outcome["stdout"]) < 5000
    assert "截断" in outcome["stdout"]


# ── 白名单边界 ─────────────────────────────────────────────────────────────


async def test_empty_allowlist_rejects_everything():
    with pytest.raises(ImageNotAllowed):
        await execute(_request(), docker=FakeDocker(), settings=_settings(allowed_images=""))


async def test_image_outside_allowlist_is_rejected():
    with pytest.raises(ImageNotAllowed):
        await execute(_request(image="evil:latest"), docker=FakeDocker(), settings=_settings())


async def test_missing_image_is_rejected_without_pull():
    class NoImage(FakeDocker):
        async def image_digest(self, image):
            return None

    with pytest.raises(ImageMissing):
        await execute(_request(), docker=NoImage(), settings=_settings())


# ── 归档与日志解码 ─────────────────────────────────────────────────────────


def test_tar_round_trip():
    data = tar_with_files({"run.py": b"print(1)", "task.json": b'{"a":1}'})

    assert tar_first_member(data) in (b"print(1)", b'{"a":1}')


def test_demux_splits_stdout_and_stderr():
    payload = b"hello\n"
    err = b"bad\n"
    frame = b"\x01\x00\x00\x00" + len(payload).to_bytes(4, "big") + payload
    frame += b"\x02\x00\x00\x00" + len(err).to_bytes(4, "big") + err

    stdout, stderr = _demux(frame)

    assert stdout == "hello\n"
    assert stderr == "bad\n"


def test_demux_without_framing_treats_as_stdout():
    stdout, stderr = _demux(b"plain text")

    assert stdout == "plain text"
    assert stderr == ""


# ── 幂等 ──────────────────────────────────────────────────────────────────


async def test_registry_replays_first_result():
    registry = RunRegistry()

    await registry.put("r1", {"status": "succeeded"})

    assert await registry.get("r1") == {"status": "succeeded"}
    assert await registry.get("missing") is None


async def test_registry_evicts_oldest():
    registry = RunRegistry(max_entries=2)
    for run_id in ("a", "b", "c"):
        await registry.put(run_id, {"status": "succeeded"})

    assert await registry.get("a") is None
    assert await registry.get("c") is not None


# ── 健康检查 ──────────────────────────────────────────────────────────────


def _healthz(monkeypatch, *, digest):
    from fastapi.testclient import TestClient

    from app import main

    settings = Settings(
        internal_token="t",
        allowed_images=IMAGE,
        docker_socket="/nonexistent/docker.sock",
        work_dir="/work",
    )
    monkeypatch.setattr(main, "get_settings", lambda: settings)

    class FakeDocker:
        def __init__(self, socket_path):
            self.socket_path = socket_path

        async def ping(self):
            return True

        async def image_digest(self, image):
            return digest

    monkeypatch.setattr(main, "DockerAPI", FakeDocker)
    return TestClient(main.app).get("/healthz")


def test_healthz_ready_when_image_present(monkeypatch):
    resp = _healthz(monkeypatch, digest="sha256:" + "a" * 64)

    assert resp.status_code == 200
    assert resp.json()["missing_images"] == []


def test_healthz_is_degraded_when_image_missing(monkeypatch):
    # 执行器不隐式拉取镜像：宿主缺镜像时提前标 unhealthy，别等第一次任务才失败。
    resp = _healthz(monkeypatch, digest=None)

    assert resp.status_code == 503
    assert resp.json()["status"] == "degraded"
    assert resp.json()["missing_images"] == [IMAGE]
