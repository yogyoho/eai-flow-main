"""trace 模块路由（前缀 /api/v1/trace；统一信封；权限见公约）。

写 `mateval:trace`（服务令牌通道同样放行：service 上下文持全量权限），
读 `mateval:read`，批量导入走服务通道 `require_service`。
POST 均支持 Idempotency-Key：命中直接回放缓存响应。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read, require_service
from app.common import idempotency
from app.common.idempotency import request_hash
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.trace import extras, service
from app.modules.trace.schemas import (
    AnchorCreateIn,
    CredentialBatchVerifyIn,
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
    eval_status: str | None = None,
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
        eval_status=eval_status,
    )
    return paged(items, total, page, page_size)


@router.get("/datasets/stats")
async def dataset_stats(
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """数据集评价状态计数（全部/已评价/评价中/待补证/未评价）。"""
    return ok(await extras.dataset_stats(session, request, ctx))


@router.get("/datasets/export")
async def export_datasets(
    request: Request,
    keyword: str | None = None,
    node_id: str | None = None,
    domain: str | None = None,
    data_class: str | None = None,
    status: str | None = None,
    eval_status: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """导出当前筛选下的数据集清单（CSV，最多 5000 行）。"""
    items, _ = await service.list_datasets(
        session,
        request,
        ctx,
        page=1,
        page_size=5000,
        keyword=keyword,
        node_id=node_id,
        domain=domain,
        data_class=data_class,
        status=status,
        eval_status=eval_status,
    )
    return Response(
        content=extras.export_datasets_csv(items),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="datasets.csv"'},
    )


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


@router.post(
    "/datasets/{dataset_id}/versions",
    summary="登记数据集新版本（legacy：change_note 风格兼容入口；前端与外部调用方请优先用 /lineage 新契约入口）",
)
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
    proof_status: str | None = None,
    keyword: str | None = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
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
        proof_status=proof_status,
        keyword=keyword,
        occurred_from=occurred_from,
        occurred_to=occurred_to,
        page=page,
        page_size=page_size,
    )
    return paged(items, total, page, page_size)


@router.get("/lineage/events/summary")
async def lineage_event_summary(
    request: Request,
    dataset_id: str | None = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """事件统计条（全量口径）：已入链/存证缺失/指纹断点/人工补录/已作废。"""
    return ok(
        await extras.lineage_event_summary(
            session, request, ctx, dataset_id=dataset_id, occurred_from=occurred_from, occurred_to=occurred_to
        )
    )


@router.get("/lineage/events/export")
async def export_lineage_events(
    request: Request,
    dataset_id: str | None = None,
    event_type: str | None = None,
    source: str | None = None,
    proof_status: str | None = None,
    keyword: str | None = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """血缘事件 JSON Lines 下载（最多 5000 行）。"""
    items, _ = await service.list_lineage_events(
        session,
        request,
        ctx,
        dataset_id=dataset_id,
        event_type=event_type,
        source=source,
        proof_status=proof_status,
        keyword=keyword,
        occurred_from=occurred_from,
        occurred_to=occurred_to,
        page=1,
        page_size=5000,
    )
    import json

    body = "\n".join(json.dumps(it, ensure_ascii=False) for it in items).encode("utf-8")
    return Response(
        content=body,
        media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="lineage-events.jsonl"'},
    )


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
    status: str | None = None,
    keyword: str | None = None,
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
        status_filter=status,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )
    return paged(items, total, page, page_size)


@router.get("/credentials/summary")
async def credential_summary(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """凭证状态计数（有效/临期/过期/吊销）。"""
    _ = ctx
    return ok(await extras.credential_summary(session))


@router.post("/credentials/batch-verify")
async def batch_verify_credentials(
    body: CredentialBatchVerifyIn,
    ctx: RequestContext = Depends(require("mateval:trace")),
    session: AsyncSession = Depends(get_db),
):
    """批量验签（单条失败不阻断整批）。"""
    return ok(await extras.batch_verify_credentials(session, ctx, body.cred_ids))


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


@router.post("/anchors")
async def create_anchor(
    payload: AnchorCreateIn,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    """运维创建锚定批次：缺省为「上次锚定之后到链尾」。签名需配置 `MATEVAL_SIGNING_KEY_FILE`。"""
    return created(
        await service.create_anchor(
            session,
            ctx,
            from_seq=payload.from_seq,
            to_seq=payload.to_seq,
            anchor_type=payload.anchor_type,
            external_ref=payload.external_ref,
        )
    )


@router.get("/anchors")
async def list_anchors(
    anchor_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """锚定批次列表（二期 §5.1）。"""
    _ = ctx
    items, total = await service.list_anchors(session, page=page, page_size=page_size, anchor_type=anchor_type)
    return paged(items, total, page, page_size)


@router.get("/anchors/coverage")
async def anchor_coverage(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """全链锚定覆盖：已覆盖区间、缺口、逐批 Merkle/头/签名复算（二期 §5.1）。"""
    _ = ctx
    return ok(await service.anchor_coverage(session))


@router.get("/proofs")
async def list_proofs(
    target_type: str | None = None,
    target_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """证据包登记列表：按目标（数据集/报告/任务）回看历次校验。"""
    items, total = await service.list_proofs(
        session,
        ctx,
        target_type=target_type,
        target_id=target_id,
        page=max(1, page),
        page_size=min(max(1, page_size), 100),
    )
    return paged(items, total, page, page_size)


@router.get("/proofs/{proof_id}")
async def get_proof(
    proof_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """证据包详情（含链区间时间线与锚定）与带时效的下载地址。"""
    return ok(await service.get_proof(session, ctx, proof_id))
