"""错误码、业务异常与统一错误信封。

错误码格式 `MEV-<模块>-<HTTP三位><两位序号>`（详细设计附录 A）。
所有错误响应体：{"code", "message", "details", "trace_id", "ts"}，HTTP 状态码并用。
业务错误（BizError）不重试；依赖类错误（503/502）可重试。
"""

from __future__ import annotations

from datetime import UTC
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

MODULE_COM = "COM"
MODULE_DAT = "DAT"
MODULE_TRC = "TRC"
MODULE_EVL = "EVL"
MODULE_GEN = "GEN"
MODULE_REL = "REL"
MODULE_REP = "REP"
MODULE_AIU = "AIU"
MODULE_VAL = "VAL"
MODULE_OPS = "OPS"
MODULE_DOC = "DOC"


def err(module: str, status: int, seq: int) -> str:
    return f"MEV-{module}-{status:03d}{seq:02d}"


class BizError(HTTPException):
    """业务错误：带错误码，不重试。details 为字段级明细。"""

    def __init__(self, code: str, message: str, status_code: int = 422, details: list[dict[str, Any]] | None = None):
        super().__init__(status_code=status_code, detail=message)
        self.code = code
        self.message = message
        self.details = details or []


def biz(module: str, status: int, seq: int, message: str, details: list[dict[str, Any]] | None = None) -> BizError:
    return BizError(err(module, status, seq), message, status, details)


def not_found(module: str, what: str) -> BizError:
    return biz(module, 404, 1, f"{what} 不存在")


def forbidden(module: str, permission: str) -> BizError:
    return biz(module, 403, 1, f"权限不足：需要 {permission}")


async def biz_error_handler(_: Request, exc: BizError) -> JSONResponse:
    from app.common.context import current_trace_id

    return JSONResponse(
        status_code=exc.status_code,
        content={
            "code": exc.code,
            "message": exc.message,
            "details": exc.details,
            "trace_id": current_trace_id(),
            "ts": _utcnow_iso(),
        },
    )


async def unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    from app.common.context import current_trace_id

    return JSONResponse(
        status_code=500,
        content={
            "code": err("COM", 500, 1),
            "message": "内部错误",
            "details": [],
            "trace_id": current_trace_id(),
            "ts": _utcnow_iso(),
        },
    )


def _utcnow_iso() -> str:
    from datetime import datetime

    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
