"""文件下载：GET /api/v1/files/{key}?token=（无会话，凭 presigned token）。

token 由 objectstore.presign_token 签发（HMAC 绑定服务端密钥），形如 `<unix到期>:<32hex>`；
此处调用 objectstore.verify_presign 校验（HMAC-SHA256 绑定 key:expires），过期 / 篡改一律 403。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app.auth.core import RequestContext
from app.auth.deps import require_read
from app.common.errors import MODULE_COM, biz
from app.common.objectstore import get_object_store
from app.common.ocr import OcrUnavailable, ocr_pdf
from app.common.responses import ok

router = APIRouter(prefix="/api/v1/files", tags=["文件"])

_MEDIA_TYPES = {
    ".json": "application/json",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".zip": "application/zip",
}


@router.get("/{key:path}")
async def download(key: str, token: str = "") -> Response:
    """按对象键下载字节；令牌缺失 / 篡改 / 过期一律 403（不区分原因，避免探测）。"""
    if not get_object_store().verify_presign(key, token):
        raise biz(MODULE_COM, 403, 1, "下载令牌无效或已过期")

    store = get_object_store()
    data = store.read(key)  # 键非法 / 对象缺失 → COM 404（统一错误信封）
    suffix = ("." + key.rsplit(".", 1)[-1].lower()) if "." in key.rsplit("/", 1)[-1] else ""
    filename = key.rsplit("/", 1)[-1]
    return StreamingResponse(
        iter([data]),
        media_type=_MEDIA_TYPES.get(suffix, "application/octet-stream"),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/ocr")
async def ocr_extract(
    request: Request,
    filename: str = "document.pdf",
    text_pages: int = 20,
    last_pages: int = 0,
    ctx: RequestContext = Depends(require_read),
) -> JSONResponse:
    """平台 OCR 解析（详细设计 §10.6）：body 为 PDF 原始字节，返回分页文本与表格。

    用途：凭证 / 文献 / 检测报告解析辅助，结果经人工确认后登记凭证与血缘 parse 事件
    （算子记 eai-flow-ocr）。服务不可用 → 503（降级矩阵：转人工录入，不中断其他功能）。
    """
    _ = ctx
    data = await request.body()
    if not data:
        raise biz(MODULE_COM, 400, 4, "请求体为空：请以二进制携带 PDF 内容")
    try:
        result = await ocr_pdf(data, filename=filename, text_pages=text_pages, last_pages=last_pages)
    except OcrUnavailable as exc:
        raise biz(MODULE_COM, 503, 5, f"OCR 服务不可用：{exc}") from exc
    return ok(
        {
            "text": result.text,
            "table_count": result.table_count,
            "engine": result.engine,
            "elapsed_ms": result.elapsed_ms,
            "pages": [
                {"page_no": p.get("page_no"), "text": p.get("text") or "", "tables": p.get("tables") or []}
                for p in result.pages
            ],
        }
    )
