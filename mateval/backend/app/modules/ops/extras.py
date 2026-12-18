"""运营审计的统计、CSV 导出与窗口链式摘要（原型 ops-audit）。

列表与筛选主体在 ``service.list_audit_logs``；本文件只补统计条、CSV 快照与
窗口摘要校验。审计记录只追加，导出本身由 ``service.export_audit_logs`` 记审计。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import MevAuditLog

# 原型“高危操作”：吊销凭证、发布报告、重签节点令牌、导出审计、申诉仲裁与驳回。
HIGH_RISK_ACTIONS = (
    "credential.revoke",
    "eval.report.publish",
    "node.token.rotate",
    "audit.export",
    "dispute.arbitrate",
    "dispute.reject",
    "review.decision",
)


def _csv(header: list[str], rows: list[list[object]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    for row in rows:
        writer.writerow(row)
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def _detail_text(detail: Any) -> str:
    if detail is None:
        return ""
    if isinstance(detail, str):
        return detail
    return json.dumps(detail, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def log_digest(row: dict) -> str:
    """单条记录的规范化摘要：动作/目标/详情/追踪号/时间，字段固定顺序。"""
    payload = "|".join(
        [
            str(row.get("log_id")),
            str(row.get("action") or ""),
            str(row.get("target_type") or ""),
            str(row.get("target_id") or ""),
            _detail_text(row.get("detail")),
            str(row.get("trace_id") or ""),
            str(row.get("occurred_at") or ""),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def chain_tip(items: list[dict]) -> str:
    """窗口链式摘要：h_i = sha256(h_{i-1} + digest_i)，按 log_id 升序。

    只覆盖传入窗口；与上次导出的 tip 比对即可发现窗口内被改写或插入的记录。
    这不是签名锚定，跨窗口的完整性仍以导出文件自带摘要为准。
    """
    tip = "0" * 64
    for row in sorted(items, key=lambda r: int(r.get("log_id") or 0)):
        tip = hashlib.sha256((tip + log_digest(row)).encode("utf-8")).hexdigest()
    return tip


async def audit_stats(session: AsyncSession, *, now: datetime | None = None) -> dict:
    """审计统计条：总量、近 7 天关键/高危操作、动作分布与窗口摘要。"""
    moment = now or datetime.now(UTC)
    since = moment - timedelta(days=7)
    day_start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    total = (await session.execute(select(func.count()).select_from(MevAuditLog))).scalar_one()
    today = (
        await session.execute(select(func.count()).select_from(MevAuditLog).where(MevAuditLog.occurred_at >= day_start))
    ).scalar_one()
    last7 = (
        await session.execute(select(func.count()).select_from(MevAuditLog).where(MevAuditLog.occurred_at >= since))
    ).scalar_one()
    high_risk = (
        await session.execute(
            select(func.count())
            .select_from(MevAuditLog)
            .where(MevAuditLog.occurred_at >= since, MevAuditLog.action.in_(HIGH_RISK_ACTIONS))
        )
    ).scalar_one()
    action_rows = (
        await session.execute(
            select(MevAuditLog.action, func.count())
            .select_from(MevAuditLog)
            .where(MevAuditLog.occurred_at >= since)
            .group_by(MevAuditLog.action)
            .order_by(func.count().desc())
        )
    ).all()
    latest = (await session.execute(select(func.max(MevAuditLog.occurred_at)))).scalar()
    window_rows = (
        (
            await session.execute(
                select(MevAuditLog).where(MevAuditLog.occurred_at >= since).order_by(MevAuditLog.log_id).limit(50000)
            )
        )
        .scalars()
        .all()
    )
    from app.modules.ops.service import dump

    items = [dump(r) for r in window_rows]
    return {
        "all": int(total),
        "today": int(today),
        "last_7d": int(last7),
        "last_7d_high_risk": int(high_risk),
        "by_action": {str(action): int(count) for action, count in action_rows},
        "latest_at": latest.isoformat() if latest is not None else None,
        "chain_tip": chain_tip(items),
        "chain_window": {"from": since.isoformat(), "to": moment.isoformat(), "checked": len(items)},
    }


def audit_logs_csv(items: list[dict]) -> bytes:
    return _csv(
        [
            "记录号",
            "时间",
            "操作人",
            "操作人类型",
            "动作",
            "目标类型",
            "目标标识",
            "节点",
            "来源 IP",
            "追踪号",
            "详情",
            "记录摘要",
        ],
        [
            [
                it.get("log_id"),
                it.get("occurred_at"),
                it.get("actor_name") or it.get("actor_id"),
                it.get("actor_type"),
                it.get("action"),
                it.get("target_type"),
                it.get("target_id"),
                it.get("node_id"),
                it.get("ip"),
                it.get("trace_id"),
                _detail_text(it.get("detail")),
                log_digest(it),
            ]
            for it in items
        ],
    )


async def verify_audit_chain(
    session: AsyncSession,
    *,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
    expected_tip: str | None = None,
) -> dict:
    """重算窗口链式摘要，给出条数、tip 与是否与预期一致（未给预期则只回传 tip）。"""
    conds = []
    if occurred_from is not None:
        conds.append(MevAuditLog.occurred_at >= occurred_from)
    if occurred_to is not None:
        conds.append(MevAuditLog.occurred_at <= occurred_to)
    rows = (
        (await session.execute(select(MevAuditLog).where(*conds).order_by(MevAuditLog.log_id).limit(50000)))
        .scalars()
        .all()
    )
    from app.modules.ops.service import dump

    items = [dump(r) for r in rows]
    tip = chain_tip(items)
    return {
        "checked": len(items),
        "tip_hash": tip,
        "expected_tip": expected_tip,
        "matched": None if not expected_tip else tip == expected_tip.strip().lower(),
        "from_log_id": items[0]["log_id"] if items else None,
        "to_log_id": items[-1]["log_id"] if items else None,
    }


async def dispute_bundle(
    session: AsyncSession,
    request: Any,
    ctx,
    dispute_id: str,
) -> dict[str, Any]:
    """证据包：申诉快照 + 全部流转审计 + 关联报告摘要，供线下仲裁与合规留档。

    包内数据按当前操作者数据范围取，不额外复制报告明细。
    """
    from app.modules.ops import service as ops_service

    dispute = await ops_service.get_dispute(session, request, ctx, dispute_id)
    audit_rows = (
        (
            await session.execute(
                select(MevAuditLog)
                .where(MevAuditLog.target_type == "dispute", MevAuditLog.target_id == dispute_id)
                .order_by(MevAuditLog.log_id.asc())
            )
        )
        .scalars()
        .all()
    )
    return {
        "schema": "mateval.dispute-bundle.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "dispute": dispute,
        "audit_trail": [
            {
                "log_id": row.log_id,
                "occurred_at": row.occurred_at.isoformat() if row.occurred_at else None,
                "action": row.action,
                "actor_id": row.actor_id,
                "actor_name": row.actor_name,
                "detail": row.detail,
                "trace_id": row.trace_id,
            }
            for row in audit_rows
        ],
        "counts": {
            "review_records": len(dispute.get("review_records") or []),
            "evidence": len(dispute.get("evidence_uris") or []),
            "audit": len(audit_rows),
        },
    }


async def contributions_csv(
    session: AsyncSession,
    request: Any,
    ctx,
    *,
    node_id: str | None = None,
    period: str | None = None,
) -> bytes:
    """贡献明细 CSV：当前筛选下的全部行（上限 5000），供线下结算复核。"""
    from app.modules.ops import service as ops_service

    items, _total = await ops_service.list_contributions(
        session, request, ctx, node_id=node_id, period=period, page=1, page_size=5000
    )
    return _csv(
        [
            "周期",
            "节点",
            "数据集",
            "复用次数",
            "引用次数",
            "下载次数",
            "模型增益",
            "质量等级",
            "质量系数",
            "贡献分",
            "计算时间",
        ],
        [
            [
                it.get("period"),
                it.get("node_id"),
                it.get("dataset_id"),
                it.get("reuse_cnt"),
                it.get("cite_cnt"),
                it.get("download_cnt"),
                it.get("model_gain"),
                it.get("quality_grade"),
                it.get("quality_factor"),
                it.get("score"),
                it.get("computed_at"),
            ]
            for it in items
        ],
    )


async def disputes_csv(
    session: AsyncSession,
    request: Any,
    ctx,
    *,
    status: str | None = None,
    node_id: str | None = None,
    requested_action: str | None = None,
    keyword: str | None = None,
) -> bytes:
    """申诉清单 CSV：当前筛选下的全部申诉（上限 5000），供仲裁与合规复核。"""
    from app.modules.ops import service as ops_service

    items, _total = await ops_service.list_disputes(
        session,
        request,
        ctx,
        status=status,
        node_id=node_id,
        requested_action=requested_action,
        keyword=keyword,
        page=1,
        page_size=5000,
    )
    return _csv(
        [
            "申诉号",
            "报告",
            "数据集",
            "节点",
            "申诉范围",
            "指标",
            "申请人",
            "请求动作",
            "状态",
            "申诉理由",
            "证据数",
            "提交时间",
            "SLA 截止",
            "仲裁结论",
            "仲裁人",
            "仲裁时间",
        ],
        [
            [
                it.get("dispute_id"),
                it.get("report_id"),
                it.get("dataset_id"),
                it.get("node_id"),
                "整体报告" if it.get("scope") == "report" else "单个指标",
                it.get("indicator_id"),
                it.get("applicant_id"),
                it.get("requested_action"),
                it.get("status"),
                it.get("reason"),
                len(it.get("evidence_uris") or []),
                it.get("created_at"),
                it.get("sla_due_at"),
                (it.get("arbitration_result") or {}).get("note")
                if isinstance(it.get("arbitration_result"), dict)
                else it.get("arbitration_result"),
                it.get("arbitrator_id"),
                it.get("arbitrated_at"),
            ]
            for it in items
        ],
    )


async def nodes_csv(session: AsyncSession, *, status: str | None = None, keyword: str | None = None) -> bytes:
    """节点接入清单 CSV：当前筛选下的全部节点（上限 5000），含数据集与报告计数。"""
    from app.modules.ops import service as ops_service

    items, _total = await ops_service.list_nodes_enriched(
        session, page=1, page_size=5000, status=status, keyword=keyword
    )
    return _csv(
        [
            "节点标识",
            "名称",
            "类型",
            "状态",
            "领域",
            "数据集数",
            "生效报告数",
            "等级分布",
            "联系人",
            "联系邮箱",
            "代理地址",
            "令牌指纹",
            "租户",
            "数据域",
            "隔离规则",
            "复核时间",
            "注册时间",
            "最近活跃",
        ],
        [
            [
                it.get("node_id"),
                it.get("name"),
                it.get("kind"),
                it.get("status"),
                "/".join(it.get("domains") or []),
                it.get("dataset_count"),
                it.get("published_report_count"),
                "; ".join(f"{g}:{n}" for g, n in (it.get("grade_distribution") or {}).items()),
                it.get("contact_name"),
                it.get("contact_email"),
                it.get("agent_base_url"),
                it.get("token_fingerprint"),
                it.get("tenant_id"),
                "/".join(it.get("data_domain_refs") or []),
                it.get("isolation_rules"),
                it.get("access_reviewed_at"),
                it.get("registered_at"),
                it.get("last_active_at"),
            ]
            for it in items
        ],
    )
