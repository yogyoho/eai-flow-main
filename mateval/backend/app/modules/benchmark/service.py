"""P-24～P-25 四臂对照实验服务层。

四臂：before / after / same_size_ctrl / quality_ctrl。
净贡献 = after − same_size_ctrl；Δ = after − before；重复 < 3 只算预期价值。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import audit, idempotency
from app.common.errors import MODULE_VAL, biz, not_found
from app.models.lineage import MevDataset
from app.models.value import MevValueBenchmarkRun, MevValueContribution

SYSTEM_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
ARMS = ("before", "after", "same_size_ctrl", "quality_ctrl")
STATUSES = ("draft", "checked", "running", "completed", "rejected")
STATUS_LABELS = {
    "draft": "草稿",
    "checked": "预检通过",
    "running": "运行中",
    "completed": "已完成",
    "rejected": "已驳回",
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
    return biz(MODULE_VAL, status, seq, message, [{"field": field}] if field else None)


def _run_dto(row: MevValueBenchmarkRun) -> dict[str, Any]:
    return {
        "benchmark_id": row.benchmark_id,
        "dataset_id": row.dataset_id,
        "scenario": row.scenario,
        "reference_model": row.reference_model,
        "test_split_id": row.test_split_id,
        "test_split_frozen": bool(row.test_split_frozen),
        "test_split_note": row.test_split_note,
        "train_pipeline": row.train_pipeline,
        "budget": row.budget or {},
        "arms": row.arms or {},
        "repeat_cnt": int(row.repeat_cnt or 0),
        "random_seed": row.random_seed,
        "metrics": row.metrics or [],
        "check_result": row.check_result or {},
        "status": row.status,
        "status_label": STATUS_LABELS.get(row.status, row.status),
        "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else row.created_at,
        "started_at": row.started_at.isoformat() if isinstance(row.started_at, datetime) else row.started_at,
        "completed_at": row.completed_at.isoformat() if isinstance(row.completed_at, datetime) else row.completed_at,
    }


def _contribution_dto(row: MevValueContribution) -> dict[str, Any]:
    def num(value: Any) -> float | None:
        return float(value) if value is not None else None

    return {
        "contribution_id": row.contribution_id,
        "benchmark_id": row.benchmark_id,
        "dataset_id": row.dataset_id,
        "metric": row.metric,
        "direction": row.direction,
        "before": num(row.before),
        "after": num(row.after),
        "same_size_ctrl": num(row.same_size_ctrl),
        "quality_ctrl": num(row.quality_ctrl),
        "delta": num(row.delta),
        "net_contribution": num(row.net_contribution),
        "ci_low": num(row.ci_low),
        "ci_high": num(row.ci_high),
        "conclusion": row.conclusion,
        "verified": bool(row.verified),
        "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else row.created_at,
    }


def _precheck(payload: dict[str, Any]) -> dict[str, Any]:
    """四要素 + 四臂一致性预检（唯一实现，创建与重新校验共用）。"""
    arms = payload.get("arms") or {}
    budget = payload.get("budget") or {}
    checks: list[dict[str, Any]] = []

    def add(key: str, label: str, passed: bool, detail: str) -> None:
        checks.append({"key": key, "label": label, "passed": bool(passed), "detail": detail})

    missing = [arm for arm in ARMS if arm not in arms]
    add(
        "arms",
        "四臂齐备",
        not missing,
        f"缺失：{'、'.join(missing)}" if missing else "before/after/same_size_ctrl/quality_ctrl 均已配置",
    )

    pipeline = str(payload.get("train_pipeline") or "").strip()
    add(
        "pipeline",
        "训练流程锁定版本",
        bool(pipeline) and pipeline != "latest",
        pipeline or "未填写",
    )
    add(
        "test_split",
        "独立测试集已冻结",
        bool(payload.get("test_split_frozen")),
        str(payload.get("test_split_id") or "未选择"),
    )
    budget_ok = all(float(budget.get(key) or 0) > 0 for key in ("gpu_h", "hours", "cost"))
    add(
        "budget",
        "四臂同预算可均分",
        budget_ok,
        f"{budget.get('gpu_h', 0)} GPU·h / {budget.get('hours', 0)} h / {budget.get('cost', 0)} 元"
        if budget_ok
        else "预算项必须全部大于 0",
    )
    add(
        "seed",
        "随机种子与重复次数",
        bool(str(payload.get("random_seed") or "").strip()) and int(payload.get("repeat_cnt") or 0) >= 1,
        f"seed={payload.get('random_seed')}, 重复 {payload.get('repeat_cnt')} 次",
    )
    after_size = arms.get("after", {}).get("sample_size") if isinstance(arms.get("after"), dict) else None
    ctrl_size = (
        arms.get("same_size_ctrl", {}).get("sample_size") if isinstance(arms.get("same_size_ctrl"), dict) else None
    )
    add(
        "same_size",
        "同样本量对照与 after 样本数一致",
        after_size is not None and ctrl_size is not None and int(after_size) == int(ctrl_size),
        f"after={after_size} / same_size_ctrl={ctrl_size}",
    )
    quality_size = (
        arms.get("quality_ctrl", {}).get("sample_size") if isinstance(arms.get("quality_ctrl"), dict) else None
    )
    add(
        "quality_size",
        "质量对照与 after 样本量一致",
        after_size is not None and quality_size is not None and int(after_size) == int(quality_size),
        f"after={after_size} / quality_ctrl={quality_size}",
    )
    passed = all(item["passed"] for item in checks)
    return {
        "passed": passed,
        "checks": checks,
        "missing_arms": missing,
        "checked_at": _now().isoformat(),
    }


async def create_run(
    session: AsyncSession,
    ctx: Any,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    dataset = await session.get(MevDataset, body.dataset_id)
    if dataset is None:
        raise not_found(MODULE_VAL, "数据集")
    benchmark_id = (body.benchmark_id or f"br-{uuid.uuid4().hex[:12]}").strip()
    if await session.get(MevValueBenchmarkRun, benchmark_id) is not None:
        raise _err(409, 1, f"实验组 {benchmark_id} 已存在", "benchmark_id")
    payload = body.model_dump(mode="json")
    arms = payload.get("arms") or {}
    check = _precheck(payload)
    now = _now()
    row = MevValueBenchmarkRun(
        benchmark_id=benchmark_id,
        dataset_id=body.dataset_id,
        scenario=body.scenario,
        reference_model=body.reference_model.strip(),
        test_split_id=body.test_split_id.strip(),
        test_split_frozen=body.test_split_frozen,
        test_split_note=body.test_split_note,
        train_pipeline=body.train_pipeline.strip(),
        budget=body.budget.model_dump(),
        arms=arms,
        repeat_cnt=body.repeat_cnt,
        random_seed=body.random_seed.strip(),
        metrics=[str(item).strip() for item in body.metrics if str(item).strip()],
        check_result=check,
        status="checked" if check["passed"] else "draft",
        created_by=_user_uuid(ctx.user_id),
        created_at=now,
    )
    session.add(row)
    await audit.record(
        session,
        action="value.benchmark.create",
        target_type="value_benchmark_run",
        target_id=benchmark_id,
        detail={"dataset_id": row.dataset_id, "precheck": check["passed"]},
    )
    data = _run_dto(row)
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=201, response=data)
    await session.commit()
    return data


async def list_runs(
    session: AsyncSession,
    *,
    dataset_id: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    conds: list[Any] = []
    if dataset_id:
        conds.append(MevValueBenchmarkRun.dataset_id == dataset_id)
    if status:
        conds.append(MevValueBenchmarkRun.status == status)
    total = int(
        (await session.execute(select(func.count()).select_from(MevValueBenchmarkRun).where(*conds))).scalar_one()
    )
    rows = (
        (
            await session.execute(
                select(MevValueBenchmarkRun)
                .where(*conds)
                .order_by(MevValueBenchmarkRun.created_at.desc())
                .offset(max(page - 1, 0) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return [_run_dto(row) for row in rows], total


async def _get(session: AsyncSession, benchmark_id: str) -> MevValueBenchmarkRun:
    row = await session.get(MevValueBenchmarkRun, benchmark_id)
    if row is None:
        raise not_found(MODULE_VAL, "对照实验组")
    return row


async def get_run(session: AsyncSession, benchmark_id: str) -> dict[str, Any]:
    row = await _get(session, benchmark_id)
    contributions = (
        (
            await session.execute(
                select(MevValueContribution)
                .where(MevValueContribution.benchmark_id == benchmark_id)
                .order_by(MevValueContribution.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    data = _run_dto(row)
    data["contributions"] = [_contribution_dto(item) for item in contributions]
    return data


async def recheck_run(session: AsyncSession, ctx: Any, benchmark_id: str) -> dict[str, Any]:
    row = await _get(session, benchmark_id)
    if row.status not in ("draft", "checked"):
        raise _err(422, 52, "仅草稿或预检通过的实验可重新校验", "status")
    check = _precheck(
        {
            "arms": row.arms or {},
            "budget": row.budget or {},
            "train_pipeline": row.train_pipeline,
            "test_split_frozen": row.test_split_frozen,
            "test_split_id": row.test_split_id,
            "random_seed": row.random_seed,
            "repeat_cnt": row.repeat_cnt,
        }
    )
    row.check_result = check
    row.status = "checked" if check["passed"] else "draft"
    await audit.record(
        session,
        action="value.benchmark.check",
        target_type="value_benchmark_run",
        target_id=benchmark_id,
        detail={"passed": check["passed"]},
    )
    data = _run_dto(row)
    await session.commit()
    return data


async def start_run(session: AsyncSession, ctx: Any, benchmark_id: str) -> dict[str, Any]:
    row = await _get(session, benchmark_id)
    if row.status != "checked":
        raise _err(422, 52, "仅预检通过的实验可提交运行", "status")
    row.status = "running"
    row.started_at = _now()
    await audit.record(
        session, action="value.benchmark.start", target_type="value_benchmark_run", target_id=benchmark_id
    )
    data = _run_dto(row)
    await session.commit()
    return data


def _conclusion(
    metric: str,
    direction: str,
    net: float,
    ci_low: float | None,
    ci_high: float | None,
    repeat_cnt: int,
) -> tuple[str, bool]:
    name = metric.lower()
    if repeat_cnt < 3:
        return "expected", False
    if ci_low is not None and ci_high is not None and ci_low <= 0 <= ci_high:
        return "uncertain", False
    if any(token in name for token in ("var", "std", "方差", "波动", "标准差")):
        return ("stable", True) if net < 0 else ("uncertain", False)
    if any(token in name for token in ("coverage", "覆盖", "空白")):
        return ("coverage_added", True) if net > 0 else ("uncertain", False)
    if direction == "lower_better":
        return ("confirmed", True) if net < 0 else ("uncertain", False)
    return ("confirmed", True) if net > 0 else ("uncertain", False)


async def complete_run(
    session: AsyncSession,
    ctx: Any,
    benchmark_id: str,
    body: Any,
    *,
    idem_key: str | None = None,
    req_hash: str | None = None,
) -> dict[str, Any]:
    row = await _get(session, benchmark_id)
    if row.status != "running":
        raise _err(422, 52, "仅运行中的实验可回传结果", "status")
    existing = int(
        (
            await session.execute(
                select(func.count())
                .select_from(MevValueContribution)
                .where(MevValueContribution.benchmark_id == benchmark_id)
            )
        ).scalar_one()
    )
    if existing:
        raise _err(409, 1, "该实验已写入贡献记录，更正请新建实验", "benchmark_id")
    seen: set[str] = set()
    records: list[MevValueContribution] = []
    now = _now()
    for item in body.metrics:
        metric = item.metric.strip()
        if metric in seen:
            raise _err(422, 51, f"指标 {metric} 重复", "metrics")
        seen.add(metric)
        values = (item.before, item.after, item.same_size_ctrl, item.quality_ctrl)
        if any(value is None for value in values):
            raise _err(423, 1, f"指标 {metric} 四臂数值不全，禁止写入贡献", "metrics")
        delta = round(item.after - item.before, 6)
        net = round(item.after - item.same_size_ctrl, 6)
        conclusion, verified = _conclusion(
            metric, item.direction, net, item.ci_low, item.ci_high, int(row.repeat_cnt or 1)
        )
        records.append(
            MevValueContribution(
                contribution_id=f"mev.valuecontrib.{uuid.uuid4()}",
                benchmark_id=benchmark_id,
                dataset_id=row.dataset_id,
                metric=metric,
                direction=item.direction,
                before=item.before,
                after=item.after,
                same_size_ctrl=item.same_size_ctrl,
                quality_ctrl=item.quality_ctrl,
                delta=delta,
                net_contribution=net,
                ci_low=item.ci_low,
                ci_high=item.ci_high,
                conclusion=conclusion,
                verified=verified,
                created_at=now,
            )
        )
    session.add_all(records)
    row.status = "completed"
    row.completed_at = now
    await audit.record(
        session,
        action="value.benchmark.complete",
        target_type="value_benchmark_run",
        target_id=benchmark_id,
        detail={"metrics": len(records), "repeat_cnt": row.repeat_cnt},
    )
    await session.flush()
    data = _run_dto(row)
    data["contributions"] = [_contribution_dto(item) for item in records]
    if idem_key and req_hash:
        await idempotency.save(session, idem_key=idem_key, req_hash=req_hash, status_code=200, response=data)
    await session.commit()
    return data
