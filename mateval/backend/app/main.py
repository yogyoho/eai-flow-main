"""MatEval 后端应用装配。

- 统一信封与错误处理（app/common）；
- 路由：自动发现 app/modules/<模块>/routers.py 中的 `router`（APIRouter）；
- /health 免鉴权，带数据库探针；
- CORS：本地开发跨端口调试（生产经 nginx 同源，无需 CORS）。
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import pkgutil
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.common.context import set_trace_id
from app.common.errors import BizError, biz_error_handler, unhandled_error_handler
from app.config import get_settings

logger = logging.getLogger("mateval")
logging.basicConfig(level=get_settings().log_level)

_MODULES_PACKAGE = "app.modules"


def _discover_routers() -> list[object]:
    """自动挂载各模块的 router：新增模块不需要改 main.py。导入失败记录并跳过（不静默）。"""

    routers: list[object] = []
    try:
        package = importlib.import_module(_MODULES_PACKAGE)
    except ModuleNotFoundError:
        return routers
    seen: set[str] = set()
    for info in pkgutil.iter_modules(package.__path__):
        if info.name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"{_MODULES_PACKAGE}.{info.name}.routers")
            router = getattr(mod, "router", None)
            if router is not None and getattr(router, "prefix", "") not in seen:
                seen.add(getattr(router, "prefix", ""))
                routers.append(router)
        except Exception as exc:  # noqa: BLE001
            logger.error("模块 %s 的 routers 导入失败（已跳过）：%s: %s", info.name, type(exc).__name__, exc)
    return routers


async def _probe_database() -> bool:
    from sqlalchemy import text

    from app.db.engine import new_session

    try:
        session = new_session()
        try:
            await session.execute(text("SELECT 1"))
        finally:
            await session.close()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("数据库探针失败：%s: %s", type(exc).__name__, exc)
        return False


@asynccontextmanager
async def lifespan(application: FastAPI):
    s = get_settings()
    if s.auto_create_schema:
        try:
            import app.models  # noqa: F401  注册全部模型
            from app.db.base import Base
            from app.db.engine import dispose_engine, get_engine

            engine = get_engine()
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            logger.info("auto_create_schema：缺失表已创建（仅开发 / 测试；生产走 alembic）")
        except Exception as exc:  # noqa: BLE001
            logger.warning("auto_create_schema 失败（服务继续启动）：%s: %s", type(exc).__name__, exc)
    # 种子独立于建表开关：生产走 alembic 建表后同样需要幂等种子（算子 / 指标卡 / 配置集 / 字典）
    try:
        from app.bootstrap import seed_if_empty

        await seed_if_empty()
    except Exception as exc:  # noqa: BLE001
        logger.warning("种子落库失败（服务继续启动）：%s: %s", type(exc).__name__, exc)
    # 进程内驱动器的任务随进程消亡：启动时恢复 waiting_review 任务的复核轮询
    try:
        from app.modules.engine import pipeline

        await pipeline.recover_waiting_review()
    except Exception as exc:  # noqa: BLE001
        logger.warning("waiting_review 恢复失败（服务继续启动）：%s: %s", type(exc).__name__, exc)
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title=s.app_name,
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/v1/docs" if s.docs_enabled else None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json" if s.docs_enabled else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:2026", "http://localhost:3040"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def trace_middleware(request: Request, call_next):
        set_trace_id(request.headers.get("x-request-id") or "")
        response = await call_next(request)
        response.headers["X-Trace-Id"] = request.state.trace_id if hasattr(request.state, "trace_id") else ""
        return response

    app.add_exception_handler(BizError, biz_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)

    @app.get("/health")
    async def health():
        db_ok = await _probe_database()
        return JSONResponse(content={"status": "ok", "service": "mateval-backend", "database": db_ok})

    @app.get("/api/v1/health")
    async def health_v1():
        return await health()

    @app.get("/api/v1/ping")
    async def ping():
        return JSONResponse(content={"pong": True})

    # 占位：避免 500 —— 未实现路由统一 404 由框架返回
    @app.exception_handler(404)
    async def not_found_handler(_: Request, exc):  # noqa: ANN001
        detail = getattr(exc, "detail", None) or "资源不存在"
        return JSONResponse(
            status_code=404, content={"code": "MEV-COM-40401", "message": str(detail), "trace_id": "", "ts": ""}
        )

    for router in _discover_routers():
        app.include_router(router)

    _ = asyncio, JSONResponse, biz_error_handler, unhandled_error_handler
    return app


app = create_app()
