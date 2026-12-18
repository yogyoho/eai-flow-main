"""评价流水线进程内驱动器（详细设计 §8.3；CONVENTIONS「评价流水线」节）。

缺省执行路径：``pipeline.start(task_id)`` —
- MATEVAL_TEMPORAL_ENABLED=false（默认）：asyncio 任务注册表 + 本文件 ``run()``；
- true：经 temporalio Client 启动 ``EvalPipelineWorkflow``（app/workflows/eval 骨架），
  连接或启动失败降级为进程内驱动并写日志。

阶段（写 mev_eval_task_stage，PK (task_id, stage)）：
prepare → collect → compute → gate → aggregate → explain → review → publish。

- prepare  锁定与上下文包：字典卡、权重配置、各维度已发布指标卡、门控规则，入对象存储；
- collect  命名输入：血缘齐备度/凭证有效率（trace.service）、AIU 依赖、复现快照与任务、
           校核与鉴定摘要；缺的记 degraded（对应指标将由算子判 N/A"等待上报"）；
- compute  逐指标调算子；单算子失败 → 该指标 N/A（不拖垮任务）；证据对象入对象存储；
- gate     门控 DSL 求值（gates.py），命中 → 通知 + 出箱 + 置 blocked（等级 D）；
- aggregate 聚合公式（aggregate.py）→ 报告草稿（in_review / publishable / limited=draft）；
- explain  降级实现：确定性文本生成器（explanation.source="builtin"），失败不阻断；
- review   置信度<0.75 或门控命中或 audit_required → 建 mev_review_task 并轮询
           （每 10 秒，7 天超时 → 保持 waiting_review + 通知出箱，不自动发布）；
- publish  校验证据链 → 置报告 publishable（实际 published 由 API 显式发布）→ 任务 succeeded。

补偿只打标：取消/失败仅释放数据集 eval_lock → none；结果与报告不可补偿删除。
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid as _uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import audit, outbox
from app.common.errors import MODULE_EVL, BizError, err
from app.common.hashing import canonical_json, sha256_of
from app.common.objectstore import get_object_store
from app.config import get_settings
from app.db.engine import new_session, set_scope
from app.models.aiu import MevAiuDependency
from app.models.eval import (
    MevEvalReport,
    MevEvalTask,
    MevEvalTaskStage,
    MevIndicatorResult,
    MevRecordResult,
    MevReviewTask,
)
from app.models.gen import MevGenAssay
from app.models.lineage import MevDataset, MevLineageEdge
from app.models.meta import MevConfigProfile, MevDictRelease, MevIndicatorCard
from app.models.rel import MevRelCheck, MevReproSnapshot, MevReproTask
from app.modules.engine import aggregate, gates, operators
from app.modules.engine.aggregate import ScoredItem
from app.modules.engine.service import DIMENSIONS, ROLE_CODE_OPS, ROLE_CODE_REVIEW, STAGES, notify

logger = logging.getLogger("mateval.engine.pipeline")

HANDLER = Callable[[str, dict], Awaitable[dict]]
_HANDLERS: dict[str, HANDLER] = {}

# 模块级任务注册表：保存进程内驱动句柄供取消
_TASKS: dict[str, asyncio.Task] = {}

REVIEW_POLL_SECONDS = 10
REVIEW_TIMEOUT_DAYS = 7
REVIEW_TIMEOUT_SECONDS = REVIEW_TIMEOUT_DAYS * 86400
NEED_REVIEW_CONFIDENCE = 0.75
DEFAULT_DIM_WEIGHTS = {"TRU": 0.25, "REL": 0.25, "AIU": 0.20, "REP": 0.15, "GEN": 0.15}
AIU_KINDS = ("template_validation", "contamination_check", "annotation_audit", "modality_alignment")

EVL_FP_MISMATCH = err(MODULE_EVL, 422, 1)
EVL_DEPENDENCY_MISSING = err(MODULE_EVL, 422, 3)
EVL_CHAIN_INCOMPLETE = err(MODULE_EVL, 422, 4)
EVL_OPERATOR_ERROR = err(MODULE_EVL, 500, 1)
EVL_INTERNAL = err(MODULE_EVL, 500, 1)
REVIEW_REJECTED = "MEV-EVL-REVIEW-REJECTED"  # 复核驳回：非注册错误码，任务 error_code 自由文本


class PipelineFailure(Exception):
    """业务失败：携带错误码，任务置 failed 并释放锁。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ── 会话与阶段记录 ──


@asynccontextmanager
async def _session() -> AsyncIterator[AsyncSession]:
    """驱动器自有会话：系统上下文（不受请求范围限制），退出时提交。"""
    session = new_session()
    try:
        await set_scope(session, is_admin=True, node_ids=[], can_high_value=True)
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def _stage_set(
    task_id: str,
    stage: str,
    *,
    status: str,
    detail: dict | None = None,
    error_code: str | None = None,
    started: bool = False,
    finished: bool = False,
    progress: float | None = None,
) -> None:
    async with _session() as session:
        row = await session.get(MevEvalTaskStage, (task_id, stage))
        if row is not None:
            row.status = status
            if started:
                row.started_at = datetime.now(UTC)
            if finished:
                row.finished_at = datetime.now(UTC)
            if detail is not None:
                row.detail = detail
            row.error_code = error_code
        task = await session.get(MevEvalTask, task_id)
        if task is not None:
            task.stage = stage
            if progress is not None:
                task.progress = round(progress, 2)


def _handler(name: str) -> Callable[[HANDLER], HANDLER]:
    def deco(fn: HANDLER) -> HANDLER:
        _HANDLERS[name] = fn
        return fn

    return deco


# ── 启动与取消 ──


async def start(task_id: str) -> dict:
    """启动流水线：Temporal 启用时走工作流（失败降级），否则进程内驱动。"""
    settings = get_settings()
    if settings.temporal_enabled:
        try:
            info = await _start_temporal(task_id)
            return {"mode": "temporal", **info}
        except Exception as exc:  # noqa: BLE001 —— 骨架期允许降级，写日志
            logger.warning("任务 %s Temporal 启动失败，降级为进程内驱动：%s: %s", task_id, type(exc).__name__, exc)
    task = asyncio.create_task(run(task_id), name=f"mateval-eval-{task_id}")
    _TASKS[task_id] = task
    task.add_done_callback(lambda _t: _TASKS.pop(task_id, None))
    return {"mode": "inline"}


async def _start_temporal(task_id: str) -> dict:
    from temporalio.client import Client

    settings = get_settings()
    client = await Client.connect(settings.temporal_url, namespace=settings.temporal_namespace)
    handle = await client.start_workflow(
        "EvalPipelineWorkflow",
        {"task_id": task_id},
        id=f"meval.eval.{task_id}",
        task_queue=settings.temporal_task_queue,
    )
    async with _session() as session:
        task = await session.get(MevEvalTask, task_id)
        if task is not None:
            task.temporal_workflow_id = handle.id
            task.temporal_run_id = handle.first_execution_run_id
    return {"workflow_id": handle.id, "run_id": handle.first_execution_run_id}


