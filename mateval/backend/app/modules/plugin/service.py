"""P-21 插件管理与审核服务层。

平台不执行插件代码：只登记 manifest、代码包地址与回归结果。发布门禁由最新一次回归结果决定。
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import audit, idempotency
from app.common.errors import MODULE_EVL, biz, not_found
from app.models.meta import MevPlugin, MevPluginRegression

SYSTEM_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
STATUSES = (
    "parsed",
    "in_review",
    "reviewed",
    "regression_failed",
    "regression_passed",
    "published",
    "retired",
    "rejected",
)
STATUS_LABELS = {
    "parsed": "已解析",
    "in_review": "审核中",
    "reviewed": "已审核",
    "regression_failed": "回归失败",
    "regression_passed": "回归通过",
    "published": "已发布",
    "retired": "已退役",
    "rejected": "已驳回",
}
KINDS = ("parser", "validator", "detector", "adapter")
KIND_LABELS = {"parser": "解析器", "validator": "校验器", "detector": "检测器", "adapter": "适配器"}
SOURCE_LABELS = {"human": "人工", "llm": "LLM 生成"}
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
DEFAULT_SANDBOX = {
    "network": False,
    "filesystem": "readonly:/work",
    "cpu": 2,
    "memory_gb": 2,
    "timeout_seconds": 60,
}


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


def _validate_manifest(manifest: Any, kind: str) -> None:
    if not isinstance(manifest, dict) or not manifest:
        raise _err(422, 41, "manifest 必须是非空对象", "manifest")
    entrypoint = manifest.get("entrypoint")
    if not isinstance(entrypoint, str) or not entrypoint.strip():
        raise _err(422, 41, "manifest 缺少 entrypoint", "manifest")
    manifest_kind = manifest.get("kind")
    if manifest_kind is not None and str(manifest_kind) != kind:
        raise _err(422, 41, "manifest.kind 与插件类型不一致", "manifest")
    permissions = manifest.get("permissions")
    if permissions is not None and not isinstance(permissions, dict):
        raise _err(422, 41, "manifest.permissions 必须是对象", "manifest")


def _regression_dto(row: MevPluginRegression) -> dict[str, Any]:
    return {
        "id": int(row.id),
        "suite_id": row.suite_id,
        "total": int(row.total),
        "passed": int(row.passed),
        "failed": int(row.failed),
        "passed_rate": float(row.passed_rate),
        "duration_seconds": float(row.duration_seconds) if row.duration_seconds is not None else None,
        "detail": row.detail or [],
        "run_at": row.run_at.isoformat() if isinstance(row.run_at, datetime) else row.run_at,
    }


def _plugin_dto(row: MevPlugin, latest: MevPluginRegression | None = None) -> dict[str, Any]:
    return {
        "plugin_id": row.plugin_id,
        "version": row.version,
        "name": row.name,
        "kind": row.kind,
        "kind_label": KIND_LABELS.get(row.kind, row.kind),
        "status": row.status,
        "status_label": STATUS_LABELS.get(row.status, row.status),
        "generated_by": row.generated_by,
        "source_label": SOURCE_LABELS.get(row.generated_by, row.generated_by),
        "author": row.author,
        "description": row.description,
        "manifest": row.manifest or {},
        "code_uri": row.code_uri,
        "code_digest": row.code_digest,
        "signature": row.signature,
        "sandbox": row.sandbox or DEFAULT_SANDBOX,
        "reviewed_at": row.reviewed_at.isoformat() if isinstance(row.reviewed_at, datetime) else row.reviewed_at,
        "review_note": row.review_note,
        "published_at": row.published_at.isoformat() if isinstance(row.published_at, datetime) else row.published_at,
        "retired_at": row.retired_at.isoformat() if isinstance(row.retired_at, datetime) else row.retired_at,
        "retire_reason": row.retire_reason,
        "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else row.created_at,
        "updated_at": row.updated_at.isoformat() if isinstance(row.updated_at, datetime) else row.updated_at,
        "latest_regression": _regression_dto(latest) if latest is not None else None,
    }


async def _get(session: AsyncSession, plugin_id: str, version: str) -> MevPlugin:
    row = await session.get(MevPlugin, {"plugin_id": plugin_id, "version": version})
    if row is None:
        raise not_found(MODULE_EVL, "插件")
    return row


async def _latest_map(session: AsyncSession, rows: list[MevPlugin]) -> dict[tuple[str, str], MevPluginRegression]:
    if not rows:
        return {}
    pairs = {(row.plugin_id, row.version) for row in rows}
    records = (
        (
            await session.execute(
                select(MevPluginRegression)
                .where(MevPluginRegression.plugin_id.in_({pid for pid, _ in pairs}))
                .order_by(MevPluginRegression.run_at.desc(), MevPluginRegression.id.desc())
            )
        )
        .scalars()
        .all()
    )
    latest: dict[tuple[str, str], MevPluginRegression] = {}
    for record in records:
        key = (record.plugin_id, record.version)
        if key in pairs and key not in latest:
            latest[key] = record
    return latest


async def list_plugins(
    session: AsyncSession,
    *,
    kind: str | None = None,
    status: str | None = None,
    generated_by: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    conds: list[Any] = []
    if kind:
        conds.append(MevPlugin.kind == kind)
    if status:
        conds.append(MevPlugin.status == status)
    if generated_by:
        conds.append(MevPlugin.generated_by == generated_by)
    if keyword:
        like = f"%{keyword}%"
        conds.append(
            or_(
                MevPlugin.plugin_id.ilike(like),
                MevPlugin.name.ilike(like),
                MevPlugin.version.ilike(like),
                MevPlugin.author.ilike(like),
            )
        )
    total = int((await session.execute(select(func.count()).select_from(MevPlugin).where(*conds))).scalar_one())
    rows = (
        (
            await session.execute(
                select(MevPlugin)
                .where(*conds)
                .order_by(MevPlugin.updated_at.desc(), MevPlugin.plugin_id, MevPlugin.version)
                .offset(max(page - 1, 0) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    latest = await _latest_map(session, list(rows))
    return [_plugin_dto(row, latest.get((row.plugin_id, row.version))) for row in rows], total


async def plugin_stats(session: AsyncSession) -> dict[str, Any]:
    status_rows = (await session.execute(select(MevPlugin.status, func.count()).group_by(MevPlugin.status))).all()
    kind_rows = (await session.execute(select(MevPlugin.kind, func.count()).group_by(MevPlugin.kind))).all()
    source_rows = (
        await session.execute(select(MevPlugin.generated_by, func.count()).group_by(MevPlugin.generated_by))
    ).all()
    by_status = {key: 0 for key in STATUSES}
    by_kind = {key: 0 for key in KINDS}
    by_source = {"human": 0, "llm": 0}
    for key, count in status_rows:
        by_status[key] = int(count)
    for key, count in kind_rows:
        by_kind[key] = int(count)
    for key, count in source_rows:
        by_source[key] = int(count)
    llm_pending = int(
        (
            await session.execute(
                select(func.count())
                .select_from(MevPlugin)
                .where(
                    MevPlugin.generated_by == "llm",
                    MevPlugin.status.in_(("parsed", "in_review")),
                )
            )
        ).scalar_one()
    )
    return {
        "all": sum(by_status.values()),
        "by_status": by_status,
        "by_kind": by_kind,
        "by_source": by_source,
        "llm_pending_review": llm_pending,
    }


async def get_plugin(session: AsyncSession, plugin_id: str, version: str) -> dict[str, Any]:
    row = await _get(session, plugin_id, version)
    records = (
        (
            await session.execute(
                select(MevPluginRegression)
                .where(
                    MevPluginRegression.plugin_id == plugin_id,
                    MevPluginRegression.version == version,
                )
                .order_by(MevPluginRegression.run_at.desc(), MevPluginRegression.id.desc())
                .limit(10)
            )
        )
        .scalars()
        .all()
    )
    data = _plugin_dto(row, records[0] if records else None)
    data["regressions"] = [_regression_dto(record) for record in records]
    return data


async def create_plugin(
    session: AsyncSession,
    ctx: Any,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    if await session.get(MevPlugin, {"plugin_id": body.plugin_id, "version": body.version}) is not None:
        raise _err(409, 1, f"插件 {body.plugin_id}@{body.version} 已存在；版本不可覆盖", "version")
    _validate_manifest(body.manifest, body.kind)
    if body.code_digest and not DIGEST_RE.match(body.code_digest):
        raise _err(422, 41, "代码包指纹格式应为 sha256:<64 hex>", "code_digest")
    now = _now()
    row = MevPlugin(
        plugin_id=body.plugin_id.strip(),
        version=body.version.strip(),
        name=body.name.strip(),
        kind=body.kind,
        status="parsed",
        generated_by=body.generated_by,
        author=body.author,
        description=body.description,
        manifest=body.manifest,
        code_uri=body.code_uri,
        code_digest=body.code_digest,
        signature=body.signature,
        sandbox=body.sandbox.model_dump(),
        created_by=_user_uuid(ctx.user_id),
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await audit.record(
        session,
        action="plugin.create",
        target_type="plugin",
        target_id=f"{row.plugin_id}@{row.version}",
        detail={"kind": row.kind, "generated_by": row.generated_by},
    )
    data = _plugin_dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=201, response=data)
    await session.commit()
    return data


async def submit_plugin(
    session: AsyncSession,
    ctx: Any,
    plugin_id: str,
    version: str,
    note: str | None,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, plugin_id, version)
    if row.status != "parsed":
        raise _err(422, 44, "仅已解析插件可提交审核", "status")
    row.status = "in_review"
    row.review_note = note or row.review_note
    row.updated_at = _now()
    await audit.record(
        session,
        action="plugin.submit",
        target_type="plugin",
        target_id=f"{plugin_id}@{version}",
        detail={"note": note},
    )
    data = _plugin_dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def review_plugin(
    session: AsyncSession,
    ctx: Any,
    plugin_id: str,
    version: str,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, plugin_id, version)
    if row.status != "in_review":
        raise _err(422, 44, "仅审核中插件可审核", "status")
    note = (body.note or "").strip()
    if not body.approve and not note:
        raise _err(422, 41, "驳回必须填写原因", "note")
    now = _now()
    row.reviewed_by = _user_uuid(ctx.user_id)
    row.reviewed_at = now
    row.review_note = note or None
    row.status = "reviewed" if body.approve else "rejected"
    row.updated_at = now
    await audit.record(
        session,
        action="plugin.review",
        target_type="plugin",
        target_id=f"{plugin_id}@{version}",
        detail={"approve": body.approve, "note": note},
    )
    data = _plugin_dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def record_regression(
    session: AsyncSession,
    ctx: Any,
    plugin_id: str,
    version: str,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, plugin_id, version)
    if row.status not in ("reviewed", "regression_failed", "regression_passed"):
        raise _err(422, 44, "当前状态不允许回传回归结果", "status")
    if row.generated_by == "llm" and row.reviewed_at is None:
        raise _err(422, 42, "LLM 生成插件必须人工审核后才能进入回归", "generated_by")
    failed = body.failed if body.failed is not None else body.total - body.passed
    if failed < 0 or body.passed + failed != body.total:
        raise _err(422, 41, "回归计数不一致：passed + failed 必须等于 total", "passed")
    passed_rate = round(body.passed / body.total, 4)
    now = _now()
    record = MevPluginRegression(
        plugin_id=plugin_id,
        version=version,
        suite_id=body.suite_id.strip(),
        total=body.total,
        passed=body.passed,
        failed=failed,
        passed_rate=passed_rate,
        duration_seconds=body.duration_seconds,
        detail=[item.model_dump() for item in body.detail],
        run_by=_user_uuid(ctx.user_id),
        run_at=now,
    )
    session.add(record)
    row.status = "regression_passed" if passed_rate >= 1.0 else "regression_failed"
    row.updated_at = now
    await audit.record(
        session,
        action="plugin.regression",
        target_type="plugin",
        target_id=f"{plugin_id}@{version}",
        detail={"suite_id": record.suite_id, "total": record.total, "passed": record.passed, "rate": passed_rate},
    )
    await session.flush()
    data = _plugin_dto(row, record)
    data["regressions"] = [_regression_dto(record)]
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def publish_plugin(
    session: AsyncSession,
    ctx: Any,
    plugin_id: str,
    version: str,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, plugin_id, version)
    if row.status != "regression_passed":
        raise _err(422, 43, "回归未通过（需 100%）不能发布", "status")
    latest = (
        (
            await session.execute(
                select(MevPluginRegression)
                .where(
                    MevPluginRegression.plugin_id == plugin_id,
                    MevPluginRegression.version == version,
                )
                .order_by(MevPluginRegression.run_at.desc(), MevPluginRegression.id.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if latest is None or float(latest.passed_rate) < 1.0:
        raise _err(422, 43, "最新回归通过率不足 100%，不能发布", "status")
    if row.generated_by == "llm" and row.reviewed_at is None:
        raise _err(422, 42, "LLM 生成插件必须人工审核后才能发布", "generated_by")
    if not (row.code_uri or "").strip():
        raise _err(422, 45, "发布前必须登记代码包地址", "code_uri")
    now = _now()
    row.status = "published"
    row.published_at = now
    row.updated_at = now
    await audit.record(
        session,
        action="plugin.publish",
        target_type="plugin",
        target_id=f"{plugin_id}@{version}",
        detail={"suite_id": latest.suite_id, "passed_rate": float(latest.passed_rate)},
    )
    data = _plugin_dto(row, latest)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def retire_plugin(
    session: AsyncSession,
    ctx: Any,
    plugin_id: str,
    version: str,
    reason: str,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, plugin_id, version)
    if row.status == "retired":
        raise _err(422, 44, "插件已退役", "status")
    now = _now()
    row.status = "retired"
    row.retired_at = now
    row.retire_reason = reason.strip()
    row.updated_at = now
    await audit.record(
        session,
        action="plugin.retire",
        target_type="plugin",
        target_id=f"{plugin_id}@{version}",
        detail={"reason": reason.strip()},
    )
    data = _plugin_dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def export_csv(
    session: AsyncSession,
    *,
    kind: str | None = None,
    status: str | None = None,
    generated_by: str | None = None,
    keyword: str | None = None,
) -> str:
    items, _ = await list_plugins(
        session,
        kind=kind,
        status=status,
        generated_by=generated_by,
        keyword=keyword,
        page=1,
        page_size=1000,
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["插件标识", "版本", "名称", "类型", "来源", "状态", "回归通过率", "代码包", "更新时间"])
    for item in items:
        rate = item["latest_regression"]["passed_rate"] if item.get("latest_regression") else ""
        writer.writerow(
            [
                item["plugin_id"],
                item["version"],
                item["name"],
                item["kind_label"],
                item["source_label"],
                item["status_label"],
                rate,
                item["code_uri"] or "",
                item["updated_at"] or "",
            ]
        )
    return "\ufeff" + buffer.getvalue()
