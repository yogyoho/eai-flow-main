"""P-20 抽样方案服务层。

样本量公式（唯一实现，前端只预览）：
- n0 = z² · 0.25 / e²（p = 0.5）
- 有限总体校正：n = ceil(n0 / (1 + (n0 − 1) / N))
- 下限：max(n, 层内最小 × 层数, 层数, required 关键项数)
- 分层按总体占比用最大余数法分配，必要时按层总体封顶。

状态机：draft → in_review → published / rejected；published 修改必须新增版本。
"""

from __future__ import annotations

import json
import math
import random
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import audit, idempotency
from app.common.errors import MODULE_EVL, biz, not_found
from app.common.objectstore import get_object_store
from app.models.data import MevDataSnapshot
from app.models.eval import MevEvalTask
from app.models.lineage import MevDataset
from app.models.meta import MevSamplingPlan, MevSamplingRun

SYSTEM_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
Z_BY_CONF = {0.90: 1.645, 0.95: 1.960, 0.99: 2.576}
STATUSES = ("draft", "in_review", "published", "rejected", "deprecated")
STATUS_LABELS = {
    "draft": "草稿",
    "in_review": "审核中",
    "published": "已发布",
    "rejected": "已驳回",
    "deprecated": "已弃用",
}
METHODS = ("stratified_random", "simple_random")
METHOD_LABELS = {"stratified_random": "分层随机", "simple_random": "简单随机"}


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_uuid(raw: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(raw))
    except (TypeError, ValueError, AttributeError):
        return None


def _user_uuid(raw: Any) -> uuid.UUID:
    return _parse_uuid(raw) or SYSTEM_USER_ID


def _err(status: int, seq: int, message: str, field: str | None = None) -> Any:
    return biz(MODULE_EVL, status, seq, message, [{"field": field}] if field else None)


def _normalize_key_items(raw: list[Any] | None) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item in raw or []:
        data = item if isinstance(item, dict) else item.model_dump()
        label = str(data.get("item") or "").strip()
        if not label:
            raise _err(422, 31, "关键项名称不能为空", "key_items")
        items.append(
            {
                "item": label,
                "field": (str(data.get("field")).strip() or None) if data.get("field") else None,
                "rule": (str(data.get("rule")).strip() or None) if data.get("rule") else None,
                "weight": float(data.get("weight") or 0),
                "required": bool(data.get("required", True)),
            }
        )
    return items


def _allocate(sample_size: int, strata: list[dict[str, Any]], total_pop: int) -> list[int]:
    """按层总体占比分配；最大余数法，按层总体封顶。"""
    if not strata:
        return []
    populations = [max(0, int(item.get("population") or 0)) for item in strata]
    if total_pop <= 0:
        base = sample_size // len(strata)
        remainder = sample_size % len(strata)
        return [base + (1 if index < remainder else 0) for index in range(len(strata))]
    quotas = [sample_size * pop / total_pop for pop in populations]
    floors = [min(int(math.floor(quota)), populations[index]) for index, quota in enumerate(quotas)]
    leftover = sample_size - sum(floors)
    order = sorted(
        range(len(strata)),
        key=lambda index: (quotas[index] - math.floor(quotas[index]), populations[index]),
        reverse=True,
    )
    while leftover > 0:
        progressed = False
        for index in order:
            if leftover <= 0:
                break
            if floors[index] < populations[index]:
                floors[index] += 1
                leftover -= 1
                progressed = True
        if not progressed:
            break
    return floors