async def cancel(task_id: str) -> bool:
    """取消注册表中的进程内驱动句柄（DB 状态由 service 层先行落库）。"""
    task = _TASKS.pop(task_id, None)
    if task is not None and not task.done():
        task.cancel()
        return True
    return False


# ── 主循环 ──


async def run(task_id: str) -> None:
    """按序执行 8 阶段；失败/取消终态化并释放数据集锁。"""
    state: dict[str, Any] = {"task_id": task_id}
    try:
        for idx, name in enumerate(STAGES, start=1):
            await _run_stage(task_id, name, idx, state)
        if state.get("review_timeout"):
            logger.warning("任务 %s 复核超时：保持 waiting_review，等待人工处理", task_id)
    except asyncio.CancelledError:
        await _mark_terminal(task_id, "cancelled", "CANCELLED", "任务被取消", "eval.task.cancelled")
        raise
    except PipelineFailure as exc:
        logger.warning("任务 %s 失败：%s %s", task_id, exc.code, exc.message)
        await _mark_terminal(task_id, "failed", exc.code, exc.message, "eval.task.failed")
    except Exception as exc:  # noqa: BLE001
        logger.exception("任务 %s 异常", task_id)
        await _mark_terminal(task_id, "failed", EVL_INTERNAL, f"{type(exc).__name__}: {exc}"[:300], "eval.task.failed")
    finally:
        _TASKS.pop(task_id, None)


async def _run_stage(task_id: str, name: str, idx: int, state: dict) -> None:
    await _stage_set(task_id, name, status="running", started=True)
    try:
        detail = await _HANDLERS[name](task_id, state)
    except asyncio.CancelledError:
        await _stage_set(task_id, name, status="failed", error_code="CANCELLED", finished=True)
        raise
    except PipelineFailure as exc:
        await _stage_set(
            task_id, name, status="failed", error_code=exc.code, detail={"message": exc.message}, finished=True
        )
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("阶段 %s 异常", name)
        await _stage_set(
            task_id,
            name,
            status="failed",
            error_code=EVL_INTERNAL,
            detail={"message": f"{type(exc).__name__}: {exc}"[:300]},
            finished=True,
        )
        raise
    skipped = isinstance(detail, dict) and bool(detail.get("skipped"))
    await _stage_set(
        task_id,
        name,
        status="skipped" if skipped else "succeeded",
        detail=detail or {},
        finished=True,
        progress=idx / len(STAGES) * 100,
    )


async def _mark_terminal(task_id: str, status: str, code: str | None, message: str | None, event_type: str) -> None:
    """终态化：阶段打标、复核任务取消、释放数据集锁（补偿只打标）、出箱与审计。"""
    async with _session() as session:
        task = await session.get(MevEvalTask, task_id)
        if task is None:
            return
        if task.stage:
            row = await session.get(MevEvalTaskStage, (task_id, task.stage))
            if row is not None and row.status == "running":
                row.status = "failed"
                row.finished_at = datetime.now(UTC)
                row.error_code = code
        reviews = (
            (
                await session.execute(
                    select(MevReviewTask).where(
                        MevReviewTask.task_id == task_id, MevReviewTask.status.in_(("pending", "assigned"))
                    )
                )
            )
            .scalars()
            .all()
        )
        for review in reviews:
            review.status = "cancelled"
        dataset = await session.get(MevDataset, task.dataset_id)
        if dataset is not None and dataset.eval_lock == "evaluating":
            dataset.eval_lock = "none"
        if task.status not in ("succeeded", "failed", "cancelled", "timeout"):
            task.status = status
            task.error_code = code
            task.error_message = message
            task.finished_at = datetime.now(UTC)
            await outbox.enqueue(
                session,
                event_type=event_type,
                aggregate_type="eval_task",
                aggregate_id=task_id,
                payload={"task_id": task_id, "status": status, "error_code": code, "error_message": message},
                destination=task.callback_url or "platform",
            )
            await audit.record(
                session,
                action=event_type,
                target_type="eval_task",
                target_id=task_id,
                detail={"code": code, "message": message},
            )


# ── prepare：锁定与上下文包 ──


def _parse_weight_payload(payload: dict | None) -> tuple[dict[str, float], dict[str, float]]:
    """权重配置载荷 → (维度权重, 指标权重)；缺省回落 DEFAULT_DIM_WEIGHTS。"""
    payload = payload or {}
    dims = payload.get("dimensions") or payload.get("dims")
    if not isinstance(dims, dict):
        dims = {k: v for k, v in payload.items() if k in DIMENSIONS and isinstance(v, (int, float))}
    dim_weights = {
        d: float(dims[d]) if isinstance(dims.get(d), (int, float)) else DEFAULT_DIM_WEIGHTS[d] for d in DIMENSIONS
    }
    ind_raw = payload.get("indicators")
    indicator_weights = (
        {str(k): float(v) for k, v in ind_raw.items() if isinstance(v, (int, float))}
        if isinstance(ind_raw, dict)
        else {}
    )
    return dim_weights, indicator_weights


async def _load_cards(session: AsyncSession, task: MevEvalTask, release: MevDictRelease) -> list[MevIndicatorCard]:
    """按字典清单 + 任务 scope 取已发布指标卡（每指标取最新版本）。

    DOC 为报告级门槛维度：无论任务 scope 如何都加载（不进 `DIMENSIONS`、不参与
    五维加权），结果写 `mev_indicator_result` 并由聚合产出 `doc_score` 门槛。
    """
    pairs: set[tuple[str, str]] = set()
    ids: set[str] = set()
    for entry in release.cards or []:
        if isinstance(entry, dict) and entry.get("indicator_id"):
            if entry.get("version"):
                pairs.add((str(entry["indicator_id"]), str(entry["version"])))
            else:
                ids.add(str(entry["indicator_id"]))
        elif isinstance(entry, str):
            if "@" in entry:
                ind, ver = entry.split("@", 1)
                pairs.add((ind, ver))
            else:
                ids.add(entry)
    dims = sorted({*(task.scope or DIMENSIONS), "DOC"})
    query = select(MevIndicatorCard).where(
        MevIndicatorCard.status == "published",
        MevIndicatorCard.dim_l1.in_(dims),
    )
    wanted = {i for i, _ in pairs} | ids
    if wanted:
        query = query.filter(MevIndicatorCard.indicator_id.in_(wanted))
    rows = (
        (await session.execute(query.order_by(MevIndicatorCard.indicator_id.asc(), MevIndicatorCard.version.desc())))
        .scalars()
        .all()
    )
    pinned_ids = {i for i, _ in pairs}
    latest: dict[str, MevIndicatorCard] = {}
    for card in rows:
        if card.indicator_id in pinned_ids and (card.indicator_id, card.version) not in pairs:
            continue  # 字典点名了具体版本时，不取其他版本
        latest.setdefault(card.indicator_id, card)
    return list(latest.values())


