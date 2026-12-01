"""EAI Workflow 客户端（二期设计 §6.1）：申诉仲裁实例的创建与状态查询。

平台契约（按设计约定）：
- `POST {WORKFLOW_BASE_URL}/instances` → `{instance_id, status}`；
- `GET  {WORKFLOW_BASE_URL}/instances/{id}` → `{status, upheld?, recompute_indicators?, note?}`。

不可达时抛 `WorkflowUnavailable`，调用方按降级处理（申诉仍受理、状态标 unreachable，
出箱告警），绝不伪造工作流回执。
"""

from __future__ import annotations

from typing import Any

import httpx

from app.config import get_settings


class WorkflowUnavailable(RuntimeError):
    """工作流服务不可用或返回非 2xx。"""


def _headers() -> dict[str, str]:
    settings = get_settings()
    headers = {"Content-Type": "application/json"}
    if settings.workflow_internal_token:
        headers["X-Internal-Auth"] = settings.workflow_internal_token
    return headers


async def create_instance(payload: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    base = settings.workflow_base_url.rstrip("/")
    if not base:
        raise WorkflowUnavailable("WORKFLOW_BASE_URL 未配置")
    async with httpx.AsyncClient(timeout=settings.eai_timeout_seconds * 3) as client:
        try:
            resp = await client.post(f"{base}/instances", json=payload, headers=_headers())
        except httpx.HTTPError as exc:
            raise WorkflowUnavailable(f"工作流服务不可达：{exc}") from exc
    if resp.status_code >= 400:
        raise WorkflowUnavailable(f"工作流受理失败（HTTP {resp.status_code}）：{resp.text[:200]}")
    body = resp.json() or {}
    data = body.get("data") if isinstance(body.get("data"), dict) else body
    instance_id = str(data.get("instance_id") or data.get("id") or "")
    if not instance_id:
        raise WorkflowUnavailable("工作流返回缺少 instance_id")
    return {"instance_id": instance_id, "status": str(data.get("status") or "running")}


async def get_instance(instance_id: str) -> dict[str, Any]:
    settings = get_settings()
    base = settings.workflow_base_url.rstrip("/")
    if not base:
        raise WorkflowUnavailable("WORKFLOW_BASE_URL 未配置")
    async with httpx.AsyncClient(timeout=settings.eai_timeout_seconds * 3) as client:
        try:
            resp = await client.get(f"{base}/instances/{instance_id}", headers=_headers())
        except httpx.HTTPError as exc:
            raise WorkflowUnavailable(f"工作流服务不可达：{exc}") from exc
    if resp.status_code >= 400:
        raise WorkflowUnavailable(f"工作流查询失败（HTTP {resp.status_code}）：{resp.text[:200]}")
    body = resp.json() or {}
    data = body.get("data") if isinstance(body.get("data"), dict) else body
    return {
        "status": str(data.get("status") or ""),
        "upheld": data.get("upheld"),
        "recompute_indicators": data.get("recompute_indicators") or [],
        "note": data.get("note") or "",
    }
