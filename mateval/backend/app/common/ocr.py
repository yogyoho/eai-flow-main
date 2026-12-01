"""平台 OCR 服务客户端（eai-flow-ocr，详细设计 §10.6）。

复用 EAI 平台内建 OCR 服务（compose service `ocr`，容器名 `eai-flow-ocr`，:8010）：
- `POST /ocr`：multipart `file`（仅 PDF）+ `text_pages`（默认 3，999=全页）+ `last_pages`；
  响应 `{pages:[{page_no, text, tables, ...}], elapsed_ms, engine, table_count, ...}`；
- 服务无鉴权且串行处理 → 本端限流 2 并发（Semaphore），超时 300 秒（平台同款）；
- 不可用即抛 OcrUnavailable，由调用方按降级矩阵处理（§12.2：凭证登记转人工录入，
  不得中断其他功能）。

参考平台调用：backend/app/extensions/bid_review/parse.py::_ocr_builtin。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.common.errors import MODULE_COM, biz

# 平台 OCR 串行处理，本端并发限流（详细设计 §10.6：1–2 并发）
_OCR_CONCURRENCY = 2
_OCR_TIMEOUT_SECONDS = 300.0
_semaphore = asyncio.Semaphore(_OCR_CONCURRENCY)


class OcrUnavailable(Exception):
    """OCR 服务不可用（连接失败 / 超时 / 5xx）。调用方降级，不得中断业务。"""


@dataclass
class OcrResult:
    text: str
    pages: list[dict[str, Any]] = field(default_factory=list)
    table_count: int = 0
    engine: str = ""
    elapsed_ms: int = 0


def _settings():
    from app.config import get_settings

    return get_settings()


def ocr_base_url() -> str:
    """OCR 服务基地址；空串表示未启用（调用方应直接走人工路径）。"""
    return (_settings().ocr_base_url or "").rstrip("/")


async def ocr_pdf(
    data: bytes, filename: str = "document.pdf", *, text_pages: int = 999, last_pages: int = 0
) -> OcrResult:
    """解析 PDF：返回拼合文本 + 分页明细（含表格行）。

    仅接受 PDF（平台契约：非 PDF 一律 400）；text_pages=999 全页解析。
    服务不可达 / 5xx → OcrUnavailable；非 PDF / 参数非法 → 业务异常（COM 模块码）。
    """
    base = ocr_base_url()
    if not base:
        raise OcrUnavailable("OCR 服务未配置（OCR_BASE_URL 为空）")
    if not data.startswith(b"%PDF"):
        raise biz(MODULE_COM, 400, 2, "OCR 仅支持 PDF 文件", [{"field": "file", "got": filename}])

    try:
        async with _semaphore:
            async with httpx.AsyncClient(timeout=_OCR_TIMEOUT_SECONDS) as client:
                resp = await client.post(
                    f"{base}/ocr",
                    files={"file": (filename, data, "application/pdf")},
                    data={"text_pages": str(text_pages), "last_pages": str(last_pages)},
                )
    except httpx.HTTPError as exc:
        raise OcrUnavailable(f"OCR 服务不可达：{type(exc).__name__}") from exc

    if resp.status_code >= 500:
        raise OcrUnavailable(f"OCR 服务错误 HTTP {resp.status_code}")
    if resp.status_code != 200:
        raise biz(MODULE_COM, resp.status_code, 3, f"OCR 解析被拒绝：HTTP {resp.status_code}")

    body = resp.json()
    pages = body.get("pages") or []
    text = "\n\n".join(p.get("text") or "" for p in pages if p.get("text"))
    return OcrResult(
        text=text,
        pages=pages,
        table_count=int(body.get("table_count") or 0),
        engine=str(body.get("engine") or ""),
        elapsed_ms=int(body.get("elapsed_ms") or 0),
    )
