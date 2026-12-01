"""溯源模块的聚合类只读端点（数据集统计/导出、凭证统计/批量验签、事件汇总）。

与 ``service`` 分层一致：接收 AsyncSession 与 RequestContext，直接读模型；
列表主体仍在 service，本文件只做跨表聚合，避免把原型统计口径散落到前端。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.models.eval import MevEvalReport, MevEvalTask
from app.models.lineage import MevCredential, MevDataset, MevLineageEdge
from app.modules.trace.service import (
    _allowed_node_ids,
    _apply_scope,
    _aware,
    _utcnow,
    verify_credential,
)

DATASET_STATUSES = ("evaluated", "evaluating", "pending_evidence", "unevaluated")


async def dataset_stats(session: AsyncSession, request, ctx: RequestContext) -> dict[str, int]:
    """按评价状态统计数据集（全部/已评价/评价中/待补证/未评价）。"""
    allowed = await _allowed_node_ids(session, request, ctx)
    await _apply_scope(session, ctx, allowed)
    if allowed == []:
        return {"all": 0, "evaluated": 0, "evaluating": 0, "pending_evidence": 0, "unevaluated": 0}
    ds_conds = [] if allowed is None else [MevDataset.node_id.in_(allowed)]
    total = int((await session.execute(select(func.count()).select_from(MevDataset).where(*ds_conds))).scalar_one())

    published = select(MevEvalReport.report_id).where(
        MevEvalReport.dataset_id == MevDataset.dataset_id,
        MevEvalReport.status == "published",
        MevEvalReport.superseded_by.is_(None),
    )
    any_report = select(MevEvalReport.report_id).where(MevEvalReport.dataset_id == MevDataset.dataset_id)
    active_task = select(MevEvalTask.task_id).where(
        MevEvalTask.dataset_id == MevDataset.dataset_id,
        MevEvalTask.status.in_(("pending", "running", "waiting_review", "suspended")),
    )

    async def count_with(*extra) -> int:
        q = select(func.count()).select_from(MevDataset).where(*ds_conds, *extra)
        return int((await session.execute(q)).scalar_one())

    evaluated = await count_with(published.exists())
    evaluating = await count_with(active_task.exists())
    unevaluated = await count_with(~any_report.exists())
    return {
        "all": total,
        "evaluated": evaluated,
        "evaluating": evaluating,
        "pending_evidence": max(0, total - evaluated - unevaluated),
        "unevaluated": unevaluated,
    }


def export_datasets_csv(items: list[dict]) -> bytes:
    """数据集清单 CSV（UTF-8 BOM，Excel 直接打开不乱码）。"""
    import csv
    import io

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["数据集标识", "名称", "节点", "领域", "数据分级", "数据类", "记录数", "版本", "等级", "状态", "注册时间"]
    )
    for it in items:
        writer.writerow(
            [
                it.get("dataset_id"),
                it.get("title") or "",
                it.get("node_name") or it.get("node_id") or "",
                it.get("domain") or "",
                it.get("data_class") or "",
                it.get("license") or "",
                it.get("record_count"),
                it.get("current_version_no"),
                it.get("grade") or "",
                it.get("status") or "",
                it.get("registered_at") or "",
            ]
        )
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


async def credential_summary(session: AsyncSession) -> dict[str, int]:
    """凭证状态计数：有效/临期（30 天）/已过期/已吊销。"""
    now = _utcnow()
    soon = now + timedelta(days=30)
    rows = (await session.execute(select(MevCredential))).scalars().all()
    out = {"all": len(rows), "valid": 0, "expiring": 0, "expired": 0, "revoked": 0}
    for c in rows:
        if c.revoked:
            out["revoked"] += 1
        elif c.expires_at is not None and _aware(c.expires_at) < now:
            out["expired"] += 1
        elif c.expires_at is not None and _aware(c.expires_at) <= soon:
            out["expiring"] += 1
        else:
            out["valid"] += 1
    return out


async def batch_verify_credentials(session: AsyncSession, ctx: RequestContext, cred_ids: list[str]) -> dict:
    """批量验签：逐条调用单条逻辑；单条异常不影响整批。"""
    passed: list[str] = []
    failed: list[dict] = []
    for cred_id in cred_ids:
        try:
            result = await verify_credential(session, ctx, cred_id)
            if result.get("verified"):
                passed.append(cred_id)
            else:
                failed.append({"cred_id": cred_id, "reason": result.get("reason") or "验签未通过"})
        except Exception as exc:  # noqa: BLE001 —— 单条失败不阻断批处理
            failed.append({"cred_id": cred_id, "reason": str(exc)})
    return {"checked": len(cred_ids), "passed": passed, "failed": failed}


async def lineage_event_summary(
    session: AsyncSession,
    request,
    ctx: RequestContext,
    *,
    dataset_id: str | None = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
) -> dict[str, int]:
    """事件汇总（全量口径）：总数/已入链/存证缺失/指纹断点/人工补录/已作废。"""
    allowed = await _allowed_node_ids(session, request, ctx)
    await _apply_scope(session, ctx, allowed)
    if allowed == []:
        return {"total": 0, "anchored": 0, "missing_proof": 0, "broken": 0, "manual": 0, "voided": 0}
    conds = []
    if allowed is not None:
        conds.append(MevDataset.node_id.in_(allowed))
    if dataset_id:
        conds.append(MevLineageEdge.dataset_id == dataset_id)
    if occurred_from is not None:
        conds.append(MevLineageEdge.occurred_at >= occurred_from)
    if occurred_to is not None:
        conds.append(MevLineageEdge.occurred_at <= occurred_to)
    base = (
        select(
            func.count(),
            func.sum(sa.case((MevLineageEdge.proof_seq.is_not(None), 1), else_=0)),
            func.sum(sa.case((MevLineageEdge.continuity_broken.is_(True), 1), else_=0)),
            func.sum(sa.case((MevLineageEdge.source == "manual", 1), else_=0)),
            func.sum(sa.case((MevLineageEdge.voided.is_(True), 1), else_=0)),
        )
        .select_from(MevLineageEdge)
        .join(MevDataset, MevDataset.dataset_id == MevLineageEdge.dataset_id)
        .where(and_(*conds) if conds else sa.true())
    )
    total, anchored, broken, manual, voided = (await session.execute(base)).one()
    total = int(total or 0)
    anchored = int(anchored or 0)
    return {
        "total": total,
        "anchored": anchored,
        "missing_proof": total - anchored,
        "broken": int(broken or 0),
        "manual": int(manual or 0),
        "voided": int(voided or 0),
    }