def compute_sampling(payload: dict[str, Any]) -> dict[str, Any]:
    """纯计算：预览与落库共用同一实现。payload 可为 Pydantic dump 或种子字典。"""
    confidence = float(payload.get("confidence") or 0)
    if confidence not in Z_BY_CONF:
        raise _err(422, 31, "置信水平只支持 0.90 / 0.95 / 0.99", "confidence")
    margin = float(payload.get("margin") or 0)
    if margin <= 0 or margin > 0.5:
        raise _err(422, 31, "允许误差必须在 (0, 0.5] 内", "margin")
    min_per_stratum = int(payload.get("min_per_stratum") or 30)
    if min_per_stratum < 1:
        raise _err(422, 31, "层内最小样本必须 ≥ 1", "min_per_stratum")
    extra_samples = int(payload.get("extra_samples") or 0)
    if extra_samples < 0:
        raise _err(422, 31, "追加复核样本不能为负", "extra_samples")
    method = str(payload.get("sampling_method") or "stratified_random")
    if method not in METHODS:
        raise _err(422, 31, "抽样方式非法", "sampling_method")

    strata_in: list[dict[str, Any]] = []
    for item in payload.get("strata") or []:
        data = item if isinstance(item, dict) else item.model_dump()
        strata_in.append(
            {
                "key": str(data.get("key") or "").strip(),
                "population": int(data.get("population") or 0),
                "exception_note": (str(data.get("exception_note")).strip() or None)
                if data.get("exception_note")
                else None,
            }
        )
    if any(not item["key"] for item in strata_in):
        raise _err(422, 31, "分层键不能为空", "strata")
    dimensions = [str(item).strip() for item in payload.get("strata_dimensions") or [] if str(item).strip()]
    if strata_in and not dimensions:
        raise _err(422, 31, "已设置分层但未选择分层维度", "strata_dimensions")
    key_items = _normalize_key_items(payload.get("key_items"))

    population = payload.get("population_size")
    population = int(population) if population else None
    z = Z_BY_CONF[confidence]
    n0 = z * z * 0.25 / (margin * margin)
    n_float = n0 / (1 + (n0 - 1) / population) if population else n0
    sample_size = math.ceil(n_float)
    sample_size = max(
        sample_size,
        min_per_stratum * len(strata_in),
        len(strata_in),
        sum(1 for item in key_items if item["required"]),
        1,
    )

    warnings: list[str] = []
    strata_pop = sum(item["population"] for item in strata_in)
    if population:
        sample_size = min(sample_size, population)
    if strata_pop > 0:
        sample_size = min(sample_size, strata_pop)
        if population and strata_pop != population:
            warnings.append(f"分层总体之和 {strata_pop} 与总体规模 {population} 不一致")
    if population and sample_size + extra_samples > population:
        warnings.append("总抽样超过总体规模")

    if method == "simple_random" and strata_in:
        warnings.append("简单随机抽样忽略分层分配，仅保留分层总体信息")
    allocation = _allocate(sample_size, strata_in, strata_pop)

    strata_out: list[dict[str, Any]] = []
    for item, allocated in zip(strata_in, allocation, strict=False):
        shortfall = max(0, min_per_stratum - allocated)
        sufficient = shortfall == 0
        strata_out.append(
            {
                "key": item["key"],
                "population": item["population"],
                "allocated": allocated,
                "min_required": min_per_stratum,
                "shortfall": shortfall,
                "sufficient": sufficient,
                "exception_note": item["exception_note"],
            }
        )
        if not sufficient:
            warnings.append(f"{item['key']} 分配 {allocated} 条低于最小要求 {min_per_stratum} 条")

    total_samples = sample_size + extra_samples
    ratio = round(total_samples / population, 4) if population else None
    return {
        "strata_dimensions": dimensions,
        "strata": strata_out,
        "key_items": key_items,
        "population_size": population,
        "confidence": confidence,
        "margin": margin,
        "z": z,
        "n0": round(n0, 2),
        "min_per_stratum": min_per_stratum,
        "extra_samples": extra_samples,
        "sample_size": sample_size,
        "total_samples": total_samples,
        "ratio": ratio,
        "warnings": warnings,
    }


