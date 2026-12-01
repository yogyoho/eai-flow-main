"""Docker Engine API 客户端（只走 unix socket，不依赖 docker CLI 与 SDK）。

为什么不用 `docker` 命令行：容器内的 CLI 版本与宿主 daemon 版本会漂，错误只能靠解析
stderr；直接说 HTTP 能拿到结构化的 404/409，也避免把宿主 shell 拉进执行路径。

只实现执行器需要的六个动作：create / put-archive / start / wait / logs / remove，
外加镜像摘要查询。**没有** exec / attach / 任意文件读写入口——调用方无法借它拿
到远程 shell。
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

DEFAULT_SOCKET = "/var/run/docker.sock"


class DockerAPIError(RuntimeError):
    """Docker daemon 返回错误或不可达。"""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _demux(data: bytes) -> tuple[str, str]:
    """拆 Docker 的多路复用日志流（8 字节帧头：stream,0,0,0,size）。

    非复用流（Tty=true 或极老的 daemon）没有帧头，整体按 stdout 返回。
    """
    stdout = bytearray()
    stderr = bytearray()
    index = 0
    framed = False
    while index + 8 <= len(data):
        stream = data[index]
        size = int.from_bytes(data[index + 4 : index + 8], "big")
        if stream not in (0, 1, 2) or index + 8 + size > len(data):
            break
        framed = True
        chunk = data[index + 8 : index + 8 + size]
        index += 8 + size
        if stream == 2:
            stderr += chunk
        else:
            stdout += chunk
    if not framed:
        return data.decode("utf-8", "replace"), ""
    return stdout.decode("utf-8", "replace"), stderr.decode("utf-8", "replace")


class DockerAPI:
    """最小 Docker Engine API 客户端。

    `transport` 只用于测试（httpx.MockTransport）；生产走 unix socket。
    """

    def __init__(
        self,
        socket_path: str = DEFAULT_SOCKET,
        *,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._socket_path = socket_path
        self._timeout = timeout
        self._transport = transport

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        if self._transport is not None:
            return httpx.AsyncClient(
                transport=self._transport,
                base_url="http://docker",
                timeout=timeout or self._timeout,
            )
        return httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds=self._socket_path),
            base_url="http://docker",
            timeout=timeout or self._timeout,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        content: bytes | None = None,
        timeout: float | None = None,
    ) -> httpx.Response:
        async with self._client(timeout) as client:
            try:
                resp = await client.request(method, path, params=params, json=json, content=content)
            except httpx.HTTPError as exc:
                raise DockerAPIError(f"Docker daemon 不可达：{type(exc).__name__}: {exc}") from exc
        if resp.status_code >= 400:
            raise DockerAPIError(
                f"Docker {method} {path} 返回 {resp.status_code}：{resp.text[:200]}",
                status_code=resp.status_code,
            )
        return resp

    async def ping(self) -> bool:
        try:
            await self._request("GET", "/_ping", timeout=5.0)
        except DockerAPIError:
            return False
        return True

    async def image_digest(self, image: str) -> str | None:
        """镜像的 config digest（sha256:…）；镜像不存在返回 None（不隐式拉取）。"""
        try:
            resp = await self._request("GET", f"/images/{image}/json")
        except DockerAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        body = resp.json() or {}
        return str(body.get("Id") or "") or None

    async def create_container(self, spec: dict[str, Any], *, name: str) -> str:
        resp = await self._request("POST", "/containers/create", params={"name": name}, json=spec)
        container_id = str((resp.json() or {}).get("Id") or "")
        if not container_id:
            raise DockerAPIError("Docker 建容器返回缺少 Id")
        return container_id

    async def put_archive(self, container_id: str, path: str, data: bytes) -> None:
        await self._request(
            "PUT",
            f"/containers/{container_id}/archive",
            params={"path": path},
            content=data,
        )

    async def get_archive(self, container_id: str, path: str) -> bytes | None:
        try:
            resp = await self._request("GET", f"/containers/{container_id}/archive", params={"path": path})
        except DockerAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return resp.content

    async def start(self, container_id: str) -> None:
        await self._request("POST", f"/containers/{container_id}/start")

    async def wait(self, container_id: str, *, timeout: float) -> int:
        """等容器退出并返回退出码；超时抛 asyncio.TimeoutError（调用方负责 kill）。"""
        async with self._client(timeout=timeout + 30) as client:
            try:
                resp = await asyncio.wait_for(
                    client.post(f"/containers/{container_id}/wait", params={"condition": "not-running"}),
                    timeout=timeout,
                )
            except httpx.HTTPError as exc:
                raise DockerAPIError(f"等待容器退出失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code >= 400:
            raise DockerAPIError(
                f"Docker 等待容器返回 {resp.status_code}：{resp.text[:200]}", status_code=resp.status_code
            )
        body = resp.json() or {}
        return int(body.get("StatusCode") or 0)

    async def kill(self, container_id: str) -> None:
        try:
            await self._request("POST", f"/containers/{container_id}/kill", params={"signal": "SIGKILL"}, timeout=15)
        except DockerAPIError as exc:  # 容器已退出时 Docker 返回 409，按已死处理
            if exc.status_code not in (404, 409):
                raise

    async def logs(self, container_id: str) -> tuple[str, str]:
        try:
            resp = await self._request(
                "GET",
                f"/containers/{container_id}/logs",
                params={"stdout": "1", "stderr": "1", "timestamps": "0"},
                timeout=30,
            )
        except DockerAPIError as exc:
            if exc.status_code == 404:
                return "", ""
            raise
        return _demux(resp.content)

    async def remove(self, container_id: str, *, force: bool = True) -> None:
        try:
            await self._request(
                "DELETE",
                f"/containers/{container_id}",
                params={"force": "1" if force else "0", "v": "1"},
                timeout=60,
            )
        except DockerAPIError as exc:
            if exc.status_code != 404:
                raise
