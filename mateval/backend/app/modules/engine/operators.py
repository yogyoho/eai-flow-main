"""内置算子（一期：读库计算）。

- 注册：``@operator(*keys)`` 把实现同时挂到「指标 ID 别名（新 23 张口径）」与
  「operator_id（目录绑定，含旧字典算子）」上；``resolve(card)`` 先按
  ``card.operator_id`` 分发、缺省回退 ``card.indicator_id`` —— 因此旧字典卡片
  （tru-proof-coverage、aiu-template-conformance 等旧算子 ID）与新字典卡片各自
  命中各自的实现，历史复算口径不漂移；
- 签名合同：``async def compute(session, ctx, card, inputs) -> OperatorResult``；
- 幂等：同一上下文同输入产出相同结果（全部读库计算，无随机、无时钟参与分值）；
- 单算子失败只影响自己这条指标：``run_operator`` 捕获一切异常 → 该指标 N/A
  （na_reason 带算子错误码 MEV-EVL-50001），不向上抛；
- 缺输入判 N/A 并给"等待上报/补齐"类 na_reason，不猜值、不用统计值冒充。

新 23 张口径（字典 2026.12.3，原型 P-18）：
TRU-01~06、GEN-01~03、REL-01~06、REP-01~03、AIU-01~03、DOC-01/02；
旧字典（2026.11.1/2026.12.1/2026.12.2）的卡片算子 ID 全部保留注册，
历史任务按 pin 字典加载旧卡仍可复算（含用途受控声明、模板符合度等旧语义）。

REL-02~06 从最近表格快照与规则包现算（`app.modules.rel.scan` 的 `*_metric`）：
分母按校核类型各自计算，缺参考值/不确定度/重复测量/单位声明/关键字段约束时判
不可评，不把「判不了」当「不合格」；REL-01 只统计约束族违规，避免维度内重复扣分。

REL-02~06 共用同一份输入面：`_rel_inputs` 在任务上下文里缓存一次，避免同一评价
任务为五条 REL 指标重复读快照与参考值。

对兄弟模块 app.modules.trace.service 的签名假设：
- ``async def lineage_completeness(session, dataset_id) -> dict``，含可提取的比率
  （键 score/rate/value，或嵌套 completeness）；
- ``async def credential_validity(session, dataset_id) -> dict``，含
  total/valid/invalid/rate（缺键时按缺失计）。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.errors import MODULE_EVL, err
from app.models.aiu import MevAiuDependency
from app.models.data import MevDataSnapshot
from app.models.eval import MevEvalTask, MevIndicatorResult
from app.models.gen import MevGenAssay
from app.models.lineage import MevCredential, MevDataset, MevLineageCrossCheck, MevLineageEdge, MevLineageProof
from app.models.rel import MevRelCheck, MevRelViolation, MevReproSnapshot, MevReproTask
from app.modules.aiu.service import dependency_summary
from app.modules.engine.aggregate import indicator_verdict

logger = logging.getLogger("mateval.engine.operators")

OPERATOR_VERSION = "1.0.0"
OPERATOR_ENTRYPOINT = "app.modules.engine.operators"
NA_UNIMPLEMENTED = "一期未实现"

# 缺失依赖类 na_reason（"等待上报/补齐"口径，报告中作为补齐项展示）
NA_LINEAGE = "血缘数据不足：等待血缘事件上报补齐"
NA_CREDENTIAL = "无有效来源凭证：等待凭证登记或验签"
NA_QUALIFICATION = "无来源主体资质凭证：等待资质（org_qualification）登记"
NA_PROOF = "无数据级存证记录：等待存证与验签回写"
NA_TEMPLATE = "等待模板校验产物上报（须匹配当前数据指纹）"
NA_CONTAMINATION = "等待污染检测产物上报（须匹配当前数据指纹）"
NA_ANNOTATION = "等待标注审计产物上报（须匹配当前数据指纹）"
NA_PROFILE = "等待数据画像上报（样本量等统计缺失）"
NA_MODALITY = "等待模态对齐产物上报（须匹配当前数据指纹）"
NA_CROSS_CHECK = "等待三类证据交叉核验记录上报（exp_record/calc_log/literature）"
NA_REL_SNAPSHOT = "数据快照未接入"
NA_REPRO_SNAPSHOT = "等待复现要素快照登记"
NA_REPRO_TASK = "复现任务未执行"
NA_REPRO_RUNNING = "复现执行中"
NA_ASSAY = "鉴定未执行"


@dataclass
class OperatorResult:
    """算子输出（详细设计 §7.3 OperatorResult 一期子集）。

    score=None ⇔ na_flag=True ⇔ verdict="not_evaluable"（数据库 CHECK 强制）。
    """

    score: float | None = None
    verdict: str = "not_evaluable"
    na_flag: bool = True
    na_reason: str | None = None
    raw_value: dict[str, Any] = field(default_factory=dict)
    rule_hits: list[str] = field(default_factory=list)
    audit_required: bool = False


ComputeFn = Callable[[AsyncSession, dict, Any, dict], Awaitable[OperatorResult]]

REGISTRY: dict[str, ComputeFn] = {}


def operator(*keys: str) -> Callable[[ComputeFn], ComputeFn]:
    """把实现注册到多个键上（指标 ID 别名 + 算子目录 ID）；重复注册以后者为准。"""

    def deco(fn: ComputeFn) -> ComputeFn:
        for key in keys:
            REGISTRY[key] = fn
        return fn

    return deco


def resolve(card: Any) -> ComputeFn | None:
    """按卡片算子绑定分发：operator_id 优先，缺省回退指标 ID（旧测试/无绑定卡）。"""
    operator_id = getattr(card, "operator_id", None)
    if operator_id and operator_id in REGISTRY:
        return REGISTRY[operator_id]
    return REGISTRY.get(getattr(card, "indicator_id", None))


# ── 工具 ──


def _scored(score: float, raw: dict | None = None, hits: list[str] | None = None) -> OperatorResult:
    clipped = max(0.0, min(1.0, float(score)))
    return OperatorResult(
        score=clipped,
        verdict=indicator_verdict(clipped),
        na_flag=False,
        raw_value=raw or {},
        rule_hits=hits or [],
    )


def _na(reason: str, raw: dict | None = None, hits: list[str] | None = None) -> OperatorResult:
    return OperatorResult(na_reason=reason, raw_value=raw or {}, rule_hits=hits or [])


def _rate_of(obj: Any) -> float | None:
    """从 trace.service / 依赖产物摘要里提取一个 [0,1] 比率；提取不到返回 None。"""
    if isinstance(obj, (int, float)):
        return max(0.0, min(1.0, float(obj)))
    if not isinstance(obj, dict):
        return None
    for key in ("score", "rate", "valid_rate", "pass_rate", "value"):
        v = obj.get(key)
        if isinstance(v, (int, float)):
            return max(0.0, min(1.0, float(v)))
    inner = obj.get("completeness")
    if isinstance(inner, (int, float)):
        return max(0.0, min(1.0, float(inner)))
    if isinstance(inner, dict):
        return _rate_of(inner)
    return None


def _num(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    return None


async def _latest(session: AsyncSession, model: Any, order_col: Any, *filters: Any) -> Any | None:
    query = select(model).where(*filters).order_by(order_col.desc()).limit(1)
    return (await session.execute(query)).scalar_one_or_none()


async def _latest_aiu(session: AsyncSession, dataset_id: str, fingerprint: str, kind: str) -> MevAiuDependency | None:
    """最新且指纹匹配的依赖产物；指纹不匹配按缺失处理（等待上报口径）。"""
    return await _latest(
        session,
        MevAiuDependency,
        MevAiuDependency.received_at,
        MevAiuDependency.dataset_id == dataset_id,
        MevAiuDependency.kind == kind,
        MevAiuDependency.dataset_fingerprint == fingerprint,
    )


# ── TRU 维度（6 张：血缘 / 凭证 / 存证完整性 / 存证可验性 / 指纹 / 资质）──


@operator("TRU-01", "tru-lineage-completeness")
async def tru01_lineage_completeness(session, ctx, card, inputs) -> OperatorResult:
    """血缘完整率：调 trace.service.lineage_completeness（不自行实现）。

    原型倒逼规则（TRU-01@1.2.0 起生效）：同一数据集连续两次已完成评价均为 N/A
    （未接入血缘上报），本次强制记 0 分并通知节点管理员；中间任一次可评即清零。
    强制 0 由历史结果推导（事实表只追加，不建计数状态）。
    """
    from app.modules.trace.service import lineage_completeness

    result = await lineage_completeness(session, ctx["dataset_id"])
    score = _rate_of(result)
    if score is not None:
        return _scored(score, raw={"raw": _jsonable(result)})

    forced, history = await _consecutive_na_history(session, ctx, "TRU-01")
    if forced:
        await _notify_forced_zero(session, ctx, "TRU-01", len(history))
        return _scored(
            0.0,
            raw={"forced_zero": True, "na_streak": len(history), "history": history, "raw": _jsonable(result)},
            hits=["lineage_forced_zero"],
        )
    return _na(NA_LINEAGE, raw={"raw": _jsonable(result), "na_streak": len(history)})


async def _consecutive_na_history(session: AsyncSession, ctx: dict, indicator_id: str) -> tuple[bool, list[dict]]:
    """该数据集最近两次（非携带）评价中该指标是否均为 N/A → (强制 0?, 历史摘要)。

    只统计已终态（succeeded）任务的实时计算行：carried 行不是本轮判定、
    waiting_review 任务尚无结论，都不进历史。
    """
    rows = (
        await session.execute(
            select(MevIndicatorResult, MevEvalTask.status)
            .join(MevEvalTask, MevEvalTask.task_id == MevIndicatorResult.task_id)
            .where(
                MevIndicatorResult.dataset_id == ctx["dataset_id"],
                MevIndicatorResult.indicator_id == indicator_id,
                MevIndicatorResult.carried_from_result_id.is_(None),
                MevEvalTask.status == "succeeded",
            )
            .order_by(MevIndicatorResult.computed_at.desc(), MevIndicatorResult.result_id.desc())
            .limit(2)
        )
    ).all()
    history = [
        {"task_id": row.task_id, "na": bool(row.na_flag), "computed_at": _jsonable(row.computed_at)} for row, _s in rows
    ]
    return len(history) == 2 and all(item["na"] for item in history), history


async def _notify_forced_zero(session: AsyncSession, ctx: dict, indicator_id: str, streak: int) -> None:
    """强制 0 分通知节点管理员（运维角色广播）；直接调用算子的测试上下文无 task_id 时跳过。"""
    task_id = ctx.get("task_id")
    if not task_id:
        return
    from app.modules.engine.service import notify

    await notify(
        session,
        kind="indicator.forced_zero",
        severity="warning",
        title=f"{indicator_id} 连续未上报，本次评价强制 0 分",
        body=f"数据集 {ctx['dataset_id']} 连续 {streak + 1} 次评价 {indicator_id} 不可评，"
        "按卡片 N/A 规则本次强制记 0 分；接入上报并复评出分后自动恢复。",
        link=f"#/eval/tasks/{task_id}",
        target_type="eval_task",
        target_id=str(task_id),
    )


async def _credential_rows(session: AsyncSession, ctx: dict) -> list[MevCredential]:
    """数据集与节点名下的凭证（TRU-02 / TRU-06 共用的证据面）。"""
    subjects = [ctx["dataset_id"]]
    node_id = (ctx.get("dataset") or {}).get("node_id")
    if node_id:
        subjects.append(str(node_id))
    rows = (await session.execute(select(MevCredential).where(MevCredential.subject_id.in_(subjects)))).scalars().all()
    return list(rows)


def _credential_valid(row: MevCredential, now: datetime) -> bool:
    return not row.revoked and (row.expires_at is None or row.expires_at >= now)


@operator("TRU-02", "tru-credential-coverage", "tru-credential-validity")
async def tru02_credential_validity(session, ctx, card, inputs) -> OperatorResult:
    """来源凭证有效率：名下凭证中未吊销且未过期（或长期有效）的比例。"""
    rows = await _credential_rows(session, ctx)
    total = len(rows)
    raw = {"total": total, "subjects": sorted({r.subject_id for r in rows})}
    if total <= 0:
        return _na(NA_CREDENTIAL, raw=raw)
    valid = sum(1 for r in rows if _credential_valid(r, datetime.now(UTC)))
    raw.update({"valid": valid, "invalid": total - valid})
    return _scored(valid / total, raw=raw)


@operator("TRU-03", "tru-proof-completeness", "tru-proof-coverage")
async def tru03_proof_coverage(session, ctx, card, inputs) -> OperatorResult:
    """存证完整性：该数据集血缘边 proof_seq 非空比例。"""
    ds = ctx["dataset_id"]
    total = (
        await session.execute(select(func.count()).select_from(MevLineageEdge).where(MevLineageEdge.dataset_id == ds))
    ).scalar() or 0
    covered = (
        await session.execute(
            select(func.count())
            .select_from(MevLineageEdge)
            .where(MevLineageEdge.dataset_id == ds, MevLineageEdge.proof_seq.is_not(None))
        )
    ).scalar() or 0
    raw = {"edge_total": int(total), "proof_covered": int(covered)}
    if int(total) <= 0:
        return _na(NA_LINEAGE, raw=raw)
    return _scored(covered / total, raw=raw)


@operator("TRU-04", "tru-proof-verifiability")
async def tru04_proof_verifiability(session, ctx, card, inputs) -> OperatorResult:
    """存证可验性：数据级存证包中 verify_status=pass 的比例；fail/expired 视为不可验。"""
    rows = (
        (await session.execute(select(MevLineageProof).where(MevLineageProof.dataset_id == ctx["dataset_id"])))
        .scalars()
        .all()
    )
    total = len(rows)
    raw = {"proof_total": total}
    if total <= 0:
        return _na(NA_PROOF, raw=raw)
    by_status: dict[str, int] = {}
    for row in rows:
        by_status[row.verify_status] = by_status.get(row.verify_status, 0) + 1
    verified = by_status.get("pass", 0)
    raw["verify_status_counts"] = by_status
    hits = [f"proof_verify_fail:{by_status.get('fail', 0) + by_status.get('expired', 0)}"]
    return _scored(verified / total, raw=raw, hits=hits)


@operator("TRU-05", "tru-fingerprint-continuity")
async def tru05_fingerprint_continuity(session, ctx, card, inputs) -> OperatorResult:
    """指纹连续性：1 − continuity_broken 比例；边数 < 2 不可评（卡片 na_rule）。"""
    ds = ctx["dataset_id"]
    total = (
        await session.execute(select(func.count()).select_from(MevLineageEdge).where(MevLineageEdge.dataset_id == ds))
    ).scalar() or 0
    broken = (
        await session.execute(
            select(func.count())
            .select_from(MevLineageEdge)
            .where(MevLineageEdge.dataset_id == ds, MevLineageEdge.continuity_broken.is_(True))
        )
    ).scalar() or 0
    raw = {"edge_total": int(total), "broken_count": int(broken)}
    if int(total) < 2:
        return _na("血缘边数不足 2 条，指纹连续性不可评", raw=raw)
    hits = [f"continuity_broken:{int(broken)}"] if int(broken) > 0 else []
    return _scored(1.0 - broken / total, raw=raw, hits=hits)


@operator("TRU-06", "tru-org-qualification")
async def tru06_org_qualification(session, ctx, card, inputs) -> OperatorResult:
    """来源主体资质：名下 org_qualification 凭证的有效（未吊销未过期）比例。"""
    rows = [r for r in await _credential_rows(session, ctx) if r.type == "org_qualification"]
    total = len(rows)
    raw = {"total": total, "subjects": sorted({r.subject_id for r in rows})}
    if total <= 0:
        return _na(NA_QUALIFICATION, raw=raw)
    valid = sum(1 for r in rows if _credential_valid(r, datetime.now(UTC)))
    raw.update({"valid": valid, "invalid": total - valid})
    hits = [f"qualification_invalid:{total - valid}"] if valid < total else []
    return _scored(valid / total, raw=raw, hits=hits)


# ── REL 维度 ──


@operator("REL-01", "rel-rule-violation", "rel-constraint-violation")
async def rel01_rule_violation(session, ctx, card, inputs) -> OperatorResult:
    """约束规则违反率：查 mev_rel_check 最新一条；只统计约束族违规（REL-02~06 各自计分）。"""
    check = await _latest(session, MevRelCheck, MevRelCheck.created_at, MevRelCheck.dataset_id == ctx["dataset_id"])
    if check is None:
        return _na(NA_REL_SNAPSHOT)
    if check.status != "succeeded":
        return _na("可靠性校核未完成", raw={"status": check.status})
    checked = int(check.checked_records or 0)
    rows = (
        (await session.execute(select(MevRelViolation).where(MevRelViolation.check_id == check.check_id)))
        .scalars()
        .all()
    )
    # 规则包可解析且是快照校核时，按 kind 过滤；复现偏差降级路径（无 snapshot_id）
    # 的违规不属于任何规则，保持全量统计（一期口径）。
    kinds: dict[str, str] = {}
    if check.snapshot_id is not None:
        from app.modules.rel.service import rule_kinds_of_check

        kinds = await rule_kinds_of_check(session, check)
    if kinds:
        from app.modules.rel.scan import CONSTRAINT_KINDS

        countable = [v for v in rows if kinds.get(v.rule_id) in CONSTRAINT_KINDS]
        scope = "constraint_rules"
    else:
        countable = list(rows)
        scope = "all_violations"
    error = sum(1 for v in countable if v.severity == "error")
    warn = sum(1 for v in countable if v.severity != "error")
    raw = {
        "check_id": check.check_id,
        "checked_records": checked,
        "violation_count_error": error,
        "violation_count_warn": warn,
        "violation_scope": scope,
        "check_violation_total": len(rows),
    }
    if checked <= 0:
        return _na("校核样本为空", raw=raw)
    hits = [f"rule_violation:{error + warn}"] if (error + warn) > 0 else []
    return _scored(1.0 - (error + warn) / checked, raw=raw, hits=hits)


# ── REL-02~06：按校核类型各自计分 ──


async def _rel_inputs(session: AsyncSession, ctx: dict) -> dict:
    """REL-02~06 的共享输入面：同一任务上下文只加载一次。

    `ctx` 每次 `_compute` 新建、任务结束即丢弃，缓存无跨任务泄漏；五条 REL 指标都
    读同一份快照/规则包/参考值，重复读只会放大 IO。
    """
    cached = ctx.get("_rel_inputs")
    if cached is not None:
        return cached
    from app.modules.rel.service import load_rel_indicator_inputs

    data = await load_rel_indicator_inputs(session, ctx["dataset_id"])
    ctx["_rel_inputs"] = data
    return data


def _rel_result(outcome: Any, data: dict) -> OperatorResult:
    """把扫描结论转成算子结果；raw 里带上快照、规则包与单位来源便于复核。"""
    raw = {
        "snapshot_id": data.get("snapshot_id"),
        "rule_set": data.get("rule_set"),
        "unit_source": data.get("unit_source"),
        "detail": outcome.detail,
    }
    if outcome.score is None:
        return _na(outcome.reason or "可靠性指标不可评", raw=raw, hits=outcome.hits)
    return _scored(outcome.score, raw=raw, hits=outcome.hits)


@operator("REL-02", "rel-reference-deviation")
async def rel02_reference_deviation(session, ctx, card, inputs) -> OperatorResult:
    """参考值偏差：与 mev_reference_value 比对，score = 1 / (1 + MAD_norm)。"""
    from app.modules.rel import scan as rel_scan

    data = await _rel_inputs(session, ctx)
    outcome = rel_scan.reference_value_metric(data["records"], data["references"], unit_map=data["unit_map"])
    return _rel_result(outcome, data)


@operator("REL-03", "rel-consistency", "rel-replicate-consistency")
async def rel03_replicate_agreement(session, ctx, card, inputs) -> OperatorResult:
    """重复测量一致性：平行样对落在重复性限内的比例。"""
    from app.modules.rel import scan as rel_scan

    data = await _rel_inputs(session, ctx)
    outcome = rel_scan.replicate_agreement_metric(data["records"], data["rules"])
    return _rel_result(outcome, data)


@operator("REL-04", "rel-outlier", "rel-outlier-rate")
async def rel04_outlier_rate(session, ctx, card, inputs) -> OperatorResult:
    """离群率：稳健 MAD 离群标记比例，得分 = 1 − 离群率；<8 条有效数值判不可评。"""
    from app.modules.rel import scan as rel_scan

    data = await _rel_inputs(session, ctx)
    outcome = rel_scan.outlier_metric(data["records"], data["rules"])
    return _rel_result(outcome, data)


@operator("REL-05", "rel-unit-terminology", "rel-unit-norm")
async def rel05_unit_norm(session, ctx, card, inputs) -> OperatorResult:
    """单位与术语规范性：单位可解析且与规则声明一致的比例（单位经本体/本地归一）。"""
    from app.modules.rel import scan as rel_scan

    data = await _rel_inputs(session, ctx)
    outcome = rel_scan.unit_norm_metric(data["records"], data["rules"], unit_map=data["unit_map"])
    return _rel_result(outcome, data)


@operator("REL-06", "rel-key-field-completeness")
async def rel06_key_field_completeness(session, ctx, card, inputs) -> OperatorResult:
    """关键字段完整性：规则包 required/not_null 约束字段全部非空的记录比例。"""
    from app.modules.rel import scan as rel_scan

    data = await _rel_inputs(session, ctx)
    outcome = rel_scan.key_field_metric(data["records"], data["rules"])
    return _rel_result(outcome, data)


async def _aiu_pass_rate(session, ctx, kind: str, na_reason: str) -> OperatorResult:
    dep = await _latest_aiu(session, ctx["dataset_id"], ctx["dataset_fingerprint"], kind)
    if dep is None:
        return _na(na_reason)
    summary = dependency_summary(dep)
    rate = _num(summary.get("pass_rate"))
    if rate is None:
        rate = _rate_of(summary)
    if rate is None:
        return _na("依赖产物缺少通过率摘要", raw={"external_ref": dep.external_ref})
    return _scored(rate, raw={"external_ref": dep.external_ref, "source_version": dep.source_version})


# ── REP 维度（3 张：环境 / 要素 / 成功率；复现偏差为旧字典兼容算子）──


@operator("REP-01", "repro-environment")
async def rep01_repro_environment(session, ctx, card, inputs) -> OperatorResult:
    """复现环境一致性：声明要素齐备率 + 声明-实际一致率（强校验）加权。

    实际画像取该快照最近一次成功执行的复现任务回传（迁移 0026 起 actual_* 列）；
    未回传画像时一致率不可评，整体退回声明齐备率，raw 如实披露 `env_match`。
    """
    from app.modules.repro.environment import environment_metric, snapshot_env_view, task_env_view

    snap = await _latest(
        session, MevReproSnapshot, MevReproSnapshot.created_at, MevReproSnapshot.dataset_id == ctx["dataset_id"]
    )
    if snap is None:
        return _na(NA_REPRO_SNAPSHOT)
    task = await _latest(
        session,
        MevReproTask,
        MevReproTask.created_at,
        MevReproTask.snapshot_id == snap.snapshot_id,
        MevReproTask.status == "succeeded",
    )
    outcome = environment_metric(snapshot_env_view(snap), task_env_view(task) if task is not None else None)
    raw = {"snapshot_id": snap.snapshot_id, "detail": outcome.detail}
    if outcome.score is None:
        return _na(outcome.reason or "复现环境一致性不可评", raw=raw, hits=outcome.hits)
    return _scored(outcome.score, raw=raw, hits=outcome.hits)


@operator("REP-02", "repro-element-coverage", "repro-completeness")
async def rep02_snapshot_completeness(session, ctx, card, inputs) -> OperatorResult:
    """要素完备率：mev_repro_snapshot 最新 completeness（八要素具备比例）。"""
    snap = await _latest(
        session, MevReproSnapshot, MevReproSnapshot.created_at, MevReproSnapshot.dataset_id == ctx["dataset_id"]
    )
    if snap is None:
        return _na(NA_REPRO_SNAPSHOT)
    return _scored(
        float(snap.completeness),
        raw={
            "snapshot_id": snap.snapshot_id,
            "missing_elements": list(snap.missing_elements or []),
        },
    )


async def _latest_repro_task(session, ctx) -> MevReproTask | None:
    return await _latest(session, MevReproTask, MevReproTask.created_at, MevReproTask.dataset_id == ctx["dataset_id"])


@operator("REP-03", "repro-success-rate")
async def rep03_repro_success_rate(session, ctx, card, inputs) -> OperatorResult:
    """复现成功率：mev_repro_task 最新成功批次的 success_rate。"""
    task = await _latest_repro_task(session, ctx)
    if task is None:
        return _na(NA_REPRO_TASK)
    if task.status in ("pending", "dispatched", "running"):
        return _na(NA_REPRO_RUNNING, raw={"repro_task_id": task.task_id, "status": task.status})
    if task.status in ("failed", "timeout", "cancelled", "not_evaluable"):
        return _na("复现未完成", raw={"repro_task_id": task.task_id, "status": task.status})
    if task.success_rate is None:
        return _na("复现结果缺少成功率", raw={"repro_task_id": task.task_id})
    return _scored(float(task.success_rate), raw={"repro_task_id": task.task_id})


@operator("repro-deviation")
async def legacy_repro_deviation(session, ctx, card, inputs) -> OperatorResult:
    """复现偏差（旧字典 2026.12.2 REP-03 卡）：deviation_mean 相对偏差，得分 = 1 − 偏差。"""
    task = await _latest_repro_task(session, ctx)
    if task is None:
        return _na(NA_REPRO_TASK)
    if task.status in ("pending", "dispatched", "running"):
        return _na(NA_REPRO_RUNNING, raw={"repro_task_id": task.task_id})
    if task.deviation_mean is None:
        return _na("复现结果缺少偏差统计", raw={"repro_task_id": task.task_id})
    deviation = abs(float(task.deviation_mean))
    return _scored(1.0 - deviation, raw={"repro_task_id": task.task_id, "deviation_mean": deviation})


# ── AIU 维度（3 张：生成检测 / 标注质量 / 三类证据一致性；旧 6 张卡算子保留）──


@operator("AIU-01", "aiu-gen-detection")
async def aiu01_gen_detection(session, ctx, card, inputs) -> OperatorResult:
    """AI 生成检测：score = 1 − 合成概率融合分；融合分越低「非合成」结论越强。"""
    assay = await _latest(session, MevGenAssay, MevGenAssay.created_at, MevGenAssay.dataset_id == ctx["dataset_id"])
    if assay is None:
        return _na(NA_ASSAY)
    if assay.status in ("pending", "running"):
        return _na("鉴定执行中", raw={"assay_id": assay.assay_id, "status": assay.status})
    if assay.status == "failed":
        return _na("鉴定执行失败（检测器不可用）", raw={"assay_id": assay.assay_id})
    if assay.verdict == "conflict":
        return _na("标识与检测结论冲突，待人工复核", raw={"assay_id": assay.assay_id})
    fusion = assay.fusion_score
    fusion = float(fusion) if fusion is not None else None  # Numeric 列 → Decimal，先转 float
    if fusion is None:
        return _na("鉴定未产出融合分", raw={"assay_id": assay.assay_id})
    hits = ["synthetic_signal_high"] if fusion > 0.65 else []
    return _scored(
        1.0 - fusion, raw={"assay_id": assay.assay_id, "fusion_score": fusion, "verdict": assay.verdict}, hits=hits
    )


# ── 旧字典 6 张 AIU 卡（模板/结构化/可训练/污染/模态）：保留注册供历史复算 ──


@operator("aiu-template-conformance")
async def legacy_aiu_template_compliance(session, ctx, card, inputs) -> OperatorResult:
    """模板符合度（旧卡）：mev_aiu_dependency kind=template_validation 最新摘要。"""
    return await _aiu_pass_rate(session, ctx, "template_validation", NA_TEMPLATE)


@operator("aiu-structure-rate")
async def legacy_aiu_structure_rate(session, ctx, card, inputs) -> OperatorResult:
    """结构化率（旧卡）：非结构化来源被解析/映射成结构化记录的比例。"""
    from app.modules.aiu.structure import load_structure_snapshots, structure_metric

    snapshots = await load_structure_snapshots(session, ctx["dataset_id"], ctx.get("dataset_fingerprint"))
    outcome = structure_metric(snapshots)
    raw = {"detail": outcome.detail}
    if outcome.score is None:
        return _na(outcome.reason or "结构化率不可评", raw=raw)
    return _scored(outcome.score, raw=raw, hits=outcome.hits)


# AIU-02（标注质量）只有准确率与 F1 两项时按等权合成：两者同为 [0,1] 的判别质量度量，
# 没有来源声明的权重依据，等权是不引入偏好的缺省；有权重诉求时由规则包/配置接。
AIU_ANNOTATION_COMPONENT_WEIGHTS = {"accuracy": 0.5, "f1": 0.5}
# 兼容别名：旧测试/外部引用沿用旧常量名
AIU03_COMPONENT_WEIGHTS = AIU_ANNOTATION_COMPONENT_WEIGHTS


@operator("AIU-02", "aiu-annotation-quality")
async def aiu02_annotation_quality(session, ctx, card, inputs) -> OperatorResult:
    """标注质量：金标准抽检一致率优先，其次准确率与 F1 加权（详细设计 §7.6）。

    指标卡公式是「一致样本 ÷ 抽检样本」（= 一致率），所以有计数时按卡片口径计分；
    来源只给准确率/F1 时才用加权。缺全部依据 → N/A 并写明补齐方式，不给 0/1 分。
    """
    dep = await _latest_aiu(session, ctx["dataset_id"], ctx["dataset_fingerprint"], "annotation_audit")
    if dep is None:
        return _na(NA_ANNOTATION)
    summary = dependency_summary(dep)
    raw: dict[str, Any] = {"external_ref": dep.external_ref, "source_version": dep.source_version}

    agreement = _num(summary.get("agreement_rate"))
    if agreement is not None:
        sampled, agreed = _num(summary.get("sampled_items")), _num(summary.get("agreed_samples"))
        raw.update({"formula": "agreed_samples / sampled_items", "agreement_rate": agreement})
        hits: list[str] = []
        if sampled and agreed is not None:
            raw["sampled_items"], raw["agreed_samples"] = sampled, agreed
            disagreed = max(0, int(round(sampled - agreed)))
            if disagreed:
                hits.append(f"annotation_disagreement:{disagreed}")
        return _scored(agreement, raw=raw, hits=hits)

    accuracy, f1 = _num(summary.get("accuracy")), _num(summary.get("f1"))
    if accuracy is not None and f1 is not None:
        score = accuracy * AIU_ANNOTATION_COMPONENT_WEIGHTS["accuracy"] + f1 * AIU_ANNOTATION_COMPONENT_WEIGHTS["f1"]
        raw.update(
            {
                "formula": "accuracy * w_accuracy + f1 * w_f1",
                "accuracy": accuracy,
                "f1": f1,
                "weights": dict(AIU_ANNOTATION_COMPONENT_WEIGHTS),
            }
        )
        return _scored(score, raw=raw)

    # 只有一项时按该项计分并显式披露缺哪一项：少一项不等于不可评，但也不能假装两项都有。
    for key, value in (("accuracy", accuracy), ("f1", f1)):
        if value is None:
            continue
        raw.update({"formula": key, key: value, "missing_component": "f1" if key == "accuracy" else "accuracy"})
        return _scored(value, raw=raw)

    return _na("标注抽检缺少准确率/F1 摘要（补齐即可评）", raw=raw)


@operator("AIU-03", "aiu-evidence-consistency")
async def aiu03_evidence_consistency(session, ctx, card, inputs) -> OperatorResult:
    """三类证据一致性：交叉核验结论的一致比例（partial 计半分，insufficient 剔除分母）。"""
    rows = (
        (
            await session.execute(
                select(MevLineageCrossCheck)
                .where(MevLineageCrossCheck.dataset_id == ctx["dataset_id"])
                .order_by(MevLineageCrossCheck.occurred_at.desc())
                .limit(500)
            )
        )
        .scalars()
        .all()
    )
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.verdict] = counts.get(row.verdict, 0) + 1
    raw = {"check_total": len(rows), "verdict_counts": counts}
    if not rows:
        return _na(NA_CROSS_CHECK, raw=raw)
    decidable = counts.get("consistent", 0) + counts.get("partial", 0) + counts.get("inconsistent", 0)
    if decidable <= 0:
        return _na("交叉核验记录均证据不足（insufficient），暂不可评", raw=raw)
    consistent = counts.get("consistent", 0)
    partial = counts.get("partial", 0)
    score = (consistent + 0.5 * partial) / decidable
    raw.update({"decidable": decidable, "consistent": consistent, "partial": partial})
    hits = [f"evidence_inconsistent:{counts.get('inconsistent', 0)}"] if counts.get("inconsistent") else []
    return _scored(score, raw=raw, hits=hits)


@operator("aiu-trainability")
async def legacy_aiu04_trainability(session, ctx, card, inputs) -> OperatorResult:
    """可训练性（旧卡）：依赖 annotation（标注审计）与 profile（数据画像）缺一即 N/A。"""
    dep = await _latest_aiu(session, ctx["dataset_id"], ctx["dataset_fingerprint"], "annotation_audit")
    if dep is None:
        return _na(NA_ANNOTATION)
    dataset = ctx.get("dataset") or {}
    if dataset.get("record_count") is None:
        return _na(NA_PROFILE, raw={"external_ref": dep.external_ref})
    summary = dependency_summary(dep)
    accuracy = _num(summary.get("accuracy"))
    if accuracy is None:
        accuracy = _rate_of(summary)
    if accuracy is None:
        return _na("标注审计缺少准确率摘要", raw={"external_ref": dep.external_ref})
    return _scored(
        accuracy,
        raw={
            "external_ref": dep.external_ref,
            "record_count": int(dataset.get("record_count") or 0),
        },
    )


@operator("aiu-contamination")
async def legacy_aiu05_leakage_risk(session, ctx, card, inputs) -> OperatorResult:
    """泄漏与污染风险（旧卡）：1 − contamination_check 摘要中的 risk_score。"""
    dep = await _latest_aiu(session, ctx["dataset_id"], ctx["dataset_fingerprint"], "contamination_check")
    if dep is None:
        return _na(NA_CONTAMINATION)
    summary = dependency_summary(dep)
    risk = _num(summary.get("risk_score"))
    if risk is None:
        risk = _num(summary.get("contamination_rate"))
    if risk is None:
        return _na("污染检测缺少风险分摘要", raw={"external_ref": dep.external_ref})
    risk = max(0.0, min(1.0, risk))
    hits = ["contamination_risk_high"] if risk > 0.6 else []
    return _scored(1.0 - risk, raw={"risk_score": risk, "external_ref": dep.external_ref}, hits=hits)


@operator("aiu-modality-alignment")
async def legacy_aiu06_modality_alignment(session, ctx, card, inputs) -> OperatorResult:
    """模态对齐度（旧卡）：配对比例 × 配对正确率（摘要缺项时回退单一 score 键）。"""
    dep = await _latest_aiu(session, ctx["dataset_id"], ctx["dataset_fingerprint"], "modality_alignment")
    if dep is None:
        return _na(NA_MODALITY)
    summary = dependency_summary(dep)
    # normalize_summary 落的是 pair_ratio / pair_correct；外部直接上报时也可能用
    # pair_rate / correct_rate，两种命名都认，避免归一化层与算子层键名漂移。
    pair = _num(summary.get("pair_rate"))
    if pair is None:
        pair = _num(summary.get("pair_ratio"))
    correct = _num(summary.get("correct_rate"))
    if correct is None:
        correct = _num(summary.get("pair_correct"))
    if pair is not None and correct is not None:
        return _scored(
            pair * correct, raw={"pair_rate": pair, "correct_rate": correct, "external_ref": dep.external_ref}
        )
    direct = _rate_of(summary)
    if direct is None:
        return _na("模态对齐缺少可计算摘要", raw={"external_ref": dep.external_ref})
    return _scored(direct, raw={"external_ref": dep.external_ref})


# ── DOC 维度（报告级门槛，不参与总分加权）──


@operator("DOC-01", "doc-basic-info")
async def doc01_basic_info(session, ctx, card, inputs) -> OperatorResult:
    """文档基本信息完备度：读取数据快照 metadata.document_parse.basic 的 6 个必填项。"""
    parse = await _document_parse(session, ctx["dataset_id"])
    if parse is None:
        return _na("文档解析产物未接入（na_rule=missing_document_parse）")
    basic = parse.get("basic") if isinstance(parse.get("basic"), dict) else {}
    required = ("title", "material_system", "process", "test_standard", "version", "owner")
    present = [key for key in required if basic.get(key) not in (None, "", [], {})]
    return _scored(len(present) / len(required), raw={"present": present, "required": list(required)})


@operator("DOC-02", "doc-content-coverage")
async def doc02_content_coverage(session, ctx, card, inputs) -> OperatorResult:
    """文档内容特征完整性：读取 metadata.document_parse.content 的 4 个章节/字段。"""
    parse = await _document_parse(session, ctx["dataset_id"])
    if parse is None:
        return _na("文档解析产物未接入（na_rule=missing_document_parse）")
    content = parse.get("content") if isinstance(parse.get("content"), dict) else {}
    required = ("composition", "process", "performance", "conclusion")
    present = [key for key in required if content.get(key) not in (None, "", [], {})]
    return _scored(len(present) / len(required), raw={"present": present, "required": list(required)})


async def _document_parse(session: AsyncSession, dataset_id: str) -> dict | None:
    row = await _latest(
        session,
        MevDataSnapshot,
        MevDataSnapshot.created_at,
        MevDataSnapshot.dataset_id == dataset_id,
    )
    if row is None:
        return None
    metadata = row.metadata_json or {}
    parse = metadata.get("document_parse") or metadata.get("document")
    return parse if isinstance(parse, dict) else None


# ── GEN 维度（3 张：声明完备率 / 透明度 / 声明一致性；用途受控为旧字典兼容算子）──


def _label_compliance(label_check: dict | None) -> float | None:
    """标识核验合规率：优先整体 compliance，其次显式/隐式 pass_rate 均值。"""
    if not isinstance(label_check, dict):
        return None
    compliance = _num(label_check.get("compliance"))
    if compliance is not None:
        return compliance
    parts = [_num((label_check.get(k) or {}).get("pass_rate")) for k in ("explicit", "implicit")]
    parts = [p for p in parts if p is not None]
    if parts:
        return sum(parts) / len(parts)
    return None


@operator("GEN-01", "gen-declaration-completeness", "gen-label-compliance")
async def gen01_label_compliance(session, ctx, card, inputs) -> OperatorResult:
    """生成声明完备率：最新鉴定的标识核验合规率；无鉴定 → N/A 鉴定未执行。"""
    assay = await _latest(session, MevGenAssay, MevGenAssay.created_at, MevGenAssay.dataset_id == ctx["dataset_id"])
    if assay is None:
        return _na(NA_ASSAY)
    if assay.status in ("pending", "running"):
        return _na("鉴定执行中", raw={"assay_id": assay.assay_id, "status": assay.status})
    compliance = _label_compliance(assay.label_check)
    if compliance is None:
        return _na("鉴定未产出标识核验结论", raw={"assay_id": assay.assay_id})
    return _scored(compliance, raw={"assay_id": assay.assay_id})


@operator("GEN-02", "gen-synthesis-transparency", "gen-ratio-transparency")
async def gen02_fusion_strength(session, ctx, card, inputs) -> OperatorResult:
    """合成占比透明度：申报面 + 检出面对账（原型公式），缺申报时融合分档代理。

    口径由证据驱动（GEN-02@1.1.0 起收录原型公式）：
    - 快照声明 ``declared_synthesis_ratio`` + 鉴定检出 ``synthetic_ratio`` 齐备 →
      原型公式 ``1 − min(1, |d − r| / max(d, 0.01))``；
    - 无申报 → 融合分档代理：fusion ≤0.20 → 0.95 / ≤0.40 → 0.80 / ≤0.65 → 0.65 /
      >0.65 → 0.30；
    - 鉴定 failed / conflict、无融合分 → N/A，不伪造分数。
    """
    from app.modules.gen.transparency import declared_vs_detected_score

    assay = await _latest(session, MevGenAssay, MevGenAssay.created_at, MevGenAssay.dataset_id == ctx["dataset_id"])
    if assay is None:
        return _na(NA_ASSAY)
    if assay.status in ("pending", "running"):
        return _na("鉴定执行中", raw={"assay_id": assay.assay_id})
    if assay.status == "failed":
        return _na("鉴定执行失败（检测器不可用）", raw={"assay_id": assay.assay_id})
    if assay.verdict == "conflict":
        return _na("标识与检测结论冲突，待人工复核", raw={"assay_id": assay.assay_id})
    fusion = assay.fusion_score
    fusion = float(fusion) if fusion is not None else None  # Numeric 列 → Decimal，先转 float
    if fusion is None:
        return _na("鉴定未产出融合分", raw={"assay_id": assay.assay_id})

    declared = await _declared_synthesis_ratio(session, ctx["dataset_id"])
    detected = float(assay.synthetic_ratio) if assay.synthetic_ratio is not None else None
    raw = {
        "assay_id": assay.assay_id,
        "fusion_score": fusion,
        "verdict": assay.verdict,
        "declared_synthesis_ratio": declared,
        "detected_synthesis_ratio": detected,
    }
    if declared is not None and detected is not None:
        raw["formula"] = "declared_vs_detected"
        return _scored(declared_vs_detected_score(declared, detected), raw=raw)
    if fusion <= 0.20:
        score = 0.95
    elif fusion <= 0.40:
        score = 0.80
    elif fusion <= 0.65:
        score = 0.65
    else:
        score = 0.30
    raw["formula"] = "fusion_band_proxy"
    return _scored(score, raw=raw)


async def _declared_synthesis_ratio(session: AsyncSession, dataset_id: str) -> float | None:
    """最近快照 metadata 里的申报合成占比（无快照/未声明 → None，只披露不报错）。"""
    from app.modules.gen.transparency import read_declared_ratio

    row = await _latest(
        session,
        MevDataSnapshot,
        MevDataSnapshot.created_at,
        MevDataSnapshot.dataset_id == dataset_id,
    )
    return read_declared_ratio(row.metadata_json) if row is not None else None


@operator("GEN-03", "gen-declaration-consistency")
async def gen03_declaration_consistency(session, ctx, card, inputs) -> OperatorResult:
    """生成声明一致性：声明面（标识核验合规率）与检出面（融合分）的一致程度。

    score = 1 − |label_compliance − fusion_score|；verdict=conflict 计 0 分并记一条
    rule_hit（转人工复核口径与鉴定服务一致）；缺任一面 → N/A，不猜值。
    """
    assay = await _latest(session, MevGenAssay, MevGenAssay.created_at, MevGenAssay.dataset_id == ctx["dataset_id"])
    if assay is None:
        return _na(NA_ASSAY)
    if assay.status in ("pending", "running"):
        return _na("鉴定执行中", raw={"assay_id": assay.assay_id, "status": assay.status})
    if assay.status == "failed":
        return _na("鉴定执行失败（检测器不可用）", raw={"assay_id": assay.assay_id})
    compliance = _label_compliance(assay.label_check)
    fusion = assay.fusion_score
    fusion = float(fusion) if fusion is not None else None
    raw = {"assay_id": assay.assay_id, "label_compliance": compliance, "fusion_score": fusion}
    if compliance is None or fusion is None:
        return _na("缺声明面（标识核验）或检出面（融合分），无法核验一致性", raw=raw)
    if assay.verdict == "conflict":
        raw["verdict"] = assay.verdict
        return _scored(0.0, raw=raw, hits=["declaration_detection_conflict"])
    return _scored(1.0 - abs(compliance - fusion), raw=raw, hits=[])


@operator("gen-usage-compliance")
async def legacy_gen03_usage_compliance(session, ctx, card, inputs) -> OperatorResult:
    """用途受控声明完备度（旧字典 2026.12.1/2026.12.2 GEN-03 卡）。

    声明随数据快照 `metadata`（`usage_declaration` 或同名顶层字段）上报并绑定指纹；
    要求触发缺省是 `data_class = high_value`，快照可声明 `usage_declaration_required=true`
    加严但**不能**放行。判不了就 N/A：不要求（未纳入）、无快照都不可评；
    高值数据有快照但一项未声明是真实 0 分，不是"未知"。
    """
    from app.modules.gen.usage import is_required, load_usage_evidence, usage_metric

    dataset = ctx.get("dataset") or {}
    data_class = dataset.get("data_class")
    if data_class is None:
        row = await session.get(MevDataset, ctx["dataset_id"])
        data_class = row.data_class if row is not None else None

    declaration, flag, snapshot_id = await load_usage_evidence(
        session, ctx["dataset_id"], ctx.get("dataset_fingerprint")
    )
    required, source = is_required(data_class, flag)
    outcome = usage_metric(declaration, required=required, requirement_source=source, snapshot_id=snapshot_id)
    raw = {"data_class": data_class, "detail": outcome.detail}
    if outcome.score is None:
        return _na(outcome.reason or "用途声明完备度不可评", raw=raw)
    return _scored(outcome.score, raw=raw, hits=outcome.hits)


# ── 缺省与入口 ──


def _jsonable(obj: Any) -> Any:
    """把返回摘要转成 JSON 可写库的纯量结构（datetime/Decimal 等转字符串）。"""
    from datetime import datetime as _dt
    from decimal import Decimal as _dec

    if isinstance(obj, _dt):
        return obj.isoformat()
    if isinstance(obj, _dec):
        return float(obj)
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj


async def run_operator(session: AsyncSession, ctx: dict, card: Any, inputs: dict) -> OperatorResult:
    """执行单算子：找不到实现 → N/A 一期未实现；异常 → N/A 算子执行异常（不拖垮任务）。"""
    indicator = card.indicator_id
    fn = resolve(card)
    if fn is None:
        return _na(NA_UNIMPLEMENTED)
    try:
        result = await fn(session, ctx, card, inputs)
    except Exception as exc:  # noqa: BLE001 —— 单算子失败只影响该指标
        logger.warning("算子 %s 执行失败：%s: %s", indicator, type(exc).__name__, exc)
        return _na(f"算子执行异常（{err(MODULE_EVL, 500, 1)}）：{type(exc).__name__}")
    if result.score is None:
        result.na_flag = True
        result.verdict = "not_evaluable"
    else:
        result.na_flag = False
        result.verdict = indicator_verdict(result.score)
        result.score = max(0.0, min(1.0, float(result.score)))
    result.raw_value = _jsonable(result.raw_value)
    result.rule_hits = [str(h) for h in result.rule_hits]
    return result
