"""lineage 模块业务逻辑（PATCH P0：数据级存证、版本谱系、三类证据交叉核验）。

约定与 trace 模块一致：
- 每个业务动作一个事务：写函数负责 commit；
- 访问数据集前先取数据范围并写入行级安全会话变量；高值数据集叠加
  `mateval:highvalue`（无权按 403，越范围按不存在 404）；
- 写接口支持 Idempotency-Key，响应先编码再入 `mev_idempotency`；
- 审计、出箱与业务同事务；
- 不伪造未接入能力：SM2/TSA 等未接入时 `verify_detail` 对应项为 false，
  达不到 `pass` 时保持 `unverified`，绝不静默通过。
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common import audit, outbox, proof
from app.common.errors import MODULE_TRC, BizError, biz, forbidden, not_found
from app.db.engine import is_postgres
from app.models.lineage import (
    MevCredential,
    MevDataset,
    MevDatasetVersion,
    MevLineageCrossCheck,
    MevLineageProof,
)
from app.modules.lineage.schemas import CrossCheckIn, ProofCreateIn, ProofVerifyIn
from app.modules.trace import service as trace_service
from app.modules.trace.schemas import DatasetVersionIn

# 容差配置目录尚未进入 P0 表结构；P0 用固定相对偏差阈值给 `matched` 一个确定性
# 判据（由服务端计算，客户端不得传入）。等待容差配置表/版本化后替换。
DEFAULT_RELATIVE_TOLERANCE = Decimal("0.05")

_seq_lock = threading.Lock()


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return _aware(dt).astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _lineage_error(doc_code: str, message: str, legacy_code: str, field: str | None = None) -> BizError:
    """文档错误码 `MAT-LINEAGE-*` 与现有 `MEV-*` 映射（草案推荐 A：主码为文档码）。"""
    details: list[dict] = []
    if field:
        details.append({"field": field})
    details.append({"doc_code": doc_code, "legacy_code": legacy_code})
    return BizError(doc_code, message, 422, details)


async def _scope_allowed(session: AsyncSession, request, ctx: RequestContext) -> list[str] | None:
    allowed = await trace_service._allowed_node_ids(session, request, ctx)
    await trace_service._apply_scope(session, ctx, allowed)
    return allowed


async def _scoped_dataset(
    session: AsyncSession, request, ctx: RequestContext, dataset_id: str
) -> tuple[MevDataset, list[str] | None]:
    allowed = await _scope_allowed(session, request, ctx)
    if allowed == []:
        raise not_found(MODULE_TRC, "数据集")
    dataset = await session.get(MevDataset, dataset_id)
    if dataset is None or (allowed is not None and dataset.node_id not in allowed):
        raise not_found(MODULE_TRC, "数据集")
    if dataset.data_class == "high_value" and not ctx.can("mateval:highvalue"):
        raise forbidden(MODULE_TRC, "mateval:highvalue")
    return dataset, allowed


async def _next_suffix_id(session: AsyncSession, *, advisory_key: str, column, like_prefix: str, width: int = 6) -> str:
    """在锁保护下按 `<prefix><数字>` 的尾段 MAX+1 生成标识（调用方拼前缀）。"""
    if is_postgres():
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": advisory_key})
    else:
        _seq_lock.acquire()
    try:
        rows = await session.execute(select(column).where(column.like(like_prefix + "%")))
        current = 0
        for (value,) in rows:
            tail = str(value)[len(like_prefix) :]
            if tail.isdigit():
                current = max(current, int(tail))
        return f"{like_prefix}{current + 1:0{width}d}"
    finally:
        if not is_postgres():
            _seq_lock.release()


# ── 版本谱系 ────────────────────────────────────────────────────────────────


async def list_versions(session: AsyncSession, request, ctx: RequestContext, dataset_id: str) -> dict:
    dataset, _ = await _scoped_dataset(session, request, ctx, dataset_id)
    rows = (
        (
            await session.execute(
                select(MevDatasetVersion)
                .where(MevDatasetVersion.dataset_id == dataset_id)
                .order_by(MevDatasetVersion.version_no)
            )
        )
        .scalars()
        .all()
    )
    items = [trace_service._version_dict(v) for v in rows]

    nodes: dict[int, dict] = {}
    for v in rows:
        nodes[v.version_no] = {
            "version_no": v.version_no,
            "parent_version_no": v.parent_version_no,
            "children": [],
        }
    roots: list[dict] = []
    for v in rows:
        node = nodes[v.version_no]
        parent = nodes.get(v.parent_version_no) if v.parent_version_no else None
        if parent is not None and parent is not node:
            parent["children"].append(node)
        else:
            roots.append(node)
    return {
        "dataset_id": dataset.dataset_id,
        "current_version_no": dataset.current_version_no,
        "items": items,
        "tree": roots,
    }


async def create_version(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    dataset_id: str,
    payload: DatasetVersionIn,
    idem: tuple[str, str] | None = None,
) -> dict:
    await _scoped_dataset(session, request, ctx, dataset_id)
    # 新接口按 PATCH 契约要求变更摘要与类型；旧 /trace 接口仍走 trace.service 的兼容路径。
    summary = payload.change_summary or payload.change_note
    if not summary or len(summary.strip()) < 10:
        raise biz(
            MODULE_TRC,
            422,
            1,
            "change_summary 长度至少 10 个字符（旧客户端可用 change_note 兜底）",
            [{"field": "change_summary"}],
        )
    if payload.change_type is None:
        raise biz(MODULE_TRC, 422, 1, "change_type 必填", [{"field": "change_type"}])
    # 复用 trace 的版本创建（字段校验、父版本、retract/proof_id、审计/存证/出箱/幂等）
    return await trace_service.create_dataset_version(session, ctx, dataset_id, payload, idem)


# ── 数据级存证 ──────────────────────────────────────────────────────────────


def _proof_dict(p: MevLineageProof) -> dict:
    return {
        "proof_id": p.proof_id,
        "dataset_id": p.dataset_id,
        "dataset_version_no": p.dataset_version_no,
        "merkle_root": p.merkle_root,
        "leaf_count": p.leaf_count,
        "leaf_hashes": p.leaf_hashes,
        "leaf_hashes_uri": p.leaf_hashes_uri,
        "proof_path": p.proof_path,
        "signature": p.signature,
        "signer_id": p.signer_id,
        "tsa_receipt": p.tsa_receipt,
        "notarized_by": p.notarized_by,
        "notarized_at": _iso(p.notarized_at),
        "verify_status": p.verify_status,
        "verified_at": _iso(p.verified_at),
        "verify_detail": p.verify_detail,
        "created_at": _iso(p.created_at),
    }


async def _signer_credential_valid(session: AsyncSession, signer_id: str, now: datetime) -> bool:
    row = (
        await session.execute(
            select(MevCredential.cred_id)
            .where(
                MevCredential.subject_id == signer_id,
                MevCredential.revoked.is_(False),
                or_(MevCredential.expires_at.is_(None), MevCredential.expires_at > now),
            )
            .limit(1)
        )
    ).first()
    return row is not None


def _find_proof_by_id(session: AsyncSession, proof_id: str):
    stmt = (
        select(MevLineageProof)
        .where(MevLineageProof.proof_id == proof_id)
        .order_by(MevLineageProof.notarized_at.desc())
        .limit(1)
    )
    return stmt


async def create_proof(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    payload: ProofCreateIn,
    idem: tuple[str, str] | None = None,
) -> tuple[dict, bool]:
    dataset, _ = await _scoped_dataset(session, request, ctx, payload.dataset_id)

    if payload.dataset_version_no is not None:
        version = (
            (
                await session.execute(
                    select(MevDatasetVersion).where(
                        MevDatasetVersion.dataset_id == payload.dataset_id,
                        MevDatasetVersion.version_no == payload.dataset_version_no,
                    )
                )
            )
            .scalars()
            .first()
        )
        if version is None:
            raise biz(
                MODULE_TRC,
                422,
                1,
                "数据集版本不存在",
                [{"field": "dataset_version_no", "value": payload.dataset_version_no}],
            )

    if payload.leaf_hashes is None and not payload.leaf_hashes_uri:
        raise biz(MODULE_TRC, 422, 1, "leaf_hashes 与 leaf_hashes_uri 至少提供一项", [{"field": "leaf_hashes"}])
    if payload.leaf_hashes is not None:
        if len(payload.leaf_hashes) != payload.leaf_count:
            raise biz(
                MODULE_TRC,
                422,
                1,
                "leaf_hashes 元素数与 leaf_count 不一致",
                [{"field": "leaf_count", "expected": len(payload.leaf_hashes), "actual": payload.leaf_count}],
            )
        try:
            recomputed = proof.dataset_merkle_root(payload.leaf_hashes)
        except ValueError as exc:
            raise biz(MODULE_TRC, 422, 1, f"leaf_hashes 非法：{exc}", [{"field": "leaf_hashes"}]) from exc
        if recomputed != payload.merkle_root:
            raise _lineage_error("MAT-LINEAGE-42101", "Merkle 根复算不一致", "MEV-TRC-42201", field="merkle_root")

    now = _utcnow()
    notarized_at = _aware(payload.notarized_at)
    if notarized_at > now:
        raise biz(MODULE_TRC, 422, 1, "notarized_at 不能晚于当前时间", [{"field": "notarized_at"}])

    # 幂等：同数据集 + 同 Merkle 根回放已有记录（200）
    existing = (
        (
            await session.execute(
                select(MevLineageProof).where(
                    MevLineageProof.dataset_id == payload.dataset_id,
                    MevLineageProof.merkle_root == payload.merkle_root,
                )
            )
        )
        .scalars()
        .first()
    )
    if existing is not None:
        return _proof_dict(existing), False

    if not await _signer_credential_valid(session, payload.signer_id, now):
        raise _lineage_error(
            "MAT-LINEAGE-42102",
            "签名对应凭证不存在、已吊销或已过期",
            "MEV-TRC-42202",
            field="signer_id",
        )

    proof_id = await _next_suffix_id(
        session,
        advisory_key=f"mev:lineage:proof:{notarized_at.strftime('%Y%m%d')}",
        column=MevLineageProof.proof_id,
        like_prefix=f"pf-{notarized_at.strftime('%Y%m%d')}-",
    )
    row = MevLineageProof(
        proof_id=proof_id,
        dataset_id=payload.dataset_id,
        dataset_version_no=payload.dataset_version_no,
        merkle_root=payload.merkle_root,
        leaf_count=payload.leaf_count,
        leaf_hashes=payload.leaf_hashes,
        leaf_hashes_uri=payload.leaf_hashes_uri,
        proof_path=payload.proof_path,
        signature=payload.signature,
        signer_id=payload.signer_id,
        tsa_receipt=payload.tsa_receipt,
        notarized_by=payload.notarized_by,
        notarized_at=notarized_at,
        verify_status="unverified",
        verified_at=None,
        verify_detail={"hash": False, "sig": False, "ts": False, "ver": False},
        created_at=now,
    )
    session.add(row)
    await session.flush()

    await audit.record(
        session,
        action="lineage.proof.create",
        target_type="lineage_proof",
        target_id=proof_id,
        detail={
            "dataset_id": payload.dataset_id,
            "merkle_root": payload.merkle_root,
            "leaf_count": payload.leaf_count,
            "signer_id": payload.signer_id,
        },
        node_id=dataset.node_id,
    )
    await outbox.enqueue(
        session,
        event_type="trace.lineage.proof.created",
        aggregate_type="lineage_proof",
        aggregate_id=proof_id,
        payload={"proof_id": proof_id, "dataset_id": payload.dataset_id, "merkle_root": payload.merkle_root},
    )
    result = _proof_dict(row)
    await trace_service._maybe_save_idem(session, idem, 201, result)
    await session.commit()
    return result, True


async def list_proofs(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    *,
    dataset_id: str | None = None,
    dataset_version_no: int | None = None,
    verify_status: str | None = None,
    signer_id: str | None = None,
    notarized_from: datetime | None = None,
    notarized_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    allowed = await _scope_allowed(session, request, ctx)
    if allowed == []:
        return [], 0
    page = max(1, page)
    page_size = min(max(1, page_size), 200)

    conds = []
    if allowed is not None:
        conds.append(MevDataset.node_id.in_(allowed))
    if not ctx.can("mateval:highvalue"):
        conds.append(MevDataset.data_class != "high_value")
    if dataset_id:
        conds.append(MevLineageProof.dataset_id == dataset_id)
    if dataset_version_no is not None:
        conds.append(MevLineageProof.dataset_version_no == dataset_version_no)
    if verify_status:
        conds.append(MevLineageProof.verify_status == verify_status)
    if signer_id:
        conds.append(MevLineageProof.signer_id == signer_id)
    if notarized_from is not None:
        conds.append(MevLineageProof.notarized_at >= _aware(notarized_from))
    if notarized_to is not None:
        conds.append(MevLineageProof.notarized_at <= _aware(notarized_to))
    cond = and_(*conds)

    base = select(MevLineageProof).join(MevDataset, MevDataset.dataset_id == MevLineageProof.dataset_id).where(cond)
    count_base = (
        select(func.count())
        .select_from(MevLineageProof)
        .join(MevDataset, MevDataset.dataset_id == MevLineageProof.dataset_id)
        .where(cond)
    )
    total = (await session.execute(count_base)).scalar_one()
    rows = (
        (
            await session.execute(
                base.order_by(MevLineageProof.notarized_at.desc(), MevLineageProof.proof_id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_proof_dict(p) for p in rows], int(total)


async def get_proof(session: AsyncSession, request, ctx: RequestContext, proof_id: str) -> dict:
    row = (await session.execute(_find_proof_by_id(session, proof_id))).scalars().first()
    if row is None:
        raise not_found(MODULE_TRC, "存证记录")
    dataset, _ = await _scoped_dataset(session, request, ctx, row.dataset_id)
    data = _proof_dict(row)
    data["dataset"] = {
        "dataset_id": dataset.dataset_id,
        "node_id": dataset.node_id,
        "domain": dataset.domain,
        "title": dataset.title,
        "data_class": dataset.data_class,
        "current_version_no": dataset.current_version_no,
        "current_fingerprint": dataset.current_fingerprint,
    }
    if row.dataset_version_no is not None:
        version = (
            (
                await session.execute(
                    select(MevDatasetVersion).where(
                        MevDatasetVersion.dataset_id == row.dataset_id,
                        MevDatasetVersion.version_no == row.dataset_version_no,
                    )
                )
            )
            .scalars()
            .first()
        )
        data["version"] = trace_service._version_dict(version) if version is not None else None
    else:
        data["version"] = None
    return data


async def proof_merkle_path(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    proof_id: str,
    *,
    leaf_index: int | None = None,
    record_key: str | None = None,
) -> dict:
    """返回单条记录的 Merkle 验证路径。

    有直存叶哈希时按 leaf_index 现算；只有 proof_path/URI 时返回登记路径，
    并明确 `path_source=stored/unavailable`，不把未复算路径冒充实算结果。
    """
    row = (await session.execute(_find_proof_by_id(session, proof_id))).scalars().first()
    if row is None:
        raise not_found(MODULE_TRC, "存证记录")
    await _scoped_dataset(session, request, ctx, row.dataset_id)

    result: dict = {
        "proof_id": row.proof_id,
        "merkle_root": row.merkle_root,
        "leaf_count": row.leaf_count,
        "leaf_index": leaf_index,
        "leaf_hash": None,
        "path": [],
        "path_source": "unavailable",
        "root_matches": None,
        "message": None,
    }

    if leaf_index is not None:
        if not row.leaf_hashes:
            result["message"] = "仅登记叶哈希 URI，无法本地计算路径；请下载证据包或使用登记 proof_path"
            return result
        if leaf_index < 0 or leaf_index >= len(row.leaf_hashes):
            raise biz(
                MODULE_TRC,
                422,
                1,
                "leaf_index 超出叶哈希范围",
                [{"field": "leaf_index", "value": leaf_index, "leaf_count": len(row.leaf_hashes)}],
            )
        recomputed = proof.dataset_merkle_root(row.leaf_hashes)
        result.update(
            {
                "leaf_hash": row.leaf_hashes[leaf_index],
                "path": proof.dataset_merkle_proof(row.leaf_hashes, leaf_index),
                "path_source": "computed",
                "root_matches": recomputed == row.merkle_root,
            }
        )
        return result

    stored = row.proof_path if isinstance(row.proof_path, dict) else {}
    stored_record = stored.get("record_key") if isinstance(stored, dict) else None
    if record_key and stored_record and str(stored_record) != record_key:
        raise biz(
            MODULE_TRC,
            422,
            1,
            "proof_path 的 record_key 与请求不一致",
            [{"field": "record_key", "value": record_key, "stored": str(stored_record)}],
        )
    path = stored.get("path") if isinstance(stored, dict) else None
    if isinstance(path, list) and path:
        result.update(
            {
                "path": path,
                "path_source": "stored",
                "message": "返回登记 proof_path；未在本地复算叶子路径",
            }
        )
        return result

    if row.leaf_hashes:
        result["message"] = "有直存叶哈希时需提供 leaf_index 才能计算路径"
    else:
        result["message"] = "未登记 proof_path，且叶哈希仅有 URI，无法提供路径"
    return result


async def verify_proof(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    proof_id: str,
    payload: ProofVerifyIn,
) -> dict:
    row = (await session.execute(_find_proof_by_id(session, proof_id))).scalars().first()
    if row is None:
        raise not_found(MODULE_TRC, "存证记录")
    dataset, _ = await _scoped_dataset(session, request, ctx, row.dataset_id)

    now = _utcnow()
    failures: list[dict] = []
    hard_failure = False

    # hash：叶哈希可用时复算并与登记根/期望根比对
    hash_ok = False
    if row.leaf_hashes:
        try:
            recomputed = proof.dataset_merkle_root(row.leaf_hashes)
        except ValueError as exc:
            recomputed = None
            failures.append({"code": "MAT-LINEAGE-42101", "stage": "hash", "message": f"叶哈希非法：{exc}"})
            hard_failure = True
        if recomputed is not None:
            if recomputed != row.merkle_root:
                failures.append(
                    {
                        "code": "MAT-LINEAGE-42101",
                        "stage": "hash",
                        "message": "Merkle 根复算不一致",
                        "evidence": {"expected": row.merkle_root, "actual": recomputed},
                    }
                )
                hard_failure = True
            elif payload.expected_root and payload.expected_root != row.merkle_root:
                failures.append(
                    {
                        "code": "MAT-LINEAGE-42101",
                        "stage": "hash",
                        "message": "期望 Merkle 根与登记根不一致",
                        "evidence": {"expected": payload.expected_root, "actual": row.merkle_root},
                    }
                )
                hard_failure = True
            else:
                hash_ok = True
    else:
        failures.append(
            {
                "code": "PROOF_LEAVES_UNAVAILABLE",
                "stage": "hash",
                "message": "仅登记叶哈希 URI，无法本地重算 Merkle 根",
            }
        )

    # ver：字段/版本一致性
    ver_ok = True
    if row.leaf_hashes is not None and len(row.leaf_hashes) != row.leaf_count:
        ver_ok = False
        hard_failure = True
        failures.append(
            {
                "code": "PROOF_LEAF_COUNT_MISMATCH",
                "stage": "ver",
                "message": "leaf_hashes 元素数与 leaf_count 不一致",
            }
        )
    if payload.dataset_version_no is not None and payload.dataset_version_no != row.dataset_version_no:
        ver_ok = False
        hard_failure = True
        failures.append(
            {
                "code": "PROOF_VERSION_MISMATCH",
                "stage": "ver",
                "message": "校验指定的数据集版本与存证记录不一致",
                "evidence": {"expected": payload.dataset_version_no, "actual": row.dataset_version_no},
            }
        )

    # sig：签方凭证当前有效且签名存在（尚无外部验签公钥，未接入时不伪造）
    sig_ok = bool(row.signature) and await _signer_credential_valid(session, row.signer_id, now)
    if not sig_ok:
        hard_failure = True
        failures.append(
            {
                "code": "MAT-LINEAGE-42102",
                "stage": "sig",
                "message": "签名对应凭证不存在、已吊销或已过期",
                "evidence": {"signer_id": row.signer_id},
            }
        )

    # ts：TSA 权威源核验尚未接入，缺失/未接入一律 false
    ts_ok = False
    if row.tsa_receipt is None:
        failures.append({"code": "TSA_RECEIPT_MISSING", "stage": "ts", "message": "未提供 TSA 回执"})
    else:
        failures.append(
            {"code": "TSA_VERIFY_UNAVAILABLE", "stage": "ts", "message": "TSA 权威源核验尚未接入，不能判定时间戳有效"}
        )

    verify_detail = {"hash": bool(hash_ok), "sig": bool(sig_ok), "ts": bool(ts_ok), "ver": bool(ver_ok)}
    if hard_failure:
        status = "fail"
    elif all(verify_detail.values()):
        status = "pass"
    else:
        status = "unverified"

    row.verify_status = status
    row.verified_at = now
    row.verify_detail = verify_detail
    await session.flush()
    await audit.record(
        session,
        action="lineage.proof.verify",
        target_type="lineage_proof",
        target_id=row.proof_id,
        detail={"verify_status": status, "verify_detail": verify_detail, "failures": len(failures)},
        node_id=dataset.node_id,
    )
    await outbox.enqueue(
        session,
        event_type="trace.lineage.proof.verified",
        aggregate_type="lineage_proof",
        aggregate_id=row.proof_id,
        payload={"proof_id": row.proof_id, "dataset_id": row.dataset_id, "verify_status": status},
    )
    await session.commit()
    return {
        "proof_id": row.proof_id,
        "verify_status": status,
        "verified_at": _iso(row.verified_at),
        "verify_detail": verify_detail,
        "failures": failures,
    }


# ── 三类证据交叉核验 ────────────────────────────────────────────────────────


def _cross_check_dict(c: MevLineageCrossCheck) -> dict:
    return {
        "check_id": c.check_id,
        "dataset_id": c.dataset_id,
        "record_key": c.record_key,
        "evidence_kind": c.evidence_kind,
        "evidence_ref": c.evidence_ref,
        "compared_field": c.compared_field,
        "observed": c.observed,
        "expected": c.expected,
        "deviation": float(c.deviation) if c.deviation is not None else None,
        "matched": c.matched,
        "tolerance_profile_ver": c.tolerance_profile_ver,
        "mismatch_detail": c.mismatch_detail,
        "rag_hits": c.rag_hits,
        "verdict": c.verdict,
        "evidence_uri": c.evidence_uri,
        "checked_by": c.checked_by,
        "occurred_at": _iso(c.occurred_at),
    }


def _as_decimal(value) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None


def _compute_deviation_and_match(observed: dict, expected: dict) -> tuple[Decimal | None, bool | None]:
    """相对偏差 = |obs-exp| / |exp|（4 位小数）；服务端据此判定 matched。"""
    obs_val = _as_decimal(observed.get("value") if isinstance(observed, dict) else None)
    exp_val = _as_decimal(expected.get("value") if isinstance(expected, dict) else None)
    if obs_val is None or exp_val is None:
        return None, None
    obs_unit = str(observed.get("unit") or "").strip() if isinstance(observed, dict) else ""
    exp_unit = str(expected.get("unit") or "").strip() if isinstance(expected, dict) else ""
    if obs_unit != exp_unit:
        return None, False
    if exp_val == 0:
        if obs_val == 0:
            return Decimal("0.0000"), True
        return None, False
    deviation = (abs(obs_val - exp_val) / abs(exp_val)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return deviation, deviation <= DEFAULT_RELATIVE_TOLERANCE


async def create_cross_check(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    payload: CrossCheckIn,
    idem: tuple[str, str] | None = None,
) -> dict:
    dataset, _ = await _scoped_dataset(session, request, ctx, payload.dataset_id)

    profile_ver = (payload.tolerance_profile_ver or "").strip()
    if not profile_ver or profile_ver.lower() == "latest":
        raise biz(MODULE_TRC, 422, 1, "tolerance_profile_ver 必填且禁止 latest", [{"field": "tolerance_profile_ver"}])

    if payload.evidence_kind == "literature" and not payload.rag_hits:
        raise biz(MODULE_TRC, 422, 1, "文献类证据必须提供 rag_hits", [{"field": "rag_hits"}])

    deviation, matched = _compute_deviation_and_match(payload.observed, payload.expected)
    if matched is False and not payload.mismatch_detail:
        raise biz(
            MODULE_TRC,
            422,
            1,
            "matched=false 时必须提供 mismatch_detail",
            [{"field": "mismatch_detail"}],
        )

    occurred_at = _aware(payload.occurred_at) if payload.occurred_at is not None else _utcnow()

    # 唯一约束 (dataset_id, record_key, evidence_kind, compared_field, occurred_at) 防重
    dup_conds = [
        MevLineageCrossCheck.dataset_id == payload.dataset_id,
        MevLineageCrossCheck.evidence_kind == payload.evidence_kind,
        MevLineageCrossCheck.occurred_at == occurred_at,
    ]
    dup_conds.append(
        MevLineageCrossCheck.record_key.is_(None)
        if payload.record_key is None
        else MevLineageCrossCheck.record_key == payload.record_key
    )
    dup_conds.append(
        MevLineageCrossCheck.compared_field.is_(None)
        if payload.compared_field is None
        else MevLineageCrossCheck.compared_field == payload.compared_field
    )
    dup = (await session.execute(select(MevLineageCrossCheck).where(and_(*dup_conds)))).scalars().first()
    if dup is not None:
        raise biz(
            MODULE_TRC,
            409,
            1,
            "重复的交叉核验记录",
            [{"field": "occurred_at", "check_id": dup.check_id}],
        )

    check_id = await _next_suffix_id(
        session,
        advisory_key=f"mev:lineage:crosscheck:{occurred_at.strftime('%Y%m%d')}",
        column=MevLineageCrossCheck.check_id,
        like_prefix=f"cc-{occurred_at.strftime('%Y%m%d')}-",
    )
    row = MevLineageCrossCheck(
        check_id=check_id,
        dataset_id=payload.dataset_id,
        record_key=payload.record_key,
        evidence_kind=payload.evidence_kind,
        evidence_ref=payload.evidence_ref,
        compared_field=payload.compared_field,
        observed=payload.observed,
        expected=payload.expected,
        deviation=deviation,
        matched=matched,
        tolerance_profile_ver=profile_ver,
        mismatch_detail=payload.mismatch_detail,
        rag_hits=payload.rag_hits,
        verdict=payload.verdict,
        evidence_uri=payload.evidence_uri,
        checked_by=payload.checked_by,
        occurred_at=occurred_at,
    )
    session.add(row)
    await session.flush()

    await audit.record(
        session,
        action="lineage.cross_check.create",
        target_type="lineage_cross_check",
        target_id=check_id,
        detail={
            "dataset_id": payload.dataset_id,
            "evidence_kind": payload.evidence_kind,
            "verdict": payload.verdict,
            "matched": matched,
        },
        node_id=dataset.node_id,
    )
    await outbox.enqueue(
        session,
        event_type="trace.lineage.cross_check.created",
        aggregate_type="lineage_cross_check",
        aggregate_id=check_id,
        payload={"check_id": check_id, "dataset_id": payload.dataset_id, "evidence_kind": payload.evidence_kind},
    )
    result = _cross_check_dict(row)
    await trace_service._maybe_save_idem(session, idem, 201, result)
    await session.commit()
    return result


async def list_cross_checks(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    *,
    dataset_id: str | None = None,
    record_key: str | None = None,
    evidence_kind: str | None = None,
    verdict: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    allowed = await _scope_allowed(session, request, ctx)
    if allowed == []:
        return [], 0
    page = max(1, page)
    page_size = min(max(1, page_size), 200)

    conds = []
    if allowed is not None:
        conds.append(MevDataset.node_id.in_(allowed))
    if not ctx.can("mateval:highvalue"):
        conds.append(MevDataset.data_class != "high_value")
    if dataset_id:
        conds.append(MevLineageCrossCheck.dataset_id == dataset_id)
    if record_key:
        conds.append(MevLineageCrossCheck.record_key == record_key)
    if evidence_kind:
        conds.append(MevLineageCrossCheck.evidence_kind == evidence_kind)
    if verdict:
        conds.append(MevLineageCrossCheck.verdict == verdict)
    cond = and_(*conds)

    base = (
        select(MevLineageCrossCheck)
        .join(MevDataset, MevDataset.dataset_id == MevLineageCrossCheck.dataset_id)
        .where(cond)
    )
    count_base = (
        select(func.count())
        .select_from(MevLineageCrossCheck)
        .join(MevDataset, MevDataset.dataset_id == MevLineageCrossCheck.dataset_id)
        .where(cond)
    )
    total = (await session.execute(count_base)).scalar_one()
    rows = (
        (
            await session.execute(
                base.order_by(MevLineageCrossCheck.occurred_at.desc(), MevLineageCrossCheck.check_id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_cross_check_dict(c) for c in rows], int(total)


CROSS_CHECK_KINDS = ("exp_record", "calc_log", "literature")


def _summary_verdict(verdicts: list[str], missing: list[str]) -> str:
    """同一对象三类证据：缺任一类或存在 insufficient 时，汇总结论只能是 insufficient。"""
    if missing or "insufficient" in verdicts:
        return "insufficient"
    if "inconsistent" in verdicts:
        return "inconsistent"
    if "partial" in verdicts:
        return "partial"
    return "consistent"


def _summary_matched(values: list[bool | None]) -> bool | None:
    if any(value is False for value in values):
        return False
    if values and all(value is True for value in values):
        return True
    return None


async def cross_check_summary(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    dataset_id: str,
    *,
    record_key: str | None = None,
) -> dict:
    """Q4 证据齐备度：按 (record_key, compared_field) 汇总三类证据覆盖。"""
    dataset, _ = await _scoped_dataset(session, request, ctx, dataset_id)
    conds = [MevLineageCrossCheck.dataset_id == dataset_id]
    if record_key:
        conds.append(MevLineageCrossCheck.record_key == record_key)
    rows = (
        (
            await session.execute(
                select(MevLineageCrossCheck)
                .where(and_(*conds))
                .order_by(MevLineageCrossCheck.occurred_at.desc(), MevLineageCrossCheck.check_id.desc())
            )
        )
        .scalars()
        .all()
    )

    groups: dict[tuple[str | None, str | None], list[MevLineageCrossCheck]] = {}
    for row in rows:
        groups.setdefault((row.record_key, row.compared_field), []).append(row)

    items: list[dict] = []
    for (group_record_key, compared_field), group in groups.items():
        kinds = {row.evidence_kind for row in group}
        missing = [kind for kind in CROSS_CHECK_KINDS if kind not in kinds]
        verdicts = [row.verdict for row in group]
        matched = _summary_matched([row.matched for row in group])
        last_at = max(_aware(row.occurred_at) for row in group)
        items.append(
            {
                "record_key": group_record_key,
                "compared_field": compared_field,
                "evidence_kinds": [kind for kind in CROSS_CHECK_KINDS if kind in kinds],
                "missing_kinds": missing,
                "complete": not missing,
                "verdict": _summary_verdict(verdicts, missing),
                "matched": matched,
                "last_occurred_at": _iso(last_at),
                "checks": [
                    {
                        "check_id": row.check_id,
                        "evidence_kind": row.evidence_kind,
                        "verdict": row.verdict,
                        "matched": row.matched,
                        "occurred_at": _iso(row.occurred_at),
                    }
                    for row in group
                ],
            }
        )

    items.sort(key=lambda item: (item["complete"], item["record_key"] or "", item["compared_field"] or ""))
    complete = sum(1 for item in items if item["complete"])
    return {
        "dataset_id": dataset.dataset_id,
        "total_records": len(items),
        "complete_records": complete,
        "incomplete_records": len(items) - complete,
        "items": items,
    }