def _plan_dto(row: MevSamplingPlan) -> dict[str, Any]:
    total = int(row.total_samples or 0)
    population = int(row.population_size) if row.population_size else None
    return {
        "plan_id": row.plan_id,
        "version": row.version,
        "name": row.name,
        "domain": row.domain,
        "dataset_id": row.dataset_id,
        "linked_indicator": row.linked_indicator,
        "sampling_method": row.sampling_method,
        "sampling_method_label": METHOD_LABELS.get(row.sampling_method, row.sampling_method),
        "round_no": row.round_no,
        "strata_dimensions": row.strata_dimensions or [],
        "strata": row.strata or [],
        "key_items": row.key_items or [],
        "population_size": population,
        "confidence": float(row.confidence),
        "margin": float(row.margin),
        "min_per_stratum": int(row.min_per_stratum or 30),
        "extra_samples": int(row.extra_samples or 0),
        "sample_size": int(row.sample_size or 0),
        "total_samples": total,
        "ratio": round(total / population, 4) if population else None,
        "status": row.status,
        "status_label": STATUS_LABELS.get(row.status, row.status),
        "note": row.note,
        "review_note": row.review_note,
        "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else row.created_at,
        "updated_at": row.updated_at.isoformat() if isinstance(row.updated_at, datetime) else row.updated_at,
        "submitted_at": row.submitted_at.isoformat() if isinstance(row.submitted_at, datetime) else row.submitted_at,
        "reviewed_at": row.reviewed_at.isoformat() if isinstance(row.reviewed_at, datetime) else row.reviewed_at,
    }


async def _get(session: AsyncSession, plan_id: str, version: str) -> MevSamplingPlan:
    row = await session.get(MevSamplingPlan, {"plan_id": plan_id, "version": version})
    if row is None:
        raise not_found(MODULE_EVL, "抽样方案")
    return row


def _apply(row: MevSamplingPlan, body: Any, computed: dict[str, Any]) -> None:
    row.name = body.name.strip()
    row.domain = body.domain
    row.dataset_id = body.dataset_id
    row.linked_indicator = body.linked_indicator
    row.sampling_method = body.sampling_method
    row.round_no = body.round_no
    row.strata_dimensions = computed["strata_dimensions"]
    row.strata = computed["strata"]
    row.key_items = computed["key_items"]
    row.population_size = computed["population_size"]
    row.confidence = computed["confidence"]
    row.margin = computed["margin"]
    row.min_per_stratum = computed["min_per_stratum"]
    row.extra_samples = computed["extra_samples"]
    row.sample_size = computed["sample_size"]
    row.total_samples = computed["total_samples"]
    row.note = body.note
    row.updated_at = _now()


async def preview(body: Any) -> dict[str, Any]:
    return compute_sampling(body.model_dump())