async def _load_gate_rules(session: AsyncSession, dataset: MevDataset) -> tuple[list[dict], str | None]:
    """最新已发布的 gate 配置集（优先同领域）；没有则用内置缺省规则。"""
    for domain in (dataset.domain, None):
        row = (
            await session.execute(
                select(MevConfigProfile)
                .where(
                    MevConfigProfile.profile_type == "gate",
                    MevConfigProfile.status == "published",
                    MevConfigProfile.domain == domain if domain is not None else MevConfigProfile.domain.is_(None),
                )
                .order_by(MevConfigProfile.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if row is not None:
            payload = row.payload or {}
            rules = payload.get("rules")
            if isinstance(rules, list):
                return rules, f"{row.profile_id}@{row.version}"
    return gates.DEFAULT_GATE_RULES, None


@_handler("prepare")
async def _prepare(task_id: str, state: dict) -> dict:
    async with _session() as session:
        task = await session.get(MevEvalTask, task_id)
        if task is None:
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, "评价任务不存在")
        dataset = await session.get(MevDataset, task.dataset_id)
        if dataset is None:
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, "数据集不存在")
        if dataset.status != "active":
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, f"数据集状态 {dataset.status} 非 active")
        if dataset.current_fingerprint != task.dataset_fingerprint:
            raise PipelineFailure(EVL_FP_MISMATCH, "数据集当前指纹与任务锁定指纹不一致")
        release = await session.get(MevDictRelease, task.dict_ver)
        if release is None:
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, f"指标字典 {task.dict_ver} 不存在")
        profile = (
            await session.execute(
                select(MevConfigProfile).where(
                    MevConfigProfile.profile_id == task.weight_profile_id,
                    MevConfigProfile.version == task.weight_profile_version,
                )
            )
        ).scalar_one_or_none()
        if profile is None or profile.status != "published":
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, "权重配置不存在或未发布")

        cards = await _load_cards(session, task, release)
        dim_weights, indicator_weights = _parse_weight_payload(profile.payload)
        gate_rules, gate_profile = await _load_gate_rules(session, dataset)

        card_meta = []
        for card in cards:
            weight = indicator_weights.get(card.indicator_id)
            card_meta.append(
                {
                    "indicator_id": card.indicator_id,
                    "version": card.version,
                    "dim": card.dim_l1,
                    "name": card.name,
                    "weight": float(weight) if weight is not None else float(card.default_weight),
                    "operator_id": card.operator_id,
                    "operator_version": card.operator_version,
                    "audit_level": card.audit_level,
                }
            )

        pack = {
            "task_id": task_id,
            "dataset_id": dataset.dataset_id,
            "dataset_fingerprint": dataset.current_fingerprint,
            "dict_ver": release.dict_ver,
            "dict_cards_hash": release.cards_hash,
            "weight_profile": f"{profile.profile_id}@{profile.version}",
            "weight_payload_hash": profile.payload_hash,
            "gate_profile": gate_profile,
            "dim_weights": dim_weights,
            "indicator_weights": indicator_weights,
            "cards": card_meta,
            "built_at": datetime.now(UTC).isoformat(),
        }
        key, fingerprint = get_object_store().put_bytes("context", canonical_json(pack).encode("utf-8"))

        state.update(
            {
                "dataset": {
                    "dataset_id": dataset.dataset_id,
                    "domain": dataset.domain,
                    "record_count": dataset.record_count,
                    "node_id": dataset.node_id,
                    "data_class": dataset.data_class,
                },
                "dataset_id": dataset.dataset_id,
                "dataset_fingerprint": dataset.current_fingerprint,
                "dict_ver": release.dict_ver,
                "dim_weights": dim_weights,
                "indicator_weights": indicator_weights,
                "cards": card_meta,
                "gate_rules": gate_rules,
                "ctx_uri": key,
            }
        )
        return {
            "context_uri": key,
            "context_fingerprint": fingerprint,
            "cards": [c["indicator_id"] for c in card_meta],
            "gate_profile": gate_profile,
        }


# ── collect：命名输入与降级标记 ──


def _norm_credential(obj: Any) -> dict:
    if not isinstance(obj, dict):
        return {"total": 0, "valid": 0, "invalid": 0, "rate": None}
    total = int(obj.get("total") or 0)
    valid = obj.get("valid")
    invalid = obj.get("invalid")
    if invalid is None and valid is not None:
        invalid = max(0, total - int(valid))
    rate = obj.get("rate") or obj.get("valid_rate") or obj.get("score")
    return {
        "total": total,
        "valid": int(valid) if isinstance(valid, (int, float)) else None,
        "invalid": int(invalid or 0),
        "rate": float(rate) if isinstance(rate, (int, float)) else None,
    }


def _norm_lineage(obj: Any) -> dict:
    score = operators._rate_of(obj)
    raw = operators._jsonable(obj) if isinstance(obj, dict) else {}
    return {"score": score, "raw": raw}


async def _latest_of(session: AsyncSession, model: Any, order_col: Any, *filters: Any) -> Any | None:
    row = await session.execute(select(model).where(*filters).order_by(order_col.desc()).limit(1))
    return row.scalar_one_or_none()


