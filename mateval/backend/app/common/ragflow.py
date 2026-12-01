"""RAGFlow 检索客户端（二期设计 §6.2）：为报告解释补充来源引用。

`POST {RAGFLOW_BASE_URL}/api/v1/retrieval`，请求体 `{question, dataset_ids, top_k}`，
响应 `data.chunks[]`（不同版本字段略有差异，解析保持宽容）。未配置或不可达 →
返回空引用并把状态标为 disabled/unavailable，解释正文照常生成。
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger("mateval.ragflow")


def ragflow_ready() -> bool:
    settings = get_settings()
    return bool(settings.ragflow_base_url and settings.ragflow_api_key and settings.ragflow_dataset_id)


def _snippet(chunk: dict[str, Any], limit: int = 240) -> str:
    for key in ("content", "content_with_weight", "text", "highlight"):
        value = chunk.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:limit]
    return ""


def _page_of(chunk: dict[str, Any]) -> int | None:
    for key in ("page", "page_no", "page_number"):
        value = chunk.get(key)
        if isinstance(value, int):
            return value
    positions = chunk.get("positions") or chunk.get("position")
    if isinstance(positions, list) and positions:
        first = positions[0]
        if isinstance(first, dict) and isinstance(first.get("page"), int):
            return first["page"]
        if isinstance(first, list) and first and isinstance(first[0], int):
            return first[0]
    doc_meta = chunk.get("doc_meta") or chunk.get("document_meta") or {}
    for key in ("page", "page_no"):
        if isinstance(doc_meta.get(key), int):
            return doc_meta[key]
    return None


def _citation(chunk: dict[str, Any]) -> dict[str, Any]:
    return {
        "doc": str(chunk.get("document_keyword") or chunk.get("document_name") or chunk.get("docnm_kwd") or ""),
        "page": _page_of(chunk),
        "snippet": _snippet(chunk),
        "score": chunk.get("similarity") if chunk.get("similarity") is not None else chunk.get("score"),
    }


async def retrieve(question: str, *, limit: int = 5) -> tuple[list[dict[str, Any]], str]:
    """返回 (citations, status)；status ∈ ok / disabled / unavailable。"""
    settings = get_settings()
    if not ragflow_ready():
        return [], "disabled"
    base = settings.ragflow_base_url.rstrip("/")
    payload = {
        "question": question,
        "dataset_ids": [settings.ragflow_dataset_id],
        "top_k": limit,
        "page_size": limit,
    }
    headers = {"Authorization": f"Bearer {settings.ragflow_api_key}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=settings.eai_timeout_seconds * 3) as client:
            resp = await client.post(f"{base}/api/v1/retrieval", json=payload, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("RAGFlow 不可达：%s", exc)
        return [], "unavailable"
    if resp.status_code >= 400:
        logger.warning("RAGFlow 检索失败（HTTP %s）：%s", resp.status_code, resp.text[:200])
        return [], "unavailable"
    body = resp.json() or {}
    data = body.get("data") if isinstance(body.get("data"), dict) else body
    chunks = data.get("chunks") or data.get("records") or []
    citations = []
    for chunk in chunks[:limit]:
        if not isinstance(chunk, dict):
            continue
        item = _citation(chunk)
        if item["snippet"]:
            citations.append(item)
    # 检索本身成功即 ok；chunks 缺正文时引用为空列表，不用 unavailable 掩盖真实原因
    # （unavailable 只表示配置缺失之外的端点不可达 / 非 200）。
    return citations, "ok"
