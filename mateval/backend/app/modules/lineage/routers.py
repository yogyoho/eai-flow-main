"""lineage 模块路由（前缀 /api/v1/lineage，与 /api/v1/trace/proofs 事件证明分开）。

与 /api/v1/trace 的边界（2026-12-19 收敛约定，详见
docs/designs/2026-12-19-mateval-trace-lineage-api-consolidation.md）：
- `/lineage/proofs` = 血缘存证包（MevLineageProof，字段级 Merkle 备份，自助验签用）；
- `/trace/proofs` = 证据包（MevProofBundle/Chain/Anchor，目标级哈希链 + 锚定，评价审计用）。
  两者是不同表、不同机制，仅共享 "proof" 名称，不互相替代。
- 版本登记：POST /lineage/datasets/{id}/versions 是推荐新契约入口
  （change_type/change_summary 必填，含节点范围检查）；
  POST /trace/datasets/{id}/versions 是 legacy 兼容入口（change_note 风格），
  两者委托同一实现 trace.service.create_dataset_version。

权限：读 `mateval:read`，写 `mateval:trace`；数据范围与高值校验在 service 层。
写接口支持 `Idempotency-Key`（与 trace 模块同一实现）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common import idempotency
from app.common.idempotency import request_hash
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.lineage import service
from app.modules.lineage.schemas import CrossCheckIn, ProofCreateIn, ProofVerifyIn
from app.modules.trace.schemas import DatasetVersionIn

router = APIRouter(prefix="/api/v1/lineage", tags=["溯源存证"])


def _idem(request: Request, body: Any, scope: str = "lineage") -> tuple[str, str] | None:
    key = request.headers.get("idempotency-key")
    if not key:
        return None
    payload = body if isinstance(body, (dict, list)) else body.model_dump(mode="json")
    return f"{scope}:{key}", request_hash(payload)


async def _idem_hit(session: AsyncSession, idem: tuple[str, str] | None):
    if idem is None:
        return None
    return await idempotency.check(session, idem[0], idem[1])


# ── 版本谱系 ────────────────────────────────────────────────────────────────


@router.get("/datasets/{dataset_id}/versions")
async def list_versions(
    request: Request,
    dataset_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.list_versions(session, request, ctx, dataset_id))


@router.post(
    "/datasets/{dataset_id}/versions",
    summary="登记数据集新版本（推荐：新契约，change_type/change_summary 必填；复用 trace.service 实现）",
)
async def create_version(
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
    return created(await service.create_version(session, request, ctx, dataset_id, payload, idem))


# ── 结构化数据级存证 ────────────────────────────────────────────────────────


@router.post("/proofs")
async def create_proof(
    request: Request,
    payload: ProofCreateIn,
    ctx: RequestContext = Depends(require("mateval:trace")),
    session: AsyncSession = Depends(get_db),
):
    idem = _idem(request, payload, scope="lineage:proofs")
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return created(hit["data"]) if hit["status_code"] == 201 else ok(hit["data"])
    result, is_new = await service.create_proof(session, request, ctx, payload, idem)
    return created(result) if is_new else ok(result)


@router.get("/proofs")
async def list_proofs(
    request: Request,
    dataset_id: str | None = None,
    dataset_version_no: int | None = None,
    verify_status: str | None = None,
    signer_id: str | None = None,
    notarized_from: datetime | None = None,
    notarized_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_proofs(
        session,
        request,
        ctx,
        dataset_id=dataset_id,
        dataset_version_no=dataset_version_no,
        verify_status=verify_status,
        signer_id=signer_id,
        notarized_from=notarized_from,
        notarized_to=notarized_to,
        page=max(1, page),
        page_size=min(max(1, page_size), 100),
    )
    return paged(items, total, page, page_size)


@router.get("/proofs/{proof_id}")
async def get_proof(
    request: Request,
    proof_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_proof(session, request, ctx, proof_id))


@router.get("/proofs/{proof_id}/merkle-path")
async def proof_merkle_path(
    request: Request,
    proof_id: str,
    leaf_index: int | None = Query(default=None, ge=0),
    record_key: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """单条记录的 Merkle 路径：有叶哈希按 leaf_index 现算，否则返回登记 proof_path。"""
    return ok(
        await service.proof_merkle_path(session, request, ctx, proof_id, leaf_index=leaf_index, record_key=record_key)
    )


@router.post("/proofs/{proof_id}/verify")
async def verify_proof(
    request: Request,
    proof_id: str,
    payload: ProofVerifyIn | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.verify_proof(session, request, ctx, proof_id, payload or ProofVerifyIn()))


# ── 三类证据交叉核验 ────────────────────────────────────────────────────────


@router.post("/cross-checks")
async def create_cross_check(
    request: Request,
    payload: CrossCheckIn,
    ctx: RequestContext = Depends(require("mateval:trace")),
    session: AsyncSession = Depends(get_db),
):
    idem = _idem(request, payload, scope="lineage:cross-checks")
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return created(hit["data"]) if hit["status_code"] == 201 else ok(hit["data"])
    return created(await service.create_cross_check(session, request, ctx, payload, idem))


@router.get("/cross-checks")
async def list_cross_checks(
    request: Request,
    dataset_id: str | None = None,
    record_key: str | None = None,
    evidence_kind: str | None = None,
    verdict: str | None = None,
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_cross_checks(
        session,
        request,
        ctx,
        dataset_id=dataset_id,
        record_key=record_key,
        evidence_kind=evidence_kind,
        verdict=verdict,
        page=max(1, page),
        page_size=min(max(1, page_size), 100),
    )
    return paged(items, total, page, page_size)


@router.get("/datasets/{dataset_id}/cross-check-summary")
async def cross_check_summary(
    request: Request,
    dataset_id: str,
    record_key: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """Q4 证据齐备度：同一记录字段三类证据是否齐全；缺证据只判 insufficient。"""
    return ok(await service.cross_check_summary(session, request, ctx, dataset_id, record_key=record_key))