@_handler("collect")
async def _collect(task_id: str, state: dict) -> dict:
    """命名输入：调 trace.service 两个函数（不自行实现齐备度/有效率口径）。"""
    from app.modules.trace.service import credential_validity, lineage_completeness

    ds_id = state["dataset_id"]
    fingerprint = state["dataset_fingerprint"]
    degraded: list[dict] = []

    async with _session() as session:
        try:
            lineage = _norm_lineage(await lineage_completeness(session, ds_id))
        except Exception as exc:  # noqa: BLE001 —— 依赖缺失记 degraded，不拖垮采集
            logger.warning("lineage_completeness 不可用：%s: %s", type(exc).__name__, exc)
            lineage = {"score": None, "raw": {}}
            degraded.append({"name": "lineage_completeness", "reason": f"{type(exc).__name__}"})
        try:
            credential = _norm_credential(await credential_validity(session, ds_id))
        except Exception as exc:  # noqa: BLE001
            logger.warning("credential_validity 不可用：%s: %s", type(exc).__name__, exc)
            credential = {"total": 0, "valid": 0, "invalid": 0, "rate": None}
            degraded.append({"name": "credential_validity", "reason": f"{type(exc).__name__}"})

        task = await session.get(MevEvalTask, task_id)
        if task is None:
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, "评价任务不存在")
        sampling: dict[str, Any] | None = None
        if task.sampling_plan_id:
            from app.modules.sampling.service import execute_for_task

            try:
                sampling = await execute_for_task(session, task_id)
            except BizError as exc:
                raise PipelineFailure(exc.code, exc.message) from exc

        proof_total = (
            await session.execute(
                select(func.count()).select_from(MevLineageEdge).where(MevLineageEdge.dataset_id == ds_id)
            )
        ).scalar() or 0
        proof_covered = (
            await session.execute(
                select(func.count())
                .select_from(MevLineageEdge)
                .where(MevLineageEdge.dataset_id == ds_id, MevLineageEdge.proof_seq.is_not(None))
            )
        ).scalar() or 0
        broken = (
            await session.execute(
                select(func.count())
                .select_from(MevLineageEdge)
                .where(MevLineageEdge.dataset_id == ds_id, MevLineageEdge.continuity_broken.is_(True))
            )
        ).scalar() or 0

        aiu: dict[str, dict | None] = {}
        for kind in AIU_KINDS:
            dep = await _latest_of(
                session,
                MevAiuDependency,
                MevAiuDependency.received_at,
                MevAiuDependency.dataset_id == ds_id,
                MevAiuDependency.kind == kind,
                MevAiuDependency.dataset_fingerprint == fingerprint,
            )
            if dep is None:
                aiu[kind] = None
                degraded.append({"name": f"aiu.{kind}", "reason": "等待上报（指纹匹配）"})
            else:
                aiu[kind] = {
                    "summary": dep.summary or {},
                    "external_ref": dep.external_ref,
                    "source_version": dep.source_version,
                }

        snapshot = await _latest_of(
            session, MevReproSnapshot, MevReproSnapshot.created_at, MevReproSnapshot.dataset_id == ds_id
        )
        repro_task = await _latest_of(session, MevReproTask, MevReproTask.created_at, MevReproTask.dataset_id == ds_id)
        rel_check = await _latest_of(session, MevRelCheck, MevRelCheck.created_at, MevRelCheck.dataset_id == ds_id)
        assay = await _latest_of(session, MevGenAssay, MevGenAssay.created_at, MevGenAssay.dataset_id == ds_id)

        collect = {
            "lineage_completeness": lineage,
            "credential_validity": credential,
            "lineage_proof": {
                "total": int(proof_total),
                "covered": int(proof_covered),
                "missing": int(proof_total - proof_covered),
            },
            "continuity": {"total": int(proof_total), "broken": int(broken)},
            "rel_check": None
            if rel_check is None
            else {
                "check_id": rel_check.check_id,
                "status": rel_check.status,
                "error": int(rel_check.violation_count_error or 0),
                "warn": int(rel_check.violation_count_warn or 0),
            },
            "repro_snapshot": None
            if snapshot is None
            else {
                "snapshot_id": snapshot.snapshot_id,
                "completeness": float(snapshot.completeness),
                "missing_elements": list(snapshot.missing_elements or []),
            },
            "repro_task": None
            if repro_task is None
            else {
                "task_id": repro_task.task_id,
                "status": repro_task.status,
                "success_rate": float(repro_task.success_rate) if repro_task.success_rate is not None else None,
                "deviation_mean": float(repro_task.deviation_mean) if repro_task.deviation_mean is not None else None,
            },
            "gen_assay": None
            if assay is None
            else {"assay_id": assay.assay_id, "status": assay.status, "label_check": assay.label_check or {}},
            "sampling": sampling,
            "aiu": aiu,
            "degraded": degraded,
        }

    state["collect"] = collect
    return {"degraded": degraded, "inputs": [k for k in collect if k != "degraded"]}


# ── compute：逐指标算子 + 证据落存储 ──


async def _next_result_id(session: AsyncSession) -> int:
    row = await session.execute(select(func.max(MevIndicatorResult.result_id)))
    return int(row.scalar() or 0) + 1


def _chain_complete(*parts: Any) -> bool:
    """证据链五元组齐备：指标与版本、算子与版本、输入指纹、证据地址、证据指纹。"""
    return all(bool(p) for p in parts)


async def _carry_result(
    session: AsyncSession, task: MevEvalTask, meta: dict, next_id: int
) -> MevIndicatorResult | None:
    """定向复评：未指定重算的指标从来源任务复制结果行，carried_from_result_id 指向来源。"""
    if not task.carried_from_task_id:
        return None
    row = await _latest_of(
        session,
        MevIndicatorResult,
        MevIndicatorResult.computed_at,
        MevIndicatorResult.task_id == task.carried_from_task_id,
        MevIndicatorResult.indicator_id == meta["indicator_id"],
    )
    if row is None:
        return None
    return MevIndicatorResult(
        result_id=next_id,
        task_id=task.task_id,
        dataset_id=task.dataset_id,
        indicator_id=row.indicator_id,
        indicator_version=row.indicator_version,
        operator_id=row.operator_id,
        operator_version=row.operator_version,
        score=row.score,
        verdict=row.verdict,
        na_flag=row.na_flag,
        na_reason=row.na_reason,
        raw_value=row.raw_value or {},
        inputs=row.inputs or {},
        input_fingerprint=row.input_fingerprint,
        rule_hits=row.rule_hits or [],
        evidence_uri=row.evidence_uri,
        evidence_fingerprint=row.evidence_fingerprint,
        chain_complete=row.chain_complete,
        carried_from_result_id=row.result_id,
        audit_required=row.audit_required,
        duration_ms=0,
        computed_at=datetime.now(UTC),
    )


