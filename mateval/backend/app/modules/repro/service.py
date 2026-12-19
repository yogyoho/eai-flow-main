"""复现服务（详细设计 §7.5；二期 §3 执行面）。

执行器口径：
- offline：生成离线任务包（默认，始终可用）；
- sandbox：走 MateVal 自有执行器（MATEVAL_REPRO_RUNNER_URL）或平台供给器（PROVISIONER_URL），
  两者都未配置时 422 MEV-REP-50051；
- node：节点代理经 `/api/v1/agent/tasks/poll` 领取、本地执行并回传（节点须 active）。
要素完备率低于阈值（默认 0.70）判"复现性不可评"（MEV-REP-42201），不判不合格。
回传回填后出箱 repro.task.completed，并创建 scope=["REP"]、trigger_type="repro" 的定向评价任务。
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common import audit, idempotency, outbox
from app.common.errors import MODULE_REP, BizError, biz, err, not_found
from app.common.hashing import canonical_json, sha256_of
from app.common.objectstore import get_object_store, presign_url
from app.config import get_settings
from app.models.audit import MevAuditLog
from app.models.lineage import MevDataset, MevNodeRegistry
from app.models.meta import MevConfigProfile
from app.models.rel import MevReproDeviation, MevReproSnapshot, MevReproTask
from app.modules.repro.schemas import ReproTaskCreate, ReproTaskHeartbeat, ReproTaskReport, SnapshotCreate

logger = logging.getLogger("mateval.repro")

EIGHT_ELEMENTS: dict[str, str] = {
    "composition": "配方成分",
    "process_parameters": "工艺参数",
    "test_standard": "测试标准",
    "instrument_calibration": "仪器与校准",
    "scripts_code": "脚本与代码",
    "random_seed": "随机种子",
    "software_versions": "软件版本",
    "data_snapshot": "数据快照",
}
TEMPLATE_REQUIRED: dict[str, tuple[str, ...]] = {
    "general@1.0": (),
    "vasp@2.1": (
        "vasp_encut",
        "vasp_kpoints",
        "vasp_pseudopotential",
        "vasp_ediff",
        "vasp_imaginary_frequency",
        "vasp_command",
    ),
    "qe@1.4": (
        "qe_ecutwfc",
        "qe_ecutrho",
        "qe_kpoints",
        "qe_pseudopotential",
        "qe_conv_thr",
        "qe_command",
    ),
    "md@1.0": (
        "md_ensemble",
        "md_temperature",
        "md_pressure",
        "md_timestep",
        "md_total_steps",
        "md_force_field",
        "md_equilibration_steps",
        "md_command",
    ),
    "dft@1.0": (
        "dft_basis_set",
        "dft_functional",
        "dft_convergence",
        "dft_kpoint_mesh",
        "dft_software",
        "dft_command",
    ),
    "calphad@1.0": (
        "calphad_database",
        "calphad_phase_list",
        "calphad_temperature_range",
        "calphad_step_size",
        "calphad_software",
        "calphad_command",
    ),
}
CRITICAL_TEMPLATE_KEYS = {"vasp_command", "qe_command"}
# 快照头元数据（与原型 P-16「通用八要素 + 元数据 = 16 项」同口径）：
# 前 6 项由服务端按请求/数据集/会话事实回填，后 2 项由客户端申报（image_ref / env_uri）。
# 客户端提交的同名键一律被服务端事实覆盖，present 不采信客户端断言。
SNAPSHOT_METADATA: dict[str, str] = {
    "meta_dataset_id": "数据集标识",
    "meta_dataset_fingerprint": "数据集指纹",
    "meta_template_ref": "模板标识",
    "meta_data_class": "数据密级",
    "meta_bundle_fingerprint": "要素包指纹",
    "meta_owner": "登记人",
    "meta_image_ref": "环境镜像",
    "meta_env_uri": "环境说明 URI",
}
DEFAULT_MIN_COMPLETENESS = 0.70
ALLOWED_TAXONOMY = ("missing_element", "env_not_restorable", "out_of_tolerance", "timeout")
VERDICT_CUTS: list[tuple[float, str]] = [(0.95, "excellent"), (0.90, "good"), (0.80, "pass")]
RETURN_FORMAT_SPEC = {
    "format": "json",
    "fields": [
        "deviations[record_fingerprint,metric,original_value,reproduced_value,tolerance,within_tolerance]",
        "success_rate",
        "failure_taxonomy",
        "result_uri",
    ],
    "transport": "POST /api/v1/repro/tasks/{task_id}/report（X-Internal-Auth 服务通道）",
}
ACTIVE_STATUSES = ("pending", "dispatched", "running")
TERMINAL_STATUSES = ("succeeded", "failed", "timeout", "not_evaluable", "cancelled")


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


def _snapshot_dict(row: MevReproSnapshot) -> dict[str, Any]:
    return {
        "snapshot_id": row.snapshot_id,
        "dataset_id": row.dataset_id,
        "dataset_fingerprint": row.dataset_fingerprint,
        "template_ref": row.template_ref or "general@1.0",
        "elements": row.elements,
        "completeness": float(row.completeness) if row.completeness is not None else None,
        "missing_elements": row.missing_elements,
        "image_ref": row.image_ref,
        "script_uri": row.script_uri,
        "random_seed": row.random_seed,
        "env_uri": row.env_uri,
        "bundle_uri": row.bundle_uri,
        "bundle_fingerprint": row.bundle_fingerprint,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _required_keys(template_ref: str | None) -> list[str]:
    template = template_ref or "general@1.0"
    extras = TEMPLATE_REQUIRED.get(template)
    if extras is None:
        raise biz(MODULE_REP, 422, 1, f"不支持的复现模板：{template}", [{"field": "template_ref"}])
    return list(EIGHT_ELEMENTS) + list(SNAPSHOT_METADATA) + list(extras)


def _metadata_elements(
    *,
    dataset_id: str | None,
    dataset_fingerprint: str | None,
    template_ref: str | None,
    data_class: str | None,
    bundle_fingerprint: str | None,
    owner: str | None,
    image_ref: str | None,
    env_uri: str | None,
) -> dict[str, dict[str, Any]]:
    """8 项快照元数据的 present/value（空串/None 视为未填）。"""
    values = {
        "meta_dataset_id": dataset_id,
        "meta_dataset_fingerprint": dataset_fingerprint,
        "meta_template_ref": template_ref,
        "meta_data_class": data_class,
        "meta_bundle_fingerprint": bundle_fingerprint,
        "meta_owner": owner,
        "meta_image_ref": image_ref,
        "meta_env_uri": env_uri,
    }
    out: dict[str, dict[str, Any]] = {}
    for key, value in values.items():
        text = str(value).strip() if value is not None else ""
        out[key] = {"present": bool(text), "value": text or None}
    return out


def _snapshot_completeness(elements: dict[str, Any], template_ref: str | None) -> tuple[float, list[str], list[str]]:
    required = _required_keys(template_ref)
    present = [key for key in required if bool((elements.get(key) or {}).get("present"))]
    missing = [key for key in required if key not in present]
    completeness = round(len(present) / len(required), 4) if required else 0.0
    if CRITICAL_TEMPLATE_KEYS & set(missing):
        completeness = min(completeness, 0.59)
    return completeness, present, missing


def _task_dict(row: MevReproTask) -> dict[str, Any]:
    return {
        "task_id": row.task_id,
        "snapshot_id": row.snapshot_id,
        "dataset_id": row.dataset_id,
        "eval_task_id": row.eval_task_id,
        "tolerance_profile_id": row.tolerance_profile_id,
        "tolerance_profile_version": row.tolerance_profile_version,
        "executor": row.executor,
        "node_id": row.node_id,
        "sample_ratio": float(row.sample_ratio) if row.sample_ratio is not None else None,
        "timeout_minutes": row.timeout_minutes,
        "status": row.status,
        "executor_ref": row.executor_ref,
        "progress": float(row.progress) if row.progress is not None else None,
        "heartbeat_at": row.heartbeat_at,
        "success_rate": float(row.success_rate) if row.success_rate is not None else None,
        "deviation_mean": float(row.deviation_mean) if row.deviation_mean is not None else None,
        "failure_taxonomy": row.failure_taxonomy,
        "verdict": row.verdict,
        "result_uri": row.result_uri,
        "result_fingerprint": row.result_fingerprint,
        "actual_image_ref": row.actual_image_ref,
        "actual_env_fingerprint": row.actual_env_fingerprint,
        "failure_reason": row.failure_reason,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
    }


def _profile_payload(session_profile: MevConfigProfile) -> dict[str, Any]:
    payload = session_profile.payload if isinstance(session_profile.payload, dict) else {}
    return payload


async def register_snapshot(
    session: AsyncSession, *, ctx: RequestContext, body: SnapshotCreate, idem: tuple[str, str] | None = None
) -> dict[str, Any]:
    await _set_rls(session, ctx)
    ds = await session.get(MevDataset, body.dataset_id)
    if ds is None:
        raise not_found(MODULE_REP, "数据集")

    content_elements = {k: v.model_dump() for k, v in body.elements.items() if k not in SNAPSHOT_METADATA}
    fingerprint_material = {
        "dataset_id": body.dataset_id,
        "dataset_fingerprint": ds.current_fingerprint,
        "template_ref": body.template_ref,
        "elements": content_elements,
    }
    bundle_fingerprint = sha256_of(fingerprint_material)
    elements = {
        **content_elements,
        **_metadata_elements(
            dataset_id=body.dataset_id,
            dataset_fingerprint=ds.current_fingerprint,
            template_ref=body.template_ref,
            data_class=ds.data_class,
            bundle_fingerprint=bundle_fingerprint,
            owner=ctx.username or ctx.user_id,
            image_ref=body.image_ref,
            env_uri=body.env_uri,
        ),
    }
    completeness, _present, missing = _snapshot_completeness(elements, body.template_ref)

    dup = (
        await session.execute(
            select(MevReproSnapshot).where(
                MevReproSnapshot.dataset_id == body.dataset_id,
                MevReproSnapshot.bundle_fingerprint == bundle_fingerprint,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise biz(
            MODULE_REP, 409, 2, "同数据集同指纹的快照已登记", [{"field": "snapshot_id", "value": dup.snapshot_id}]
        )

    row = MevReproSnapshot(
        snapshot_id=f"mev.reprosnap.{uuid.uuid4()}",
        dataset_id=body.dataset_id,
        dataset_fingerprint=ds.current_fingerprint,
        template_ref=body.template_ref,
        elements=elements,
        completeness=completeness,
        missing_elements=missing,
        image_ref=body.image_ref,
        script_uri=body.script_uri,
        random_seed=body.random_seed or elements.get("random_seed", {}).get("fingerprint"),
        env_uri=body.env_uri,
        bundle_uri=None,  # 打包对象在派发 offline 任务时生成
        bundle_fingerprint=bundle_fingerprint,
        created_by=_uuid_or_none(ctx.user_id),
    )
    session.add(row)
    await audit.record(
        session,
        action="repro.snapshot.register",
        target_type="repro_snapshot",
        target_id=row.snapshot_id,
        detail={"completeness": completeness, "missing": missing, "bundle_fingerprint": bundle_fingerprint},
    )
    data = _snapshot_dict(row)
    if idem:
        await idempotency.save(session, idem_key=idem[0], req_hash=idem[1], status_code=201, response=data)
    await session.commit()
    return data


async def get_snapshot(session: AsyncSession, *, snapshot_id: str) -> MevReproSnapshot:
    row = await session.get(MevReproSnapshot, snapshot_id)
    if row is None:
        raise not_found(MODULE_REP, "复现快照")
    return row


async def get_completeness(session: AsyncSession, *, snapshot_id: str) -> dict[str, Any]:
    row = await get_snapshot(session, snapshot_id=snapshot_id)
    required = _required_keys(row.template_ref)
    ds = await session.get(MevDataset, row.dataset_id)
    # 元数据按行事实回填后再算 present：历史快照（登记于元数据口径之前）同样可核对；
    # completeness/missing 保留登记时的冻结值。
    elements = {
        **(row.elements or {}),
        **_metadata_elements(
            dataset_id=row.dataset_id,
            dataset_fingerprint=row.dataset_fingerprint,
            template_ref=row.template_ref or "general@1.0",
            data_class=ds.data_class if ds is not None else None,
            bundle_fingerprint=row.bundle_fingerprint,
            owner=str(row.created_by) if row.created_by else None,
            image_ref=row.image_ref,
            env_uri=row.env_uri,
        ),
    }
    return {
        "snapshot_id": row.snapshot_id,
        "dataset_id": row.dataset_id,
        "template_ref": row.template_ref or "general@1.0",
        "required_elements": required,
        "completeness": float(row.completeness),
        "missing_elements": row.missing_elements,
        "present_elements": [k for k in required if elements.get(k, {}).get("present")],
        "bundle_fingerprint": row.bundle_fingerprint,
        "evaluable": float(row.completeness) >= DEFAULT_MIN_COMPLETENESS,
    }


async def list_snapshots(
    session: AsyncSession,
    *,
    request: Any,
    ctx: RequestContext,
    dataset_id: str | None,
    page: int,
    page_size: int,
) -> tuple[list[dict[str, Any]], int]:
    from app.models.lineage import MevDataset

    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        return [], 0
    await _set_rls(session, ctx)
    stmt = select(MevReproSnapshot).join(MevDataset, MevDataset.dataset_id == MevReproSnapshot.dataset_id)
    count_stmt = (
        select(func.count())
        .select_from(MevReproSnapshot)
        .join(MevDataset, MevDataset.dataset_id == MevReproSnapshot.dataset_id)
    )
    if node_filter is not None:
        stmt = stmt.where(MevDataset.node_id.in_(node_filter))
        count_stmt = count_stmt.where(MevDataset.node_id.in_(node_filter))
    if dataset_id:
        stmt = stmt.where(MevReproSnapshot.dataset_id == dataset_id)
        count_stmt = count_stmt.where(MevReproSnapshot.dataset_id == dataset_id)
    total = int((await session.execute(count_stmt)).scalar() or 0)
    rows = (
        (
            await session.execute(
                stmt.order_by(MevReproSnapshot.created_at.desc()).offset(max(0, page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_snapshot_dict(r) for r in rows], total


async def build_task_package(session: AsyncSession, row: MevReproTask) -> dict[str, Any]:
    """任务包（离线包 / 沙箱 / 节点代理共用，§3.1）。"""
    snapshot = await get_snapshot(session, snapshot_id=row.snapshot_id)
    profile = (
        await session.execute(
            select(MevConfigProfile).where(
                MevConfigProfile.profile_type == "tolerance",
                MevConfigProfile.profile_id == row.tolerance_profile_id,
                MevConfigProfile.version == row.tolerance_profile_version,
            )
        )
    ).scalar_one_or_none()
    return {
        "task_id": row.task_id,
        "snapshot": {
            "snapshot_id": snapshot.snapshot_id,
            "dataset_id": snapshot.dataset_id,
            "dataset_fingerprint": snapshot.dataset_fingerprint,
            "image_ref": snapshot.image_ref,
            "elements": snapshot.elements,
            "completeness": float(snapshot.completeness),
            "bundle_fingerprint": snapshot.bundle_fingerprint,
        },
        "random_seed": snapshot.random_seed,
        "tolerance": {
            "profile_id": row.tolerance_profile_id,
            "version": row.tolerance_profile_version,
            "payload": _profile_payload(profile) if profile is not None else {},
        },
        "sample_ratio": float(row.sample_ratio),
        "timeout_minutes": int(row.timeout_minutes),
        "return_format": RETURN_FORMAT_SPEC,
    }


async def create_task(
    session: AsyncSession, *, ctx: RequestContext, body: ReproTaskCreate, idem: tuple[str, str] | None = None
) -> dict[str, Any]:
    await _set_rls(session, ctx)
    snapshot = await get_snapshot(session, snapshot_id=body.snapshot_id)
    node_filter = await dataset_node_filter(session, request=None, ctx=ctx)  # request=None：范围已由调用方鉴权给出
    if node_filter == []:
        raise not_found(MODULE_REP, "复现快照")
    if node_filter is not None:
        ds = await session.get(MevDataset, snapshot.dataset_id)
        if ds is None or ds.node_id not in node_filter:
            raise not_found(MODULE_REP, "复现快照")
    profile = (
        await session.execute(
            select(MevConfigProfile).where(
                MevConfigProfile.profile_type == "tolerance",
                MevConfigProfile.profile_id == body.tolerance_profile_id,
                MevConfigProfile.version == body.tolerance_profile_version,
            )
        )
    ).scalar_one_or_none()
    if profile is None or profile.status != "published":
        raise biz(
            MODULE_REP,
            400,
            2,
            "容差配置不存在或未发布",
            [{"field": "tolerance_profile_id", "value": body.tolerance_profile_id}],
        )
    payload = _profile_payload(profile)
    min_completeness = float(payload.get("min_completeness", DEFAULT_MIN_COMPLETENESS))
    if float(snapshot.completeness) < min_completeness:
        raise biz(
            MODULE_REP,
            422,
            1,
            "要素完备率低于阈值，补齐即可评（复现性不可评，不判不合格）",
            [
                {"field": "completeness", "value": float(snapshot.completeness)},
                {"field": "threshold", "value": min_completeness},
            ],
        )
    if body.executor == "node" and not body.node_id:
        raise biz(MODULE_REP, 422, 3, "executor=node 时 node_id 必填", [{"field": "node_id"}])
    settings = get_settings()
    runner_ready = bool(settings.repro_runner_url and settings.repro_runner_token)
    if body.executor == "sandbox" and not (runner_ready or settings.provisioner_url):
        # 二期：沙箱执行器走 MateVal 自有执行器或平台供给器；都没有时 fail-closed，不伪造执行。
        raise BizError(
            err(MODULE_REP, 500, 51),
            "执行器 sandbox 不可用：未配置沙箱执行器（MATEVAL_REPRO_RUNNER_URL / PROVISIONER_URL），"
            "请改用 offline 离线任务包",
            status_code=422,
            details=[
                {"field": "executor", "value": body.executor},
                {"field": "env", "value": "MATEVAL_REPRO_RUNNER_URL / PROVISIONER_URL"},
            ],
        )
    if body.executor == "node":
        node = await session.get(MevNodeRegistry, body.node_id) if body.node_id else None
        if node is None or node.status != "active":
            raise BizError(
                err(MODULE_REP, 500, 51),
                "执行器 node 不可用：节点不存在或已停用",
                status_code=422,
                details=[{"field": "node_id", "value": body.node_id}],
            )

    active = (
        await session.execute(
            select(MevReproTask).where(
                MevReproTask.snapshot_id == snapshot.snapshot_id, MevReproTask.status.in_(ACTIVE_STATUSES)
            )
        )
    ).scalar_one_or_none()
    if active is not None:
        # code 固定 MEV-REP-42301（同快照已有进行中任务），HTTP 状态按接口约定取 409
        raise BizError(
            err(MODULE_REP, 423, 1),
            "同快照已有进行中的复现任务",
            status_code=409,
            details=[{"field": "task_id", "value": active.task_id}],
        )

    row = MevReproTask(
        task_id=f"mev.reprotask.{uuid.uuid4()}",
        snapshot_id=snapshot.snapshot_id,
        dataset_id=snapshot.dataset_id,
        eval_task_id=body.eval_task_id,
        tolerance_profile_id=body.tolerance_profile_id,
        tolerance_profile_version=body.tolerance_profile_version,
        executor=body.executor,
        node_id=body.node_id,
        sample_ratio=body.sample_ratio,
        timeout_minutes=body.timeout_minutes,
        status="pending",
        created_by=_uuid_or_none(ctx.user_id),
    )
    session.add(row)
    await session.flush()

    extra: dict[str, Any] = {}
    if body.executor == "offline":
        package = await build_task_package(session, row)
        store = get_object_store()
        key, fp = store.put_bytes("repro", canonical_json(package).encode("utf-8"))
        row.status = "dispatched"
        row.executor_ref = key
        row.started_at = _now()
        extra = {
            "package_key": key,
            "package_fingerprint": fp,
            "download_url": presign_url(key, store.presign_token(key)),
        }

    await audit.record(
        session,
        action="repro.task.create",
        target_type="repro_task",
        target_id=row.task_id,
        detail={"executor": row.executor, "status": row.status, "snapshot_id": snapshot.snapshot_id},
    )
    data = {**_task_dict(row), **extra}
    if idem:
        await idempotency.save(session, idem_key=idem[0], req_hash=idem[1], status_code=202, response=data)
    await session.commit()
    if body.executor == "sandbox":
        from app.modules.repro import sandbox

        data.update(sandbox.start(row.task_id))
    return data


async def list_tasks(
    session: AsyncSession,
    *,
    request: Any,
    ctx: RequestContext,
    page: int,
    page_size: int,
    dataset_id: str | None,
    snapshot_id: str | None,
    status: str | None,
) -> tuple[list[dict[str, Any]], int]:
    from app.models.lineage import MevDataset

    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        return [], 0
    await _set_rls(session, ctx)
    stmt = select(MevReproTask).join(MevDataset, MevDataset.dataset_id == MevReproTask.dataset_id)
    count_stmt = (
        select(func.count())
        .select_from(MevReproTask)
        .join(MevDataset, MevDataset.dataset_id == MevReproTask.dataset_id)
    )
    if node_filter is not None:
        stmt = stmt.where(MevDataset.node_id.in_(node_filter))
        count_stmt = count_stmt.where(MevDataset.node_id.in_(node_filter))
    for col, val in (
        (MevReproTask.dataset_id, dataset_id),
        (MevReproTask.snapshot_id, snapshot_id),
        (MevReproTask.status, status),
    ):
        if val:
            stmt = stmt.where(col == val)
            count_stmt = count_stmt.where(col == val)
    total = (await session.execute(count_stmt)).scalar() or 0
    rows = (
        (
            await session.execute(
                stmt.order_by(MevReproTask.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_task_dict(r) for r in rows], int(total)


async def _visible_task(session: AsyncSession, *, request: Any, ctx: RequestContext, task_id: str) -> MevReproTask:
    from app.models.lineage import MevDataset

    node_filter = await dataset_node_filter(session, request, ctx)
    if node_filter == []:
        raise not_found(MODULE_REP, "复现任务")
    stmt = (
        select(MevReproTask)
        .join(MevDataset, MevDataset.dataset_id == MevReproTask.dataset_id)
        .where(MevReproTask.task_id == task_id)
    )
    if node_filter is not None:
        stmt = stmt.where(MevDataset.node_id.in_(node_filter))
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise not_found(MODULE_REP, "复现任务")
    return row


async def get_task(session: AsyncSession, *, request: Any, ctx: RequestContext, task_id: str) -> dict[str, Any]:
    row = await _visible_task(session, request=request, ctx=ctx, task_id=task_id)
    return _task_dict(row)


async def get_task_result(session: AsyncSession, *, request: Any, ctx: RequestContext, task_id: str) -> dict[str, Any]:
    row = await _visible_task(session, request=request, ctx=ctx, task_id=task_id)
    deviations = (
        (
            await session.execute(
                select(MevReproDeviation)
                .where(MevReproDeviation.task_id == task_id)
                .order_by(MevReproDeviation.record_fingerprint, MevReproDeviation.metric)
            )
        )
        .scalars()
        .all()
    )
    return {
        **_task_dict(row),
        "deviations": [
            {
                "record_fingerprint": d.record_fingerprint,
                "metric": d.metric,
                "original_value": d.original_value,
                "reproduced_value": d.reproduced_value,
                "tolerance": d.tolerance,
                "deviation_rate": _deviation_rate(d.original_value, d.reproduced_value),
                "within_tolerance": d.within_tolerance,
            }
            for d in deviations
        ],
    }


def _deviation_rate(original: Any, reproduced: Any) -> float | None:
    """偏差率 = |复现值-原始值| / |原始值|；原始值缺失或为 0 返回 None。"""
    try:
        o = float(original)
        r = float(reproduced)
    except (TypeError, ValueError):
        return None
    if o == 0:
        return None
    return round(abs(r - o) / abs(o), 6)


async def task_timeline(session: AsyncSession, *, request: Any, ctx: RequestContext, task_id: str) -> dict[str, Any]:
    """复现执行阶段时间线与心跳统计（原型 repro-task-detail）。"""
    row = await _visible_task(session, request=request, ctx=ctx, task_id=task_id)
    now = _now()
    heartbeat_count = (
        await session.execute(
            select(func.count())
            .select_from(MevAuditLog)
            .where(MevAuditLog.action == "repro.task.heartbeat", MevAuditLog.target_id == task_id)
        )
    ).scalar_one()
    stages = [
        {
            "stage": "下发",
            "at": row.created_at,
            "status": "succeeded" if row.executor_ref or row.started_at else "pending",
        },
        {"stage": "环境预检", "at": row.started_at, "status": "succeeded" if row.started_at else "pending"},
        {
            "stage": "执行",
            "at": row.started_at,
            "status": "running"
            if row.status in ("dispatched", "running")
            else ("succeeded" if row.finished_at else "pending"),
            "progress": float(row.progress) if row.progress is not None else None,
        },
        {"stage": "结果回收", "at": row.finished_at, "status": "succeeded" if row.result_uri else "pending"},
        {"stage": "偏差评定", "at": row.finished_at, "status": "succeeded" if row.verdict else "pending"},
    ]
    interval = None
    if row.heartbeat_at is not None and row.started_at is not None:
        interval = round((row.heartbeat_at - row.started_at).total_seconds(), 1)
    return {
        "task_id": task_id,
        "status": row.status,
        "stages": stages,
        "heartbeat_count": int(heartbeat_count or 0),
        "last_heartbeat_at": row.heartbeat_at,
        "max_interval_seconds": interval,
        "now": now,
    }


async def export_tasks_csv(
    session: AsyncSession, *, request: Any, ctx: RequestContext, status: str | None = None
) -> bytes:
    """复现任务清单 CSV（最多 5000 行）。"""
    import csv
    import io

    items, _ = await list_tasks(session, request=request, ctx=ctx, page=1, page_size=5000, status=status)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["任务号", "快照号", "数据集", "状态", "进度", "成功率", "平均偏差", "结论", "创建时间", "结束时间"]
    )
    for it in items:
        writer.writerow(
            [
                it.get("task_id"),
                it.get("snapshot_id"),
                it.get("dataset_id"),
                it.get("status"),
                it.get("progress"),
                it.get("success_rate"),
                it.get("deviation_mean"),
                it.get("verdict"),
                it.get("created_at"),
                it.get("finished_at"),
            ]
        )
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


async def cancel_task(session: AsyncSession, *, ctx: RequestContext, request: Any, task_id: str) -> dict[str, Any]:
    row = await _visible_task(session, request=request, ctx=ctx, task_id=task_id)
    if row.status not in ACTIVE_STATUSES:
        raise biz(MODULE_REP, 409, 4, "任务已终态，无法取消", [{"field": "status", "value": row.status}])
    row.status = "cancelled"
    row.finished_at = _now()
    await audit.record(
        session, action="repro.task.cancel", target_type="repro_task", target_id=task_id, detail={"from": row.status}
    )
    await session.commit()
    return _task_dict(row)


def _verdict_for(success_rate: float) -> str:
    for cut, verdict in VERDICT_CUTS:
        if success_rate >= cut:
            return verdict
    return "fail"


async def report_task(
    session: AsyncSession, *, ctx: RequestContext, task_id: str, body: ReproTaskReport
) -> dict[str, Any]:
    """回传回填（服务/节点通道）：幂等——任务已终态时直接返回当前结果。"""
    row = await session.get(MevReproTask, task_id)
    if row is None:
        raise not_found(MODULE_REP, "复现任务")
    if row.status in TERMINAL_STATUSES:
        return {**_task_dict(row), "idempotent_replay": True}

    taxonomy = [t for t in body.failure_taxonomy if t in ALLOWED_TAXONOMY]
    for dev in body.deviations:
        await session.merge(
            MevReproDeviation(
                task_id=task_id,
                record_fingerprint=dev.record_fingerprint,
                metric=dev.metric,
                original_value=dev.original_value,
                reproduced_value=dev.reproduced_value,
                tolerance=dev.tolerance,
                within_tolerance=dev.within_tolerance,
            )
        )

    total = len(body.deviations)
    if total:
        within = sum(1 for d in body.deviations if d.within_tolerance)
        success_rate = round(within / total, 4) if body.success_rate is None else float(body.success_rate)
        rel_errors = [
            abs((d.reproduced_value or 0.0) - (d.original_value or 0.0)) / max(abs(d.original_value or 0.0), 1e-9)
            for d in body.deviations
            if d.reproduced_value is not None and d.original_value is not None
        ]
        row.status = "succeeded"
        row.success_rate = success_rate
        row.deviation_mean = round(sum(rel_errors) / len(rel_errors), 6) if rel_errors else None
        row.verdict = _verdict_for(success_rate)
        row.failure_taxonomy = taxonomy or (["out_of_tolerance"] if within < total else [])
        row.deviations = [{"metric": d.metric, "within_tolerance": bool(d.within_tolerance)} for d in body.deviations]
    elif "timeout" in taxonomy:
        row.status = "timeout"
        row.verdict = "not_evaluable"  # §7.5：超时降级为"未评"，不判不合格
        row.failure_taxonomy = taxonomy
    elif "env_not_restorable" in taxonomy:
        row.status = "not_evaluable"
        row.verdict = "not_evaluable"
        row.failure_taxonomy = taxonomy
    elif body.success is False or body.failure_reason:
        row.status = "failed"
        row.failure_taxonomy = taxonomy
        row.failure_reason = body.failure_reason or "执行器报告失败"
    else:
        row.status = "failed"
        row.failure_reason = body.failure_reason or "回传缺少偏差明细且未声明成功"

    row.result_uri = body.result_uri
    row.result_fingerprint = body.result_fingerprint
    row.actual_image_ref = body.actual_image_ref
    row.actual_env_fingerprint = body.actual_env_fingerprint
    row.progress = 100
    row.heartbeat_at = _now()
    row.finished_at = _now()

    await outbox.enqueue(
        session,
        event_type="repro.task.completed",
        aggregate_type="repro_task",
        aggregate_id=task_id,
        payload={
            "task_id": task_id,
            "dataset_id": row.dataset_id,
            "snapshot_id": row.snapshot_id,
            "status": row.status,
            "verdict": row.verdict,
            "success_rate": None if row.success_rate is None else float(row.success_rate),
        },
        destination="platform",
    )
    await audit.record(
        session,
        action="repro.task.report",
        target_type="repro_task",
        target_id=task_id,
        detail={"status": row.status, "verdict": row.verdict, "taxonomy": row.failure_taxonomy},
    )

    # 定向重评：scope=["REP"]、trigger_type="repro"。engine 为兄弟模块（运行时导入）；
    # 假定其只增行不提交，由本事务统一 commit；失败不阻断回填。
    directed_task: dict[str, Any] | None = None
    try:
        from app.modules.engine import create_task as engine_create_task

        directed_task = await engine_create_task(
            session,
            dataset_id=row.dataset_id,
            scope=["REP"],
            trigger_type="repro",
            requested_by=ctx.user_id or None,
        )
    except Exception as exc:  # noqa: BLE001 — 引擎不可用不阻断回传回填
        logger.warning("创建 REP 定向评价任务失败（task_id=%s）：%s: %s", task_id, type(exc).__name__, exc)

    await session.commit()
    return {**_task_dict(row), "directed_eval_task": directed_task, "idempotent_replay": False}


async def heartbeat_task(
    session: AsyncSession, *, ctx: RequestContext, task_id: str, body: ReproTaskHeartbeat
) -> dict[str, Any]:
    """执行器心跳（§9.3）：pending/dispatched → running，进度只增不减；终态幂等返回。"""
    row = await session.get(MevReproTask, task_id)
    if row is None:
        raise not_found(MODULE_REP, "复现任务")
    if row.status in TERMINAL_STATUSES:
        return {**_task_dict(row), "idempotent_replay": True}

    now = _now()
    row.heartbeat_at = now
    if body.executor_ref:
        row.executor_ref = body.executor_ref
    if body.progress is not None:
        current = float(row.progress) if row.progress is not None else 0.0
        row.progress = max(current, min(100.0, float(body.progress)))

    resumed = row.status in ("pending", "dispatched")
    if resumed:
        row.status = "running"
        row.started_at = row.started_at or now
        await outbox.enqueue(
            session,
            event_type="repro.task.running",
            aggregate_type="repro_task",
            aggregate_id=task_id,
            payload={
                "task_id": task_id,
                "dataset_id": row.dataset_id,
                "snapshot_id": row.snapshot_id,
                "executor": row.executor,
                "started_at": now.isoformat(),
            },
            destination="platform",
        )
    await audit.record(
        session,
        action="repro.task.heartbeat",
        target_type="repro_task",
        target_id=task_id,
        detail={"progress": float(row.progress), "resumed": resumed, "message": body.message},
    )
    await session.commit()
    return {**_task_dict(row), "idempotent_replay": False}


async def list_tolerance_profiles(session: AsyncSession, *, include_deprecated: bool = False) -> list[dict[str, Any]]:
    """容差配置集列表（配置集 type=tolerance）。"""
    stmt = select(MevConfigProfile).where(MevConfigProfile.profile_type == "tolerance")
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
            "domain": r.domain,
            "status": r.status,
            "payload_hash": r.payload_hash,
            "change_note": r.change_note,
            "updated_at": r.updated_at,
        }
        for r in rows
    ]
