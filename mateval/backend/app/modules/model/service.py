"""P-27 模型注册与评估服务层。

ECE ≤ 0.08 → 主用；否则只能辅助。版本与产物指纹均不可重复；发布后冻结。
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
from app.models.meta import MevModelEval, MevModelRegistry

SYSTEM_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
PRIMARY_ECE_MAX = 0.08
RULE_REVIEW_MIN = 0.9
PRIMARY_THRESHOLD = 0.5
ASSISTANT_THRESHOLD = 0.65
STATUSES = ("draft", "evaluated", "published", "retired")
STATUS_LABELS = {"draft": "草稿", "evaluated": "已评估", "published": "已发布", "retired": "已退役"}
MODE_LABELS = {"primary": "主用", "assistant": "辅助"}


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


def _dto(row: MevModelRegistry) -> dict[str, Any]:
    def num(value: Any) -> float | None:
        return float(value) if value is not None else None

    return {
        "model_id": row.model_id,
        "version": row.version,
        "name": row.name,
        "kind": row.kind,
        "training_job_ref": row.training_job_ref,
        "training_data_ref": row.training_data_ref,
        "test_split_id": row.test_split_id,
        "artifact_uri": row.artifact_uri,
        "artifact_digest": row.artifact_digest,
        "metrics": row.metrics or {},
        "ece": num(row.ece),
        "brier": num(row.brier),
        "rule_consistency": num(row.rule_consistency),
        "usage_mode": row.usage_mode,
        "usage_mode_label": MODE_LABELS.get(row.usage_mode, row.usage_mode),
        "status": row.status,
        "status_label": STATUS_LABELS.get(row.status, row.status),
        "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else row.created_at,
        "published_at": row.published_at.isoformat() if isinstance(row.published_at, datetime) else row.published_at,
        "retired_at": row.retired_at.isoformat() if isinstance(row.retired_at, datetime) else row.retired_at,
    }


def _eval_dto(row: MevModelEval) -> dict[str, Any]:
    def num(value: Any) -> float | None:
        return float(value) if value is not None else None

    return {
        "eval_id": row.eval_id,
        "test_split_id": row.test_split_id,
        "metrics": row.metrics or {},
        "calibration_curve": row.calibration_curve or [],
        "ece": num(row.ece),
        "brier": num(row.brier),
        "rule_consistency": num(row.rule_consistency),
        "passed": bool(row.passed),
        "evaluated_at": row.evaluated_at.isoformat() if isinstance(row.evaluated_at, datetime) else row.evaluated_at,
    }


async def _get(session: AsyncSession, model_id: str, version: str) -> MevModelRegistry:
    row = await session.get(MevModelRegistry, {"model_id": model_id, "version": version})
    if row is None:
        raise not_found(MODULE_EVL, "模型版本")
    return row


async def list_models(
    session: AsyncSession,
    *,
    usage_mode: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    conds: list[Any] = []
    if usage_mode:
        conds.append(MevModelRegistry.usage_mode == usage_mode)
    if status:
        conds.append(MevModelRegistry.status == status)
    if keyword:
        like = f"%{keyword}%"
        conds.append(
            or_(
                MevModelRegistry.model_id.ilike(like),
                MevModelRegistry.name.ilike(like),
                MevModelRegistry.version.ilike(like),
                MevModelRegistry.artifact_digest.ilike(like),
            )
        )
    total = int((await session.execute(select(func.count()).select_from(MevModelRegistry).where(*conds))).scalar_one())
    rows = (
        (
            await session.execute(
                select(MevModelRegistry)
                .where(*conds)
                .order_by(MevModelRegistry.created_at.desc(), MevModelRegistry.model_id)
                .offset(max(page - 1, 0) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_dto(row) for row in rows], total


async def model_stats(session: AsyncSession) -> dict[str, Any]:
    status_rows = (
        await session.execute(select(MevModelRegistry.status, func.count()).group_by(MevModelRegistry.status))
    ).all()
    mode_rows = (
        await session.execute(select(MevModelRegistry.usage_mode, func.count()).group_by(MevModelRegistry.usage_mode))
    ).all()
    by_status = {key: 0 for key in STATUSES}
    by_mode = {"primary": 0, "assistant": 0}
    for key, count in status_rows:
        by_status[key] = int(count)
    for key, count in mode_rows:
        by_mode[key] = int(count)
    evaluated = int(
        (
            await session.execute(
                select(func.count()).select_from(MevModelRegistry).where(MevModelRegistry.ece.is_not(None))
            )
        ).scalar_one()
    )
    calibrated = int(
        (
            await session.execute(
                select(func.count())
                .select_from(MevModelRegistry)
                .where(MevModelRegistry.ece.is_not(None), MevModelRegistry.ece <= PRIMARY_ECE_MAX)
            )
        ).scalar_one()
    )
    return {
        "all": sum(by_status.values()),
        "by_status": by_status,
        "by_mode": by_mode,
        "evaluated": evaluated,
        "calibrated": calibrated,
        "uncalibrated": evaluated - calibrated,
        "thresholds": {
            "ece_max": PRIMARY_ECE_MAX,
            "rule_review_min": RULE_REVIEW_MIN,
            "primary": PRIMARY_THRESHOLD,
            "assistant": ASSISTANT_THRESHOLD,
        },
    }


async def get_model(session: AsyncSession, model_id: str, version: str) -> dict[str, Any]:
    row = await _get(session, model_id, version)
    evals = (
        (
            await session.execute(
                select(MevModelEval)
                .where(MevModelEval.model_id == model_id, MevModelEval.version == version)
                .order_by(MevModelEval.evaluated_at.desc())
            )
        )
        .scalars()
        .all()
    )
    data = _dto(row)
    data["evals"] = [_eval_dto(item) for item in evals]
    return data


async def create_model(
    session: AsyncSession,
    ctx: Any,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    if not DIGEST_RE.match(body.artifact_digest):
        raise _err(422, 61, "产物指纹格式应为 sha256:<64 hex>", "artifact_digest")
    if await session.get(MevModelRegistry, {"model_id": body.model_id, "version": body.version}) is not None:
        raise _err(409, 1, f"模型 {body.model_id}@{body.version} 已存在；版本不可覆盖", "version")
    dup = (
        await session.execute(select(MevModelRegistry).where(MevModelRegistry.artifact_digest == body.artifact_digest))
    ).scalar_one_or_none()
    if dup is not None:
        raise _err(409, 1, "同一产物指纹不可重复注册", "artifact_digest")
    row = MevModelRegistry(
        model_id=body.model_id.strip(),
        version=body.version.strip(),
        name=body.name.strip(),
        kind=body.kind,
        training_job_ref=body.training_job_ref,
        training_data_ref=body.training_data_ref,
        test_split_id=body.test_split_id,
        artifact_uri=body.artifact_uri,
        artifact_digest=body.artifact_digest,
        metrics=body.metrics,
        usage_mode="assistant",
        status="draft",
        created_by=_user_uuid(ctx.user_id),
        created_at=_now(),
    )
    session.add(row)
    await audit.record(
        session,
        action="model.create",
        target_type="model_registry",
        target_id=f"{row.model_id}@{row.version}",
        detail={"digest": row.artifact_digest},
    )
    data = _dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=201, response=data)
    await session.commit()
    return data


async def evaluate_model(
    session: AsyncSession,
    ctx: Any,
    model_id: str,
    version: str,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, model_id, version)
    if row.status in ("published", "retired"):
        raise _err(422, 63, "已发布或已退役模型不可重新评估；请升版", "status")
    passed = body.ece <= PRIMARY_ECE_MAX
    now = _now()
    record = MevModelEval(
        eval_id=f"mev.modeleval.{uuid.uuid4()}",
        model_id=model_id,
        version=version,
        test_split_id=body.test_split_id or row.test_split_id,
        metrics=body.metrics,
        calibration_curve=body.calibration_curve,
        ece=body.ece,
        brier=body.brier,
        rule_consistency=body.rule_consistency,
        passed=passed,
        evaluated_by=_user_uuid(ctx.user_id),
        evaluated_at=now,
    )
    session.add(record)
    row.ece = body.ece
    row.brier = body.brier
    row.rule_consistency = body.rule_consistency
    if body.metrics:
        row.metrics = body.metrics
    if body.test_split_id:
        row.test_split_id = body.test_split_id
    row.usage_mode = "primary" if passed else "assistant"
    row.status = "evaluated"
    await session.flush()
    await audit.record(
        session,
        action="model.evaluate",
        target_type="model_registry",
        target_id=f"{model_id}@{version}",
        detail={"ece": float(body.ece), "usage_mode": row.usage_mode},
    )
    data = _dto(row)
    data["eval"] = _eval_dto(record)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data


async def set_mode(
    session: AsyncSession,
    ctx: Any,
    model_id: str,
    version: str,
    usage_mode: str,
) -> dict[str, Any]:
    row = await _get(session, model_id, version)
    if row.status in ("published", "retired"):
        raise _err(422, 63, "已发布或已退役模型不可修改使用模式；请升版", "status")
    if usage_mode == "primary":
        if row.ece is None or float(row.ece) > PRIMARY_ECE_MAX:
            raise _err(422, 62, "校准未达标（ECE > 0.08），不能提升为主用模式", "usage_mode")
    row.usage_mode = usage_mode
    await audit.record(
        session,
        action="model.mode",
        target_type="model_registry",
        target_id=f"{model_id}@{version}",
        detail={"usage_mode": usage_mode},
    )
    data = _dto(row)
    await session.commit()
    return data


async def publish_model(
    session: AsyncSession,
    ctx: Any,
    model_id: str,
    version: str,
) -> dict[str, Any]:
    row = await _get(session, model_id, version)
    if row.status != "evaluated" or row.ece is None:
        raise _err(422, 63, "仅已评估模型可发布", "status")
    row.status = "published"
    row.published_at = _now()
    await audit.record(
        session,
        action="model.publish",
        target_type="model_registry",
        target_id=f"{model_id}@{version}",
        detail={"usage_mode": row.usage_mode, "ece": float(row.ece)},
    )
    data = _dto(row)
    await session.commit()
    return data


async def retire_model(
    session: AsyncSession,
    ctx: Any,
    model_id: str,
    version: str,
    reason: str,
) -> dict[str, Any]:
    row = await _get(session, model_id, version)
    if row.status == "retired":
        raise _err(422, 63, "模型已退役", "status")
    row.status = "retired"
    row.retired_at = _now()
    await audit.record(
        session,
        action="model.retire",
        target_type="model_registry",
        target_id=f"{model_id}@{version}",
        detail={"reason": reason.strip()},
    )
    data = _dto(row)
    await session.commit()
    return data


async def export_csv(
    session: AsyncSession,
    *,
    usage_mode: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> str:
    rows, _ = await list_models(session, usage_mode=usage_mode, status=status, keyword=keyword, page=1, page_size=1000)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["模型", "版本", "架构", "产物指纹", "ECE", "Brier", "规则一致率", "使用模式", "状态", "发布时间"])
    for row in rows:
        writer.writerow(
            [
                row["model_id"],
                row["version"],
                row["kind"] or "",
                row["artifact_digest"],
                row["ece"] if row["ece"] is not None else "",
                row["brier"] if row["brier"] is not None else "",
                row["rule_consistency"] if row["rule_consistency"] is not None else "",
                row["usage_mode_label"],
                row["status_label"],
                row["published_at"] or "",
            ]
        )
    return "\ufeff" + buffer.getvalue()
