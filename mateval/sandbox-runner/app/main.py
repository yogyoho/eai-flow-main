"""MatEval 复现执行器 HTTP 面。

只暴露三个端点：健康检查、发起一次 run、按 run_id 取回结果。没有通用 exec /
文件读写端点，所以这个服务即使被打穿也拿不到"在宿主上执行任意命令"的能力，
它只会按白名单镜像建一个一次性容器跑一个固定脚本。
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.docker_api import DockerAPI, DockerAPIError
from app.runner import ImageMissing, ImageNotAllowed, RunRegistry, execute
from app.schemas import RunRequest

logging.basicConfig(level=get_settings().log_level)
logger = logging.getLogger("mateval.sandbox")

app = FastAPI(title="MatEval 复现执行器", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)
registry = RunRegistry()
_semaphore = asyncio.Semaphore(get_settings().max_concurrency)


def _error(status: int, code: str, message: str, details: list[dict] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "details": details or []},
    )


async def require_internal(x_internal_auth: str | None = Header(default=None)) -> None:
    settings = get_settings()
    if not settings.internal_token:
        if settings.allow_unauth:
            return
        raise HTTPException(status_code=503, detail="执行器未配置 MATEVAL_SANDBOX_INTERNAL_TOKEN（fail-closed）")
    if x_internal_auth != settings.internal_token:
        raise HTTPException(status_code=401, detail="内部令牌不匹配")


@app.get("/healthz")
async def healthz() -> JSONResponse:
    settings = get_settings()
    docker = DockerAPI(settings.docker_socket)
    docker_ok = await docker.ping()
    allowlist = settings.image_allowlist()
    missing = [image for image in allowlist if docker_ok and await docker.image_digest(image) is None]
    # 空白名单或镜像缺失都算没准备好：宁可让编排标 unhealthy，也不要等第一次复现任务
    # 才发现宿主上没有镜像（执行器不隐式拉取）。
    ready = docker_ok and bool(allowlist) and not missing
    payload = {
        "status": "ok" if ready else "degraded",
        "docker": docker_ok,
        "allowed_images": allowlist,
        "missing_images": missing,
        "network_mode": settings.network_mode,
    }
    return JSONResponse(status_code=200 if ready else 503, content=payload)


@app.post("/api/runs", dependencies=[Depends(require_internal)])
async def create_run(body: RunRequest) -> JSONResponse:
    cached = await registry.get(body.run_id)
    if cached is not None:
        return JSONResponse(content={**cached, "idempotent_replay": True})

    settings = get_settings()
    try:
        try:
            await asyncio.wait_for(_semaphore.acquire(), timeout=settings.queue_timeout_seconds)
        except TimeoutError:
            return _error(429, "MEV-SBX-42901", "执行器并发已满，请稍后重试")
        try:
            result = await execute(body, settings=settings)
        finally:
            _semaphore.release()
    except ImageNotAllowed as exc:
        return _error(403, "MEV-SBX-40301", str(exc), [{"field": "image", "value": body.image}])
    except ImageMissing as exc:
        return _error(422, "MEV-SBX-42202", str(exc), [{"field": "image", "value": body.image}])
    except ValueError as exc:
        return _error(422, "MEV-SBX-42203", str(exc))
    except DockerAPIError as exc:
        logger.warning("Docker 调用失败：%s", exc)
        return _error(502, "MEV-SBX-50201", f"沙箱宿主调用失败：{exc}")

    await registry.put(body.run_id, result)
    return JSONResponse(content=result)


@app.get("/api/runs/{run_id}", dependencies=[Depends(require_internal)])
async def get_run(run_id: str) -> JSONResponse:
    cached = await registry.get(run_id)
    if cached is None:
        return _error(404, "MEV-SBX-40401", f"没有 run {run_id} 的记录（执行器只保留最近的结果）")
    return JSONResponse(content=cached)
