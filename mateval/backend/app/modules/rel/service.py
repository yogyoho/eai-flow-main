"""可靠性校核服务（详细设计 §7.5）。

一期降级口径：数据快照未接入，规则扫描不可执行 → 校核任务置 not_evaluable 并记录原因；
若同数据集存在已成功的复现任务逐条偏差（mev_repro_deviation），把超差项作为 warn 违规
写入 mev_rel_violation，并按"容差内偏差占比"给出校核得分。
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common import audit, idempotency
from app.common.errors import MODULE_REL, biz, not_found
from app.common.hashing import canonical_json
from app.models.eval import MevEvalTask
from app.models.lineage import MevDataset, MevNodeRegistry
from app.models.meta import MevConfigProfile
from app.models.rel import MevReferenceValue, MevRelCheck, MevRelViolation, MevReproDeviation, MevReproTask
from app.modules.rel.schemas import (
    VALID_CHECK_KINDS,
    VALID_SOURCE_TYPES,
    ReferenceLookup,
    ReferenceValueCreate,
    ReferenceValueUpdate,
    RelCheckCreate,
)

NOT_EVALUABLE_REASON = "数据快照未接入，待数据集成平台推送"
_REPRO_RULE_ID = "repro_deviation"


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid(value: str | None) -> uuid.UUID | None:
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


def _check_dict(row: MevRelCheck) -> dict[str, Any]:
    total = row.total_records or 0
    warn = row.violation_count_warn or 0
    score: float | None = None
    if row.status == "succeeded" and total:
        score = round((total - warn) / total, 4)
    return {
        "check_id": row.check_id,
        "eval_task_id": row.eval_task_id,
        "dataset_id": row.dataset_id,
        "dataset_fingerprint": row.dataset_fingerprint,
        "rule_set_id": row.rule_set_id,
        "rule_set_version": row.rule_set_version,
        "checks": row.checks,
        "status": row.status,
        "total_records": row.total_records,
        "checked_records": row.checked_records,
        "violation_count_error": row.violation_count_error,
        "violation_count_warn": row.violation_count_warn,
        "evidence_uri": row.evidence_uri,
        "error_code": row.error_code,
        "score": score,
        "reason": row.error_code if row.status == "not_evaluable" else None,
        # 二期：列表与详情都要能看出证据来源；只在创建响应里补字段会让刷新后
        # 的详情页退化成「复现偏差复核」。
        "evidence_source": "data_snapshot" if row.snapshot_id else "repro_deviation",
        "snapshot_id": row.snapshot_id,
        "created_at": row.created_at,
        "finished_at": row.finished_at,
    }


def _violation_dict(row: MevRelViolation) -> dict[str, Any]:
    return {
        "violation_id": row.violation_id,
        "check_id": row.check_id,
        "dataset_id": row.dataset_id,
        "rule_id": row.rule_id,
        "rule_set_version": row.rule_set_version,
        "severity": row.severity,
        "field_path": row.field_path,
        "record_fingerprint": row.record_fingerprint,
        "observed": row.observed,
        "expected": row.expected,
        "message": row.message,
        "evidence_uri": row.evidence_uri,
        "occurred_at": row.occurred_at,
    }


async def create_check(
    session: AsyncSession,
    *,
    ctx: RequestContext,
    body: RelCheckCreate,
    idem: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """创建并同步执行校核（一期进程内降级执行）。"""
    await _set_rls(session, ctx)
    ds = await session.get(MevDataset, body.dataset_id)
    if ds is None:
        raise not_found(MODULE_REL, "数据集")
    bad = sorted(set(body.checks) - set(VALID_CHECK_KINDS))
    if bad:
        raise biz(MODULE_REL, 422, 3, "checks 含未支持的校核类型", [{"field": "checks", "value": bad}])
    if body.eval_task_id is not None:
        if await session.get(MevEvalTask, body.eval_task_id) is None:
            raise not_found(MODULE_REL, "评价任务")
    profile = (
        await session.execute(
            select(MevConfigProfile).where(
                MevConfigProfile.profile_type == "rule_set",
                MevConfigProfile.profile_id == body.rule_set_id,
                MevConfigProfile.version == body.rule_set_version,
            )
        )
    ).scalar_one_or_none()
    if profile is None or profile.status != "published":
        raise biz(
            MODULE_REL,
            400,
            1,
            "规则包不存在或未发布",
            [
                {"field": "rule_set_id", "value": body.rule_set_id},
                {"field": "rule_set_version", "value": body.rule_set_version},
            ],
        )

    check_id = f"mev.relcheck.{uuid.uuid4()}"
    row = MevRelCheck(
        check_id=check_id,
        eval_task_id=body.eval_task_id,
        dataset_id=body.dataset_id,
        dataset_fingerprint=ds.current_fingerprint,
        rule_set_id=body.rule_set_id,
        rule_set_version=body.rule_set_version,
        checks=list(body.checks),
        status="running",
    )
    session.add(row)
    await session.flush()

    # 二期：优先按数据快照（表格样本）做列式扫描；无快照时回退一期复现偏差降级证据。
    from app.common import ontology
    from app.modules.data import service as data_service
    from app.modules.rel import scan as rel_scan

    tabular_snapshot = await data_service.latest_snapshot(session, body.dataset_id, "tabular")
    tabular_records, _schema = await data_service.tabular_samples(session, body.dataset_id)
    base_id = (await session.execute(select(func.max(MevRelViolation.violation_id)))).scalar() or 0

    result: dict[str, Any]
    if tabular_snapshot is not None and tabular_records:
        # 单位归一（详细设计 §10.4）：本体 materials 域优先，不可达退回本地别名表；
        # 只收集本次规则/样本涉及的单位，避免逐行远端调用。
        rules = (profile.payload or {}).get("rules") or []
        unit_map, unit_source = await ontology.canonicalize_units(rel_scan.collect_unit_values(tabular_records, rules))
        scanned = rel_scan.scan_records(tabular_records, rules, list(body.checks), unit_map=unit_map)
        row.snapshot_id = tabular_snapshot.snapshot_id
        for seq, item in enumerate(scanned.violations, start=1):
            session.add(
                MevRelViolation(
                    violation_id=base_id + seq,
                    check_id=check_id,
                    dataset_id=body.dataset_id,
                    rule_id=item.rule_id,
                    rule_set_version=body.rule_set_version,
                    severity=item.severity,
                    field_path=item.field_path,
                    record_fingerprint=item.record_fingerprint,
                    observed=item.observed,
                    expected=item.expected,
                    message=item.message,
                    evidence_uri=tabular_snapshot.storage_key,
                    occurred_at=_now(),
                )
            )
        row.status = "succeeded"
        row.total_records = scanned.total
        row.checked_records = scanned.checked
        row.violation_count_error = scanned.error_count
        row.violation_count_warn = scanned.warn_count
        row.finished_at = _now()
        result = {
            **_check_dict(row),
            "evidence_source": "data_snapshot",
            "snapshot_id": tabular_snapshot.snapshot_id,
            # 单位归一来源（ontology|local|exact|unknown）：如实披露判定依据，
            # 本体不可达时降级为本地别名表而非阻断扫描。
            "unit_source": unit_source,
            "applied_rule_ids": scanned.applied_rule_ids,
            "skipped_rule_ids": scanned.skipped_rule_ids,
        }
        dev_rows: list[Any] = []
    else:
        dev_rows = (
            await session.execute(
                select(MevReproDeviation, MevReproTask)
                .join(MevReproTask, MevReproTask.task_id == MevReproDeviation.task_id)
                .where(
                    MevReproTask.dataset_id == body.dataset_id,
                    MevReproTask.status.in_(("succeeded", "timeout", "not_evaluable")),
                )
            )
        ).all()
        if not dev_rows:
            row.status = "not_evaluable"
            row.error_code = NOT_EVALUABLE_REASON  # mev_rel_check 无独立 reason 列，暂存于此
            row.finished_at = _now()
            result = {**_check_dict(row), "score": None, "reason": NOT_EVALUABLE_REASON}
        else:
            total = len(dev_rows)
            warn = 0
            for seq, (dev, task) in enumerate(dev_rows, start=1):
                if dev.within_tolerance:
                    continue
                warn += 1
                session.add(
                    MevRelViolation(
                        violation_id=base_id + seq,
                        check_id=check_id,
                        dataset_id=body.dataset_id,
                        rule_id=_REPRO_RULE_ID,
                        rule_set_version=body.rule_set_version,
                        severity="warn",
                        field_path=dev.metric,
                        record_fingerprint=dev.record_fingerprint,
                        observed={
                            "reproduced_value": None if dev.reproduced_value is None else float(dev.reproduced_value)
                        },
                        expected={
                            "original_value": None if dev.original_value is None else float(dev.original_value),
                            "tolerance": None if dev.tolerance is None else float(dev.tolerance),
                        },
                        message=f"复现偏差超差：{dev.metric}",
                        evidence_uri=task.result_uri,
                        occurred_at=_now(),
                    )
                )
            row.status = "succeeded"
            row.total_records = total
            row.checked_records = total
            row.violation_count_warn = warn
            row.finished_at = _now()
            result = _check_dict(row)

    await audit.record(
        session,
        action="rel.check.create",
        target_type="rel_check",
        target_id=check_id,
        detail={"status": row.status, "checks": list(body.checks)},
    )
    if idem:
        await idempotency.save(session, idem_key=idem[0], req_hash=idem[1], status_code=201, response=result)
    await session.commit()
    return result


async def list_checks(
    session: AsyncSession,
    *,
    request: Any,
    ctx: RequestContext,
    page: int,
    page_size: int,
    dataset_id: str | None,
    status: str | None,
    rule_set_id: str | None = None,
    keyword: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        return [], 0
    await _set_rls(session, ctx)
    stmt = select(MevRelCheck).join(MevDataset, MevDataset.dataset_id == MevRelCheck.dataset_id)
    count_stmt = (
        select(func.count()).select_from(MevRelCheck).join(MevDataset, MevDataset.dataset_id == MevRelCheck.dataset_id)
    )
    if node_filter is not None:
        stmt = stmt.where(MevDataset.node_id.in_(node_filter))
        count_stmt = count_stmt.where(MevDataset.node_id.in_(node_filter))
    if dataset_id:
        stmt = stmt.where(MevRelCheck.dataset_id == dataset_id)
        count_stmt = count_stmt.where(MevRelCheck.dataset_id == dataset_id)
    if status:
        stmt = stmt.where(MevRelCheck.status == status)
        count_stmt = count_stmt.where(MevRelCheck.status == status)
    if rule_set_id:
        stmt = stmt.where(MevRelCheck.rule_set_id == rule_set_id)
        count_stmt = count_stmt.where(MevRelCheck.rule_set_id == rule_set_id)
    if keyword:
        like = f"%{keyword}%"
        kw = or_(
            MevRelCheck.check_id.ilike(like),
            MevRelCheck.dataset_id.ilike(like),
            MevDataset.title.ilike(like),
        )
        stmt = stmt.where(kw)
        count_stmt = count_stmt.where(kw)
    total = (await session.execute(count_stmt)).scalar() or 0
    rows = (
        (
            await session.execute(
                stmt.order_by(MevRelCheck.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    items = [_check_dict(r) for r in rows]
    if items:
        ids = {it["dataset_id"] for it in items}
        titles = {
            d.dataset_id: d.title
            for d in (await session.execute(select(MevDataset).where(MevDataset.dataset_id.in_(ids)))).scalars().all()
        }
        for it in items:
            it["dataset_title"] = titles.get(it["dataset_id"])
    return items, int(total)


async def get_check(session: AsyncSession, *, request: Any, ctx: RequestContext, check_id: str) -> dict[str, Any]:
    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        raise not_found(MODULE_REL, "校核任务")
    await _set_rls(session, ctx)
    stmt = (
        select(MevRelCheck)
        .join(MevDataset, MevDataset.dataset_id == MevRelCheck.dataset_id)
        .where(MevRelCheck.check_id == check_id)
    )
    if node_filter is not None:
        stmt = stmt.where(MevDataset.node_id.in_(node_filter))
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_REL, "校核任务")
    return _check_dict(row)


async def list_violations(
    session: AsyncSession,
    *,
    request: Any,
    ctx: RequestContext,
    check_id: str,
    page: int,
    page_size: int,
) -> tuple[list[dict[str, Any]], int]:
    await get_check(session, request=request, ctx=ctx, check_id=check_id)  # 可见性校验
    total = (
        await session.execute(
            select(func.count()).select_from(MevRelViolation).where(MevRelViolation.check_id == check_id)
        )
    ).scalar() or 0
    rows = (
        (
            await session.execute(
                select(MevRelViolation)
                .where(MevRelViolation.check_id == check_id)
                .order_by(MevRelViolation.occurred_at.desc(), MevRelViolation.violation_id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_violation_dict(r) for r in rows], int(total)


async def list_rule_sets(session: AsyncSession, *, include_deprecated: bool = False) -> list[dict[str, Any]]:
    """规则包为全局配置集（无数据范围），直接列出。"""
    stmt = select(MevConfigProfile).where(MevConfigProfile.profile_type == "rule_set")
    if not include_deprecated:
        stmt = stmt.where(MevConfigProfile.status != "deprecated")
    rows = (
        (await session.execute(stmt.order_by(MevConfigProfile.profile_id, MevConfigProfile.version.desc())))
        .scalars()
        .all()
    )
    return [
        {
            "profile_id": r.profile_id,
            "version": r.version,
            "profile_type": r.profile_type,
            "domain": r.domain,
            "status": r.status,
            "payload_hash": r.payload_hash,
            "change_note": r.change_note,
            "updated_at": r.updated_at,
        }
        for r in rows
    ]


def _ref_dict(r: MevReferenceValue) -> dict[str, Any]:
    return {
        "id": r.id,
        "domain": r.domain,
        "material_system": r.material_system,
        "property": r.property,
        "value": r.value,
        "uncertainty": r.uncertainty,
        "unit": r.unit,
        "conditions": r.conditions,
        "template_field": r.template_field,
        "source_type": r.source_type,
        "source_ref": r.source_ref,
        "valid_from": r.valid_from,
        "valid_to": r.valid_to,
        "created_by": r.created_by,
        "created_at": r.created_at,
    }


async def lookup_reference_values(session: AsyncSession, *, body: ReferenceLookup) -> list[dict[str, Any]]:
    """按（领域、材料体系、性能指标、试验条件）查参考值；条件做子集匹配并过滤有效期。"""
    rows = (
        (
            await session.execute(
                select(MevReferenceValue).where(
                    MevReferenceValue.domain == body.domain,
                    MevReferenceValue.material_system == body.material_system,
                    MevReferenceValue.property == body.property,
                )
            )
        )
        .scalars()
        .all()
    )
    today = date.today()
    hits: list[dict[str, Any]] = []
    for r in rows:
        stored = r.conditions or {}
        if any(stored.get(k) != v for k, v in (body.conditions or {}).items()):
            continue
        if r.valid_from and today < r.valid_from:
            continue
        if r.valid_to and today > r.valid_to:
            continue
        hits.append(_ref_dict(r))
    return hits


async def list_reference_values(
    session: AsyncSession,
    *,
    page: int,
    page_size: int,
    domain: str | None,
    material_system: str | None,
    property_name: str | None,
    source_type: str | None = None,
    keyword: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    stmt = select(MevReferenceValue)
    count_stmt = select(func.count()).select_from(MevReferenceValue)
    for col, val in (
        (MevReferenceValue.domain, domain),
        (MevReferenceValue.material_system, material_system),
        (MevReferenceValue.property, property_name),
        (MevReferenceValue.source_type, source_type),
    ):
        if val:
            stmt = stmt.where(col == val)
            count_stmt = count_stmt.where(col == val)
    if keyword:
        like = f"%{keyword}%"
        kw = or_(
            MevReferenceValue.material_system.ilike(like),
            MevReferenceValue.property.ilike(like),
            MevReferenceValue.source_ref.ilike(like),
            MevReferenceValue.template_field.ilike(like),
        )
        stmt = stmt.where(kw)
        count_stmt = count_stmt.where(kw)
    total = (await session.execute(count_stmt)).scalar() or 0
    rows = (
        (
            await session.execute(
                stmt.order_by(MevReferenceValue.id.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_ref_dict(r) for r in rows], int(total)


async def create_reference_value(
    session: AsyncSession, *, ctx: RequestContext, body: ReferenceValueCreate
) -> dict[str, Any]:
    if body.source_type not in VALID_SOURCE_TYPES:
        raise biz(MODULE_REL, 422, 4, "source_type 非法", [{"field": "source_type", "value": body.source_type}])
    candidates = (
        (
            await session.execute(
                select(MevReferenceValue).where(
                    MevReferenceValue.domain == body.domain,
                    MevReferenceValue.material_system == body.material_system,
                    MevReferenceValue.property == body.property,
                    MevReferenceValue.source_ref == body.source_ref,
                )
            )
        )
        .scalars()
        .all()
    )
    dup = next(
        (r for r in candidates if canonical_json(r.conditions or {}) == canonical_json(body.conditions or {})), None
    )
    if dup is not None:
        raise biz(
            MODULE_REL, 409, 1, "同域/材料体系/指标/来源号/条件组合的参考值已存在", [{"field": "id", "value": dup.id}]
        )
    row = MevReferenceValue(
        domain=body.domain,
        material_system=body.material_system,
        property=body.property,
        value=body.value,
        uncertainty=body.uncertainty,
        unit=body.unit,
        conditions=body.conditions,
        template_field=body.template_field,
        source_type=body.source_type,
        source_ref=body.source_ref,
        valid_from=body.valid_from,
        valid_to=body.valid_to,
        created_by=_uuid(ctx.user_id) or uuid.uuid4(),
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        action="rel.reference_value.create",
        target_type="reference_value",
        target_id=str(row.id),
        detail={"domain": body.domain, "property": body.property},
    )
    await session.commit()
    return _ref_dict(row)


async def update_reference_value(
    session: AsyncSession, *, ctx: RequestContext, body: ReferenceValueUpdate
) -> dict[str, Any]:
    row = await session.get(MevReferenceValue, body.id)
    if row is None:
        raise not_found(MODULE_REL, "参考值")
    changes = body.model_dump(exclude={"id"}, exclude_none=True)
    if "source_type" in changes and changes["source_type"] not in VALID_SOURCE_TYPES:
        raise biz(MODULE_REL, 422, 4, "source_type 非法", [{"field": "source_type", "value": changes["source_type"]}])
    for k, v in changes.items():
        setattr(row, k, v)
    await audit.record(
        session,
        action="rel.reference_value.update",
        target_type="reference_value",
        target_id=str(row.id),
        detail={"fields": sorted(changes)},
    )
    await session.commit()
    return _ref_dict(row)


async def delete_reference_value(session: AsyncSession, *, ctx: RequestContext, ref_id: int) -> dict[str, Any]:
    row = await session.get(MevReferenceValue, ref_id)
    if row is None:
        raise not_found(MODULE_REL, "参考值")
    detail = _ref_dict(row)
    await session.delete(row)
    await audit.record(
        session,
        action="rel.reference_value.delete",
        target_type="reference_value",
        target_id=str(ref_id),
        detail={"domain": detail["domain"], "property": detail["property"]},
    )
    await session.commit()
    return {"deleted": True, "id": ref_id}


# ── 指标算子输入（REL-02~05） ───────────────────────────────────────────────


async def select_rule_pack(session: AsyncSession, *, dataset_id: str, domain: str | None) -> MevConfigProfile | None:
    """选本数据集评价所用的规则包：最近一次校核的 → 同域已发布 → 通用已发布。

    校核过就用校核的那份，保证「看过的违规」与「算出的指标分」同源；没有校核
    时按领域取最新已发布规则包，再退到领域为空的通用包。
    """
    check = (
        await session.execute(
            select(MevRelCheck)
            .where(MevRelCheck.dataset_id == dataset_id)
            .order_by(MevRelCheck.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if check is not None:
        profile = (
            await session.execute(
                select(MevConfigProfile).where(
                    MevConfigProfile.profile_id == check.rule_set_id,
                    MevConfigProfile.version == check.rule_set_version,
                )
            )
        ).scalar_one_or_none()
        if profile is not None:
            return profile

    base = select(MevConfigProfile).where(
        MevConfigProfile.profile_type == "rule_set",
        MevConfigProfile.status == "published",
    )
    if domain:
        scoped = (
            await session.execute(
                base.where(MevConfigProfile.domain == domain)
                .order_by(MevConfigProfile.updated_at.desc(), MevConfigProfile.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if scoped is not None:
            return scoped
    return (
        await session.execute(
            base.where(MevConfigProfile.domain.is_(None))
            .order_by(MevConfigProfile.updated_at.desc(), MevConfigProfile.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def rule_kinds_of_check(session: AsyncSession, check: MevRelCheck) -> dict[str, str]:
    """校核所用规则包的 rule_id → kind；包已删/改时返回空，调用方退回旧口径。"""
    profile = (
        await session.execute(
            select(MevConfigProfile).where(
                MevConfigProfile.profile_id == check.rule_set_id,
                MevConfigProfile.version == check.rule_set_version,
            )
        )
    ).scalar_one_or_none()
    if profile is None:
        return {}
    from app.modules.rel.scan import rule_kind_map

    return rule_kind_map(list((profile.payload or {}).get("rules") or []))


async def _load_reference_values(session: AsyncSession, domain: str | None) -> list[dict[str, Any]]:
    """该领域的全部有效参考值，转成纯量 dict（Numeric → float）。"""
    if not domain:
        return []
    rows = (await session.execute(select(MevReferenceValue).where(MevReferenceValue.domain == domain))).scalars().all()
    today = date.today()
    out: list[dict[str, Any]] = []
    for row in rows:
        if row.valid_from and today < row.valid_from:
            continue
        if row.valid_to and today > row.valid_to:
            continue
        out.append(
            {
                "id": row.id,
                "template_field": row.template_field,
                "property": row.property,
                "value": float(row.value),
                "uncertainty": float(row.uncertainty) if row.uncertainty is not None else None,
                "unit": row.unit,
                "conditions": row.conditions or {},
            }
        )
    return out


async def load_rel_indicator_inputs(session: AsyncSession, dataset_id: str) -> dict[str, Any]:
    """REL-02~05 算子的输入面：最近表格快照 + 规则包 + 单位归一 + 参考值。

    读取一次、四个算子共用同一口径（各自调用一次；快照条数有上限，成本可接受）。
    单位集合把规则、样本与参考值一并收集，避免 REL-02 在规则包没有 unit_norm 时
    拿不到归一表。
    """
    from app.common import ontology
    from app.modules.data import service as data_service
    from app.modules.rel import scan as rel_scan

    dataset = await session.get(MevDataset, dataset_id)
    domain = dataset.domain if dataset is not None else None

    snapshot = await data_service.latest_snapshot(session, dataset_id, "tabular")
    records: list[dict[str, Any]] = []
    snapshot_id: str | None = None
    if snapshot is not None:
        package = await data_service.read_package(session, snapshot.snapshot_id)
        records = [r for r in package.get("records") or [] if isinstance(r, dict)]
        snapshot_id = snapshot.snapshot_id

    profile = await select_rule_pack(session, dataset_id=dataset_id, domain=domain)
    rules = list((profile.payload or {}).get("rules") or []) if profile is not None else []
    references = await _load_reference_values(session, domain)

    unit_values = rel_scan.collect_unit_values(records, rules)
    seen = set(unit_values)
    for record in records:
        unit = record.get("unit")
        if unit is not None and str(unit) not in seen:
            seen.add(str(unit))
            unit_values.append(str(unit))
    for ref in references:
        unit = ref.get("unit")
        if unit is not None and str(unit) not in seen:
            seen.add(str(unit))
            unit_values.append(str(unit))
    unit_map, unit_source = await ontology.canonicalize_units(unit_values)

    return {
        "dataset_id": dataset_id,
        "domain": domain,
        "snapshot_id": snapshot_id,
        "records": records,
        "rules": rules,
        "unit_map": unit_map,
        "unit_source": unit_source,
        "references": references,
        "rule_set": None
        if profile is None
        else {
            "profile_id": profile.profile_id,
            "version": profile.version,
            "status": profile.status,
        },
    }
