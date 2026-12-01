"""数据快照服务（二期设计 §4.1）。

样本整包以 canonical JSON 存对象存储（kind=data-snapshot），库内只存 key 与指纹。
高值数据集样本包默认不出域：登记与下载均要求 `mateval:highvalue`。
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common import audit
from app.common.errors import MODULE_DAT, BizError, err, forbidden, not_found
from app.common.hashing import canonical_json
from app.common.objectstore import get_object_store, presign_url
from app.config import get_settings
from app.models.data import MevDataSnapshot
from app.models.lineage import MevDataset, MevNodeRegistry
from app.modules.data.schemas import SnapshotUploadIn

logger = logging.getLogger("mateval.data")

MAX_BYTES_CODE = 413
INVALID_CODE = 422


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _snapshot_dict(row: MevDataSnapshot) -> dict[str, Any]:
    return {
        "snapshot_id": row.snapshot_id,
        "dataset_id": row.dataset_id,
        "dataset_fingerprint": row.dataset_fingerprint,
        "modality": row.modality,
        "sample_count": row.sample_count,
        "storage_key": row.storage_key,
        "storage_fingerprint": row.storage_fingerprint,
        "schema": row.schema_json,
        "metadata": row.metadata_json or {},
        "created_at": _iso(row.created_at),
    }


def _decode_b64(value: str) -> bytes | None:
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None


def _validate_records(modality: str, records: list[dict[str, Any]]) -> None:
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise BizError(
                err(MODULE_DAT, INVALID_CODE, 4),
                f"第 {index + 1} 条样本不是对象",
                status_code=422,
            )
        if modality in ("text", "mixed") and "text" in record:
            if not isinstance(record["text"], str) or not record["text"].strip():
                raise BizError(err(MODULE_DAT, INVALID_CODE, 4), f"第 {index + 1} 条文本样本为空", status_code=422)
        if modality == "image" or ("image_b64" in record):
            raw = _decode_b64(str(record.get("image_b64") or ""))
            if raw is None:
                raise BizError(
                    err(MODULE_DAT, INVALID_CODE, 4),
                    f"第 {index + 1} 条图像样本 image_b64 非法",
                    status_code=422,
                )
            if not raw:
                raise BizError(err(MODULE_DAT, INVALID_CODE, 4), f"第 {index + 1} 条图像样本为空", status_code=422)
            record["_bytes"] = len(raw)  # 估算用，不落盘
    for record in records:
        record.pop("_bytes", None)


def _estimate_bytes(records: list[dict[str, Any]], schema: list[dict[str, Any]] | None) -> int:
    total = 0
    for record in records:
        if "image_b64" in record:
            total += len(str(record["image_b64"]))
        else:
            total += len(canonical_json(record).encode("utf-8"))
    if schema:
        total += len(canonical_json(schema).encode("utf-8"))
    return total


async def _require_highvalue(ctx: RequestContext, dataset: MevDataset) -> None:
    if dataset.data_class == "high_value" and not ctx.can("mateval:highvalue"):
        raise forbidden(MODULE_DAT, "mateval:highvalue")


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except (ValueError, AttributeError):
        return None


async def dataset_node_filter(session: AsyncSession, request: Any, ctx: RequestContext) -> list[str] | None:
    """None=不过滤；[]=全拒；否则节点标识白名单（"*dept*" 按部门映射展开）。"""
    from app.auth.deps import dataset_scope

    node_ids = await dataset_scope(request, ctx)
    if node_ids is None:
        return None
    if not node_ids or node_ids != ["*dept*"]:
        return list(node_ids)
    dept_ids = {u for u in (_uuid(d) for d in (ctx.identity.get("dept_ids") or [])) if u}
    own = _uuid(ctx.identity.get("dept_id"))
    if own:
        dept_ids.add(own)
    if not dept_ids:
        return []
    rows = (
        (await session.execute(select(MevNodeRegistry.node_id).where(MevNodeRegistry.owner_dept_id.in_(dept_ids))))
        .scalars()
        .all()
    )
    return list(rows)


async def _require_dataset_scope(
    session: AsyncSession, request: Any | None, ctx: RequestContext, dataset: MevDataset
) -> None:
    if request is None or ctx.actor_type != "user":
        return
    node_ids = await dataset_node_filter(session, request, ctx)
    if node_ids is not None and dataset.node_id not in node_ids:
        raise not_found(MODULE_DAT, "数据集")


async def create_snapshot(
    session: AsyncSession,
    *,
    ctx: RequestContext,
    body: SnapshotUploadIn,
    request: Any | None = None,
    source: str = "",
) -> dict[str, Any]:
    dataset = await session.get(MevDataset, body.dataset_id)
    if dataset is None:
        raise not_found(MODULE_DAT, "数据集")
    await _require_dataset_scope(session, request, ctx, dataset)
    await _require_highvalue(ctx, dataset)

    settings = get_settings()
    if len(body.records) > int(settings.data_snapshot_max_records):
        raise BizError(
            err(MODULE_DAT, 413, 1),
            f"样本条数超过上限 {settings.data_snapshot_max_records}",
            status_code=413,
            details=[{"field": "records", "value": len(body.records)}],
        )
    if _estimate_bytes(body.records, body.schema_) > int(settings.data_snapshot_max_bytes):
        raise BizError(
            err(MODULE_DAT, 413, 1),
            f"样本包超过上限 {settings.data_snapshot_max_bytes} 字节",
            status_code=413,
            details=[{"field": "records", "value": len(body.records)}],
        )
    _validate_records(body.modality, body.records)

    package = {
        "snapshot_version": 1,
        "dataset_id": body.dataset_id,
        "modality": body.modality,
        "schema": body.schema_,
        "records": body.records,
        "metadata": body.metadata,
        "source": source,
    }
    raw = canonical_json(package).encode("utf-8")
    store = get_object_store()
    key, fingerprint = store.put_bytes("data-snapshot", raw)
    snapshot = MevDataSnapshot(
        snapshot_id=f"mev.data.{uuid.uuid4()}",
        dataset_id=body.dataset_id,
        dataset_fingerprint=dataset.current_fingerprint,
        modality=body.modality,
        sample_count=len(body.records),
        storage_key=key,
        storage_fingerprint=fingerprint,
        schema_json=body.schema_,
        metadata_json=body.metadata or {},
        created_by=_uuid_or_none(ctx.user_id),
        created_at=_now(),
    )
    session.add(snapshot)
    await audit.record(
        session,
        action="data.snapshot.create",
        target_type="data_snapshot",
        target_id=snapshot.snapshot_id,
        detail={
            "dataset_id": body.dataset_id,
            "modality": body.modality,
            "sample_count": len(body.records),
            "source": source,
        },
    )
    await session.commit()
    return _snapshot_dict(snapshot)


def _uuid_or_none(value: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except (ValueError, AttributeError):
        return None


def _dataset_visible_filters(dataset_id: str | None, modality: str | None):
    conds = []
    if dataset_id:
        conds.append(MevDataSnapshot.dataset_id == dataset_id)
    if modality:
        conds.append(MevDataSnapshot.modality == modality)
    return conds


async def list_snapshots(
    session: AsyncSession,
    *,
    request: Any,
    ctx: RequestContext,
    dataset_id: str | None = None,
    modality: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    conds = _dataset_visible_filters(dataset_id, modality)
    node_ids = await dataset_node_filter(session, request, ctx) if ctx.actor_type == "user" else None
    if node_ids == []:
        return [], 0
    if node_ids is not None:
        conds.append(
            MevDataSnapshot.dataset_id.in_(select(MevDataset.dataset_id).where(MevDataset.node_id.in_(node_ids)))
        )
    total = int((await session.execute(select(func.count()).select_from(MevDataSnapshot).where(*conds))).scalar_one())
    rows = (
        (
            await session.execute(
                select(MevDataSnapshot)
                .where(*conds)
                .order_by(MevDataSnapshot.created_at.desc(), MevDataSnapshot.snapshot_id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_snapshot_dict(r) for r in rows], total


async def latest_snapshot(
    session: AsyncSession, dataset_id: str, modality: str | None = None
) -> MevDataSnapshot | None:
    conds = [MevDataSnapshot.dataset_id == dataset_id]
    if modality:
        conds.append(MevDataSnapshot.modality == modality)
    return (
        await session.execute(
            select(MevDataSnapshot).where(*conds).order_by(MevDataSnapshot.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()


async def get_snapshot(
    session: AsyncSession, ctx: RequestContext, snapshot_id: str, request: Any | None = None
) -> dict[str, Any]:
    row = await session.get(MevDataSnapshot, snapshot_id)
    if row is None:
        raise not_found(MODULE_DAT, "数据快照")
    dataset = await session.get(MevDataset, row.dataset_id)
    if dataset is not None:
        await _require_dataset_scope(session, request, ctx, dataset)
        await _require_highvalue(ctx, dataset)
    store = get_object_store()
    return {
        **_snapshot_dict(row),
        "download_url": presign_url(row.storage_key, store.presign_token(row.storage_key)),
    }


async def read_package(session: AsyncSession, snapshot_id: str) -> dict[str, Any]:
    row = await session.get(MevDataSnapshot, snapshot_id)
    if row is None:
        raise not_found(MODULE_DAT, "数据快照")
    store = get_object_store()
    try:
        return json.loads(store.read(row.storage_key).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 —— 对象缺失/损坏按 404，不暴露存储细节
        logger.warning("数据快照对象不可读（%s）：%s", snapshot_id, exc)
        raise not_found(MODULE_DAT, "数据快照对象") from exc


async def text_samples(session: AsyncSession, dataset_id: str, limit: int = 20) -> list[str]:
    row = await latest_snapshot(session, dataset_id, "text")
    if row is None:
        return []
    package = await read_package(session, row.snapshot_id)
    out: list[str] = []
    for record in package.get("records") or []:
        text = record.get("text")
        if isinstance(text, str) and text.strip():
            out.append(text)
        elif isinstance(record.get("value"), str):
            out.append(record["value"])
    return out[:limit]


async def image_samples(session: AsyncSession, dataset_id: str, limit: int = 20) -> list[dict[str, Any]]:
    row = await latest_snapshot(session, dataset_id, "image")
    if row is None:
        return []
    package = await read_package(session, row.snapshot_id)
    out: list[dict[str, Any]] = []
    for record in (package.get("records") or [])[:limit]:
        raw = _decode_b64(str(record.get("image_b64") or ""))
        if raw:
            out.append(
                {
                    "key": record.get("key"),
                    "media_type": record.get("media_type") or "image/png",
                    "bytes": raw,
                    "metadata": record.get("metadata") or {},
                }
            )
    return out


async def tabular_samples(session: AsyncSession, dataset_id: str) -> tuple[list[dict[str, Any]], list[dict]]:
    row = await latest_snapshot(session, dataset_id, "tabular")
    if row is None:
        return [], []
    package = await read_package(session, row.snapshot_id)
    return package.get("records") or [], package.get("schema") or row.schema_json or []