@_handler("compute")
async def _compute(task_id: str, state: dict) -> dict:
    async with _session() as session:
        task = await session.get(MevEvalTask, task_id)
        if task is None:
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, "评价任务不存在")
        targeted = set(task.targeted_indicators or [])
        ctx = {
            "task_id": task_id,
            "dataset_id": state["dataset_id"],
            "dataset_fingerprint": state["dataset_fingerprint"],
            "dict_ver": state["dict_ver"],
            "dataset": state.get("dataset") or {},
        }
        inputs = {"collect": state.get("collect") or {}, "context_uri": state.get("ctx_uri")}
        store = get_object_store()
        next_id = await _next_result_id(session)
        computed: list[str] = []
        carried: list[str] = []
        failed: list[dict] = []
        for meta in state.get("cards") or []:
            indicator = meta["indicator_id"]
            if targeted and indicator not in targeted and task.carried_from_task_id:
                started = time.monotonic()
                row = await _carry_result(session, task, meta, next_id)
                if row is None:
                    failed.append({"indicator_id": indicator, "reason": "来源任务缺少可携带结果"})
                    continue
                carried.append(indicator)
            else:
                started = time.monotonic()
                try:
                    outcome = await operators.run_operator(session, ctx, _CardView(meta), dict(inputs))
                except Exception as exc:  # noqa: BLE001 —— run_operator 已兜底，此处防御
                    failed.append(
                        {
                            "indicator_id": indicator,
                            "reason": f"算子执行异常（{EVL_OPERATOR_ERROR}）：{type(exc).__name__}",
                        }
                    )
                    continue
                op_id = meta.get("operator_id") or f"builtin.{indicator.lower()}"
                op_ver = meta.get("operator_version") or operators.OPERATOR_VERSION
                evidence = {
                    "kind": "evidence",
                    "indicator_id": indicator,
                    "indicator_version": meta["version"],
                    "task_id": task_id,
                    "dataset_id": ctx["dataset_id"],
                    "dataset_fingerprint": ctx["dataset_fingerprint"],
                    "dict_ver": ctx["dict_ver"],
                    "inputs": operators._jsonable(inputs),
                    "raw_value": outcome.raw_value,
                    "score": outcome.score,
                    "computed_at": datetime.now(UTC).isoformat(),
                }
                ev_bytes = canonical_json(evidence).encode("utf-8")
                ev_key, ev_fp = store.put_bytes("evidence", ev_bytes)
                input_fp = sha256_of(
                    {
                        "dataset_fingerprint": ctx["dataset_fingerprint"],
                        "dict_ver": ctx["dict_ver"],
                        "indicator": [indicator, meta["version"]],
                        "operator": [op_id, op_ver],
                        "inputs": operators._jsonable(inputs),
                    }
                )
                row = MevIndicatorResult(
                    result_id=next_id,
                    task_id=task_id,
                    dataset_id=ctx["dataset_id"],
                    indicator_id=indicator,
                    indicator_version=meta["version"],
                    operator_id=op_id,
                    operator_version=op_ver,
                    score=outcome.score,
                    verdict=outcome.verdict,
                    na_flag=outcome.na_flag,
                    na_reason=outcome.na_reason,
                    raw_value=outcome.raw_value,
                    inputs=operators._jsonable(inputs),
                    input_fingerprint=input_fp,
                    rule_hits=outcome.rule_hits,
                    evidence_uri=ev_key,
                    evidence_fingerprint=ev_fp,
                    chain_complete=_chain_complete(indicator, meta["version"], op_id, op_ver, input_fp, ev_key, ev_fp),
                    # 必审只落在「有结论」的指标上：N/A 是等待上报、没有可审对象，
                    # 补齐后复评出分才会触发 mandatory 卡的人工复核。
                    audit_required=bool(
                        outcome.score is not None and (outcome.audit_required or meta.get("audit_level") == "mandatory")
                    ),
                    duration_ms=int((time.monotonic() - started) * 1000),
                    computed_at=datetime.now(UTC),
                )
                computed.append(indicator)
            session.add(row)
            next_id += 1
        return {"computed": computed, "carried": carried, "failed": failed}


class _CardView:
    """算子需要的指标卡只读视图（dict → 属性）。"""

    def __init__(self, meta: dict) -> None:
        self.indicator_id = meta["indicator_id"]
        self.version = meta["version"]
        self.dim_l1 = meta["dim"]
        self.name = meta["name"]
        self.default_weight = meta["weight"]
        self.operator_id = meta.get("operator_id")
        self.operator_version = meta.get("operator_version")
        self.audit_level = meta.get("audit_level") or "none"


# ── gate：门控 DSL 求值 ──


@_handler("gate")
async def _gate(task_id: str, state: dict) -> dict:
    async with _session() as session:
        task = await session.get(MevEvalTask, task_id)
        if task is None:
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, "评价任务不存在")
        rows = (
            (await session.execute(select(MevIndicatorResult).where(MevIndicatorResult.task_id == task_id)))
            .scalars()
            .all()
        )
        metrics = gates.build_metrics(
            state.get("collect") or {},
            [{"indicator_id": r.indicator_id, "score": float(r.score) if r.score is not None else None} for r in rows],
        )
        rules = state.get("gate_rules") or gates.DEFAULT_GATE_RULES
        hits = gates.evaluate(rules, metrics)
        state["gate_hits"] = hits
        if hits:
            task.gate_hits = hits
            await notify(
                session,
                kind="gate.hit",
                role_code=ROLE_CODE_OPS,
                severity="critical",
                title=f"任务 {task_id} 命中 {len(hits)} 条门控",
                body="；".join(str(h.get("name") or h.get("gate")) for h in hits),
                link=f"#/eval/tasks/{task_id}",
                target_type="eval_task",
                target_id=task_id,
            )
            await outbox.enqueue(
                session,
                event_type="eval.gate.hit",
                aggregate_type="eval_task",
                aggregate_id=task_id,
                payload={"task_id": task_id, "gate_hits": hits},
                destination=task.callback_url or "platform",
            )
            await audit.record(
                session, action="eval.gate.hit", target_type="eval_task", target_id=task_id, detail={"gate_hits": hits}
            )
        return {"hits": hits, "metrics": metrics}


# ── aggregate：聚合公式 → 报告草稿 ──


# 硬门（G1 凭证伪造 / G2 标识篡改）→ 完整性判 fail；详见详细设计 §5.4 双层判定。
AUTO_INTEGRITY_HARD_GATES = frozenset({"G1", "G2"})


def _auto_integrity(gate_hits: list[dict] | None, evidence_complete: bool) -> str:
    """报告完整性自动判定：硬门命中 → fail；可评指标证据链全齐 → pass；否则 na。

    na = 证据不足，无法判定（不伪造）；fail/pass 之后仍可经判定接口人工复核改写
    （未发布前）。真实性按守卫口径跟随：fail/na 时 authenticity 落 na。
    """
    for hit in gate_hits or []:
        if str(hit.get("gate") or "") in AUTO_INTEGRITY_HARD_GATES:
            return "fail"
    return "pass" if evidence_complete else "na"


