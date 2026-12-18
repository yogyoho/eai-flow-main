"""AI 生成鉴定服务（详细设计 §7.4）。

一期检测器已接入：数值统计三探针（分布异常/仿真特征/复现一致性，样本源为复现回传
偏差 MevReproDeviation）+ 文本探针框架（LLM 直连；一期无文本样本面 → 不可评）。
全部检测器不可评 → status=failed、错误 MEV-GEN-50301 记录在 detector_scores；
部分可用 → weighted_logit 融合出分，标识与检测结论冲突转人工复核（不自动判负）。
标识核验先做元数据级核验：数据集无显式/隐式标识字段 → compliance=unlabeled。
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Text, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common import audit, outbox
from app.common.errors import MODULE_GEN, biz, not_found
from app.models.aiops import MevGenSplit
from app.models.eval import MevEvalTask
from app.models.gen import MevGenAssay, MevGenAssaySample, MevGenDetectorMetrics
from app.models.lineage import MevDataset
from app.models.meta import MevConfigProfile
from app.modules.gen.schemas import AssayCreate, AssayReview, LabelCheckRequest

DETECTOR_UNAVAILABLE_CODE = "MEV-GEN-50301"
# 缺省检测器配置集（种子见 evalconfig/seed_data.py DETECTOR_GENERAL）
DEFAULT_DETECTOR_PROFILE_ID = "mat.detector.general"
# 标识核验与检测结论互斥 → 人工复核（§7.4：冲突不自动判负）
CONFLICT_GATE_ID = "G2"

BUILTIN_DETECTORS: list[dict[str, Any]] = [
    {
        "detector_id": "text-style-probe",
        "modality": "text",
        "version": "1.0.0",
        "status": "builtin",
        "phase": 1,
        "requires": "llm",
        "description": "风格探针（LLM 直连判定文本合成痕迹）",
    },
    {
        "detector_id": "text-perplexity-probe",
        "modality": "text",
        "version": "1.0.0",
        "status": "builtin",
        "phase": 1,
        "requires": "llm",
        "description": "困惑度探针（LLM logprobs）",
    },
    {
        "detector_id": "text-watermark-verify",
        "modality": "text",
        "version": "0.0.0",
        "status": "not_integrated",
        "phase": 1,
        "description": "水印核验（占位；无水印库）",
    },
    {
        "detector_id": "numeric-distribution-anomaly",
        "modality": "numeric",
        "version": "1.0.0",
        "status": "builtin",
        "phase": 1,
        "description": "分布异常检测（纯统计：小数位规整/重复率/步长均匀/过正态）",
    },
    {
        "detector_id": "numeric-simulation-signature",
        "modality": "numeric",
        "version": "1.0.0",
        "status": "builtin",
        "phase": 1,
        "description": "仿真特征检测（纯统计：单调段/等差步长/过平滑）",
    },
    {
        "detector_id": "numeric-repro-consistency",
        "modality": "numeric",
        "version": "1.0.0",
        "status": "builtin",
        "phase": 1,
        "description": "复现一致性检测（容差内比例越低越可疑）",
    },
    {
        "detector_id": "image-metadata-probe",
        "modality": "image",
        "version": "2.0.0",
        "status": "builtin",
        "phase": 2,
        "optional": True,
        "description": "图像元数据探针（生成器软件标记/相机 EXIF 缺失，PNG/JPEG）",
    },
    {
        "detector_id": "image-frequency-probe",
        "modality": "image",
        "version": "2.0.0",
        "status": "builtin",
        "phase": 2,
        "optional": True,
        "description": "图像频域探针（8×8 DCT 高频能量占比，8 位非隔行 PNG）",
    },
]


def detector_registry() -> list[dict[str, Any]]:
    """检测器清单（GET /gen/detectors）：状态按运行时能力动态标注。

    builtin 检测器若其外部依赖未配置，也如实标注 status=not_integrated（前端
    据此引导配置），如文本探针依赖 LLM 直连（MATEVAL_LLM_BASE_URL/MODEL）。
    """
    from app.common.llm import llm_direct_ready

    llm_ok = llm_direct_ready()
    rows = []
    for d in BUILTIN_DETECTORS:
        row = dict(d)
        if row.get("requires") == "llm" and not llm_ok:
            row["status"] = "not_integrated"
            row["description"] += "；未配置 LLM 直连，不可用"
        rows.append(row)
    return rows


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid_or_none(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError):
        return None


async def _set_rls(session: AsyncSession, ctx: RequestContext) -> None:
    from app.db.engine import set_scope

    await set_scope(session, is_admin=ctx.is_admin, node_ids=[], can_high_value=ctx.can("mateval:highvalue"))


async def dataset_node_filter(session: AsyncSession, request: Any, ctx: RequestContext) -> list[str] | None:
    """None=不过滤；[]=全拒；否则节点标识白名单（"*dept*" 按部门映射展开）。"""
    from app.auth.deps import dataset_scope
    from app.models.lineage import MevNodeRegistry

    node_ids = await dataset_scope(request, ctx)
    if node_ids is None:
        return None
    if not node_ids or node_ids != ["*dept*"]:
        return list(node_ids)
    dept_ids = {u for u in (_uuid_or_none(d) for d in (ctx.identity.get("dept_ids") or [])) if u}
    own = _uuid_or_none(ctx.identity.get("dept_id"))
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


def label_check_for_dataset(ds: MevDataset) -> dict[str, Any]:
    """元数据级标识核验：显式（模板/映射承载的生成声明）与隐式（来源系统/外部引用）。"""
    explicit = [f for f in ("template_ref", "mapping_ref") if getattr(ds, f, None)]
    implicit = [f for f in ("source_system", "external_ref") if getattr(ds, f, None)]
    if explicit:
        compliance = "labeled"
    elif implicit:
        compliance = "partial"
    else:
        compliance = "unlabeled"
    return {
        "level": "metadata_only",
        "explicit": {"present": bool(explicit), "fields": explicit},
        "implicit": {"present": bool(implicit), "fields": implicit},
        "compliance": compliance,
        "checked_at": _now().isoformat(timespec="seconds"),
        "note": "一期仅元数据级核验；记录级哈希、清单签名与水印校验待数据快照接入",
    }


def _assay_dict(row: MevGenAssay) -> dict[str, Any]:
    return {
        "assay_id": row.assay_id,
        "dataset_id": row.dataset_id,
        "dataset_fingerprint": row.dataset_fingerprint,
        "eval_task_id": row.eval_task_id,
        "split_id": row.split_id,
        "modalities": row.modalities,
        "sample_size": row.sample_size,
        "sampling": row.sampling,
        "random_seed": row.random_seed,
        "detector_profile_id": row.detector_profile_id,
        "detector_profile_version": row.detector_profile_version,
        "label_check": row.label_check,
        "detector_scores": row.detector_scores,
        "fusion_score": float(row.fusion_score) if row.fusion_score is not None else None,
        "confidence": float(row.confidence) if row.confidence is not None else None,
        "verdict": row.verdict,
        "synthetic_ratio": float(row.synthetic_ratio) if row.synthetic_ratio is not None else None,
        "ratio_ci": row.ratio_ci,
        "gate_hits": row.gate_hits,
        "review_status": row.review_status,
        "review_decision": row.review_decision,
        "status": row.status,
        "evidence_uri": row.evidence_uri,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "finished_at": row.finished_at,
        "reviewed_by": row.reviewed_by,
        "reviewed_at": row.reviewed_at,
        "duration_ms": _duration_ms(row.created_at, row.finished_at),
    }


def _duration_ms(start: datetime | None, end: datetime | None) -> int | None:
    """耗时毫秒；SQLite 返回 naive、PG 返回 aware，统一按 UTC 处理后再相减。"""
    if start is None or end is None:
        return None

    def _aware(dt: datetime) -> datetime:
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)

    return int((_aware(end) - _aware(start)).total_seconds() * 1000)


async def create_assay(session: AsyncSession, *, ctx: RequestContext, body: AssayCreate) -> dict[str, Any]:
    await _set_rls(session, ctx)
    ds = await session.get(MevDataset, body.dataset_id)
    if ds is None:
        raise not_found(MODULE_GEN, "数据集")
    if body.eval_task_id is not None and await session.get(MevEvalTask, body.eval_task_id) is None:
        raise not_found(MODULE_GEN, "评价任务")
    if body.split_id is not None:
        split = await session.get(MevGenSplit, body.split_id)
        if split is None:
            raise not_found(MODULE_GEN, "划分版本")
        if split.status != "frozen":
            raise biz(
                MODULE_GEN,
                422,
                61,
                "鉴定任务只能使用已冻结的划分",
                [{"field": "split_id", "value": body.split_id}],
            )
        if int((split.check_result or {}).get("violation_count") or 0) > 0:
            raise biz(
                MODULE_GEN,
                422,
                62,
                "划分存在跨集违规，禁止启动鉴定",
                [{"field": "split_id", "value": body.split_id}],
            )

    row = MevGenAssay(
        assay_id=f"mev.genassay.{uuid.uuid4()}",
        dataset_id=body.dataset_id,
        dataset_fingerprint=ds.current_fingerprint,
        eval_task_id=body.eval_task_id,
        split_id=body.split_id,
        modalities=list(body.modalities),
        sample_size=body.sample_size,
        sampling=body.sampling,
        random_seed=secrets.randbits(62),  # 随机种子自动生成并入库
        detector_profile_id=body.detector_profile_id,
        detector_profile_version=body.detector_profile_version,
        label_check=label_check_for_dataset(ds),
        status="running",
        created_by=_uuid_or_none(ctx.user_id),
    )
    session.add(row)
    await session.flush()

    # 阶段二（痕迹检测）：执行可用检测器（数值统计三探针 + 文本探针走 LLM），
    # 全部不可评才失败（MEV-GEN-50301）；部分可用 → 融合出分并按需转人工复核。
    import math

    from app.modules.gen import detectors as det

    profile_id = body.detector_profile_id or DEFAULT_DETECTOR_PROFILE_ID
    profile_version = body.detector_profile_version
    profile = (
        (
            await session.execute(
                select(MevConfigProfile)
                .where(
                    MevConfigProfile.profile_type == "detector",
                    MevConfigProfile.profile_id == profile_id,
                    *([] if profile_version is None else [MevConfigProfile.version == profile_version]),
                    MevConfigProfile.status == "published",
                )
                .order_by(MevConfigProfile.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    if profile is None:
        raise biz(
            MODULE_GEN,
            400,
            1,
            "检测器配置不存在或未发布（缺省组合 mat.detector.general 见配置集种子）",
            [{"field": "detector_profile_id", "value": profile_id}],
        )
    profile_payload = profile.payload or {}
    profile_meta = {"profile_id": profile.profile_id, "version": profile.version}
    row.detector_profile_id = profile.profile_id
    row.detector_profile_version = profile.version

    # 模态展开：mixed → 文本+数值（图像一期无检测器）；请求里指明的单模态按请求
    wanted_modalities: set[str] = set()
    for m in body.modalities:
        if m == "mixed":
            wanted_modalities.update(("text", "numeric", "image"))
        else:
            wanted_modalities.add(m)

    outcomes: list[det.DetectorOutcome] = []
    numeric = await det.load_numeric_samples(session, row.dataset_id)
    if "numeric" in wanted_modalities:
        merged: list[float] = []
        for _metric, xs in numeric["series"].items():
            merged.extend(xs)
        outcomes.append(
            det.DetectorOutcome(
                "numeric-distribution-anomaly",
                "numeric",
                "statistical",
                available=merged is not None and len(merged) >= 8,
                score=det.probe_distribution(merged) if len(merged) >= 8 else None,
                detail={"per_metric": {k: len(v) for k, v in numeric["series"].items()}},
                degraded=None if len(merged) >= 8 else "数值样本不足（<8，需复现回传偏差）",
            )
        )
        outcomes.append(
            det.DetectorOutcome(
                "numeric-simulation-signature",
                "numeric",
                "statistical",
                available=len(merged) >= 8,
                score=det.probe_simulation_signature(merged) if len(merged) >= 8 else None,
                degraded=None if len(merged) >= 8 else "数值样本不足（<8，需复现回传偏差）",
            )
        )
        outcomes.append(
            det.DetectorOutcome(
                "numeric-repro-consistency",
                "numeric",
                "statistical",
                available=numeric["within_ratio"] is not None,
                score=det.probe_repro_consistency(numeric["within_ratio"]),
                detail={"deviation_mean": numeric["deviation_mean"]},
                degraded=None if numeric["within_ratio"] is not None else "无成功复现任务",
            )
        )

    # 文本探针：样本面来自数据快照（二期）；无样本或 LLM 不可用 → 不可评
    if "text" in wanted_modalities:
        from app.modules.data import service as data_service

        text_samples = await data_service.text_samples(session, row.dataset_id)
        llm_chat = None
        try:
            from app.common.llm import chat as llm_chat_fn

            llm_chat = llm_chat_fn
        except Exception:  # noqa: BLE001 —— LLM 未配置走降级
            llm_chat = None
        score, reason, style_detail = await det.probe_text_style(text_samples, llm_chat)
        outcomes.append(
            det.DetectorOutcome(
                "text-style-probe",
                "text",
                "model_based",
                available=score is not None,
                score=score,
                detail=style_detail,
                degraded=reason,
            )
        )
        ppl_score, ppl_reason, ppl_detail = await det.probe_text_perplexity(text_samples, llm_chat)
        outcomes.append(
            det.DetectorOutcome(
                "text-perplexity-probe",
                "text",
                "model_based",
                available=ppl_score is not None,
                score=ppl_score,
                detail=ppl_detail,
                degraded=ppl_reason,
            )
        )

    # 图像探针：样本面来自数据快照（二期）；非 PNG/JPEG 或不可解析按不可评
    if "image" in wanted_modalities:
        from app.modules.data import service as data_service

        image_samples = await data_service.image_samples(session, row.dataset_id)
        meta_score, meta_reason, meta_detail = det.probe_image_metadata(image_samples)
        outcomes.append(
            det.DetectorOutcome(
                "image-metadata-probe",
                "image",
                "statistical",
                available=meta_score is not None,
                score=meta_score,
                detail=meta_detail,
                degraded=meta_reason,
            )
        )
        freq_score, freq_reason, freq_detail = det.probe_image_frequency(image_samples)
        outcomes.append(
            det.DetectorOutcome(
                "image-frequency-probe",
                "image",
                "statistical",
                available=freq_score is not None,
                score=freq_score,
                detail=freq_detail,
                degraded=freq_reason,
            )
        )

    produced = [o for o in outcomes if o.available and o.score is not None]
    degraded = [{"detector_id": o.detector_id, "reason": o.degraded} for o in outcomes if not o.available]

    if not produced:
        # 检测器均不可评 → 失败（口径保留）；assay 行与 degraded 清单留供补齐后复评。
        row.status = "failed"
        row.review_status = "not_required"
        row.detector_scores = {
            "error_code": DETECTOR_UNAVAILABLE_CODE,
            "message": "无可用检测器产出（数值需复现回传偏差；文本需 LLM 直连 + 数据快照）",
            "stage": "detector",
            "requested_modalities": list(body.modalities),
            "degraded": degraded,
            "registry": [d["detector_id"] for d in detector_registry() if d["status"] == "builtin"],
            "failed_at": _now().isoformat(timespec="seconds"),
        }
        row.finished_at = _now()
        await outbox.enqueue(
            session,
            event_type="gen.assay.failed",
            aggregate_type="gen_assay",
            aggregate_id=row.assay_id,
            payload={
                "assay_id": row.assay_id,
                "dataset_id": row.dataset_id,
                "status": "failed",
                "error_code": DETECTOR_UNAVAILABLE_CODE,
            },
            destination="platform",
        )
        await audit.record(
            session,
            action="gen.assay.create",
            target_type="gen_assay",
            target_id=row.assay_id,
            detail={
                "status": "failed",
                "error_code": DETECTOR_UNAVAILABLE_CODE,
                "compliance": row.label_check.get("compliance"),
            },
        )
        await session.commit()
        return _assay_dict(row)

    # 融合（weighted_logit，按配置权重；逐检测器异常已隔离为 degraded）
    fusion = det.fuse(produced, (profile_payload.get("fusion") or {}).get("category_weights"))
    row.fusion_score = fusion
    row.verdict = det.verdict_of(fusion)

    # 置信度：可用检测器数量加分，检测器间分歧（标准差）减分，夹在 [0.1, 0.95]
    scores = [o.score for o in produced]
    mean_s = sum(scores) / len(scores)
    disp = math.sqrt(sum((s - mean_s) ** 2 for s in scores) / len(scores))
    row.confidence = round(min(0.95, max(0.1, 0.4 + 0.2 * min(len(produced), 3) / 3 - 0.3 * disp * 2)), 4)

    # 合成占比（Wilson 95%）：检测器结论 likely/generated 视为合成样本；
    # 有效样本 <30 不给占比（§7.4）——一期检测器粒度样本记数不足 30 时保持 None。
    synthetic_k = sum(1 for o in produced if (o.score or 0) >= det.VERDICT_BANDS["likely"])
    if len(produced) >= 30:
        lo, hi = det.wilson_interval(synthetic_k, len(produced))
        row.synthetic_ratio = round(synthetic_k / len(produced), 4)
        row.ratio_ci = [lo, hi]

    # 门控与复核：标识与检测结论冲突 → 转人工（不自动判负）；标识被篡改按 G2 硬门控记录
    compliance = (row.label_check or {}).get("compliance")
    gate_hits: list[str] = []
    if compliance in ("labeled", "partial") and row.verdict in ("likely", "generated"):
        row.verdict = "conflict"
        row.review_status = "pending_review"
    elif row.verdict == "generated":
        gate_hits.append(CONFLICT_GATE_ID)
    row.gate_hits = gate_hits
    row.status = "succeeded"
    row.detector_scores = {
        "profile": profile_meta,
        "detectors": {o.detector_id: {"score": o.score, "category": o.category, "detail": o.detail} for o in produced},
        "fusion": {"method": "weighted_logit", "score": fusion, "verdict": row.verdict},
        "degraded": degraded,
        "confidence": row.confidence,
    }
    row.finished_at = _now()

    # 样本明细（一期按检测器粒度落 mev_gen_assay_sample；逐记录粒度待数据快照面）
    from sqlalchemy import text as _text

    from app.db.engine import is_postgres

    # 分区表上 ORM 省略列时序列 DEFAULT 不可靠（lineage edge_seq 同因失败过）：PG 显式取号
    if is_postgres():
        for o in produced:
            seq_row = await session.execute(_text("SELECT nextval('mev_gen_assay_sample_seq')"))
            session.add(
                MevGenAssaySample(
                    sample_id=int(seq_row.scalar_one()),
                    assay_id=row.assay_id,
                    sample_key=o.detector_id,
                    modality=o.modality,
                    scores={"score": o.score, "detail": o.detail},
                    machine_verdict=det.verdict_of(o.score),
                )
            )
    else:
        next_sample_id = int(
            (await session.execute(_text("SELECT COALESCE(MAX(sample_id), 0) FROM mev_gen_assay_sample"))).scalar() or 0
        )
        for o in produced:
            next_sample_id += 1
            session.add(
                MevGenAssaySample(
                    sample_id=next_sample_id,
                    assay_id=row.assay_id,
                    sample_key=o.detector_id,
                    modality=o.modality,
                    scores={"score": o.score, "detail": o.detail},
                    machine_verdict=det.verdict_of(o.score),
                )
            )

    await outbox.enqueue(
        session,
        event_type="gen.assay.succeeded",
        aggregate_type="gen_assay",
        aggregate_id=row.assay_id,
        payload={
            "assay_id": row.assay_id,
            "dataset_id": row.dataset_id,
            "status": "succeeded",
            "verdict": row.verdict,
            "fusion_score": row.fusion_score,
            "review_status": row.review_status,
            "degraded": degraded,
        },
        destination="platform",
    )
    await audit.record(
        session,
        action="gen.assay.create",
        target_type="gen_assay",
        target_id=row.assay_id,
        detail={
            "status": row.status,
            "verdict": row.verdict,
            "fusion_score": row.fusion_score,
            "compliance": row.label_check.get("compliance"),
            "degraded": [d["detector_id"] for d in degraded],
        },
    )
    await session.commit()
    return _assay_dict(row)


async def list_assays(
    session: AsyncSession,
    *,
    request: Any,
    ctx: RequestContext,
    page: int,
    page_size: int,
    dataset_id: str | None,
    status: str | None,
    modality: str | None = None,
    verdict: str | None = None,
    review_status: str | None = None,
    keyword: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        return [], 0
    await _set_rls(session, ctx)
    stmt = select(MevGenAssay).join(MevDataset, MevDataset.dataset_id == MevGenAssay.dataset_id)
    count_stmt = (
        select(func.count()).select_from(MevGenAssay).join(MevDataset, MevDataset.dataset_id == MevGenAssay.dataset_id)
    )
    if node_filter is not None:
        stmt = stmt.where(MevDataset.node_id.in_(node_filter))
        count_stmt = count_stmt.where(MevDataset.node_id.in_(node_filter))
    for col, val in (
        (MevGenAssay.dataset_id, dataset_id),
        (MevGenAssay.status, status),
        (MevGenAssay.verdict, verdict),
        (MevGenAssay.review_status, review_status),
    ):
        if val:
            stmt = stmt.where(col == val)
            count_stmt = count_stmt.where(col == val)
    if modality:
        cond = MevGenAssay.modalities.cast(Text).ilike(f"%{modality}%")
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if keyword:
        like = f"%{keyword}%"
        kw = or_(
            MevGenAssay.assay_id.ilike(like),
            MevGenAssay.dataset_id.ilike(like),
            MevDataset.title.ilike(like),
        )
        stmt = stmt.where(kw)
        count_stmt = count_stmt.where(kw)
    total = (await session.execute(count_stmt)).scalar() or 0
    rows = (
        (
            await session.execute(
                stmt.order_by(MevGenAssay.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    items = [_assay_dict(r) for r in rows]
    if items:
        ids = {it["dataset_id"] for it in items}
        titles = {
            d.dataset_id: d.title
            for d in (await session.execute(select(MevDataset).where(MevDataset.dataset_id.in_(ids)))).scalars().all()
        }
        for it in items:
            it["dataset_title"] = titles.get(it["dataset_id"])
    return items, int(total)


async def assay_summary(session: AsyncSession, *, request: Any, ctx: RequestContext) -> dict[str, int]:
    """鉴定页签计数：全部/待复核/冲突待裁定/已完成。"""
    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        return {"all": 0, "pending_review": 0, "conflict": 0, "done": 0}
    await _set_rls(session, ctx)
    stmt = select(MevGenAssay.review_status, MevGenAssay.status, func.count()).select_from(MevGenAssay)
    if node_filter is not None:
        stmt = stmt.join(MevDataset, MevDataset.dataset_id == MevGenAssay.dataset_id).where(
            MevDataset.node_id.in_(node_filter)
        )
    stmt = stmt.group_by(MevGenAssay.review_status, MevGenAssay.status)
    rows = (await session.execute(stmt)).all()
    total = sum(int(n) for _, _, n in rows)
    pending = sum(int(n) for rs, _, n in rows if rs == "pending")
    conflict = sum(int(n) for rs, _, n in rows if rs == "conflict")
    done = sum(int(n) for rs, st, n in rows if rs == "done" or st == "succeeded")
    return {"all": total, "pending_review": pending, "conflict": conflict, "done": done}


async def _visible_assay(session: AsyncSession, *, request: Any, ctx: RequestContext, assay_id: str) -> MevGenAssay:
    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        raise not_found(MODULE_GEN, "鉴定任务")
    stmt = (
        select(MevGenAssay)
        .join(MevDataset, MevDataset.dataset_id == MevGenAssay.dataset_id)
        .where(MevGenAssay.assay_id == assay_id)
    )
    if node_filter is not None:
        stmt = stmt.where(MevDataset.node_id.in_(node_filter))
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_GEN, "鉴定任务")
    return row


async def get_assay(session: AsyncSession, *, request: Any, ctx: RequestContext, assay_id: str) -> dict[str, Any]:
    return _assay_dict(await _visible_assay(session, request=request, ctx=ctx, assay_id=assay_id))


async def list_samples(
    session: AsyncSession,
    *,
    request: Any,
    ctx: RequestContext,
    assay_id: str,
    page: int,
    page_size: int,
) -> tuple[list[dict[str, Any]], int]:
    """一期样本明细为空/占位：检测器接入前 mev_gen_assay_sample 不落行。"""
    await _visible_assay(session, request=request, ctx=ctx, assay_id=assay_id)
    total = (
        await session.execute(
            select(func.count()).select_from(MevGenAssaySample).where(MevGenAssaySample.assay_id == assay_id)
        )
    ).scalar() or 0
    rows = (
        (
            await session.execute(
                select(MevGenAssaySample)
                .where(MevGenAssaySample.assay_id == assay_id)
                .order_by(MevGenAssaySample.sample_id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    items = [
        {
            "sample_id": s.sample_id,
            "assay_id": s.assay_id,
            "sample_key": s.sample_key,
            "modality": s.modality,
            "record_fingerprint": s.record_fingerprint,
            "scores": s.scores,
            "machine_verdict": s.machine_verdict,
            "human_verdict": s.human_verdict,
            "in_review_set": s.in_review_set,
            "evidence_uri": s.evidence_uri,
        }
        for s in rows
    ]
    return items, int(total)


async def review_assay(
    session: AsyncSession, *, ctx: RequestContext, request: Any, assay_id: str, body: AssayReview
) -> dict[str, Any]:
    """人工结论回写（mateval:review）。"""
    row = await _visible_assay(session, request=request, ctx=ctx, assay_id=assay_id)
    row.review_status = "conflict" if body.decision == "confirm_conflict" else "done"
    row.review_decision = {"decision": body.decision, "note": body.note, "human_verdict": body.human_verdict}
    row.reviewed_by = _uuid_or_none(ctx.user_id)
    row.reviewed_at = _now()
    await audit.record(
        session,
        action="gen.assay.review",
        target_type="gen_assay",
        target_id=assay_id,
        detail={"decision": body.decision, "human_verdict": body.human_verdict},
    )
    await session.commit()
    return _assay_dict(row)


async def run_label_check(session: AsyncSession, *, body: LabelCheckRequest) -> dict[str, Any]:
    """同步轻量标识核验：仅元数据级，不落任何鉴定行。"""
    ds = await session.get(MevDataset, body.dataset_id)
    if ds is None:
        raise not_found(MODULE_GEN, "数据集")
    check = label_check_for_dataset(ds)
    return {"dataset_id": body.dataset_id, "dataset_fingerprint": ds.current_fingerprint, "label_check": check}


async def list_detector_metrics(
    session: AsyncSession,
    *,
    page: int,
    page_size: int,
    modality: str | None,
    detector_profile_id: str | None,
) -> tuple[list[dict[str, Any]], int]:
    stmt = select(MevGenDetectorMetrics)
    count_stmt = select(func.count()).select_from(MevGenDetectorMetrics)
    for col, val in (
        (MevGenDetectorMetrics.modality, modality),
        (MevGenDetectorMetrics.detector_profile_id, detector_profile_id),
    ):
        if val:
            stmt = stmt.where(col == val)
            count_stmt = count_stmt.where(col == val)
    total = (await session.execute(count_stmt)).scalar() or 0
    rows = (
        (
            await session.execute(
                stmt.order_by(MevGenDetectorMetrics.computed_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "detector_profile_id": r.detector_profile_id,
            "detector_profile_version": r.detector_profile_version,
            "modality": r.modality,
            "review_set_size": r.review_set_size,
            "tp": r.tp,
            "fp": r.fp,
            "fn": r.fn,
            "tn": r.tn,
            "false_positive_rate": float(r.false_positive_rate),
            "false_negative_rate": float(r.false_negative_rate),
            "computed_at": r.computed_at,
        }
        for r in rows
    ], int(total)
