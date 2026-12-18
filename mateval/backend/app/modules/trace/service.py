"""trace 模块业务逻辑（详细设计 §7.2）。

约定：
- 每个业务动作一个事务：函数收 AsyncSession 并负责 commit；批量路径用 SAVEPOINT 做行级隔离；
- 凡查询 MevDataset（及经 dataset 关联的查询）先取数据范围：None 不过滤、[] 全拒、
  ["*dept*"] 按节点归属部门 ∈ 用户部门过滤，并写入行级安全会话变量（set_scope）；
- 标识序号在事务级咨询锁（PG）或进程内锁（SQLite）下按 MAX(序号)+1 分配；
- 幂等：调用方传 (idem_key, req_hash) 时，响应在 commit 前写入 mev_idempotency；
- 存证 / 审计 / 出箱与业务同事务。
"""

from __future__ import annotations

import hashlib
import logging
import threading
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import dataset_scope
from app.common import audit, external_anchor, idempotency, outbox, proof, signing
from app.common.errors import MODULE_TRC, BizError, biz, err, forbidden, not_found
from app.common.hashing import canonical_json, sha256_of
from app.common.objectstore import get_object_store, presign_url
from app.config import get_settings
from app.db.engine import is_postgres, set_scope
from app.models.audit import MevProofAnchor, MevProofBundle, MevProofChain
from app.models.eval import MevEvalReport, MevEvalTask
from app.models.lineage import (
    MevCredential,
    MevDataset,
    MevDatasetVersion,
    MevLineageEdge,
    MevLineageNode,
    MevNodeRegistry,
)
from app.modules.trace.schemas import (
    CredentialIn,
    DatasetRegisterIn,
    DatasetVersionIn,
    LineageEventIn,
    ProofVerifyIn,
    VoidEdgeIn,
)

logger = logging.getLogger("mateval.trace")

MAX_EVENTS_PER_BATCH = 500
MAX_GRAPH_DEPTH = 10
DATASET_SEQ_WIDTH = 6
CRED_SEQ_WIDTH = 6

# 齐备度：七类事件的顺序链与权重（manual 减半）
CHAIN = [
    "collect",
    "extract",
    "clean",
    "crop",
    "denoise",
    "parse",
    "transform",
    "annotate",
    "evaluate",
    "authorize",
    "publish",
]
CHAIN_ORDER = {et: i for i, et in enumerate(CHAIN)}
WEIGHT_FULL = 1.0
WEIGHT_MANUAL = 0.5

# tone 按事件类型：collect/parse→in，transform/annotate→trans，publish/authorize→out，evaluate→warn
_TONE_BY_EVENT = {
    "collect": "in",
    "extract": "in",
    "clean": "trans",
    "crop": "trans",
    "denoise": "trans",
    "parse": "in",
    "transform": "trans",
    "annotate": "trans",
    "publish": "out",
    "authorize": "out",
    "evaluate": "warn",
}

# 血缘节点类型推断（引用前缀 → 类型；node_key 约定 <type>:<ref_id>）
_NODE_TYPES = ("dataset", "dataset_version", "record", "document", "model", "report", "credential", "snapshot")

# 序号分配锁：SQLite 无事务级咨询锁，用进程内锁串行化（PG 走 pg_advisory_xact_lock）
_seq_lock = threading.Lock()


# ── 通用小工具 ──────────────────────────────────────────────────────────────


