"""P-07/P-08/P-10/P-12/P-13/P-14 后端服务。"""

from __future__ import annotations

import hashlib
import random
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import audit
from app.common.errors import MODULE_GEN, biz, not_found
from app.models.aiops import (
    MevGenAnomalyRegion,
    MevGenConsistencyCheck,
    MevGenCorpusSample,
    MevGenRobustnessReport,
    MevGenSplit,
    MevGenSplitGroup,
    MevTrainingJob,
)
from app.models.eval import MevReviewTask
from app.modules.aiops.schemas import (
    AnomalyCreateIn,
    AnomalyReviewIn,
    ConsistencyCreateIn,
    CorpusBatchIn,
    RobustnessCreateIn,
    SplitGenerateIn,
    TrainingArtifactIn,
    TrainingJobIn,
)

CATEGORY_LABELS = {
    "real": "真实",
    "ai_generated": "AI 生成",
    "partially_synthetic": "局部合成",
    "processed": "常规处理 / 增强",
}
MODALITY_LABELS = {"image": "图像", "tabular": "表格", "text": "文本"}
LICENSE_LABELS = {"open": "open", "internal_only": "internal-only", "restricted": "restricted"}
SPLIT_TYPES = ("train", "calib", "test")


def _now() -> datetime:
    return datetime.now(UTC)


def _uid(prefix: str) -> str:
    return f"{prefix}-{datetime.now(UTC):%Y%m%d}-{uuid.uuid4().hex[:6]}"


def _actor(ctx: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(getattr(ctx, "user_id", "") or ""))
    except (ValueError, AttributeError, TypeError):
        return None


def _float(value: Any) -> float | None:
    return float(value) if value is not None else None


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else value


def _pct(part: int, total: int) -> float | None:
    return round(part / total, 4) if total else None


def _fingerprint(sample_id: str) -> str:
    return "sha256:" + hashlib.sha256(sample_id.encode("utf-8")).hexdigest()


# ── P-07 样本库 ──────────────────────────────────────────────────────────────


def _sample_dto(row: MevGenCorpusSample) -> dict[str, Any]:
    return {
        "sample_id": row.sample_id,
        "corpus_id": row.corpus_id,
        "modality": row.modality,
        "modality_label": MODALITY_LABELS.get(row.modality, row.modality),
        "category": row.category,
        "category_label": CATEGORY_LABELS.get(row.category, row.category),
        "attribute": row.attribute,
        "source": row.source,
        "batch": row.batch,
        "license": row.license,
        "license_label": LICENSE_LABELS.get(row.license, row.license),
        "fingerprint": row.fingerprint,
        "group_key": row.group_key,
        "in_training": bool(row.in_training),
        "blocked": row.license != "open",
        "status": row.status,
        "created_at": _iso(row.created_at),
    }


async def corpus_summary(session: AsyncSession, corpus_id: str) -> dict[str, Any]:
    rows = (
        (await session.execute(select(MevGenCorpusSample).where(MevGenCorpusSample.corpus_id == corpus_id)))
        .scalars()
        .all()
    )
    total = len(rows)
    categories = {key: 0 for key in CATEGORY_LABELS}
    modalities = {key: 0 for key in MODALITY_LABELS}
    licenses = {key: 0 for key in LICENSE_LABELS}
    batches: dict[str, int] = {}
    sources: dict[str, int] = {}
    fingerprints: dict[str, list[str]] = {}
    for row in rows:
        categories[row.category] = categories.get(row.category, 0) + 1
        modalities[row.modality] = modalities.get(row.modality, 0) + 1
        licenses[row.license] = licenses.get(row.license, 0) + 1
        if row.batch:
            batches[row.batch] = batches.get(row.batch, 0) + 1
        if row.source:
            sources[row.source] = sources.get(row.source, 0) + 1
        if row.fingerprint:
            fingerprints.setdefault(row.fingerprint, []).append(row.sample_id)
    duplicate_groups = [{"fingerprint": fp, "sample_ids": ids} for fp, ids in fingerprints.items() if len(ids) > 1]
    top_sources = sorted(sources.items(), key=lambda item: item[1], reverse=True)[:4]
    return {
        "corpus_id": corpus_id,
        "total": total,
        "categories": categories,
        "category_labels": CATEGORY_LABELS,
        "modalities": modalities,
        "modality_labels": MODALITY_LABELS,
        "licenses": licenses,
        "license_labels": LICENSE_LABELS,
        "batches": batches,
        "sources": [{"source": name, "count": count, "ratio": _pct(count, total)} for name, count in top_sources],
        "single_source_over_40": bool(top_sources and top_sources[0][1] / total > 0.4) if total else False,
        "restricted": licenses.get("restricted", 0),
        "restricted_exceptions": 0,
        "blocked": sum(1 for row in rows if row.license != "open"),
        "in_training": sum(1 for row in rows if row.in_training),
        "duplicate_groups": duplicate_groups,
        "duplicate_count": sum(len(ids) - 1 for ids in (g["sample_ids"] for g in duplicate_groups)),
    }


