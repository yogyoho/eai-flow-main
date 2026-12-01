"""trace 模块路由（前缀 /api/v1/trace；统一信封；权限见公约）。

写 `mateval:trace`（服务令牌通道同样放行：service 上下文持全量权限），
读 `mateval:read`，批量导入走服务通道 `require_service`。
POST 均支持 Idempotency-Key：命中直接回放缓存响应。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read, require_service
from app.common import idempotency
from app.common.idempotency import request_hash
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.trace import service
from app.modules.trace.schemas import (
    CredentialIn,
    CredentialRevokeIn,
    DatasetRegisterIn,
    DatasetVersionIn,
    ProofVerifyIn,
    VoidEdgeIn,
)

router = APIRouter(prefix="/api/v1/trace", tags=["溯源"])


def _idem(request: Request, body: Any, scope: str = "trace") -> tuple[str, str] | None:
    """提取 Idempotency-Key → (带作用域的键, 请求载荷哈希)；未带键返回 None。"""
    key = request.headers.get("idempotency-key")
    if not key:
        return None
    payload = body if isinstance(body, (dict, list)) else body.model_dump(mode="json")
    return f"{scope}:{key}", request_hash(payload)


async def _idem_hit(session: AsyncSession, idem: tuple[str, str] | None):
    """幂等命中返回缓存的 {"status_code","data"}；未带键或未命中返回 None。"""
    if idem is None:
        return None
    return await idempotency.check(session, idem[0], idem[1])


# ── 数据集 ──────────────────────────────────────────────────────────────────


@router.post("/datasets")
async def register_dataset(
    request: Request,
    payload: DatasetRegisterIn,
    ctx: RequestContext = Depends(require("mateval:trace")),
    session: AsyncSession = Depends(get_db),
):
    idem = _idem(request, payload)
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return created(hit["data"]) if hit["status_code"] == 201 else ok(hit["data"])
    return created(await service.register_dataset(session, ctx, payload, idem))


@router.get("/datasets")
async def list_datasets(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    keyword: str | None = None,
    node_id: str | None = None,
    domain: str | None = None,
    data_class: str | None = None,
    status: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_datasets(
        session,
        request,
        ctx,
        page=page,
        page_size=page_size,
        keyword=keyword,
        node_id=node_id,
        domain=domain,
        data_class=data_class,
        status=status,
    )
    return paged(items, total, page, page_size)


@router.post("/datasets/batch")
async def batch_register_datasets(
    request: Request,
    rows: list[dict[str, Any]],
    ctx: RequestContext = Depends(require_service),
    session: AsyncSession = Depends(get_db),
):
    """服务通道批量注册（JSON Lines 数组）：逐行成功/拒绝。"""
    idem = _idem(request, rows, scope="trace:batch")
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return ok(hit["data"])
    return ok(await service.batch_register_datasets(session, ctx, rows))


@router.get("/datasets/{dataset_id}")
async def dataset_detail(
    request: Request,
    dataset_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.dataset_detail(session, request, ctx, dataset_id))


@router.post("/datasets/{dataset_id}/versions")
async def create_dataset_version(
    request: Request,
    dataset_id: str,
    payload: DatasetVersionIn,
    ctx: RequestContext = Depends(require("mateval:trace")),
    session: AsyncSession = Depends(get_db),
):
    idem = _idem(request, payload)
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return created(hit["data"]) if hit["status_code"] == 201 else ok(hit["data"])
    return created(await service.create_dataset_version(session, ctx, dataset_id, payload, idem))


# ── 标识解析 ────────────────────────────────────────────────────────────────


@router.get("/identifiers/resolve")
async def resolve_identifier(
    id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    _ = ctx
    return ok(await service.resolve_identifier(session, id))


# ── 血缘 ────────────────────────────────────────────────────────────────────


@router.post("/lineage/events")
async def ingest_lineage_events(
    request: Request,
    events: list[dict[str, Any]],
    ctx: RequestContext = Depends(require("mateval:trace")),
    session: AsyncSession = Depends(get_db),
):
    """血缘上报：`trace` 或机器（服务令牌经 require 同样放行）。

    SQLite 本地 / 测试并发写（如后台流水线）会以 SQLITE_BUSY_SNAPSHOT 立即拒绝个别行
    （读快照过期升级写，busy_timeout 不适用）；批量按 edge_id+payload_hash 幂等，
    因此对被拒行整批重放（已受理的走重复跳过），最多 3 轮。PG 不触发。
    """
    import asyncio

    idem = _idem(request, events, scope="trace:events")
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return ok(hit["data"])

    result = await service.ingest_lineage_events(session, ctx, events)
    for attempt in range(2):
        locked = [r for r in result.get("rejected", []) if "database is locked" in r.get("message", "")]
        if not locked:
            break
        await asyncio.sleep(0.3 * (attempt + 1))
        result = await service.ingest_lineage_events(session, ctx, events)
    return ok(result)


@router.get("/lineage/events")
async def list_lineage_events(
    request: Request,
    dataset_id: str | None = None,
    event_type: str | None = None,
    source: str | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_lineage_events(
        session,
        request,
        ctx,
        dataset_id=dataset_id,
        event_type=event_type,
        source=source,
        page=page,
        page_size=page_size,
    )
    return paged(items, total, page, page_size)


@router.get("/lineage/graph")
async def lineage_graph(
    request: Request,
    root_id: str,
    direction: str = "both",
    depth: int = 3,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.lineage_graph(session, request, ctx, root_id=root_id, direction=direction, depth=depth))


@router.post("/lineage/edges/{edge_id}/void")
async def void_lineage_edge(
    request: Request,
    edge_id: str,
    payload: VoidEdgeIn,
    ctx: RequestContext = Depends(require("mateval:trace")),
    session: AsyncSession = Depends(get_db),
):
    idem = _idem(request, payload, scope="trace:void")
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return ok(hit["data"])
    return ok(await service.void_lineage_edge(session, ctx, edge_id, payload))


# ── 凭证 ────────────────────────────────────────────────────────────────────


@router.post("/credentials")
async def create_credential(
    request: Request,
    payload: CredentialIn,
    ctx: RequestContext = Depends(require("mateval:trace")),
    session: AsyncSession = Depends(get_db),
):
    idem = _idem(request, payload)
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return created(hit["data"]) if hit["status_code"] == 201 else ok(hit["data"])
    return created(await service.create_credential(session, ctx, payload, idem))


@router.get("/credentials")
async def list_credentials(
    subject_id: str | None = None,
    subject_type: str | None = None,
    type: str | None = None,
    revoked: bool | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    _ = ctx
    items, total = await service.list_credentials(
        session,
        subject_id=subject_id,
        subject_type=subject_type,
        cred_type=type,
        revoked=revoked,
        page=page,
        page_size=page_size,
    )
    return paged(items, total, page, page_size)


@router.get("/credentials/{cred_id}")
async def credential_detail(
    cred_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    _ = ctx
    return ok(await service.credential_detail(session, cred_id))


@router.post("/credentials/{cred_id}/verify")
async def verify_credential(
    cred_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.verify_credential(session, ctx, cred_id))


@router.post("/credentials/{cred_id}/revoke")
async def revoke_credential(
    request: Request,
    cred_id: str,
    payload: CredentialRevokeIn,
    ctx: RequestContext = Depends(require("mateval:trace")),
    session: AsyncSession = Depends(get_db),
):
    idem = _idem(request, payload, scope="trace:revoke")
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return ok(hit["data"])
    return ok(await service.revoke_credential(session, ctx, cred_id, payload.reason, idem))


# ── 存证证据包 ──────────────────────────────────────────────────────────────


@router.post("/proofs/verify")
async def verify_proof(
    request: Request,
    payload: ProofVerifyIn,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """读权限；目标为高值数据集时另需 `mateval:highvalue`（路由总表 §9.3）。"""
    idem = _idem(request, payload, scope="trace:proofs")
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return ok(hit["data"])
    return ok(await service.verify_proof(session, ctx, payload))