@_handler("aggregate")
async def _aggregate(task_id: str, state: dict) -> dict:
    async with _session() as session:
        task = await session.get(MevEvalTask, task_id)
        if task is None:
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, "评价任务不存在")
        rows = (
            (
                await session.execute(
                    select(MevIndicatorResult)
                    .where(MevIndicatorResult.task_id == task_id)
                    .order_by(MevIndicatorResult.result_id.asc())
                )
            )
            .scalars()
            .all()
        )
        meta_map = {m["indicator_id"]: m for m in state.get("cards") or []}
        record_rows = (
            (
                await session.execute(
                    select(MevRecordResult)
                    .where(MevRecordResult.task_id == task_id)
                    .order_by(MevRecordResult.record_key, MevRecordResult.field_path)
                )
            )
            .scalars()
            .all()
        )
        record_stats: dict[str, dict] = {}
        if record_rows:
            grouped_records: dict[str, list[MevRecordResult]] = {}
            for record in record_rows:
                grouped_records.setdefault(record.indicator_id, []).append(record)
            for indicator_id, records in grouped_records.items():
                keys = {record.record_key for record in records}
                insufficient = {record.record_key for record in records if record.verdict == "insufficient"}
                denominator = keys - insufficient
                passed = {
                    key
                    for key in denominator
                    if all(record.verdict == "pass" for record in records if record.record_key == key)
                }
                record_stats[indicator_id] = {
                    "score": round(len(passed) / len(denominator), 4) if denominator else None,
                    "denominator": len(denominator),
                    "passed": len(passed),
                    "key_downgrade": any(
                        record.verdict == "key_missing" for record in records if record.record_key in denominator
                    ),
                }
        items = []
        for r in rows:
            meta = meta_map.get(r.indicator_id) or {}
            stats = record_stats.get(r.indicator_id)
            if stats is not None:
                score = stats["score"]
                key_downgrade = bool(stats["key_downgrade"])
                na_reason = None if score is not None else "记录级证据不足（B=0），不可计算"
            else:
                score = float(r.score) if r.score is not None else None
                key_downgrade = False
                na_reason = r.na_reason
            items.append(
                ScoredItem(
                    indicator_id=r.indicator_id,
                    dim=meta.get("dim") or "TRU",
                    weight=float(meta.get("weight") or 0.1),
                    score=score,
                    chain_complete=bool(r.chain_complete),
                    na_reason=na_reason,
                    label=meta.get("name") or r.indicator_id,
                    key_downgrade=key_downgrade,
                )
            )
        gate_hit = bool(state.get("gate_hits"))
        result = aggregate.evaluate_report(items, state.get("dim_weights") or DEFAULT_DIM_WEIGHTS, gate_hit)
        audit_required = any(bool(r.audit_required) for r in rows)
        needs_review = bool(
            gate_hit
            or audit_required
            or (result["confidence"] is not None and result["confidence"] < NEED_REVIEW_CONFIDENCE)
        )
        limited = bool(result["limited"])

        count = (
            await session.execute(
                select(func.count()).select_from(MevEvalReport).where(MevEvalReport.dataset_id == task.dataset_id)
            )
        ).scalar() or 0
        report_id = f"mev.evalreport.{_uuid.uuid4()}@v{int(count) + 1}"
        operator_set = sorted({(r.operator_id, r.operator_version) for r in rows})
        report_hash = sha256_of(
            {
                "report_id": report_id,
                "task_id": task_id,
                "dataset_id": task.dataset_id,
                "dataset_fingerprint": task.dataset_fingerprint,
                "dict_ver": task.dict_ver,
                "total_score": result["total_score"],
                "grade": result["grade"],
                "operator_set": operator_set,
            }
        )
        bundle = {
            "report_id": report_id,
            "task_id": task_id,
            "dataset_id": task.dataset_id,
            "dataset_fingerprint": task.dataset_fingerprint,
            "dict_ver": task.dict_ver,
            "dim_weights": state.get("dim_weights"),
            "gate_hits": state.get("gate_hits") or [],
            "total_score": result["total_score"],
            "coverage": result["coverage"],
            "confidence": result["confidence"],
            "grade": result["grade"],
            "key_downgrade": bool(result.get("key_downgrade")),
            "sampling": (state.get("collect") or {}).get("sampling"),
            "report_hash": report_hash,
            "results": [
                {
                    "indicator_id": r.indicator_id,
                    "indicator_version": r.indicator_version,
                    "score": float(r.score) if r.score is not None else None,
                    "na_flag": bool(r.na_flag),
                    "chain_complete": bool(r.chain_complete),
                    "evidence_uri": r.evidence_uri,
                    "evidence_fingerprint": r.evidence_fingerprint,
                }
                for r in rows
            ],
            "built_at": datetime.now(UTC).isoformat(),
        }
        bundle_key, _bundle_fp = get_object_store().put_bytes("report", canonical_json(bundle).encode("utf-8"))

        evaluable = [i for i in items if i.score is not None]
        evidence_complete = bool(evaluable) and all(i.chain_complete for i in evaluable)

        # 真实性自动判定（PATCH P0 双层判定）：硬门命中 fail、证据链全齐 pass、
        # 其余 na（不伪造）；完整性非 pass 时真实性按守卫落 na。
        auto_integrity = _auto_integrity(state.get("gate_hits") or [], evidence_complete)
        auto_authenticity = None if auto_integrity == "pass" else "na"
        bundle["integrity_verdict"] = auto_integrity
        bundle["authenticity_verdict"] = auto_authenticity

        status = "draft" if limited else ("in_review" if needs_review else "publishable")
        sampling = (state.get("collect") or {}).get("sampling")
        sampling_coverage = (
            None
            if not sampling
            else {
                "snapshot_id": sampling.get("snapshot_id"),
                "strata_summary": sampling.get("strata_summary") or [],
                "key_item_results": sampling.get("key_item_results") or [],
            }
        )
        report = MevEvalReport(
            report_id=report_id,
            task_id=task_id,
            dataset_id=task.dataset_id,
            dataset_fingerprint=task.dataset_fingerprint,
            dict_ver=task.dict_ver,
            weight_profile_id=task.weight_profile_id,
            weight_profile_version=task.weight_profile_version,
            operator_set_hash=sha256_of(operator_set),
            total_score=result["total_score"] if result["total_score"] is not None else 0.0,
            confidence=result["confidence"],
            coverage=result["coverage"],
            grade=result["grade"],
            limited=limited,
            key_downgrade=bool(result.get("key_downgrade")),
            doc_score=result.get("doc_score"),
            sampling_plan_id=sampling.get("plan_id") if sampling else None,
            sampling_plan_version=sampling.get("plan_version") if sampling else None,
            sampling_run_id=sampling.get("run_id") if sampling else None,
            sample_size=sampling.get("sample_size") if sampling else None,
            sampling_coverage=sampling_coverage,
            dim_scores=result["dim_scores"],
            gate_hits=state.get("gate_hits") or [],
            blocked=gate_hit,
            evidence_complete=evidence_complete,
            integrity_verdict=auto_integrity,
            authenticity_verdict=auto_authenticity,
            improvement_plan=result["improvement_plan"],
            explanation=None,
            evidence_bundle_uri=bundle_key,
            report_file_uri=bundle_key,
            report_hash=report_hash,
            status=status,
        )
        session.add(report)
        state.update(
            {
                "report_id": report_id,
                "needs_review": needs_review,
                "review_reason": ("gate_hit" if gate_hit else "audit_required" if audit_required else "low_confidence"),
                "limited": limited,
                "aggregate": result,
            }
        )
        return {
            "report_id": report_id,
            "status": status,
            "grade": result["grade"],
            "total_score": result["total_score"],
            "coverage": result["coverage"],
            "confidence": result["confidence"],
            "limited": limited,
            "needs_review": needs_review,
            "gate_hit": gate_hit,
            "integrity_verdict": auto_integrity,
            "bundle_uri": bundle_key,
        }