def _uuid_or_none(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def _valid_fingerprint(fp: str) -> bool:
    """^sha256:[0-9a-f]{64}$（与 DDL CHECK 逐字相同）。"""
    if not isinstance(fp, str) or not fp.startswith("sha256:") or len(fp) != 7 + 64:
        return False
    body = fp[7:]
    return body == body.lower() and all(c in "0123456789abcdef" for c in body)


def _infer_node_type(ref: str) -> str:
    if ref.startswith("urn:mat:ds:"):
        return "dataset"
    if ref.startswith("urn:mat:dsver:") or "@v" in ref:
        return "dataset_version"
    if ref.startswith("urn:mat:cred:"):
        return "credential"
    if ref.startswith("mev.evalreport") or ref.startswith("urn:mat:report:"):
        return "report"
    if ref.startswith("mev.snapshot") or ref.startswith("urn:mat:snap:"):
        return "snapshot"
    if ref.startswith("model:"):
        return "model"
    if ref.startswith("doc:") or ref.startswith("document:"):
        return "document"
    return "record"


def _node_key(ref: str) -> str:
    """把任意引用归一为血缘节点键 <type>:<ref_id>（已是键形式则原样返回）。"""
    if ref.split(":", 1)[0] in _NODE_TYPES:
        return ref
    return f"{_infer_node_type(ref)}:{ref}"


async def _maybe_save_idem(session: AsyncSession, idem: tuple[str, str] | None, status_code: int, data: object) -> None:
    """幂等缓存与业务同事务落库（公约：check 命中直接返回缓存，落库前 save）。"""
    if idem:
        await idempotency.save(session, idem_key=idem[0], req_hash=idem[1], status_code=status_code, response=data)


# ── 数据范围 ────────────────────────────────────────────────────────────────


async def _allowed_node_ids(session: AsyncSession, request, ctx: RequestContext) -> list[str] | None:
    """None=不过滤；否则为允许的节点标识列表（可能为空 → 全拒）。

    ["*dept*"] 展开为"节点归属部门 ∈ 用户部门"的节点集合（公约 §数据范围）。
    """
    scope = await dataset_scope(request, ctx)
    if scope is None:
        return None
    if not scope:
        return []
    if scope == ["*dept*"]:
        depts = set(ctx.identity.get("dept_ids") or [])
        if ctx.identity.get("dept_id"):
            depts.add(ctx.identity["dept_id"])
        if not depts:
            return []
        rows = await session.execute(
            select(MevNodeRegistry.node_id).where(MevNodeRegistry.owner_dept_id.in_(list(depts)))
        )
        return list(rows.scalars().all())
    return list(scope)


async def _apply_scope(session: AsyncSession, ctx: RequestContext, node_ids: list[str] | None) -> None:
    """行级安全会话变量（纵深防御；仅 PG 生效）。"""
    await set_scope(
        session,
        is_admin=ctx.is_admin,
        node_ids=node_ids or [],
        can_high_value=ctx.can("mateval:highvalue"),
    )


# ── 序号分配 ────────────────────────────────────────────────────────────────


async def _next_suffix_seq(session: AsyncSession, *, advisory_key: str, column, like_prefix: str) -> int:
    """在锁保护下按某文本列尾段 `:<数字>` 的 MAX+1 返回下一个序号（调用方拼接标识）。"""
    if is_postgres():
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": advisory_key})
    else:
        # SQLite（测试 / 本地）：进程内锁；生产不走 SQLite。
        _seq_lock.acquire()
    try:
        rows = await session.execute(select(column).where(column.like(like_prefix + "%")))
        current = 0
        for (value,) in rows:
            tail = str(value).rsplit(":", 1)[-1]
            if tail.isdigit():
                current = max(current, int(tail))
        return current + 1
    finally:
        if not is_postgres():
            _seq_lock.release()


# ── 数据集 ──────────────────────────────────────────────────────────────────


def _dataset_dict(d: MevDataset, node_name: str | None = None, report: MevEvalReport | None = None) -> dict:
    data = {
        "dataset_id": d.dataset_id,
        "node_id": d.node_id,
        "domain": d.domain,
        "title": d.title,
        "template_ref": d.template_ref,
        "mapping_ref": d.mapping_ref,
        "data_class": d.data_class,
        "license": d.license,
        "status": d.status,
        "eval_lock": d.eval_lock,
        "current_version_no": d.current_version_no,
        "current_fingerprint": d.current_fingerprint,
        "hash_algo": d.hash_algo or "sha256",
        "record_count": d.record_count,
        "size_bytes": d.size_bytes,
        "external_ref": d.external_ref,
        "source_system": d.source_system,
        "source_subject": d.source_subject,
        "sample_object": d.sample_object,
        "instrument_software": d.instrument_software,
        "generation_conditions": d.generation_conditions,
        "raw_record_ref": d.raw_record_ref,
        "processing_version": d.processing_version,
        "six_elements_complete": all(
            bool(getattr(d, key))
            for key in (
                "source_subject",
                "sample_object",
                "instrument_software",
                "generation_conditions",
                "raw_record_ref",
                "processing_version",
            )
        ),
        "registered_at": _iso(d.registered_at),
        "updated_at": _iso(d.updated_at),
    }
    if node_name is not None:
        data["node_name"] = node_name
    if report is not None:
        data["grade"] = report.grade
        data["confidence"] = float(report.confidence) if report.confidence is not None else None
        data["total_score"] = float(report.total_score) if report.total_score is not None else None
        data["limited"] = bool(report.limited)
        data["report_id"] = report.report_id
    return data


def _version_dict(v: MevDatasetVersion) -> dict:
    return {
        "id": v.id,
        "dataset_id": v.dataset_id,
        "version_no": v.version_no,
        "parent_version_no": v.parent_version_no,
        "fingerprint": v.fingerprint,
        "hash_algo": v.hash_algo or "sha256",
        "record_count": v.record_count,
        "size_bytes": v.size_bytes,
        "snapshot_uri": v.snapshot_uri,
        "change_note": v.change_note,
        "change_summary": v.change_summary or v.change_note,
        "change_type": v.change_type,
        "proof_id": v.proof_id,
        "created_by": str(v.registered_by) if v.registered_by else None,
        "created_at": _iso(v.registered_at),
        "registered_at": _iso(v.registered_at),
    }


async def register_dataset(
    session: AsyncSession,
    ctx: RequestContext,
    payload: DatasetRegisterIn,
    idem: tuple[str, str] | None = None,
    *,
    commit: bool = True,
) -> dict:
    """注册数据集：节点必须存在且 active；指纹全局去重；标识按节点+领域六位流水。"""
    if payload.hash_algo not in (None, "sha256"):
        raise biz(MODULE_TRC, 400, 1, "当前仅支持 sha256 指纹算法", [{"field": "hash_algo"}])
    if not _valid_fingerprint(payload.fingerprint):
        raise biz(MODULE_TRC, 400, 1, "指纹格式非法", [{"field": "fingerprint", "pattern": "^sha256:[0-9a-f]{64}$"}])
    if get_settings().require_six_elements:
        missing = [
            field
            for field in (
                "source_subject",
                "sample_object",
                "instrument_software",
                "generation_conditions",
                "raw_record_ref",
                "processing_version",
            )
            if not str(getattr(payload, field, "") or "").strip()
        ]
        if missing:
            raise biz(
                MODULE_TRC,
                422,
                1,
                "数据集注册必须填写六要素（来源主体、样品/计算对象、仪器与软件、生成条件、原始记录、处理版本）",
                [{"field": field} for field in missing],
            )

    node = await session.get(MevNodeRegistry, payload.node_id)
    if node is None or node.status != "active":
        raise biz(MODULE_TRC, 404, 1, "节点不存在或未激活", [{"field": "node_id", "value": payload.node_id}])

    existing = (
        (await session.execute(select(MevDatasetVersion).where(MevDatasetVersion.fingerprint == payload.fingerprint)))
        .scalars()
        .first()
    )
    if existing is not None:
        raise biz(
            MODULE_TRC,
            409,
            1,
            "指纹已注册",
            [{"field": "fingerprint", "dataset_id": existing.dataset_id, "version_no": existing.version_no}],
        )

    seq = await _next_suffix_seq(
        session,
        advisory_key=f"mev:ds:{payload.node_id}:{payload.domain}",
        column=MevDataset.dataset_id,
        like_prefix=f"urn:mat:ds:{payload.node_id}:{payload.domain}:",
    )
    dataset_id = f"urn:mat:ds:{payload.node_id}:{payload.domain}:{seq:0{DATASET_SEQ_WIDTH}d}"
    registered_by = _uuid_or_none(ctx.user_id)
    now = _utcnow()
    dataset = MevDataset(
        dataset_id=dataset_id,
        node_id=payload.node_id,
        domain=payload.domain,
        title=payload.title,
        template_ref=payload.template_ref,
        mapping_ref=payload.mapping_ref,
        data_class=payload.data_class,
        license=payload.license,
        status="active",
        eval_lock="none",
        current_version_no=1,
        current_fingerprint=payload.fingerprint,
        hash_algo="sha256",
        record_count=payload.record_count,
        size_bytes=payload.size_bytes,
        external_ref=payload.external_ref,
        source_system=payload.source_system,
        source_subject=payload.source_subject,
        sample_object=payload.sample_object,
        instrument_software=payload.instrument_software,
        generation_conditions=payload.generation_conditions,
        raw_record_ref=payload.raw_record_ref,
        processing_version=payload.processing_version,
        registered_by=registered_by,
        registered_at=now,
        updated_at=now,
    )
    version = MevDatasetVersion(
        dataset_id=dataset_id,
        version_no=1,
        fingerprint=payload.fingerprint,
        hash_algo="sha256",
        record_count=payload.record_count,
        size_bytes=payload.size_bytes,
        snapshot_uri=payload.snapshot_uri,
        change_note=payload.change_note,
        registered_by=registered_by,
    )
    session.add_all([dataset, version])
    await session.flush()

    await proof.append(
        session,
        event_type="dataset.register",
        target_type="dataset",
        target_id=dataset_id,
        payload_hash=sha256_of(
            {
                "dataset_id": dataset_id,
                "node_id": payload.node_id,
                "domain": payload.domain,
                "fingerprint": payload.fingerprint,
                "version_no": 1,
                "data_class": payload.data_class,
            }
        ),
    )
    await audit.record(
        session,
        action="dataset.register",
        target_type="dataset",
        target_id=dataset_id,
        detail={"node_id": payload.node_id, "domain": payload.domain, "fingerprint": payload.fingerprint},
        node_id=payload.node_id,
    )
    await outbox.enqueue(
        session,
        event_type="trace.dataset.registered",
        aggregate_type="dataset",
        aggregate_id=dataset_id,
        payload={
            "dataset_id": dataset_id,
            "node_id": payload.node_id,
            "domain": payload.domain,
            "fingerprint": payload.fingerprint,
            "version_no": 1,
        },
    )

    result = _dataset_dict(dataset)
    result["version_no"] = 1
    await _maybe_save_idem(session, idem, 201, result)
    if commit:
        await session.commit()
    return result


async def list_datasets(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    *,
    page: int = 1,
    page_size: int = 20,
    keyword: str | None = None,
    node_id: str | None = None,
    domain: str | None = None,
    data_class: str | None = None,
    status: str | None = None,
    eval_status: str | None = None,
) -> tuple[list[dict], int]:
    """数据集分页列表：数据范围必过滤；items 带 node_name 与生效报告的 grade/confidence。"""
    allowed = await _allowed_node_ids(session, request, ctx)
    await _apply_scope(session, ctx, allowed)
    if allowed == []:
        return [], 0

    page = max(1, page)
    page_size = min(max(1, page_size), 200)

    conds = []
    if allowed is not None:
        conds.append(MevDataset.node_id.in_(allowed))
    if node_id:
        conds.append(MevDataset.node_id == node_id)
    if domain:
        conds.append(MevDataset.domain == domain)
    if data_class:
        conds.append(MevDataset.data_class == data_class)
    if status:
        conds.append(MevDataset.status == status)
    if keyword:
        like = f"%{keyword}%"
        conds.append(or_(MevDataset.title.ilike(like), MevDataset.dataset_id.ilike(like)))
    if eval_status:
        published = select(MevEvalReport.report_id).where(
            MevEvalReport.dataset_id == MevDataset.dataset_id,
            MevEvalReport.status == "published",
            MevEvalReport.superseded_by.is_(None),
        )
        any_report = select(MevEvalReport.report_id).where(MevEvalReport.dataset_id == MevDataset.dataset_id)
        active_task = select(MevEvalTask.task_id).where(
            MevEvalTask.dataset_id == MevDataset.dataset_id,
            MevEvalTask.status.in_(("pending", "running", "waiting_review", "suspended")),
        )
        if eval_status == "evaluated":
            conds.append(published.exists())
        elif eval_status == "evaluating":
            conds.append(active_task.exists())
        elif eval_status == "unevaluated":
            conds.append(~any_report.exists())
        elif eval_status == "pending_evidence":
            conds.append(any_report.exists() & ~published.exists() & ~active_task.exists())
    cond = and_(*conds)

    total = (await session.execute(select(func.count()).select_from(MevDataset).where(cond))).scalar_one()
    rows = (
        await session.execute(
            select(MevDataset, MevNodeRegistry.name)
            .join(MevNodeRegistry, MevNodeRegistry.node_id == MevDataset.node_id)
            .where(cond)
            .order_by(MevDataset.registered_at.desc(), MevDataset.dataset_id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    active_reports: dict[str, MevEvalReport] = {}
    ids = [d.dataset_id for d, _ in rows]
    if ids:
        reps = (
            await session.execute(
                select(MevEvalReport).where(
                    MevEvalReport.dataset_id.in_(ids),
                    MevEvalReport.status == "published",
                    MevEvalReport.superseded_by.is_(None),
                )
            )
        ).scalars()
        active_reports = {r.dataset_id: r for r in reps}

    items = [_dataset_dict(d, node_name=name, report=active_reports.get(d.dataset_id)) for d, name in rows]
    return items, int(total)


async def dataset_detail(session: AsyncSession, request, ctx: RequestContext, dataset_id: str) -> dict:
    """聚合：{dataset, versions[], credentials[], eval_history[]}；越权按不存在处理（404）。"""
    allowed = await _allowed_node_ids(session, request, ctx)
    await _apply_scope(session, ctx, allowed)
    if allowed == []:
        raise not_found(MODULE_TRC, "数据集")

    dataset = await session.get(MevDataset, dataset_id)
    if dataset is None or (allowed is not None and dataset.node_id not in allowed):
        raise not_found(MODULE_TRC, "数据集")

    versions = (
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
    credentials = (
        (
            await session.execute(
                select(MevCredential)
                .where(MevCredential.subject_id == dataset_id)
                .order_by(MevCredential.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    reports = (
        (
            await session.execute(
                select(MevEvalReport)
                .where(MevEvalReport.dataset_id == dataset_id)
                .order_by(MevEvalReport.created_at.desc())
            )
        )
        .scalars()
        .all()
    )

    node = await session.get(MevNodeRegistry, dataset.node_id)
    return {
        "dataset": _dataset_dict(dataset, node_name=node.name if node else None),
        "versions": [_version_dict(v) for v in versions],
        "credentials": [_credential_dict(c) for c in credentials],
        "eval_history": [
            {
                "report_id": r.report_id,
                "task_id": r.task_id,
                "total_score": float(r.total_score) if r.total_score is not None else None,
                "grade": r.grade,
                "confidence": float(r.confidence) if r.confidence is not None else None,
                "status": r.status,
                "published_at": _iso(r.published_at),
                "superseded_by": r.superseded_by,
            }
            for r in reports
        ],
    }


async def create_dataset_version(
    session: AsyncSession,
    ctx: RequestContext,
    dataset_id: str,
    payload: DatasetVersionIn,
    idem: tuple[str, str] | None = None,
) -> dict:
    """New dataset version: fingerprint dup -> 409; update current_*; proof chain + outbox."""
    if payload.hash_algo not in (None, "sha256"):
        raise biz(MODULE_TRC, 400, 1, "当前仅支持 sha256 指纹算法", [{"field": "hash_algo"}])
    if not _valid_fingerprint(payload.fingerprint):
        raise biz(MODULE_TRC, 400, 1, "指纹格式非法", [{"field": "fingerprint", "pattern": "^sha256:[0-9a-f]{64}$"}])

    dataset = await session.get(MevDataset, dataset_id)
    if dataset is None:
        raise not_found(MODULE_TRC, "数据集")

    if payload.change_type == "retract" and not payload.dispute_id:
        raise biz(MODULE_TRC, 422, 1, "retract 变更必须关联 dispute_id", [{"field": "dispute_id"}])
    if payload.change_summary is not None and len(payload.change_summary) < 10:
        raise biz(MODULE_TRC, 422, 1, "change_summary 长度至少 10 个字符", [{"field": "change_summary"}])

    dup = (
        (
            await session.execute(
                select(MevDatasetVersion).where(
                    MevDatasetVersion.dataset_id == dataset_id, MevDatasetVersion.fingerprint == payload.fingerprint
                )
            )
        )
        .scalars()
        .first()
    )
    if dup is not None:
        raise biz(
            MODULE_TRC,
            409,
            1,
            "指纹已注册",
            [{"field": "fingerprint", "dataset_id": dataset_id, "version_no": dup.version_no}],
        )

    next_no = dataset.current_version_no + 1
    parent_no = payload.parent_version_no if payload.parent_version_no is not None else dataset.current_version_no
    if parent_no >= next_no or parent_no < 1:
        raise biz(MODULE_TRC, 422, 1, "parent_version_no 必须指向已有版本", [{"field": "parent_version_no"}])
    parent = (
        (
            await session.execute(
                select(MevDatasetVersion).where(
                    MevDatasetVersion.dataset_id == dataset_id, MevDatasetVersion.version_no == parent_no
                )
            )
        )
        .scalars()
        .first()
    )
    if parent is None:
        raise biz(MODULE_TRC, 422, 1, "parent_version_no 不存在", [{"field": "parent_version_no"}])

    if payload.proof_id:
        proof_row = (
            await session.execute(
                text("SELECT proof_id FROM mev_lineage_proof WHERE proof_id = :pid AND dataset_id = :ds"),
                {"pid": payload.proof_id, "ds": dataset_id},
            )
        ).first()
        if proof_row is None:
            raise biz(MODULE_TRC, 422, 1, "proof_id 不存在或不属于该数据集", [{"field": "proof_id"}])

    version = MevDatasetVersion(
        dataset_id=dataset_id,
        version_no=next_no,
        parent_version_no=parent_no,
        fingerprint=payload.fingerprint,
        hash_algo="sha256",
        record_count=payload.record_count,
        size_bytes=payload.size_bytes,
        snapshot_uri=payload.snapshot_uri,
        change_note=payload.change_note,
        change_summary=payload.change_summary or payload.change_note,
        change_type=payload.change_type,
        proof_id=payload.proof_id,
        registered_by=_uuid_or_none(ctx.user_id),
    )
    session.add(version)
    dataset.current_version_no = next_no
    dataset.current_fingerprint = payload.fingerprint
    dataset.hash_algo = "sha256"
    if payload.record_count is not None:
        dataset.record_count = payload.record_count
    if payload.size_bytes is not None:
        dataset.size_bytes = payload.size_bytes
    dataset.updated_at = _utcnow()
    await session.flush()

    await proof.append(
        session,
        event_type="dataset.version",
        target_type="dataset",
        target_id=dataset_id,
        payload_hash=sha256_of({"dataset_id": dataset_id, "version_no": next_no, "fingerprint": payload.fingerprint}),
    )
    await audit.record(
        session,
        action="dataset.version.create",
        target_type="dataset",
        target_id=dataset_id,
        detail={
            "version_no": next_no,
            "parent_version_no": parent_no,
            "fingerprint": payload.fingerprint,
            "change_type": payload.change_type,
            "proof_id": payload.proof_id,
            "dispute_id": payload.dispute_id,
        },
        node_id=dataset.node_id,
    )
    await outbox.enqueue(
        session,
        event_type="trace.dataset.version.created",
        aggregate_type="dataset",
        aggregate_id=dataset_id,
        payload={
            "dataset_id": dataset_id,
            "version_no": next_no,
            "fingerprint": payload.fingerprint,
            "node_id": dataset.node_id,
        },
    )

    result = _version_dict(version)
    await _maybe_save_idem(session, idem, 201, result)
    await session.commit()
    return result


async def batch_register_datasets(session: AsyncSession, ctx: RequestContext, rows: list[dict]) -> dict:
    """服务通道批量注册（JSON Lines 数组）：逐行成功/拒绝，行间互不影响（SAVEPOINT）。"""
    accepted = 0
    rejected: list[dict] = []
    details: list[dict] = []
    for index, row in enumerate(rows):
        try:
            payload = DatasetRegisterIn.model_validate(row)
        except Exception as exc:  # noqa: BLE001 —— 单行结构不合法只拒该行
            rejected.append({"index": index, "code": "MEV-TRC-40001", "message": _pydantic_message(exc)})
            continue
        try:
            async with session.begin_nested():
                result = await register_dataset(session, ctx, payload, commit=False)
            accepted += 1
            details.append(
                {"index": index, "dataset_id": result["dataset_id"], "version_no": result.get("version_no", 1)}
            )
        except Exception as exc:  # noqa: BLE001 —— 该行业务性拒绝，保存点已回滚
            rejected.append(
                {
                    "index": index,
                    "code": getattr(exc, "code", None) or "MEV-TRC-40001",
                    "message": str(getattr(exc, "message", None) or getattr(exc, "detail", exc))[:300],
                }
            )
    await session.commit()
    return {"accepted": accepted, "rejected": rejected, "details": details}


def _pydantic_message(exc: Exception) -> str:
    """把 pydantic 校验错误压成单行消息（带字段路径）。"""
    errors = getattr(exc, "errors", None)
    if errors:
        try:
            e0 = errors()[0]
            loc = ".".join(str(p) for p in e0.get("loc", [])) or "body"
            return f"{loc}: {e0.get('msg', 'invalid')}"
        except Exception:  # noqa: BLE001
            return "行结构非法"
    return str(exc)[:300]


# ── 标识解析 ────────────────────────────────────────────────────────────────


async def resolve_identifier(session: AsyncSession, identifier: str) -> dict:
    """解析 urn：dataset / dataset_version / credential / lineage_node；未找到 404。"""
    dataset = await session.get(MevDataset, identifier)
    if dataset is not None:
        return {
            "type": "dataset",
            "id": dataset.dataset_id,
            "status": dataset.status,
            "node_id": dataset.node_id,
            "domain": dataset.domain,
            "current_version_no": dataset.current_version_no,
            "current_fingerprint": dataset.current_fingerprint,
        }

    version = await _find_dataset_version(session, identifier)
    if version is not None:
        parent = await session.get(MevDataset, version.dataset_id)
        return {
            "type": "dataset_version",
            "id": f"{version.dataset_id}@v{version.version_no}",
            "status": parent.status if parent else None,
            "node_id": parent.node_id if parent else None,
            "dataset_id": version.dataset_id,
            "version_no": version.version_no,
            "fingerprint": version.fingerprint,
        }

    cred = await session.get(MevCredential, identifier)
    if cred is not None:
        return {
            "type": "credential",
            "id": cred.cred_id,
            "status": _credential_status(cred),
            "node_id": None,
            "subject_type": cred.subject_type,
            "subject_id": cred.subject_id,
            "cred_type": cred.type,
        }

    lnode = await session.get(MevLineageNode, identifier)
    if lnode is None and identifier.split(":", 1)[0] not in _NODE_TYPES:
        # 允许用原始引用解析（自动补类型前缀再查一次）
        lnode = await session.get(MevLineageNode, _node_key(identifier))
    if lnode is not None:
        return {
            "type": "lineage_node",
            "id": lnode.node_key,
            "status": "registered",
            "node_id": lnode.dataset_id,
            "lnode_type": lnode.type,
            "ref_id": lnode.ref_id,
            "fingerprint": lnode.fingerprint,
        }

    raise not_found(MODULE_TRC, "标识")


async def _find_dataset_version(session: AsyncSession, identifier: str) -> MevDatasetVersion | None:
    """支持 <dataset_id>@v<n> 与纯数字（mev_dataset_version.id）两种写法。"""
    if "@v" in identifier:
        dsid, _, tail = identifier.rpartition("@v")
        if not tail.isdigit():
            return None
        return (
            (
                await session.execute(
                    select(MevDatasetVersion).where(
                        MevDatasetVersion.dataset_id == dsid, MevDatasetVersion.version_no == int(tail)
                    )
                )
            )
            .scalars()
            .first()
        )
    if identifier.isdigit():
        return await session.get(MevDatasetVersion, int(identifier))
    return None


# ── 血缘事件 ────────────────────────────────────────────────────────────────


async def _ensure_lineage_node(
    session: AsyncSession, cache: dict[str, MevLineageNode], ref: str, dataset_id: str, fingerprint: str | None
) -> str:
    """自动登记血缘节点（不存在才建），返回归一化节点键。"""
    key = _node_key(ref)
    if key in cache:
        return key
    row = await session.get(MevLineageNode, key)
    if row is None:
        ltype, _, ref_id = key.partition(":")
        row = MevLineageNode(node_key=key, type=ltype, ref_id=ref_id, fingerprint=fingerprint, dataset_id=dataset_id)
        session.add(row)
        await session.flush()
    cache[key] = row
    return key


def _truncate_cache(cache: dict, size: int) -> None:
    """保存点回滚后，把缓存截回进入该行之前的状态（其中新建的节点已不存在）。"""
    if len(cache) > size:
        for k in list(cache)[size:]:
            del cache[k]


async def _edge_payload_hash(event: LineageEventIn, occurred_at: str) -> str:
    """事件规范化载荷哈希：调用方提供则用之，否则按规范化字段复算（幂等与存证共用）。"""
    if event.payload_hash:
        return event.payload_hash
    data = {
        "edge_id": event.edge_id,
        "dataset_id": event.dataset_id,
        "event_type": event.event_type,
        "from_ref": _node_key(event.from_ref),
        "to_ref": _node_key(event.to_ref),
        "operator": event.operator,
        "operator_version": event.operator_version,
        "actor": event.actor,
        "source": event.source,
        "input_fingerprint": event.input_fingerprint,
        "output_fingerprint": event.output_fingerprint,
        "occurred_at": occurred_at,
    }
    if event.sub_type:
        data["sub_type"] = event.sub_type
    return sha256_of(data)


async def ingest_lineage_events(session: AsyncSession, ctx: RequestContext, events: list[dict]) -> dict:
    """单批 ≤500：逐条校验，坏行单独拒绝；edge_id+payload_hash 幂等；指纹不衔接只打标。"""
    if len(events) > MAX_EVENTS_PER_BATCH:
        raise biz(
            MODULE_TRC,
            400,
            1,
            f"单批事件数超过上限 {MAX_EVENTS_PER_BATCH}",
            [{"field": "events", "count": len(events)}],
        )

    accepted = 0
    duplicates = 0
    rejected: list[dict] = []
    lnode_cache: dict[str, MevLineageNode] = {}
    dataset_cache: dict[str, bool] = {}
    seq_counter: int | None = None
    pg_seq = False
    if not is_postgres():
        # SQLite：迁移里的 mev_lineage_edge_seq 不存在，显式给 edge_seq 赋值
        seq_counter = int(
            (await session.execute(text("SELECT COALESCE(MAX(edge_seq), 0) FROM mev_lineage_edge"))).scalar() or 0
        )
    else:
        # PG：ORM 对无 default 的 NOT NULL 列会显式插 NULL、盖掉表上的序列 DEFAULT，
        # 因此每行 INSERT 前显式取号
        pg_seq = True

    for index, raw in enumerate(events):
        cache_mark = (len(lnode_cache), len(dataset_cache))
        try:
            async with session.begin_nested():
                event = LineageEventIn.model_validate(raw)
                payload_hash = await _edge_payload_hash(
                    event, _iso(_aware(event.occurred_at)) if event.occurred_at else _iso(_utcnow())
                )
                if not _valid_fingerprint(payload_hash):
                    raise biz(MODULE_TRC, 400, 1, "payload_hash 格式非法", [{"field": "payload_hash"}])

                if event.dataset_id not in dataset_cache:
                    hit = (
                        await session.execute(
                            select(MevDataset.dataset_id).where(MevDataset.dataset_id == event.dataset_id)
                        )
                    ).first()
                    dataset_cache[event.dataset_id] = hit is not None
                if not dataset_cache[event.dataset_id]:
                    raise biz(MODULE_TRC, 404, 1, "数据集不存在", [{"field": "dataset_id", "value": event.dataset_id}])

                # 幂等：edge_id+payload_hash 相同 → 重复跳过；同 ID 不同哈希 → 该行 409
                prev = (
                    await session.execute(
                        select(MevLineageEdge.payload_hash).where(MevLineageEdge.edge_id == event.edge_id)
                    )
                ).all()
                if any(p == payload_hash for (p,) in prev):
                    duplicates += 1
                    continue
                if prev:
                    raise biz(
                        MODULE_TRC,
                        409,
                        2,
                        "事件 ID 冲突：同 edge_id 不同载荷",
                        [{"field": "edge_id", "value": event.edge_id}],
                    )

                occurred_at = _aware(event.occurred_at) if event.occurred_at else _utcnow()
                from_key = await _ensure_lineage_node(
                    session, lnode_cache, event.from_ref, event.dataset_id, event.input_fingerprint
                )
                to_key = await _ensure_lineage_node(
                    session, lnode_cache, event.to_ref, event.dataset_id, event.output_fingerprint
                )

                # 指纹不衔接：只打标不拒绝（血缘是证据，留下断点比丢掉证据更有用）
                upstream = (
                    await session.execute(
                        select(MevLineageEdge.output_fingerprint)
                        .where(
                            MevLineageEdge.to_ref == from_key,
                            MevLineageEdge.dataset_id == event.dataset_id,
                            MevLineageEdge.voided.is_(False),
                        )
                        .order_by(MevLineageEdge.edge_seq.desc())
                        .limit(1)
                    )
                ).first()
                continuity_broken = upstream is not None and upstream[0] != event.input_fingerprint

                # 受理事件先入存证链取序号，随行一次写入（触发器只允许 void 更新，不可后补 UPDATE）
                proof_seq = await proof.append(
                    session,
                    event_type="lineage.event",
                    target_type="lineage_edge",
                    target_id=event.edge_id,
                    payload_hash=payload_hash,
                )
                edge = MevLineageEdge(
                    edge_id=event.edge_id,
                    dataset_id=event.dataset_id,
                    event_type=event.event_type,
                    sub_type=event.sub_type,
                    from_ref=from_key,
                    to_ref=to_key,
                    operator=event.operator,
                    operator_version=event.operator_version,
                    actor=event.actor,
                    actor_user_id=_uuid_or_none(event.actor_user_id) if event.source == "manual" else None,
                    source=event.source,
                    input_fingerprint=event.input_fingerprint,
                    output_fingerprint=event.output_fingerprint,
                    params_uri=event.params_uri,
                    payload_hash=payload_hash,
                    proof_uri=event.proof_uri,
                    proof_seq=proof_seq,
                    continuity_broken=continuity_broken,
                    occurred_at=occurred_at,
                    reported_by=_uuid_or_none(ctx.user_id),
                )
                if seq_counter is not None:
                    seq_counter += 1
                    edge.edge_seq = seq_counter
                elif pg_seq:
                    edge.edge_seq = int(
                        (await session.execute(text("SELECT nextval('mev_lineage_edge_seq')"))).scalar()
                    )
                session.add(edge)
                await session.flush()
                accepted += 1

                if event.source == "manual":
                    await audit.record(
                        session,
                        action="lineage.event.manual",
                        target_type="lineage_edge",
                        target_id=event.edge_id,
                        detail={
                            "actor_user_id": event.actor_user_id or ctx.user_id,
                            "dataset_id": event.dataset_id,
                            "event_type": event.event_type,
                            "index": index,
                        },
                    )
        except Exception as exc:  # noqa: BLE001 —— 该行拒绝（保存点已回滚），其余照常受理
            logger.warning("血缘事件 #%s 拒绝：%r code=%s", index, exc, getattr(exc, "code", None), exc_info=exc)
            _truncate_cache(lnode_cache, cache_mark[0])
            _truncate_cache(dataset_cache, cache_mark[1])
            rejected.append(
                {
                    "index": index,
                    "code": getattr(exc, "code", None) or "MEV-TRC-40001",
                    "message": f"{type(exc).__name__}: {exc}"[:300],
                }
            )

    await session.commit()
    return {"accepted": accepted, "rejected": rejected, "duplicates": duplicates}


async def list_lineage_events(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    *,
    dataset_id: str | None = None,
    event_type: str | None = None,
    source: str | None = None,
    proof_status: str | None = None,
    keyword: str | None = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    """血缘事件分页：经 dataset 关联，必须应用数据范围。"""
    allowed = await _allowed_node_ids(session, request, ctx)
    await _apply_scope(session, ctx, allowed)
    if allowed == []:
        return [], 0

    page = max(1, page)
    page_size = min(max(1, page_size), 200)

    conds = []
    if allowed is not None:
        conds.append(MevDataset.node_id.in_(allowed))
    if dataset_id:
        conds.append(MevLineageEdge.dataset_id == dataset_id)
    if event_type:
        conds.append(MevLineageEdge.event_type == event_type)
    if source:
        conds.append(MevLineageEdge.source == source)
    if proof_status == "anchored":
        conds.append(MevLineageEdge.proof_seq.is_not(None))
    elif proof_status == "missing":
        conds.append(MevLineageEdge.proof_seq.is_(None))
    elif proof_status == "broken":
        conds.append(MevLineageEdge.continuity_broken.is_(True))
    elif proof_status == "voided":
        conds.append(MevLineageEdge.voided.is_(True))
    if keyword:
        like = f"%{keyword}%"
        conds.append(
            or_(
                MevLineageEdge.edge_id.ilike(like),
                MevLineageEdge.dataset_id.ilike(like),
                MevLineageEdge.input_fingerprint.ilike(like),
                MevLineageEdge.output_fingerprint.ilike(like),
                MevLineageEdge.operator.ilike(like),
            )
        )
    if occurred_from is not None:
        conds.append(MevLineageEdge.occurred_at >= occurred_from)
    if occurred_to is not None:
        conds.append(MevLineageEdge.occurred_at <= occurred_to)
    cond = and_(*conds)

    count_sql = (
        select(func.count())
        .select_from(MevLineageEdge)
        .join(MevDataset, MevDataset.dataset_id == MevLineageEdge.dataset_id)
        .where(cond)
    )
    total = (await session.execute(count_sql)).scalar_one()
    rows = (
        (
            await session.execute(
                select(MevLineageEdge)
                .join(MevDataset, MevDataset.dataset_id == MevLineageEdge.dataset_id)
                .where(cond)
                .order_by(MevLineageEdge.occurred_at.desc(), MevLineageEdge.edge_seq.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )

    items = [
        {
            "edge_seq": e.edge_seq,
            "edge_id": e.edge_id,
            "dataset_id": e.dataset_id,
            "event_type": e.event_type,
            "sub_type": e.sub_type,
            "from_ref": e.from_ref,
            "to_ref": e.to_ref,
            "operator": e.operator,
            "operator_version": e.operator_version,
            "actor": e.actor,
            "source": e.source,
            "input_fingerprint": e.input_fingerprint,
            "output_fingerprint": e.output_fingerprint,
            "payload_hash": e.payload_hash,
            "proof_seq": e.proof_seq,
            "anchored": e.proof_seq is not None,
            "params_uri": e.params_uri,
            "proof_uri": e.proof_uri,
            "continuity_broken": e.continuity_broken,
            "voided": e.voided,
            "void_reason": e.void_reason,
            "occurred_at": _iso(e.occurred_at),
            "received_at": _iso(e.received_at),
        }
        for e in rows
    ]
    return items, int(total)


async def void_lineage_edge(session: AsyncSession, ctx: RequestContext, edge_id: str, payload: VoidEdgeIn) -> dict:
    """补偿作废：只打标（voided + void_reason），不物理删除。"""
    rows = (await session.execute(select(MevLineageEdge).where(MevLineageEdge.edge_id == edge_id))).scalars().all()
    if not rows:
        raise not_found(MODULE_TRC, "血缘边")

    updated = 0
    for edge in rows:
        if not edge.voided:
            edge.voided = True
            edge.void_reason = payload.void_reason
            updated += 1
    await audit.record(
        session,
        action="lineage.edge.void",
        target_type="lineage_edge",
        target_id=edge_id,
        detail={"void_reason": payload.void_reason, "updated": updated},
    )
    result = {"edge_id": edge_id, "voided": True, "updated": updated}
    await session.commit()
    return result


# ── 血缘图 ──────────────────────────────────────────────────────────────────


async def lineage_graph(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    *,
    root_id: str,
    direction: str = "both",
    depth: int = 3,
) -> dict:
    """递归 CTE 沿 mev_lineage_edge 展开（递归项带 depth 递增并 WHERE depth < :depth 防环）。"""
    if not root_id:
        raise biz(MODULE_TRC, 400, 1, "root_id 必填", [{"field": "root_id"}])
    if direction not in ("upstream", "downstream", "both"):
        raise biz(MODULE_TRC, 400, 1, "direction 取值非法", [{"field": "direction", "value": direction}])
    if not 1 <= depth <= MAX_GRAPH_DEPTH:
        raise biz(MODULE_TRC, 400, 1, f"depth 取值须为 1..{MAX_GRAPH_DEPTH}", [{"field": "depth", "value": depth}])

    allowed = await _allowed_node_ids(session, request, ctx)
    await _apply_scope(session, ctx, allowed)
    if allowed == []:
        raise not_found(MODULE_TRC, "血缘根节点")

    root_key = _node_key(root_id)
    await _require_root(session, root_id, root_key, allowed)

    on_clause = {
        "both": "(e.from_ref = w.node_key OR e.to_ref = w.node_key)",
        "upstream": "e.to_ref = w.node_key",
        "downstream": "e.from_ref = w.node_key",
    }[direction]
    walk_sql = text(
        f"""
        WITH RECURSIVE walk(node_key, depth) AS (
            SELECT :root, 0
            UNION
            SELECT CASE WHEN e.from_ref = w.node_key THEN e.to_ref ELSE e.from_ref END,
                   w.depth + 1
            FROM walk w
            JOIN mev_lineage_edge e ON {on_clause}
            WHERE e.voided = false AND w.depth < :depth
        )
        SELECT node_key, MIN(depth) AS depth FROM walk GROUP BY node_key
        """
    )
    walk_rows = (await session.execute(walk_sql, {"root": root_key, "depth": depth})).all()
    keys = [k for (k, _) in walk_rows]

    lnodes: dict[str, MevLineageNode] = {}
    if keys:
        for n in (await session.execute(select(MevLineageNode).where(MevLineageNode.node_key.in_(keys)))).scalars():
            lnodes[n.node_key] = n

    ds_ids = [k[len("dataset:") :] for k in keys if k.startswith("dataset:")]
    datasets: dict[str, MevDataset] = {}
    if ds_ids:
        ds_cond = MevDataset.dataset_id.in_(ds_ids)
        if allowed is not None:
            ds_cond = ds_cond & MevDataset.node_id.in_(allowed)
        for d in (await session.execute(select(MevDataset).where(ds_cond))).scalars():
            datasets[d.dataset_id] = d

    edges: list[MevLineageEdge] = []
    if keys:
        sub_cond = and_(
            MevLineageEdge.from_ref.in_(keys),
            MevLineageEdge.to_ref.in_(keys),
            MevLineageEdge.voided.is_(False),
        )
        edges = list((await session.execute(select(MevLineageEdge).where(sub_cond))).scalars())

    # 节点呈现与 tone（tone 取该节点关联事件的链上最晚事件类型）
    events_by_key: dict[str, set[str]] = {}
    for e in edges:
        events_by_key.setdefault(e.from_ref, set()).add(e.event_type)
        events_by_key.setdefault(e.to_ref, set()).add(e.event_type)

    nodes_out: list[dict] = []
    for key in keys:
        ln = lnodes.get(key)
        dsid = key[len("dataset:") :] if key.startswith("dataset:") else None
        ds = datasets.get(dsid) if dsid else None
        if ln is not None:
            label = ln.title or ln.ref_id
            sub = ln.type
        elif ds is not None:
            label = ds.title or ds.dataset_id
            sub = f"dataset · {ds.domain}"
        else:
            ltype, _, ref_id = key.partition(":")
            label = ref_id
            sub = ltype
        nodes_out.append({"key": key, "label": label, "sub": sub, "tone": _node_tone(events_by_key.get(key))})

    edges_out = [{"source": e.from_ref, "target": e.to_ref, "broken": bool(e.continuity_broken)} for e in edges]

    completeness = _completeness(set(datasets), edges)
    return {"root": root_key, "nodes": nodes_out, "edges": edges_out, "completeness": completeness}


def _node_tone(events: set[str] | None) -> str:
    best = "in"
    best_order = -1
    for et in events or set():
        order = CHAIN_ORDER.get(et, -1)
        if order > best_order and et in _TONE_BY_EVENT:
            best_order = order
            best = _TONE_BY_EVENT[et]
    return best


async def _require_root(session: AsyncSession, root_id: str, root_key: str, allowed: list[str] | None) -> None:
    """根必须可解析：血缘节点、数据集或边上出现过的引用，否则 404。"""
    if await session.get(MevLineageNode, root_key) is not None:
        return
    candidate = root_key[8:] if root_key.startswith("dataset:") else root_id  # "dataset:" 长度为 8
    dataset = await session.get(MevDataset, candidate)
    if dataset is not None:
        if allowed is not None and dataset.node_id not in allowed:
            raise not_found(MODULE_TRC, "血缘根节点")
        return
    hit = (
        await session.execute(
            select(MevLineageEdge.edge_id)
            .where(or_(MevLineageEdge.from_ref == root_key, MevLineageEdge.to_ref == root_key))
            .limit(1)
        )
    ).first()
    if hit is None:
        raise not_found(MODULE_TRC, "血缘根节点")


def _completeness(dataset_ids: set[str], edges: list[MevLineageEdge]) -> dict:
    """齐备度：present=已具备且未作废；missing=应具备而未具备；score=Σpresent权重/Σ应有权重。

    应具备：collect/parse/transform/annotate 恒要求；evaluate 在已有 authorize/publish 时要求；
    authorize 在已有 publish 时要求；publish 仅在已有 evaluate 时要求（§7.2）。manual 权重 0.5。
    多数据集子图：score 取均值，present 取交集，missing 取并集。
    """
    per_ds: dict[str, list[MevLineageEdge]] = {dsid: [] for dsid in dataset_ids}
    for e in edges:
        per_ds.setdefault(e.dataset_id, []).append(e)

    scores: list[float] = []
    present_sets: list[set[str]] = []
    missing_union: set[str] = set()
    for ds_edges in per_ds.values():
        by_type: dict[str, list[MevLineageEdge]] = {}
        for e in ds_edges:
            by_type.setdefault(e.event_type, []).append(e)
        present = {et for et, rows in by_type.items() if any(not r.voided for r in rows)}

        def weight(et: str) -> float:
            rows = by_type.get(et) or []  # noqa: B023 —— 闭包与调用同迭代，by_type 取当前值
            manual_only = bool(rows) and all(r.source == "manual" for r in rows)
            return WEIGHT_MANUAL if manual_only else WEIGHT_FULL

        required = set(CHAIN[:4])
        if present & {"authorize", "publish"}:
            required.add("evaluate")
        if "publish" in present:
            required.add("authorize")
        if "evaluate" in present:
            required.add("publish")

        numerator = sum(weight(et) for et in present)
        denominator = sum(weight(et) for et in required)
        scores.append(numerator / denominator if denominator > 0 else 1.0)
        present_sets.append(set(present))
        missing_union |= {et for et in required if et not in present}

    present_all = set.intersection(*present_sets) if present_sets else set()
    ordered = lambda s: sorted(s, key=lambda et: CHAIN_ORDER.get(et, 99))  # noqa: E731
    return {
        "present": ordered(present_all),
        "missing": ordered(missing_union),
        "score": round(sum(scores) / len(scores), 4) if scores else 1.0,
    }


# ── 凭证 ────────────────────────────────────────────────────────────────────


def _credential_status(c: MevCredential) -> str:
    if c.revoked:
        return "revoked"
    if c.expires_at is not None and _aware(c.expires_at) < _utcnow():
        return "expired"
    return "active"


def _credential_dict(c: MevCredential) -> dict:
    return {
        "cred_id": c.cred_id,
        "subject_type": c.subject_type,
        "subject_id": c.subject_id,
        "type": c.type,
        "payload_uri": c.payload_uri,
        "payload_fingerprint": c.payload_fingerprint,
        "issuer_signature": c.issuer_signature,
        "issued_by": c.issued_by,
        "issued_at": _iso(c.issued_at),
        "expires_at": _iso(c.expires_at),
        "revoked": c.revoked,
        "revoked_at": _iso(c.revoked_at),
        "revocation_reason": c.revocation_reason,
        "last_verify": c.last_verify,
        "last_verify_at": _iso(c.last_verify_at),
        "proof_seq": c.proof_seq,
    }


async def create_credential(
    session: AsyncSession, ctx: RequestContext, payload: CredentialIn, idem: tuple[str, str] | None = None
) -> dict:
    """登记凭证：同主体+类型+指纹重复 → 409；载荷可给 URI、仅指纹或直接上传（payload_b64）。"""
    if payload.payload_b64:
        import base64
        import binascii

        try:
            data = base64.b64decode(payload.payload_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise biz(MODULE_TRC, 400, 1, "payload_b64 不是合法的 base64", [{"field": "payload_b64"}]) from exc
        payload_uri, fingerprint = get_object_store().put_bytes("credentials", data)
    elif payload.payload_uri and payload.payload_fingerprint:
        payload_uri, fingerprint = payload.payload_uri, payload.payload_fingerprint
    elif payload.payload_fingerprint:
        # 只有指纹：载荷未入库，URI 以 urn 占位（DB 列非空）
        payload_uri = f"urn:mat:fp:{payload.payload_fingerprint}"
        fingerprint = payload.payload_fingerprint
    else:
        raise biz(MODULE_TRC, 400, 1, "须提供 payload_uri+指纹、仅指纹，或直接上传载荷 payload_b64")
    if not _valid_fingerprint(fingerprint):
        raise biz(MODULE_TRC, 400, 1, "指纹格式非法", [{"field": "payload_fingerprint", "value": fingerprint}])

    dup = (
        (
            await session.execute(
                select(MevCredential).where(
                    MevCredential.subject_id == payload.subject_id,
                    MevCredential.type == payload.type,
                    MevCredential.payload_fingerprint == fingerprint,
                )
            )
        )
        .scalars()
        .first()
    )
    if dup is not None:
        raise biz(
            MODULE_TRC,
            409,
            1,
            "凭证已登记（同主体+类型+指纹）",
            [{"field": "payload_fingerprint", "cred_id": dup.cred_id}],
        )

    seq = await _next_suffix_seq(
        session,
        advisory_key=f"mev:cred:{payload.subject_id}",
        column=MevCredential.cred_id,
        like_prefix=f"urn:mat:cred:{payload.subject_id}:",
    )
    cred_id = f"urn:mat:cred:{payload.subject_id}:{seq:0{CRED_SEQ_WIDTH}d}"
    # 先入存证链取序号，随行一次写入（触发器只允许 void 更新，不可后补 UPDATE）
    proof_seq = await proof.append(
        session,
        event_type="credential.issue",
        target_type="credential",
        target_id=cred_id,
        payload_hash=sha256_of(
            {
                "cred_id": cred_id,
                "subject_type": payload.subject_type,
                "subject_id": payload.subject_id,
                "type": payload.type,
                "payload_fingerprint": fingerprint,
            }
        ),
    )
    cred = MevCredential(
        cred_id=cred_id,
        subject_type=payload.subject_type,
        subject_id=payload.subject_id,
        type=payload.type,
        payload_uri=payload_uri,
        payload_fingerprint=fingerprint,
        issuer_signature=payload.issuer_signature,
        issued_by=payload.issued_by or ctx.user_id or "service",
        issued_at=_aware(payload.issued_at),
        expires_at=_aware(payload.expires_at) if payload.expires_at else None,
        proof_seq=proof_seq,
        created_by=_uuid_or_none(ctx.user_id),
    )
    session.add(cred)
    await session.flush()
    await audit.record(
        session,
        action="credential.issue",
        target_type="credential",
        target_id=cred.cred_id,
        detail={"subject_id": cred.subject_id, "type": cred.type},
    )
    result = _credential_dict(cred)
    await _maybe_save_idem(session, idem, 201, result)
    await session.commit()
    return result


async def list_credentials(
    session: AsyncSession,
    *,
    subject_id: str | None = None,
    subject_type: str | None = None,
    cred_type: str | None = None,
    revoked: bool | None = None,
    status_filter: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    """凭证分页列表（可按有效/临期/过期/吊销与关键字过滤）。"""
    page = max(1, page)
    page_size = min(max(1, page_size), 200)
    conds = []
    if subject_id:
        conds.append(MevCredential.subject_id == subject_id)
    if subject_type:
        conds.append(MevCredential.subject_type == subject_type)
    if cred_type:
        conds.append(MevCredential.type == cred_type)
    if revoked is not None:
        conds.append(MevCredential.revoked.is_(revoked))
    now = _utcnow()
    if status_filter == "revoked":
        conds.append(MevCredential.revoked.is_(True))
    elif status_filter == "expired":
        conds.append(MevCredential.revoked.is_(False))
        conds.append(MevCredential.expires_at.is_not(None))
        conds.append(MevCredential.expires_at < now)
    elif status_filter == "expiring":
        conds.append(MevCredential.revoked.is_(False))
        conds.append(MevCredential.expires_at.is_not(None))
        conds.append(MevCredential.expires_at >= now)
        conds.append(MevCredential.expires_at <= now + timedelta(days=30))
    elif status_filter == "valid":
        conds.append(MevCredential.revoked.is_(False))
        conds.append(or_(MevCredential.expires_at.is_(None), MevCredential.expires_at > now + timedelta(days=30)))
    if keyword:
        like = f"%{keyword}%"
        conds.append(
            or_(
                MevCredential.cred_id.ilike(like),
                MevCredential.subject_id.ilike(like),
                MevCredential.issued_by.ilike(like),
            )
        )
    cond = and_(*conds)

    total = (await session.execute(select(func.count()).select_from(MevCredential).where(cond))).scalar_one()
    rows = (
        (
            await session.execute(
                select(MevCredential)
                .where(cond)
                .order_by(MevCredential.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_credential_dict(c) for c in rows], int(total)


async def credential_detail(session: AsyncSession, cred_id: str) -> dict:
    cred = await session.get(MevCredential, cred_id)
    if cred is None:
        raise not_found(MODULE_TRC, "凭证")
    return _credential_dict(cred)


def credential_sign_payload(cred: MevCredential) -> dict:
    """凭证签名对象字段（二期 §5.3）：签发方对规范化 JSON 的 sha256 签名。"""
    return {
        "subject_type": cred.subject_type,
        "subject_id": cred.subject_id,
        "type": cred.type,
        "payload_fingerprint": cred.payload_fingerprint,
        "issued_by": cred.issued_by,
        "issued_at": _iso(cred.issued_at),
    }


async def verify_credential(session: AsyncSession, ctx: RequestContext, cred_id: str) -> dict:
    """重算载荷指纹、判过期与吊销、验签发方签名 → 写 last_verify（二期 §5.3）。"""
    cred = await session.get(MevCredential, cred_id)
    if cred is None:
        raise not_found(MODULE_TRC, "凭证")

    expired = cred.expires_at is not None and _aware(cred.expires_at) < _utcnow()
    revoked = bool(cred.revoked)
    fingerprint_match: bool | None = None
    store = get_object_store()
    if cred.payload_uri and not cred.payload_uri.startswith(("urn:", "http://", "https://")):
        if store.exists(cred.payload_uri):
            actual = "sha256:" + hashlib.sha256(store.read(cred.payload_uri)).hexdigest()
            fingerprint_match = actual == cred.payload_fingerprint

    # 签名三态：valid / invalid / unknown。unknown（未配置公钥或无签名）不伪造通过。
    sig_ok = signing.verify_with_public_key(
        signing.credential_message(credential_sign_payload(cred)), cred.issuer_signature
    )
    signature_status = "valid" if sig_ok is True else ("invalid" if sig_ok is False else "unknown")

    verified = (not expired) and (not revoked) and (fingerprint_match is not False) and signature_status != "invalid"
    cred.last_verify = {
        "verified": verified,
        "expired": expired,
        "revoked": revoked,
        "fingerprint_match": fingerprint_match,
        "signature": signature_status,
        "checked_by": ctx.user_id or ctx.actor_type,
    }
    cred.last_verify_at = _utcnow()
    await audit.record(
        session,
        action="credential.verify",
        target_type="credential",
        target_id=cred_id,
        detail={"verified": verified, "expired": expired, "revoked": revoked},
    )
    result = {
        "cred_id": cred_id,
        "verified": verified,
        "checks": {
            "expired": expired,
            "revoked": revoked,
            "fingerprint_match": fingerprint_match,
            "signature_present": bool(cred.issuer_signature),
            "signature": signature_status,
        },
        "last_verify": cred.last_verify,
        "last_verify_at": _iso(cred.last_verify_at),
    }
    await session.commit()
    return result


async def revoke_credential(
    session: AsyncSession, ctx: RequestContext, cred_id: str, reason: str, idem: tuple[str, str] | None = None
) -> dict:
    """吊销：理由必填；入链 credential.revoke；审计。已吊销 → 410 MEV-TRC-41001。"""
    cred = await session.get(MevCredential, cred_id)
    if cred is None:
        raise not_found(MODULE_TRC, "凭证")
    if cred.revoked:
        raise biz(MODULE_TRC, 410, 1, "凭证已吊销", [{"field": "cred_id", "value": cred_id}])

    now = _utcnow()
    cred.revoked = True
    cred.revoked_at = now
    cred.revoked_by = _uuid_or_none(ctx.user_id)
    cred.revocation_reason = reason
    await proof.append(
        session,
        event_type="credential.revoke",
        target_type="credential",
        target_id=cred_id,
        payload_hash=sha256_of({"cred_id": cred_id, "reason": reason, "revoked_at": _iso(now)}),
    )
    await audit.record(
        session,
        action="credential.revoke",
        target_type="credential",
        target_id=cred_id,
        detail={"reason": reason},
    )
    result = _credential_dict(cred)
    await _maybe_save_idem(session, idem, 200, result)
    await session.commit()
    return result


# ── 存证证据包 ──────────────────────────────────────────────────────────────


async def verify_proof(session: AsyncSession, ctx: RequestContext, payload: ProofVerifyIn) -> dict:
    """取目标链区间 → proof.verify → 生成证据包入对象存储（kind=proofs）→ 15 分钟下载地址。

    verified = 链完整 且 覆盖区间的锚定存在、锚定头指向区间末行、Merkle 根覆盖区间且按当前行复算
    一致；已签名锚定另验签（§7.2）。区间通常不是从创世行开始，首行 prev_hash 作为边界信任，
    由覆盖锚定批次保证。
    """
    if payload.target_type == "dataset":
        ds = await session.get(MevDataset, payload.target_id)
        if ds is not None and ds.data_class == "high_value" and not ctx.can("mateval:highvalue"):
            raise forbidden(MODULE_TRC, "mateval:highvalue")

    rows = (
        (
            await session.execute(
                select(MevProofChain)
                .where(MevProofChain.target_type == payload.target_type, MevProofChain.target_id == payload.target_id)
                .order_by(MevProofChain.seq)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        raise not_found(MODULE_TRC, "存证记录")

    from_seq, to_seq = rows[0].seq, rows[-1].seq
    chain_ok = await proof.verify(session, from_seq, to_seq)
    anchors = (
        (
            await session.execute(
                select(MevProofAnchor)
                .where(MevProofAnchor.first_seq <= to_seq, MevProofAnchor.last_seq >= from_seq)
                .order_by(MevProofAnchor.first_seq)
            )
        )
        .scalars()
        .all()
    )
    head_ok = bool(anchors)
    merkle_ok = bool(anchors)
    # 签名：未配置密钥或历史锚定未签名 → None（待补）；配置了密钥但验签失败 → False。
    anchor_items = []
    signature_failed = False
    signature_checked = False
    for a in anchors:
        a_hashes = (
            (
                await session.execute(
                    select(MevProofChain.hash)
                    .where(MevProofChain.seq.between(a.first_seq, a.last_seq))
                    .order_by(MevProofChain.seq)
                )
            )
            .scalars()
            .all()
        )
        # 锚定头指向区间末行、Merkle 根覆盖区间全部行；两者都用当前链行复算，能发现锚定后被改写
        anchor_head_ok = bool(a_hashes) and a.head_hash == a_hashes[-1]
        anchor_merkle_ok = bool(a_hashes) and proof.merkle_root(list(a_hashes)) == a.merkle_root
        head_ok = head_ok and anchor_head_ok
        merkle_ok = merkle_ok and anchor_merkle_ok
        sig_ok = signing.verify_signature(a.merkle_root, a.signature, a.signature_alg)
        if sig_ok is False:
            signature_failed = True
        if sig_ok is not None:
            signature_checked = True
        anchor_items.append(
            {
                "anchor_id": a.id,
                "first_seq": a.first_seq,
                "last_seq": a.last_seq,
                "merkle_root": a.merkle_root,
                "head_hash": a.head_hash,
                "head_ok": anchor_head_ok,
                "merkle_ok": anchor_merkle_ok,
                "signature_alg": a.signature_alg,
                "signature": a.signature,
                "signature_ok": sig_ok,
                "anchor_type": a.anchor_type,
                "external_ref": a.external_ref,
                "created_at": _iso(a.created_at),
            }
        )
    signature_status = "invalid" if signature_failed else ("valid" if signature_checked else "missing")
    verified = bool(chain_ok and head_ok and merkle_ok and not signature_failed)

    # 二期 §5.1：跨窗口完整性单独披露，不改变区间结论（历史未全锚定不追溯判负）。
    coverage = await anchor_coverage(session)

    proof_id = f"mev.proof.{uuid.uuid4()}"
    bundle = {
        "proof_id": proof_id,
        "target_type": payload.target_type,
        "target_id": payload.target_id,
        "generated_at": _iso(_utcnow()),
        "interval": {"from_seq": from_seq, "to_seq": to_seq},
        "chain_verified": bool(chain_ok),
        "head_hash_ok": bool(head_ok),
        "merkle_verified": bool(merkle_ok),
        "signature_status": signature_status,
        "verified": verified,
        "full_chain_covered": coverage["full_covered"],
        "gaps": coverage["gaps"],
        "chain_head_seq": coverage["tip"],
        "anchors": anchor_items,
        "timeline": [
            {
                "seq": r.seq,
                "event_type": r.event_type,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "payload_hash": r.payload_hash,
                "prev_hash": r.prev_hash,
                "hash": r.hash,
                "anchor_id": r.anchor_id,
                "created_at": _iso(r.created_at),
            }
            for r in rows
        ],
    }
    store = get_object_store()
    key, _fp = store.put_bytes("proofs", canonical_json(bundle).encode("utf-8"))
    download_url = presign_url(key, store.presign_token(key))

    session.add(
        MevProofBundle(
            proof_id=proof_id,
            target_type=payload.target_type,
            target_id=payload.target_id,
            from_seq=from_seq,
            to_seq=to_seq,
            chain_verified=bool(chain_ok),
            head_hash_ok=bool(head_ok),
            verified=verified,
            anchor_count=len(anchors),
            object_key=key,
            object_fingerprint=_fp,
            created_by=_uuid_or_none(ctx.user_id),
        )
    )
    await audit.record(
        session,
        action="proof.verify",
        target_type=payload.target_type,
        target_id=payload.target_id,
        detail={"proof_id": proof_id, "verified": verified, "from_seq": from_seq, "to_seq": to_seq},
    )
    result = {
        "proof_id": proof_id,
        "verified": verified,
        "download_url": download_url,
        "full_chain_covered": coverage["full_covered"],
        "gaps": coverage["gaps"],
        "chain_head_seq": coverage["tip"],
    }
    await session.commit()
    return result


async def create_anchor(
    session: AsyncSession,
    ctx: RequestContext,
    *,
    from_seq: int | None = None,
    to_seq: int | None = None,
    anchor_type: str = "internal",
    external_ref: str | None = None,
) -> dict:
    """为一个链区间创建锚定批次：Merkle 根 + 头哈希 +（可选）Ed25519 签名。

    缺省区间为「上次锚定之后到链尾」；锚定后回填区间内各行的 anchor_id。
    私钥来自 `MATEVAL_SIGNING_KEY_FILE`，未配置时签名留空并返回 `signature_status=missing`。
    """
    tip = (await session.execute(select(func.max(MevProofChain.seq)))).scalar()
    if tip is None:
        raise not_found(MODULE_TRC, "存证链")
    tip = int(tip)
    if from_seq is None:
        last_anchored = (await session.execute(select(func.max(MevProofAnchor.last_seq)))).scalar()
        from_seq = int(last_anchored or 0) + 1
    end = tip if to_seq is None else int(to_seq)
    if from_seq < 1 or end < from_seq or end > tip:
        raise biz(MODULE_TRC, 422, 1, f"锚定区间不合法：{from_seq}–{end}（链尾 {tip}）")

    # 同一段链行只能属于一个锚定批次：重复或重叠的区间会让 anchor_id 回填互相覆盖，
    # 且唯一约束只挡完全相同区间（重叠的仍会落库）。这里提前判重叠并返回 409，
    # 避免把约束冲突暴露成 500（2026-12-01 现场复现）。
    overlap = (
        await session.execute(
            select(MevProofAnchor.first_seq, MevProofAnchor.last_seq)
            .where(MevProofAnchor.first_seq <= end, MevProofAnchor.last_seq >= from_seq)
            .order_by(MevProofAnchor.first_seq)
            .limit(1)
        )
    ).first()
    if overlap is not None:
        raise biz(
            MODULE_TRC,
            409,
            1,
            f"锚定区间 {from_seq}–{end} 与已有批次 {overlap.first_seq}–{overlap.last_seq} 重叠",
            [{"field": "first_seq", "value": f"{overlap.first_seq}-{overlap.last_seq}"}],
        )

    row_hashes = (
        (
            await session.execute(
                select(MevProofChain.hash).where(MevProofChain.seq.between(from_seq, end)).order_by(MevProofChain.seq)
            )
        )
        .scalars()
        .all()
    )
    if not row_hashes:
        raise not_found(MODULE_TRC, "待锚定存证行")
    root = proof.merkle_root(list(row_hashes))
    head_hash = row_hashes[-1]
    alg, signature = signing.sign(root)

    # 二期 §5.2：外部锚定必须拿到真实回执；未配置/不可达 → 422 且不落批次。
    external_provider: str | None = None
    external_receipt: dict | None = None
    if anchor_type == "external":
        if external_ref:
            external_provider = "manual"
            external_receipt = {"source": "manual", "external_ref": external_ref}
        else:
            try:
                receipt = await external_anchor.submit(root, from_seq=from_seq, to_seq=end)
            except external_anchor.ExternalAnchorUnavailable as exc:
                # 错误码 MEV-TRC-50301（依赖服务不可用）；HTTP 状态按接口约定取 422。
                raise BizError(
                    err(MODULE_TRC, 503, 1),
                    f"外部锚定失败：{exc}",
                    status_code=422,
                    details=[{"field": "anchor_type", "value": "external"}],
                ) from exc
            external_ref = receipt.external_ref
            external_provider = receipt.provider
            external_receipt = receipt.receipt

    anchor = MevProofAnchor(
        first_seq=from_seq,
        last_seq=end,
        merkle_root=root,
        head_hash=head_hash,
        signature_alg=alg,
        signature=signature,
        anchor_type=anchor_type,
        external_ref=external_ref,
        external_provider=external_provider,
        external_receipt=external_receipt,
    )
    session.add(anchor)
    await session.flush()
    await session.execute(
        text("UPDATE mev_proof_chain SET anchor_id = :aid WHERE seq BETWEEN :a AND :b"),
        {"aid": anchor.id, "a": from_seq, "b": end},
    )
    await audit.record(
        session,
        action="proof.anchor",
        target_type="proof_chain",
        target_id=f"{from_seq}-{end}",
        detail={
            "anchor_id": anchor.id,
            "merkle_root": root,
            "head_hash": head_hash,
            "signature_alg": alg,
            "rows": len(row_hashes),
        },
    )
    await session.commit()
    return {
        "anchor_id": anchor.id,
        "first_seq": from_seq,
        "last_seq": end,
        "row_count": len(row_hashes),
        "merkle_root": root,
        "head_hash": head_hash,
        "signature_alg": alg,
        "signature": signature,
        "signature_status": "valid" if signature else "missing",
        "anchor_type": anchor_type,
        "external_ref": external_ref,
        "external_provider": external_provider,
        "external_receipt": external_receipt,
        "created_at": _iso(anchor.created_at),
    }


def _anchor_dict(a: MevProofAnchor) -> dict:
    return {
        "anchor_id": a.id,
        "first_seq": a.first_seq,
        "last_seq": a.last_seq,
        "row_count": max(0, int(a.last_seq) - int(a.first_seq) + 1),
        "merkle_root": a.merkle_root,
        "head_hash": a.head_hash,
        "signature_alg": a.signature_alg,
        "signature": a.signature,
        "signature_status": "valid" if a.signature else "missing",
        "anchor_type": a.anchor_type,
        "external_ref": a.external_ref,
        "external_provider": a.external_provider,
        "external_receipt": a.external_receipt,
        "created_at": _iso(a.created_at),
    }


async def list_anchors(
    session: AsyncSession, *, page: int = 1, page_size: int = 20, anchor_type: str | None = None
) -> tuple[list[dict], int]:
    """锚定批次列表（二期 §5.1）。"""
    conds = []
    if anchor_type:
        conds.append(MevProofAnchor.anchor_type == anchor_type)
    total = int((await session.execute(select(func.count()).select_from(MevProofAnchor).where(*conds))).scalar_one())
    rows = (
        (
            await session.execute(
                select(MevProofAnchor)
                .where(*conds)
                .order_by(MevProofAnchor.first_seq.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_anchor_dict(a) for a in rows], total


async def anchor_coverage(session: AsyncSession) -> dict:
    """全链锚定覆盖（二期 §5.1）：区间连续性、缺口、逐批 Merkle/头/签名复算。"""
    tip_row = (await session.execute(select(func.max(MevProofChain.seq)))).scalar()
    tip = int(tip_row) if tip_row is not None else 0
    anchors = (await session.execute(select(MevProofAnchor).order_by(MevProofAnchor.first_seq))).scalars().all()

    covered_ranges: list[list[int]] = []
    gaps: list[list[int]] = []
    anchors_out: list[dict] = []
    cursor = 1
    signature_failed = False
    verified_any = False
    for a in anchors:
        covered_ranges.append([a.first_seq, a.last_seq])
        if a.first_seq > cursor:
            gaps.append([cursor, a.first_seq - 1])
        cursor = max(cursor, a.last_seq + 1)
        row_hashes = (
            (
                await session.execute(
                    select(MevProofChain.hash)
                    .where(MevProofChain.seq.between(a.first_seq, a.last_seq))
                    .order_by(MevProofChain.seq)
                )
            )
            .scalars()
            .all()
        )
        head_ok = bool(row_hashes) and a.head_hash == row_hashes[-1]
        merkle_ok = bool(row_hashes) and proof.merkle_root(list(row_hashes)) == a.merkle_root
        sig_ok = signing.verify_signature(a.merkle_root, a.signature, a.signature_alg)
        if sig_ok is False:
            signature_failed = True
        if sig_ok is not None:
            verified_any = True
        item = _anchor_dict(a)
        item.update({"head_ok": head_ok, "merkle_ok": merkle_ok, "signature_ok": sig_ok})
        anchors_out.append(item)
    if tip and cursor <= tip:
        gaps.append([cursor, tip])

    return {
        "tip": tip,
        "first_seq": 1 if tip else 0,
        "anchor_count": len(anchors),
        "covered_ranges": covered_ranges,
        "gaps": gaps,
        "full_covered": bool(tip) and not gaps,
        "merkle_ok": all(a.get("merkle_ok") for a in anchors_out) if anchors_out else False,
        "head_ok": all(a.get("head_ok") for a in anchors_out) if anchors_out else False,
        "signature_status": "invalid" if signature_failed else ("valid" if verified_any else "missing"),
        "anchors": anchors_out,
    }


async def list_proofs(
    session: AsyncSession,
    ctx: RequestContext,
    *,
    target_type: str | None = None,
    target_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    """证据包登记列表（按目标回看历次校验）；高值数据集目标需 `mateval:highvalue`。"""
    if target_type == "dataset" and target_id:
        ds = await session.get(MevDataset, target_id)
        if ds is not None and ds.data_class == "high_value" and not ctx.can("mateval:highvalue"):
            raise forbidden(MODULE_TRC, "mateval:highvalue")
    conds = []
    if target_type:
        conds.append(MevProofBundle.target_type == target_type)
    if target_id:
        conds.append(MevProofBundle.target_id == target_id)
    total = int((await session.execute(select(func.count()).select_from(MevProofBundle).where(*conds))).scalar_one())
    rows = (
        (
            await session.execute(
                select(MevProofBundle)
                .where(*conds)
                .order_by(MevProofBundle.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_proof_bundle_dict(r) for r in rows], total


async def get_proof(session: AsyncSession, ctx: RequestContext, proof_id: str) -> dict:
    """证据包详情：登记行 + 对象存储里的整包（时间线与锚定），附 15 分钟下载地址。"""
    row = (
        await session.execute(select(MevProofBundle).where(MevProofBundle.proof_id == proof_id))
    ).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_TRC, "证据包")
    if row.target_type == "dataset":
        ds = await session.get(MevDataset, row.target_id)
        if ds is not None and ds.data_class == "high_value" and not ctx.can("mateval:highvalue"):
            raise forbidden(MODULE_TRC, "mateval:highvalue")

    store = get_object_store()
    import json

    try:
        bundle = json.loads(store.read(row.object_key).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 —— 对象缺失/损坏按 404，不暴露存储细节
        logger.warning("证据包对象不可读（proof_id=%s）：%s", proof_id, exc)
        raise not_found(MODULE_TRC, "证据包对象") from exc
    return {
        **_proof_bundle_dict(row),
        "signature_status": bundle.get("signature_status"),
        "merkle_verified": bundle.get("merkle_verified"),
        "full_chain_covered": bundle.get("full_chain_covered"),
        "gaps": bundle.get("gaps") or [],
        "chain_head_seq": bundle.get("chain_head_seq"),
        "download_url": presign_url(row.object_key, store.presign_token(row.object_key)),
        "bundle": bundle,
    }


def _proof_bundle_dict(row: MevProofBundle) -> dict:
    return {
        "proof_id": row.proof_id,
        "target_type": row.target_type,
        "target_id": row.target_id,
        "from_seq": row.from_seq,
        "to_seq": row.to_seq,
        "chain_verified": bool(row.chain_verified),
        "head_hash_ok": bool(row.head_hash_ok),
        "verified": bool(row.verified),
        "anchor_count": row.anchor_count,
        "object_key": row.object_key,
        "object_fingerprint": row.object_fingerprint,
        "created_by": row.created_by,
        "created_at": _iso(row.created_at),
    }


# ── 引擎命名输入：血缘齐备度与凭证有效率（详细设计 §7.1 口径）───────────────


LINEAGE_CHAIN_TYPES: tuple[str, ...] = ("collect", "parse", "transform", "annotate", "authorize", "publish")


async def lineage_completeness(session: AsyncSession, dataset_id: str) -> dict:
    """血缘齐备度：六环节覆盖比例 × 链连续性；无边返回 score=None（不可评）。"""
    rows = (
        await session.execute(
            select(MevLineageEdge.event_type, MevLineageEdge.continuity_broken).where(
                MevLineageEdge.dataset_id == dataset_id, MevLineageEdge.voided.is_(False)
            )
        )
    ).all()
    total = len(rows)
    if total == 0:
        return {"dataset_id": dataset_id, "total_edges": 0, "covered_types": [], "broken": 0, "score": None}
    covered = {t for (t, _broken) in rows if t in LINEAGE_CHAIN_TYPES}
    broken = sum(1 for (_t, b) in rows if b)
    coverage = len(covered) / len(LINEAGE_CHAIN_TYPES)
    continuity = (total - broken) / total
    return {
        "dataset_id": dataset_id,
        "total_edges": total,
        "covered_types": sorted(covered),
        "broken": broken,
        "score": round(coverage * continuity, 4),
    }


async def credential_validity(session: AsyncSession, dataset_id: str) -> dict:
    """凭证有效率：未撤销且未过期（或长期有效）计有效；rate = valid/total。"""
    now = _utcnow()
    rows = (
        await session.execute(
            select(MevCredential.revoked, MevCredential.expires_at).where(MevCredential.subject_id == dataset_id)
        )
    ).all()
    total = len(rows)
    valid = sum(1 for revoked, expires_at in rows if not revoked and (expires_at is None or expires_at >= now))
    invalid = total - valid
    rate = round(valid / total, 4) if total else None
    return {"subject_id": dataset_id, "total": total, "valid": valid, "invalid": invalid, "rate": rate}