async def list_plans(
    session: AsyncSession,
    *,
    status: str | None = None,
    domain: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    conds: list[Any] = []
    if status:
        conds.append(MevSamplingPlan.status == status)
    if domain:
        conds.append(MevSamplingPlan.domain == domain)
    if keyword:
        like = f"%{keyword}%"
        conds.append(
            or_(
                MevSamplingPlan.plan_id.ilike(like),
                MevSamplingPlan.name.ilike(like),
                MevSamplingPlan.version.ilike(like),
            )
        )
    total = int((await session.execute(select(func.count()).select_from(MevSamplingPlan).where(*conds))).scalar_one())
    rows = (
        (
            await session.execute(
                select(MevSamplingPlan)
                .where(*conds)
                .order_by(MevSamplingPlan.plan_id, MevSamplingPlan.created_at.desc())
                .offset(max(page - 1, 0) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_plan_dto(row) for row in rows], total


async def plan_stats(session: AsyncSession) -> dict[str, Any]:
    status_rows = (
        await session.execute(select(MevSamplingPlan.status, func.count()).group_by(MevSamplingPlan.status))
    ).all()
    method_rows = (
        await session.execute(
            select(MevSamplingPlan.sampling_method, func.count()).group_by(MevSamplingPlan.sampling_method)
        )
    ).all()
    by_status = {key: 0 for key in STATUSES}
    by_method = {key: 0 for key in METHODS}
    for key, count in status_rows:
        by_status[key] = int(count)
    for key, count in method_rows:
        by_method[key] = int(count)
    return {"all": sum(by_status.values()), "by_status": by_status, "by_method": by_method}


async def get_plan(session: AsyncSession, plan_id: str, version: str) -> dict[str, Any]:
    row = await _get(session, plan_id, version)
    data = _plan_dto(row)
    previous = (
        (
            await session.execute(
                select(MevSamplingPlan)
                .where(
                    MevSamplingPlan.plan_id == plan_id,
                    MevSamplingPlan.version != version,
                )
                .order_by(MevSamplingPlan.created_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    data["previous"] = (
        {
            "version": previous.version,
            "confidence": float(previous.confidence),
            "margin": float(previous.margin),
            "sample_size": int(previous.sample_size or 0),
            "total_samples": int(previous.total_samples or 0),
            "strata_count": len(previous.strata_dimensions or []),
        }
        if previous is not None
        else None
    )
    return data


async def create_plan(
    session: AsyncSession,
    ctx: Any,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    if await session.get(MevSamplingPlan, {"plan_id": body.plan_id, "version": body.version}) is not None:
        raise _err(409, 1, f"抽样方案 {body.plan_id}@{body.version} 已存在", "version")
    computed = compute_sampling(body.model_dump())
    now = _now()
    row = MevSamplingPlan(
        plan_id=body.plan_id.strip(),
        version=body.version.strip(),
        created_by=_user_uuid(ctx.user_id),
        created_at=now,
        updated_at=now,
        status="draft",
    )
    _apply(row, body, computed)
    session.add(row)
    await audit.record(
        session,
        action="sampling.create",
        target_type="sampling_plan",
        target_id=f"{row.plan_id}@{row.version}",
        detail={"sample_size": row.sample_size, "total_samples": row.total_samples},
    )
    data = _plan_dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=201, response=data)
    await session.commit()
    return data


async def update_plan(
    session: AsyncSession,
    ctx: Any,
    plan_id: str,
    version: str,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, plan_id, version)
    if row.status not in ("draft", "rejected"):
        raise _err(422, 33, "仅草稿或已驳回方案可修改；已发布方案请新增版本", "status")
    computed = compute_sampling(body.model_dump())
    _apply(row, body, computed)
    await audit.record(
        session,
        action="sampling.update",
        target_type="sampling_plan",
        target_id=f"{plan_id}@{version}",
        detail={"sample_size": row.sample_size, "status": row.status},
    )
    data = _plan_dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


def _assert_submittable(row: MevSamplingPlan) -> None:
    if not any(bool(item.get("required")) for item in (row.key_items or [])):
        raise _err(422, 31, "提交审核前至少需要一个必检关键项", "key_items")
    for item in row.strata or []:
        if not item.get("sufficient") and not (item.get("exception_note") or "").strip():
            raise _err(422, 31, f"分层 {item.get('key')} 样本不足，需填写例外说明", "strata")


async def submit_plan(
    session: AsyncSession,
    ctx: Any,
    plan_id: str,
    version: str,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, plan_id, version)
    if row.status not in ("draft", "rejected"):
        raise _err(422, 33, "仅草稿或已驳回方案可提交审核", "status")
    _assert_submittable(row)
    now = _now()
    row.status = "in_review"
    row.submitted_by = _user_uuid(ctx.user_id)
    row.submitted_at = now
    row.updated_at = now
    if body is not None and body.note:
        row.note = body.note
    await audit.record(
        session,
        action="sampling.submit",
        target_type="sampling_plan",
        target_id=f"{plan_id}@{version}",
        detail={"note": body.note if body else None},
    )
    data = _plan_dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def review_plan(
    session: AsyncSession,
    ctx: Any,
    plan_id: str,
    version: str,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, plan_id, version)
    if row.status != "in_review":
        raise _err(422, 33, "仅审核中方案可审核", "status")
    note = (body.note or "").strip()
    if not body.approve and not note:
        raise _err(422, 31, "驳回必须填写原因", "note")
    now = _now()
    row.reviewed_by = _user_uuid(ctx.user_id)
    row.reviewed_at = now
    row.review_note = note or None
    row.updated_at = now
    row.status = "published" if body.approve else "rejected"
    await audit.record(
        session,
        action="sampling.review",
        target_type="sampling_plan",
        target_id=f"{plan_id}@{version}",
        detail={"approve": body.approve, "note": note},
    )
    data = _plan_dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


def _run_dict(run: MevSamplingRun) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "plan_id": run.plan_id,
        "plan_version": run.plan_version,
        "dataset_id": run.dataset_id,
        "task_id": run.task_id,
        "snapshot_id": run.snapshot_id,
        "sample_size": run.sample_size,
        "selected_keys": run.selected_keys or [],
        "strata_summary": run.strata_summary or [],
        "key_item_results": run.key_item_results or [],
        "status": run.status,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


async def execute_plan(
    session: AsyncSession,
    ctx: Any,
    plan_id: str,
    version: str,
    dataset_id: str,
    task_id: str | None = None,
    *,
    commit: bool = True,
) -> dict[str, Any]:
    """按已发布方案从最新数据快照选样；返回本次抽样记录。"""
    plan = await session.get(MevSamplingPlan, {"plan_id": plan_id, "version": version})
    if plan is None:
        raise not_found(MODULE_EVL, "抽样方案")
    if plan.status != "published":
        raise _err(422, 61, "只有已发布抽样方案可执行", "status")
    dataset = await session.get(MevDataset, dataset_id)
    if dataset is None:
        raise not_found(MODULE_EVL, "数据集")
    if task_id:
        task = await session.get(MevEvalTask, task_id)
        if task is None or task.dataset_id != dataset_id:
            raise _err(422, 62, "评价任务与数据集不匹配", "task_id")

    snapshot = (
        await session.execute(
            select(MevDataSnapshot)
            .where(MevDataSnapshot.dataset_id == dataset_id)
            .order_by(MevDataSnapshot.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if snapshot is None:
        raise _err(422, 63, "数据集没有数据快照，不能执行抽样", "dataset_id")
    package = json.loads(get_object_store().read(snapshot.storage_key).decode("utf-8"))
    records = package.get("records") or []
    if not records:
        raise _err(422, 64, "数据快照没有样本，不能执行抽样", "dataset_id")

    seed = f"{plan_id}:{version}:{dataset_id}"
    rng = random.Random(seed)
    dimensions = [str(item) for item in (plan.strata_dimensions or []) if str(item).strip()]
    sample_size = min(int(plan.sample_size or 0) or len(records), len(records))
    selected: list[dict[str, Any]] = []
    strata_summary: list[dict[str, Any]] = []

    def key_of(record: dict[str, Any], index: int) -> str:
        return str(record.get("record_key") or record.get("id") or record.get("sample_id") or f"r-{index + 1}")

    def read_path(record: dict[str, Any], path: str) -> Any:
        current: Any = record
        for part in path.split("."):
            if not isinstance(current, dict):
                return None
            current = current.get(part)
        return current

    if dimensions:
        groups: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        for index, record in enumerate(records):
            if not isinstance(record, dict):
                continue
            label = " | ".join(str(read_path(record, dim) or "—") for dim in dimensions)
            groups.setdefault(label, []).append((index, record))
        total = sum(len(items) for items in groups.values())
        allocated: dict[str, int] = {}
        for label, items in groups.items():
            allocated[label] = max(1, round(sample_size * len(items) / total)) if total else 0
        while sum(allocated.values()) > sample_size:
            label = max(allocated, key=lambda key: allocated[key])
            if allocated[label] <= 1:
                break
            allocated[label] -= 1
        while sum(allocated.values()) < sample_size:
            label = max(groups, key=lambda key: len(groups[key]) - allocated.get(key, 0))
            if allocated.get(label, 0) < len(groups[label]):
                allocated[label] = allocated.get(label, 0) + 1
            else:
                break
        for label, items in groups.items():
            take = min(allocated.get(label, 0), len(items))
            chosen = rng.sample(items, take) if take < len(items) else items
            selected.extend(record for _, record in chosen)
            strata_summary.append({"key": label, "population": len(items), "selected": len(chosen)})
    else:
        selected = rng.sample(records, sample_size) if sample_size < len(records) else list(records)
        strata_summary.append({"key": "全量", "population": len(records), "selected": len(selected)})

    selected_keys = [key_of(record, index) for index, record in enumerate(selected) if isinstance(record, dict)]
    key_results: list[dict[str, Any]] = []
    for item in plan.key_items or []:
        field = item.get("field") if isinstance(item, dict) else None
        checked = 0
        passed = 0
        if field:
            for record in selected:
                if not isinstance(record, dict):
                    continue
                checked += 1
                value = read_path(record, str(field))
                if value not in (None, "", [], {}):
                    passed += 1
        key_results.append(
            {
                "item": item.get("item"),
                "field": field,
                "required": bool(item.get("required", True)),
                "checked": checked,
                "passed": passed,
                "passed_rate": round(passed / checked, 4) if checked else None,
            }
        )

    run = MevSamplingRun(
        run_id=f"mev.samplingrun.{uuid.uuid4()}",
        plan_id=plan_id,
        plan_version=version,
        dataset_id=dataset_id,
        task_id=task_id,
        snapshot_id=snapshot.snapshot_id,
        sample_size=len(selected_keys),
        selected_keys=selected_keys,
        strata_summary=strata_summary,
        key_item_results=key_results,
        status="completed",
        created_by=_parse_uuid(getattr(ctx, "user_id", None)),
        created_at=_now(),
    )
    session.add(run)
    await audit.record(
        session,
        action="sampling.execute",
        target_type="sampling_run",
        target_id=run.run_id,
        detail={
            "plan_id": plan_id,
            "plan_version": version,
            "dataset_id": dataset_id,
            "sample_size": run.sample_size,
            "task_id": task_id,
        },
        node_id=dataset.node_id,
    )
    if commit:
        await session.commit()
    return _run_dict(run)


async def execute_for_task(session: AsyncSession, task_id: str) -> dict[str, Any] | None:
    """评价流水线入口：任务绑定了抽样方案时自动执行（同一任务已执行过则复用运行记录）。"""
    task = await session.get(MevEvalTask, task_id)
    if task is None or not task.sampling_plan_id or not task.sampling_plan_version:
        return None
    existing = (
        await session.execute(
            select(MevSamplingRun)
            .where(MevSamplingRun.task_id == task_id)
            .order_by(MevSamplingRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return _run_dict(existing)
    return await execute_plan(
        session,
        SimpleNamespace(user_id=None),
        task.sampling_plan_id,
        task.sampling_plan_version,
        task.dataset_id,
        task_id=task_id,
        commit=False,
    )


async def list_runs(
    session: AsyncSession, *, dataset_id: str | None = None, task_id: str | None = None, limit: int = 20
) -> list[dict[str, Any]]:
    conds = []
    if dataset_id:
        conds.append(MevSamplingRun.dataset_id == dataset_id)
    if task_id:
        conds.append(MevSamplingRun.task_id == task_id)
    rows = (
        (
            await session.execute(
                select(MevSamplingRun)
                .where(*conds)
                .order_by(MevSamplingRun.created_at.desc())
                .limit(max(1, min(limit, 100)))
            )
        )
        .scalars()
        .all()
    )
    return [_run_dict(row) for row in rows]


async def deprecate_plan(
    session: AsyncSession,
    ctx: Any,
    plan_id: str,
    version: str,
    reason: str,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, plan_id, version)
    if row.status == "deprecated":
        raise _err(422, 33, "方案已弃用", "status")
    row.status = "deprecated"
    row.note = f"{row.note}\n弃用：{reason.strip()}" if row.note else f"弃用：{reason.strip()}"
    row.updated_at = _now()
    await audit.record(
        session,
        action="sampling.deprecate",
        target_type="sampling_plan",
        target_id=f"{plan_id}@{version}",
        detail={"reason": reason.strip()},
    )
    data = _plan_dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def published_versions(session: AsyncSession) -> list[dict[str, Any]]:
    """任务发起页选择器：只返回已发布方案。"""
    rows = (
        (
            await session.execute(
                select(MevSamplingPlan)
                .where(MevSamplingPlan.status == "published")
                .order_by(MevSamplingPlan.plan_id, MevSamplingPlan.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "plan_id": row.plan_id,
            "version": row.version,
            "name": row.name,
            "domain": row.domain,
            "dataset_id": row.dataset_id,
            "sample_size": int(row.sample_size or 0),
            "total_samples": int(row.total_samples or 0),
        }
        for row in rows
    ]