# ── explain：确定性文本生成器（降级实现） ──


def _builtin_explanation(state: dict) -> dict:
    result = state.get("aggregate") or {}
    collect = state.get("collect") or {}
    dim_scores = result.get("dim_scores") or {}
    total = result.get("total_score")
    parts = []
    if total is not None:
        parts.append(
            f"总分 {total:.4f}，等级 {result.get('grade')}；"
            f"覆盖率 {result.get('coverage', 0):.2f}，置信度 {result.get('confidence', 0):.2f}"
        )
    else:
        parts.append("所有维度均无可评指标，报告不可评分")
    weak = []
    for dim, info in dim_scores.items():
        score = info.get("score")
        cov = info.get("coverage", 0)
        if score is None:
            weak.append(f"{dim} 维度无可评指标（覆盖率 {cov:.2f}）")
        elif score < 0.60:
            weak.append(f"{dim} 维度得分 {score:.4f} 低于合格线")
    if weak:
        parts.append("扣分归因：" + "；".join(weak))
    doc_score = result.get("doc_score")
    if doc_score is not None and float(doc_score) < 0.60:
        parts.append(f"DOC 文档门槛得分 {float(doc_score):.4f} 低于 0.60，报告受限")
    if state.get("gate_hits"):
        parts.append(
            "命中门控："
            + "；".join(f"{h.get('gate')} {h.get('name') or ''}".strip() for h in state["gate_hits"])
            + "，已阻断发布"
        )
    degraded = collect.get("degraded") or []
    if degraded:
        parts.append("缺失输入：" + "；".join(d.get("name", "") for d in degraded) + "（补齐后复评可提升覆盖率）")
    plan = result.get("improvement_plan") or []
    headroom = 0.0
    for info in dim_scores.values():
        score = info.get("score")
        if score is not None and score < 0.90:
            headroom += info.get("weight", 0) * (0.90 - score)
    return {
        "source": "builtin",
        "summary": "。".join(parts) + "。",
        "attribution": weak,
        "gate_notes": state.get("gate_hits") or [],
        "missing_inputs": [d.get("name") for d in degraded],
        "suggestions": [p.get("action") for p in plan[:10] if p.get("action")],
        "expected_gain": round(min(1.0, headroom), 4),
        "generated_at": datetime.now(UTC).isoformat(),
    }


@_handler("explain")
async def _explain(task_id: str, state: dict) -> dict:
    async with _session() as session:
        report = await session.get(MevEvalReport, state.get("report_id") or "")
        if report is None:
            return {"skipped": True, "reason": "报告不存在"}
        report.explanation = _builtin_explanation(state)
        return {"source": "builtin"}


# ── review：必检判定与轮询 ──


@_handler("review")
async def _review(task_id: str, state: dict) -> dict:
    if not state.get("needs_review"):
        return {"skipped": True}
    report_id = state.get("report_id")
    async with _session() as session:
        task = await session.get(MevEvalTask, task_id)
        report = await session.get(MevEvalReport, report_id or "")
        if task is None or report is None:
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, "任务或报告不存在")
        kind = (
            "gate_hit"
            if state.get("gate_hits")
            else ("low_confidence" if state.get("review_reason") == "low_confidence" else "eval_sample")
        )
        now = datetime.now(UTC)
        review = MevReviewTask(
            review_id=f"mev.review.{_uuid.uuid4()}",
            kind=kind,
            target_type="eval_report",
            target_id=report.report_id,
            task_id=task_id,
            title=f"评价报告 {report.report_id} 待复核（{state.get('review_reason')}）",
            assignee_role=ROLE_CODE_REVIEW,
            status="pending",
            sla_due_at=now + timedelta(days=REVIEW_TIMEOUT_DAYS),
        )
        session.add(review)
        await notify(
            session,
            kind="review.created",
            role_code=ROLE_CODE_REVIEW,
            severity="warning",
            title=review.title,
            link=f"#/eval/reports/{report.report_id}",
            target_type="eval_report",
            target_id=report.report_id,
        )
        await audit.record(
            session,
            action="eval.review.create",
            target_type="eval_report",
            target_id=report.report_id,
            detail={"review_id": review.review_id, "kind": kind},
        )
        task.status = "waiting_review"
        task.stage = "review"

    return await _review_poll(task_id, state, report_id)