async def list_corpus_samples(
    session: AsyncSession,
    *,
    corpus_id: str,
    page: int,
    page_size: int,
    modality: str | None = None,
    category: str | None = None,
    license_: str | None = None,
    batch: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    conds = [MevGenCorpusSample.corpus_id == corpus_id]
    if modality:
        conds.append(MevGenCorpusSample.modality == modality)
    if category:
        conds.append(MevGenCorpusSample.category == category)
    if license_:
        conds.append(MevGenCorpusSample.license == license_)
    if batch:
        conds.append(MevGenCorpusSample.batch == batch)
    if status:
        conds.append(MevGenCorpusSample.status == status)
    if keyword:
        like = f"%{keyword.strip()}%"
        conds.append(
            or_(
                MevGenCorpusSample.sample_id.ilike(like),
                MevGenCorpusSample.source.ilike(like),
                MevGenCorpusSample.fingerprint.ilike(like),
            )
        )
    total = int(
        (await session.execute(select(func.count()).select_from(MevGenCorpusSample).where(*conds))).scalar_one()
    )
    rows = (
        (
            await session.execute(
                select(MevGenCorpusSample)
                .where(*conds)
                .order_by(MevGenCorpusSample.created_at.desc(), MevGenCorpusSample.sample_id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_sample_dto(row) for row in rows], total


async def create_corpus_samples(session: AsyncSession, ctx: Any, body: CorpusBatchIn) -> dict[str, Any]:
    inserted = 0
    skipped = 0
    errors: list[dict[str, Any]] = []
    for item in body.samples:
        existing = await session.get(MevGenCorpusSample, item.sample_id)
        if existing is not None:
            skipped += 1
            continue
        try:
            row = MevGenCorpusSample(
                sample_id=item.sample_id,
                corpus_id=body.corpus_id,
                modality=item.modality,
                category=item.category,
                attribute=item.attribute,
                source=item.source,
                batch=item.batch,
                license=item.license,
                fingerprint=item.fingerprint or _fingerprint(item.sample_id),
                group_key=item.group_key,
                in_training=item.in_training,
                status="active",
                meta=item.meta,
                created_at=_now(),
            )
            session.add(row)
            await session.flush()
            inserted += 1
        except Exception as exc:  # noqa: BLE001 - 单行失败不拖垮整批
            errors.append({"sample_id": item.sample_id, "reason": str(exc)[:200]})
    await audit.record(
        session,
        action="gen.corpus.import",
        target_type="gen_corpus",
        target_id=body.corpus_id,
        detail={"inserted": inserted, "skipped": skipped, "errors": len(errors)},
    )
    await session.commit()
    return {"corpus_id": body.corpus_id, "inserted": inserted, "skipped": skipped, "errors": errors}


# ── P-08 划分与泄漏校验 ─────────────────────────────────────────────────────


def _split_dto(row: MevGenSplit) -> dict[str, Any]:
    return {
        "split_id": row.split_id,
        "corpus_id": row.corpus_id,
        "version": row.version,
        "parent_split_id": row.parent_split_id,
        "status": row.status,
        "group_keys": row.group_keys or [],
        "ratios": row.ratios or {},
        "seed": row.seed,
        "min_per_stratum": row.min_per_stratum,
        "sample_count": row.sample_count,
        "excluded_restricted": row.excluded_restricted,
        "merged_duplicates": row.merged_duplicates,
        "check_result": row.check_result or {},
        "proof_no": row.proof_no,
        "frozen_at": _iso(row.frozen_at),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _split_result(groups: list[Any], min_per_stratum: int) -> dict[str, Any]:
    by_group: dict[str, dict[str, int]] = {}
    for group in groups:
        by_group.setdefault(group.group_key, {})[group.split_type] = int(group.sample_count)
    violations: list[dict[str, Any]] = []
    small_groups: list[dict[str, Any]] = []
    for group_key, dist in sorted(by_group.items()):
        if len([v for v in dist.values() if v > 0]) > 1:
            violations.append({"group_key": group_key, "distribution": dist, "samples": sum(dist.values())})
        total = sum(dist.values())
        if total < min_per_stratum:
            small_groups.append({"group_key": group_key, "samples": total, "distribution": dist})
    distribution = {split: 0 for split in SPLIT_TYPES}
    for group in groups:
        distribution[group.split_type] = distribution.get(group.split_type, 0) + int(group.sample_count)
    total = sum(distribution.values())
    return {
        "violations": violations,
        "small_groups": small_groups,
        "distribution": distribution,
        "total": total,
        "violation_count": len(violations),
        "violation_samples": sum(v["samples"] for v in violations),
        "small_group_count": len(small_groups),
        "checked_at": _now().isoformat(),
    }


async def _split_groups(session: AsyncSession, split_id: str) -> list[MevGenSplitGroup]:
    return list(
        (
            await session.execute(
                select(MevGenSplitGroup)
                .where(MevGenSplitGroup.split_id == split_id)
                .order_by(MevGenSplitGroup.group_key, MevGenSplitGroup.split_type)
            )
        )
        .scalars()
        .all()
    )


async def _split_detail(session: AsyncSession, row: MevGenSplit) -> dict[str, Any]:
    groups = await _split_groups(session, row.split_id)
    matrix: dict[str, dict[str, Any]] = {}
    for group in groups:
        entry = matrix.setdefault(group.group_key, {"group_key": group.group_key, "train": 0, "calib": 0, "test": 0})
        entry[group.split_type] = int(group.sample_count)
    data = _split_dto(row)
    data["groups"] = [
        {
            "group_key": group.group_key,
            "split_type": group.split_type,
            "sample_count": int(group.sample_count),
            "sample_ids": group.sample_ids or [],
        }
        for group in groups
    ]
    data["matrix"] = list(matrix.values())
    data["check_result"] = row.check_result or {}
    return data


async def generate_split(session: AsyncSession, ctx: Any, body: SplitGenerateIn) -> dict[str, Any]:
    ratios = {key: float(body.ratios.get(key, 0)) for key in SPLIT_TYPES}
    if any(value < 0 for value in ratios.values()) or abs(sum(ratios.values()) - 1.0) > 0.001:
        raise biz(MODULE_GEN, 422, 71, "划分比例必须非负且合计为 1.00", [{"field": "ratios"}])
    samples = (
        (
            await session.execute(
                select(MevGenCorpusSample).where(
                    MevGenCorpusSample.corpus_id == body.corpus_id,
                    MevGenCorpusSample.status == "active",
                )
            )
        )
        .scalars()
        .all()
    )
    if not samples:
        raise biz(MODULE_GEN, 422, 72, "样本库为空，不能生成划分", [{"field": "corpus_id"}])

    excluded_restricted = sum(1 for row in samples if row.license == "restricted")
    seen: set[str] = set()
    merged_duplicates = 0
    kept: list[MevGenCorpusSample] = []
    for row in samples:
        if row.license == "restricted":
            continue
        if row.fingerprint:
            if row.fingerprint in seen:
                merged_duplicates += 1
                continue
            seen.add(row.fingerprint)
        kept.append(row)
    if not kept:
        raise biz(MODULE_GEN, 422, 73, "排除受限与重复样本后没有可划分样本", [{"field": "corpus_id"}])

    grouped: dict[str, list[MevGenCorpusSample]] = {}
    for row in kept:
        grouped.setdefault(row.group_key or row.sample_id, []).append(row)

    assigned: dict[tuple[str, str], list[str]] = {}
    for group_key, rows in grouped.items():
        rng = random.Random(f"{body.seed}:{group_key}")
        draw = rng.random()
        if draw < ratios["train"]:
            split_type = "train"
        elif draw < ratios["train"] + ratios["calib"]:
            split_type = "calib"
        else:
            split_type = "test"
        assigned.setdefault((group_key, split_type), []).extend(row.sample_id for row in rows)

    max_version = int(
        (
            await session.execute(select(func.max(MevGenSplit.version)).where(MevGenSplit.corpus_id == body.corpus_id))
        ).scalar_one()
        or 0
    )
    split = MevGenSplit(
        split_id=_uid("LV"),
        corpus_id=body.corpus_id,
        version=max_version + 1,
        status="draft",
        group_keys=list(body.group_keys),
        ratios=ratios,
        seed=body.seed,
        min_per_stratum=body.min_per_stratum,
        sample_count=len(kept),
        excluded_restricted=excluded_restricted,
        merged_duplicates=merged_duplicates,
        check_result={},
        created_by=_actor(ctx),
        created_at=_now(),
        updated_at=_now(),
    )
    session.add(split)
    await session.flush()
    for (group_key, split_type), sample_ids in sorted(assigned.items()):
        session.add(
            MevGenSplitGroup(
                split_id=split.split_id,
                group_key=group_key,
                split_type=split_type,
                sample_count=len(sample_ids),
                sample_ids=sample_ids,
            )
        )
    await session.flush()
    groups = await _split_groups(session, split.split_id)
    result = _split_result(groups, body.min_per_stratum)
    split.check_result = result
    split.status = "checked" if result["violation_count"] == 0 else "draft"
    split.updated_at = _now()
    await audit.record(
        session,
        action="gen.split.generate",
        target_type="gen_split",
        target_id=split.split_id,
        detail={"corpus_id": body.corpus_id, "version": split.version},
    )
    await session.commit()
    return await _split_detail(session, split)


async def list_splits(
    session: AsyncSession, *, corpus_id: str | None, page: int, page_size: int
) -> tuple[list[dict[str, Any]], int]:
    conds = []
    if corpus_id:
        conds.append(MevGenSplit.corpus_id == corpus_id)
    total = int((await session.execute(select(func.count()).select_from(MevGenSplit).where(*conds))).scalar_one())
    rows = (
        (
            await session.execute(
                select(MevGenSplit)
                .where(*conds)
                .order_by(MevGenSplit.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_split_dto(row) for row in rows], total


async def get_split(session: AsyncSession, split_id: str) -> dict[str, Any]:
    row = await session.get(MevGenSplit, split_id)
    if row is None:
        raise not_found(MODULE_GEN, "划分版本")
    return await _split_detail(session, row)


async def check_split(session: AsyncSession, split_id: str) -> dict[str, Any]:
    row = await session.get(MevGenSplit, split_id)
    if row is None:
        raise not_found(MODULE_GEN, "划分版本")
    if row.status == "frozen":
        raise biz(MODULE_GEN, 409, 74, "已冻结划分不可重新校验", [{"field": "split_id"}])
    groups = await _split_groups(session, split_id)
    result = _split_result(groups, row.min_per_stratum)
    row.check_result = result
    row.status = "checked" if result["violation_count"] == 0 else "draft"
    row.updated_at = _now()
    await audit.record(
        session,
        action="gen.split.check",
        target_type="gen_split",
        target_id=split_id,
        detail={"violations": result["violation_count"]},
    )
    await session.commit()
    return await _split_detail(session, row)


async def freeze_split(session: AsyncSession, split_id: str, proof_no: str) -> dict[str, Any]:
    row = await session.get(MevGenSplit, split_id)
    if row is None:
        raise not_found(MODULE_GEN, "划分版本")
    if row.status == "frozen":
        return await _split_detail(session, row)
    groups = await _split_groups(session, split_id)
    result = _split_result(groups, row.min_per_stratum)
    if result["violation_count"] > 0:
        raise biz(
            MODULE_GEN,
            409,
            75,
            f"冻结被阻断：检测到 {result['violation_count']} 组跨集违规",
            [{"field": "split_id", "value": split_id}],
        )
    row.check_result = result
    row.status = "frozen"
    row.proof_no = proof_no
    row.frozen_at = _now()
    row.updated_at = _now()
    await audit.record(
        session,
        action="gen.split.freeze",
        target_type="gen_split",
        target_id=split_id,
        detail={"proof_no": proof_no},
    )
    await session.commit()
    return await _split_detail(session, row)


async def move_split_group(
    session: AsyncSession, ctx: Any, split_id: str, group_key: str, target: str, proof_no: str | None
) -> dict[str, Any]:
    row = await session.get(MevGenSplit, split_id)
    if row is None:
        raise not_found(MODULE_GEN, "划分版本")
    if row.status == "frozen":
        raise biz(MODULE_GEN, 409, 76, "已冻结划分不可整组迁移", [{"field": "split_id"}])
    groups = await _split_groups(session, split_id)
    selected = [group for group in groups if group.group_key == group_key]
    if not selected:
        raise not_found(MODULE_GEN, "划分组")

    max_version = int(
        (
            await session.execute(select(func.max(MevGenSplit.version)).where(MevGenSplit.corpus_id == row.corpus_id))
        ).scalar_one()
        or row.version
    )
    new_split = MevGenSplit(
        split_id=_uid("LV"),
        corpus_id=row.corpus_id,
        version=max_version + 1,
        parent_split_id=row.split_id,
        status="draft",
        group_keys=row.group_keys or [],
        ratios=row.ratios or {},
        seed=row.seed,
        min_per_stratum=row.min_per_stratum,
        sample_count=row.sample_count,
        excluded_restricted=row.excluded_restricted,
        merged_duplicates=row.merged_duplicates,
        check_result={},
        created_by=_actor(ctx),
        created_at=_now(),
        updated_at=_now(),
    )
    session.add(new_split)
    await session.flush()

    merged: dict[tuple[str, str], list[str]] = {}
    for group in groups:
        split_type = target if group.group_key == group_key else group.split_type
        merged.setdefault((group.group_key, split_type), []).extend(group.sample_ids or [])
    for (key, split_type), sample_ids in sorted(merged.items()):
        session.add(
            MevGenSplitGroup(
                split_id=new_split.split_id,
                group_key=key,
                split_type=split_type,
                sample_count=len(sample_ids),
                sample_ids=sample_ids,
            )
        )
    await session.flush()
    result = _split_result(await _split_groups(session, new_split.split_id), new_split.min_per_stratum)
    new_split.check_result = result
    new_split.status = "checked" if result["violation_count"] == 0 else "draft"
    new_split.updated_at = _now()
    await audit.record(
        session,
        action="gen.split.move_group",
        target_type="gen_split",
        target_id=new_split.split_id,
        detail={"from": row.split_id, "group_key": group_key, "target": target, "proof_no": proof_no},
    )
    await session.commit()
    return await _split_detail(session, new_split)


# ── P-10 异常区域 ────────────────────────────────────────────────────────────


def _region_dto(row: MevGenAnomalyRegion) -> dict[str, Any]:
    return {
        "region_id": row.region_id,
        "assay_id": row.assay_id,
        "sample_key": row.sample_key,
        "region_type": row.region_type,
        "score": _float(row.score),
        "area_ratio": _float(row.area_ratio),
        "x": row.x,
        "y": row.y,
        "w": row.w,
        "h": row.h,
        "description": row.description,
        "confidence_level": row.confidence_level,
        "mask_uri": row.mask_uri,
        "coords": row.coords,
        "created_at": _iso(row.created_at),
    }


async def list_anomaly_samples(
    session: AsyncSession, *, assay_id: str | None, page: int, page_size: int
) -> tuple[list[dict[str, Any]], int]:
    conds = []
    if assay_id:
        conds.append(MevGenAnomalyRegion.assay_id == assay_id)
    grouped = (
        await session.execute(
            select(
                MevGenAnomalyRegion.sample_key,
                func.count().label("region_count"),
                func.max(MevGenAnomalyRegion.score).label("max_score"),
            )
            .where(*conds)
            .group_by(MevGenAnomalyRegion.sample_key)
            .order_by(func.max(MevGenAnomalyRegion.score).desc())
        )
    ).all()
    total = len(grouped)
    items = [
        {"sample_key": key, "region_count": count, "max_score": _float(score)}
        for key, count, score in grouped[(page - 1) * page_size : page * page_size]
    ]
    return items, total


async def get_anomaly_sample(session: AsyncSession, sample_key: str) -> dict[str, Any]:
    rows = (
        (
            await session.execute(
                select(MevGenAnomalyRegion)
                .where(MevGenAnomalyRegion.sample_key == sample_key)
                .order_by(MevGenAnomalyRegion.score.desc())
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        raise not_found(MODULE_GEN, "异常区域样本")
    regions = [_region_dto(row) for row in rows]
    scores = [item["score"] for item in regions if item["score"] is not None]
    high = sum(1 for item in regions if (item["score"] or 0) >= 0.8)
    medium = sum(1 for item in regions if 0.5 <= (item["score"] or 0) < 0.8)
    low = len(regions) - high - medium
    return {
        "sample_key": sample_key,
        "assay_id": rows[0].assay_id,
        "regions": regions,
        "summary": {
            "region_count": len(regions),
            "high": high,
            "medium": medium,
            "low": low,
            "max_score": max(scores) if scores else None,
            "median_score": sorted(scores)[len(scores) // 2] if scores else None,
            "high_area_ratio": round(
                sum(item["area_ratio"] or 0 for item in regions if (item["score"] or 0) >= 0.8), 4
            ),
        },
    }


async def create_anomaly_regions(session: AsyncSession, ctx: Any, body: AnomalyCreateIn) -> dict[str, Any]:
    inserted = 0
    for item in body.regions:
        score = float(item.score)
        confidence = item.confidence_level or ("high" if score >= 0.8 else "medium" if score >= 0.5 else "low")
        session.add(
            MevGenAnomalyRegion(
                region_id=item.region_id or _uid("rg"),
                assay_id=body.assay_id,
                sample_key=body.sample_key,
                region_type=item.region_type,
                score=item.score,
                area_ratio=item.area_ratio,
                x=item.x,
                y=item.y,
                w=item.w,
                h=item.h,
                description=item.description,
                confidence_level=confidence,
                mask_uri=item.mask_uri,
                coords=item.coords,
                created_at=_now(),
            )
        )
        inserted += 1
    await audit.record(
        session,
        action="gen.anomaly.regions",
        target_type="gen_anomaly_sample",
        target_id=body.sample_key,
        detail={"inserted": inserted, "assay_id": body.assay_id},
    )
    await session.commit()
    return {"sample_key": body.sample_key, "inserted": inserted}


async def review_anomaly_sample(
    session: AsyncSession, ctx: Any, sample_key: str, body: AnomalyReviewIn
) -> dict[str, Any]:
    exists = (
        await session.execute(select(MevGenAnomalyRegion).where(MevGenAnomalyRegion.sample_key == sample_key).limit(1))
    ).scalar_one_or_none()
    if exists is None:
        raise not_found(MODULE_GEN, "异常区域样本")
    now = _now()
    row = MevReviewTask(
        review_id=f"mev.review.{uuid.uuid4()}",
        kind="gen_assay",
        target_type="gen_anomaly_sample",
        target_id=sample_key,
        title=f"异常区域人工复核：{sample_key}",
        status="decided",
        decision={"action": body.decision, "note": body.note, "overrides": {}},
        decided_by=_actor(ctx),
        decided_at=now,
        created_at=now,
    )
    session.add(row)
    await audit.record(
        session,
        action="gen.anomaly.review",
        target_type="review_task",
        target_id=row.review_id,
        detail={"sample_key": sample_key, "decision": body.decision},
    )
    await session.commit()
    return {
        "review_id": row.review_id,
        "sample_key": sample_key,
        "status": row.status,
        "decision": row.decision,
    }


# ── P-12 一致性核验 ─────────────────────────────────────────────────────────


def _consistency_dto(row: MevGenConsistencyCheck) -> dict[str, Any]:
    return {
        "check_id": row.check_id,
        "dataset_id": row.dataset_id,
        "generation_ref": row.generation_ref,
        "declaration": row.declaration or {},
        "run_log": row.run_log or {},
        "evidence": row.evidence or {},
        "items": row.items or [],
        "verdict": row.verdict,
        "note": row.note,
        "status": row.status,
        "checked_by": str(row.checked_by) if row.checked_by else None,
        "checked_at": _iso(row.checked_at),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


async def list_consistency_checks(
    session: AsyncSession, *, dataset_id: str | None, status: str | None, page: int, page_size: int
) -> tuple[list[dict[str, Any]], int]:
    conds = []
    if dataset_id:
        conds.append(MevGenConsistencyCheck.dataset_id == dataset_id)
    if status:
        conds.append(MevGenConsistencyCheck.status == status)
    total = int(
        (await session.execute(select(func.count()).select_from(MevGenConsistencyCheck).where(*conds))).scalar_one()
    )
    rows = (
        (
            await session.execute(
                select(MevGenConsistencyCheck)
                .where(*conds)
                .order_by(MevGenConsistencyCheck.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_consistency_dto(row) for row in rows], total


async def get_consistency_check(session: AsyncSession, check_id: str) -> dict[str, Any]:
    row = await session.get(MevGenConsistencyCheck, check_id)
    if row is None:
        raise not_found(MODULE_GEN, "一致性核验")
    return _consistency_dto(row)


async def create_consistency_check(session: AsyncSession, ctx: Any, body: ConsistencyCreateIn) -> dict[str, Any]:
    missing = [
        name
        for name, value in (
            ("declaration", body.declaration),
            ("run_log", body.run_log),
            ("evidence", body.evidence),
        )
        if not value
    ]
    verdict = body.verdict
    if missing:
        verdict = "insufficient"
    row = MevGenConsistencyCheck(
        check_id=_uid("cc"),
        dataset_id=body.dataset_id,
        generation_ref=body.generation_ref,
        declaration=body.declaration,
        run_log=body.run_log,
        evidence=body.evidence,
        items=[item.model_dump() for item in body.items],
        verdict=verdict,
        note=body.note,
        status="draft",
        checked_by=_actor(ctx),
        checked_at=_now(),
        created_at=_now(),
        updated_at=_now(),
    )
    session.add(row)
    await audit.record(
        session,
        action="gen.consistency.create",
        target_type="gen_consistency",
        target_id=row.check_id,
        detail={"missing": missing, "verdict": verdict},
    )
    await session.commit()
    return _consistency_dto(row)


async def confirm_consistency_check(session: AsyncSession, ctx: Any, check_id: str) -> dict[str, Any]:
    row = await session.get(MevGenConsistencyCheck, check_id)
    if row is None:
        raise not_found(MODULE_GEN, "一致性核验")
    row.status = "confirmed"
    row.checked_by = _actor(ctx) or row.checked_by
    row.checked_at = _now()
    row.updated_at = _now()
    await audit.record(
        session,
        action="gen.consistency.confirm",
        target_type="gen_consistency",
        target_id=check_id,
        detail={"verdict": row.verdict},
    )
    await session.commit()
    return _consistency_dto(row)


# ── P-13 训练任务 ───────────────────────────────────────────────────────────


def _job_dto(row: MevTrainingJob) -> dict[str, Any]:
    return {
        "job_id": row.job_id,
        "job_type": row.job_type,
        "model_ref": row.model_ref,
        "dataset_id": row.dataset_id,
        "status": row.status,
        "progress": row.progress,
        "gpu_count": row.gpu_count,
        "duration_minutes": row.duration_minutes,
        "artifact_uri": row.artifact_uri,
        "artifact_fingerprint": row.artifact_fingerprint,
        "metrics": row.metrics or {},
        "failure_reason": row.failure_reason,
        "retry_count": row.retry_count,
        "submitted_at": _iso(row.submitted_at),
        "finished_at": _iso(row.finished_at),
    }


async def list_training_jobs(
    session: AsyncSession, *, job_type: str | None, status: str | None, page: int, page_size: int
) -> tuple[list[dict[str, Any]], int]:
    conds = []
    if job_type:
        conds.append(MevTrainingJob.job_type == job_type)
    if status:
        conds.append(MevTrainingJob.status == status)
    total = int((await session.execute(select(func.count()).select_from(MevTrainingJob).where(*conds))).scalar_one())
    rows = (
        (
            await session.execute(
                select(MevTrainingJob)
                .where(*conds)
                .order_by(MevTrainingJob.submitted_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_job_dto(row) for row in rows], total


async def training_summary(session: AsyncSession) -> dict[str, Any]:
    rows = (await session.execute(select(MevTrainingJob))).scalars().all()
    counts = {key: 0 for key in ("queued", "running", "failed", "completed", "cancelled")}
    for row in rows:
        counts[row.status] = counts.get(row.status, 0) + 1
    completed = [row for row in rows if row.status == "completed"]
    with_artifact = [row for row in completed if row.artifact_fingerprint]
    failures = [_job_dto(row) for row in rows if row.status == "failed"][:10]
    return {
        "total": len(rows),
        "counts": counts,
        "gpu_in_use": sum(row.gpu_count for row in rows if row.status == "running"),
        "artifact_rate": round(len(with_artifact) / len(completed), 4) if completed else None,
        "failures": failures,
        "note": "产物未登记指纹的模型在下游模型选择器中不可见。",
    }


async def create_training_job(session: AsyncSession, ctx: Any, body: TrainingJobIn) -> dict[str, Any]:
    row = MevTrainingJob(
        job_id=body.job_id or _uid("tr"),
        job_type=body.job_type,
        model_ref=body.model_ref,
        dataset_id=body.dataset_id,
        status="queued",
        progress=0,
        gpu_count=body.gpu_count,
        metrics=body.metrics,
        retry_count=0,
        submitted_at=_now(),
        created_by=_actor(ctx),
    )
    session.add(row)
    await audit.record(
        session,
        action="gen.training.create",
        target_type="training_job",
        target_id=row.job_id,
        detail={"model_ref": body.model_ref, "gpu_count": body.gpu_count},
    )
    await session.commit()
    return _job_dto(row)


async def retry_training_job(session: AsyncSession, ctx: Any, job_id: str) -> dict[str, Any]:
    row = await session.get(MevTrainingJob, job_id)
    if row is None:
        raise not_found(MODULE_GEN, "训练任务")
    if row.status not in ("failed", "cancelled"):
        raise biz(MODULE_GEN, 422, 81, "仅失败或已取消任务可重试", [{"field": "job_id"}])
    clone = MevTrainingJob(
        job_id=_uid("tr"),
        job_type=row.job_type,
        model_ref=row.model_ref,
        dataset_id=row.dataset_id,
        status="queued",
        progress=0,
        gpu_count=row.gpu_count,
        metrics=row.metrics or {},
        retry_count=row.retry_count + 1,
        submitted_at=_now(),
        created_by=_actor(ctx),
    )
    session.add(clone)
    await audit.record(
        session,
        action="gen.training.retry",
        target_type="training_job",
        target_id=clone.job_id,
        detail={"from": job_id, "retry_count": clone.retry_count},
    )
    await session.commit()
    return _job_dto(clone)


async def cancel_training_job(session: AsyncSession, ctx: Any, job_id: str) -> dict[str, Any]:
    row = await session.get(MevTrainingJob, job_id)
    if row is None:
        raise not_found(MODULE_GEN, "训练任务")
    if row.status not in ("queued", "running"):
        raise biz(MODULE_GEN, 422, 82, "仅排队或运行中任务可取消", [{"field": "job_id"}])
    row.status = "cancelled"
    row.finished_at = _now()
    await audit.record(session, action="gen.training.cancel", target_type="training_job", target_id=job_id)
    await session.commit()
    return _job_dto(row)


async def register_training_artifact(
    session: AsyncSession, ctx: Any, job_id: str, body: TrainingArtifactIn
) -> dict[str, Any]:
    row = await session.get(MevTrainingJob, job_id)
    if row is None:
        raise not_found(MODULE_GEN, "训练任务")
    if row.artifact_fingerprint and row.artifact_fingerprint != body.artifact_fingerprint:
        raise biz(MODULE_GEN, 409, 83, "产物指纹已登记且不可修改；重训请新建任务", [{"field": "artifact_fingerprint"}])
    row.artifact_uri = body.artifact_uri
    row.artifact_fingerprint = body.artifact_fingerprint
    row.metrics = {**(row.metrics or {}), **body.metrics}
    await audit.record(
        session,
        action="gen.training.artifact",
        target_type="training_job",
        target_id=job_id,
        detail={"fingerprint": body.artifact_fingerprint},
    )
    await session.commit()
    return _job_dto(row)


# ── P-14 鲁棒性报告 ─────────────────────────────────────────────────────────


def _robustness_dto(row: MevGenRobustnessReport) -> dict[str, Any]:
    return {
        "report_id": row.report_id,
        "model_ref": row.model_ref,
        "test_split_id": row.test_split_id,
        "status": row.status,
        "baseline_auc": _float(row.baseline_auc),
        "worst_auc": _float(row.worst_auc),
        "max_degradation": _float(row.max_degradation),
        "coverage": row.coverage or {},
        "rows": row.rows or [],
        "conclusion": row.conclusion,
        "generated_at": _iso(row.generated_at),
        "confirmed_by": str(row.confirmed_by) if row.confirmed_by else None,
        "confirmed_at": _iso(row.confirmed_at),
    }


async def list_robustness_reports(
    session: AsyncSession, *, model_ref: str | None, page: int, page_size: int
) -> tuple[list[dict[str, Any]], int]:
    conds = []
    if model_ref:
        conds.append(MevGenRobustnessReport.model_ref == model_ref)
    total = int(
        (await session.execute(select(func.count()).select_from(MevGenRobustnessReport).where(*conds))).scalar_one()
    )
    rows = (
        (
            await session.execute(
                select(MevGenRobustnessReport)
                .where(*conds)
                .order_by(MevGenRobustnessReport.generated_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_robustness_dto(row) for row in rows], total


async def get_robustness_report(session: AsyncSession, report_id: str) -> dict[str, Any]:
    row = await session.get(MevGenRobustnessReport, report_id)
    if row is None:
        raise not_found(MODULE_GEN, "鲁棒性报告")
    return _robustness_dto(row)


async def create_robustness_report(session: AsyncSession, ctx: Any, body: RobustnessCreateIn) -> dict[str, Any]:
    rows = [item.model_dump() for item in body.rows]
    values = [item["auc"] for item in rows if item.get("auc") is not None]
    baseline = next(
        (item["auc"] for item in rows if item.get("auc") is not None and "基线" in item["perturbation"]),
        values[0] if values else None,
    )
    worst = min(values) if values else None
    degradation = round(baseline - worst, 4) if baseline is not None and worst is not None else None
    uncovered = [item for item in rows if item.get("status") == "uncovered" or item.get("auc") is None]
    coverage = dict(body.coverage or {})
    coverage.setdefault("covered", len(rows) - len(uncovered))
    coverage.setdefault("total", len(rows))
    coverage.setdefault("gaps", [item["perturbation"] for item in uncovered])
    row = MevGenRobustnessReport(
        report_id=body.report_id or _uid("rb"),
        model_ref=body.model_ref,
        test_split_id=body.test_split_id,
        status="coverage_incomplete" if uncovered else "draft",
        baseline_auc=baseline,
        worst_auc=worst,
        max_degradation=degradation,
        coverage=coverage,
        rows=rows,
        conclusion=body.conclusion,
        generated_at=_now(),
        created_at=_now(),
    )
    session.add(row)
    await audit.record(
        session,
        action="gen.robustness.create",
        target_type="gen_robustness",
        target_id=row.report_id,
        detail={"model_ref": body.model_ref, "gaps": len(uncovered)},
    )
    await session.commit()
    return _robustness_dto(row)


async def confirm_robustness_report(session: AsyncSession, ctx: Any, report_id: str) -> dict[str, Any]:
    row = await session.get(MevGenRobustnessReport, report_id)
    if row is None:
        raise not_found(MODULE_GEN, "鲁棒性报告")
    row.status = "confirmed"
    row.confirmed_by = _actor(ctx)
    row.confirmed_at = _now()
    await audit.record(session, action="gen.robustness.confirm", target_type="gen_robustness", target_id=report_id)
    await session.commit()
    return _robustness_dto(row)
