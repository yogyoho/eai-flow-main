"""统一响应信封与分页（详细设计 §7.1）。

成功：{"code":"OK","message":...,"data":...,"trace_id":...,"ts":...}
分页：data = {"items":[...],"page","page_size","total"}
"""

from __future__ import annotations

from datetime import UTC
from typing import Any

from fastapi import Response


def _ts() -> str:
    from datetime import datetime

    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _trace_id() -> str:
    from app.common.context import current_trace_id

    return current_trace_id()


def ok(data: Any = None, message: str = "成功", status_code: int = 200) -> Response:
    import json

    return Response(
        content=json.dumps(
            {"code": "OK", "message": message, "data": data, "trace_id": _trace_id(), "ts": _ts()},
            ensure_ascii=False,
            default=str,
        ),
        status_code=status_code,
        media_type="application/json; charset=utf-8",
    )


def created(data: Any = None, message: str = "已创建") -> Response:
    return ok(data, message, 201)


def accepted(task_id: str, status: str, status_url: str, extra: dict[str, Any] | None = None) -> Response:
    data = {"task_id": task_id, "status": status, "status_url": status_url}
    if extra:
        data.update(extra)
    return ok(data, "已受理", 202)


def paged(items: list[Any], total: int, page: int, page_size: int) -> Response:
    return ok({"items": items, "page": page, "page_size": page_size, "total": total})