async def _review_poll(task_id: str, state: dict, report_id: str | None) -> dict:
    """复核轮询（每 10 秒；decided→应用决定，rejected→任务失败，超时→保持 waiting_review）。

    独立成函数以便进程重启后对 waiting_review 任务恢复轮询（进程内驱动器的内存
    协程随进程消亡，重启后由 recover_waiting_review 重新挂起）。
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + REVIEW_TIMEOUT_SECONDS
    while True:
        await asyncio.sleep(REVIEW_POLL_SECONDS)
        async with _session() as session:
            review = (
                await session.execute(
                    select(MevReviewTask)
                    .where(
                        MevReviewTask.task_id == task_id,
                        MevReviewTask.kind.in_(("gate_hit", "low_confidence", "eval_sample")),
                        MevReviewTask.target_id == report_id,
                    )
                    .order_by(MevReviewTask.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        if review is None:
            continue
        if review.status == "decided":
            await _apply_review_decision(task_id, state, review)
            return {"review_id": review.review_id, "decision": review.decision}
        if review.status == "rejected":
            async with _session() as session:
                report = await session.get(MevEvalReport, report_id or "")
                if report is not None:
                    report.status = "rejected"
            raise PipelineFailure(REVIEW_REJECTED, "复核驳回")
        if review.status == "timeout" or loop.time() >= deadline:
            async with _session() as session:
                row = await session.get(MevReviewTask, review.review_id)
                if row is not None and row.status in ("pending", "assigned"):
                    row.status = "timeout"
                await notify(
                    session,
                    kind="review.timeout",
                    role_code=ROLE_CODE_OPS,
                    severity="warning",
                    title=f"复核 {review.review_id} 超时（{REVIEW_TIMEOUT_DAYS} 天）",
                    body="超时不自动发布：任务保持 waiting_review",
                    link=f"#/eval/reports/{report_id}",
                    target_type="eval_report",
                    target_id=report_id,
                )
                await outbox.enqueue(
                    session,
                    event_type="eval.review.timeout",
                    aggregate_type="eval_task",
                    aggregate_id=task_id,
                    payload={"task_id": task_id, "review_id": review.review_id, "report_id": report_id},
                    destination="platform",
                )
            state["review_timeout"] = True
            await _stage_set(
                task_id,
                "review",
                status="failed",
                error_code="REVIEW_TIMEOUT",
                detail={"message": "复核超时，任务保持 waiting_review"},
            )
            return {"timeout": True}


async def resume_review(task_id: str) -> None:
    """重启恢复：对 waiting_review 的任务重建 state 并重新挂复核轮询（进程内驱动器）。

    报告与阶段在重启前已完成，只需恢复 review 轮询；完成后按原 run() 的
    publish 阶段语义走 _publish（终态化 + 锁释放）。
    """
    async with _session() as session:
        task = await session.get(MevEvalTask, task_id)
        if task is None or task.status != "waiting_review":
            return
        report = (
            (
                await session.execute(
                    select(MevEvalReport)
                    .where(MevEvalReport.dataset_id == task.dataset_id)
                    .order_by(MevEvalReport.created_at.desc())
                )
            )
            .scalars()
            .first()
        )
        if report is None:
            return
        task_fingerprint = task.dataset_fingerprint
    state: dict[str, Any] = {
        "task_id": task_id,
        "dataset_id": task.dataset_id,
        "dataset_fingerprint": task_fingerprint,
        "report_id": report.report_id,
        "needs_review": True,
        "review_reason": "recovered",
    }
    detail = await _review_poll(task_id, state, report.report_id)
    if not detail.get("timeout"):
        await _publish(task_id, state)


async def recover_waiting_review() -> int:
    """启动恢复：对所有 waiting_review 任务重新挂复核轮询；返回恢复数量。"""
    async with _session() as session:
        rows = (
            (await session.execute(select(MevEvalTask.task_id).where(MevEvalTask.status == "waiting_review")))
            .scalars()
            .all()
        )
    for task_id in rows:
        task = asyncio.create_task(resume_review(task_id), name=f"mateval-eval-resume-{task_id}")
        _TASKS[task_id] = task
        task.add_done_callback(lambda _t, tid=task_id: _TASKS.pop(tid, None))
    if rows:
        logger.info("已恢复 %d 个 waiting_review 任务的复核轮询", len(rows))
    return len(rows)


async def _apply_review_decision(task_id: str, state: dict, review: MevReviewTask) -> None:
    """复核通过：如有改分 overrides，在报告列上应用并留痕（结果行不可变，不回写）。"""
    decision = review.decision or {}
    overrides = decision.get("overrides") or {}
    note = decision.get("note") or ""
    async with _session() as session:
        report = await session.get(MevEvalReport, state.get("report_id") or "")
        task = await session.get(MevEvalTask, task_id)
        if report is None or task is None:
            return
        if overrides:
            rows = (
                (await session.execute(select(MevIndicatorResult).where(MevIndicatorResult.task_id == task_id)))
                .scalars()
                .all()
            )
            meta_map = {m["indicator_id"]: m for m in state.get("cards") or []}
            items = []
            for r in rows:
                meta = meta_map.get(r.indicator_id) or {}
                score = float(r.score) if r.score is not None else None
                overridden = overrides.get(r.indicator_id)
                if isinstance(overridden, (int, float)) and score is not None:
                    score = max(0.0, min(1.0, float(overridden)))
                items.append(
                    ScoredItem(
                        indicator_id=r.indicator_id,
                        dim=meta.get("dim") or "TRU",
                        weight=float(meta.get("weight") or 0.1),
                        score=score,
                        chain_complete=bool(r.chain_complete),
                        na_reason=r.na_reason,
                        label=meta.get("name") or r.indicator_id,
                    )
                )
            reval = aggregate.evaluate_report(
                items, state.get("dim_weights") or DEFAULT_DIM_WEIGHTS, bool(state.get("gate_hits"))
            )
            report.total_score = reval["total_score"] if reval["total_score"] is not None else 0.0
            report.confidence = reval["confidence"]
            report.coverage = reval["coverage"]
            report.grade = reval["grade"]
            report.limited = bool(reval["limited"])
            report.doc_score = reval.get("doc_score")
            report.dim_scores = reval["dim_scores"]
            report.improvement_plan = reval["improvement_plan"]
            report.review_override_note = note or "复核改分"
            await audit.record(
                session,
                action="eval.review.override",
                target_type="eval_report",
                target_id=report.report_id,
                detail={
                    "review_id": review.review_id,
                    "note": note,
                    "overrides": {k: str(v) for k, v in overrides.items()},
                },
            )
        report.status = "draft" if report.limited else "publishable"
        task.status = "running"


# ── publish：证据链校验与发布就绪 ──


@_handler("publish")
async def _publish(task_id: str, state: dict) -> dict:
    if state.get("review_timeout"):
        return {"skipped": True, "reason": "复核超时，任务保持 waiting_review"}
    async with _session() as session:
        task = await session.get(MevEvalTask, task_id)
        report = await session.get(MevEvalReport, state.get("report_id") or "")
        if task is None or report is None:
            raise PipelineFailure(EVL_DEPENDENCY_MISSING, "任务或报告不存在")
        store = get_object_store()
        rows = (
            (await session.execute(select(MevIndicatorResult).where(MevIndicatorResult.task_id == task_id)))
            .scalars()
            .all()
        )
        missing = [
            r.indicator_id
            for r in rows
            if not r.na_flag and (not r.chain_complete or not r.evidence_uri or not store.exists(r.evidence_uri))
        ]
        if missing:
            raise PipelineFailure(EVL_CHAIN_INCOMPLETE, f"证据链不完整：{','.join(missing[:10])}")
        if report.evidence_bundle_uri and not store.exists(report.evidence_bundle_uri):
            raise PipelineFailure(EVL_CHAIN_INCOMPLETE, "报告证据包缺失")
        if report.status == "in_review":
            report.status = "publishable"
        if not report.limited and report.status not in ("publishable", "in_review"):
            raise PipelineFailure(EVL_CHAIN_INCOMPLETE, f"报告状态 {report.status} 无法进入发布就绪")

        dataset = await session.get(MevDataset, task.dataset_id)
        if dataset is not None and dataset.eval_lock == "evaluating":
            dataset.eval_lock = "none"
        task.status = "succeeded"
        task.finished_at = datetime.now(UTC)
        task.progress = 100
        await outbox.enqueue(
            session,
            event_type="eval.task.succeeded",
            aggregate_type="eval_task",
            aggregate_id=task_id,
            payload={
                "task_id": task_id,
                "status": "succeeded",
                "task_type": "eval",
                "report_id": report.report_id,
                "grade": report.grade,
            },
            destination=task.callback_url or "platform",
        )
        return {
            "report_id": report.report_id,
            "report_status": report.status,
            "grade": report.grade,
            "limited": bool(report.limited),
            "publishable": report.status == "publishable",
        }
