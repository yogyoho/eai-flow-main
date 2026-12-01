"""可靠性校核的聚合与导出端点（原型 rel-checks / rel-check-detail）。

列表主体与执行逻辑在 ``service``；本文件补统计条、按规则聚合、参考值比对、
重新校核与 CSV/JSON 导出，均只读或复用既有 create_check。
"""

from __future__ import annotations

import csv
import io
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.models.rel import MevReferenceValue, MevRelCheck, MevRelViolation
from app.modules.rel import service
from app.modules.rel.schemas import RelCheckCreate


def _csv(header: list[str], rows: list[list[object]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    for row in rows:
        writer.writerow(row)
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


async def checks_summary(session: AsyncSession, request, ctx: RequestContext) -> dict[str, int]:
    node_filter = await service.dataset_node_filter(session, request, ctx)
    if node_filter == []:
        return {"all": 0, "pending": 0, "running": 0, "succeeded": 0, "failed": 0, "not_evaluable": 0}
    stmt = select(MevRelCheck.status, func.count()).select_from(MevRelCheck)
    if node_filter is not None:
        stmt = stmt.where(
            MevRelCheck.dataset_id.in_(
                select(service.MevDataset.dataset_id).where(service.MevDataset.node_id.in_(node_filter))
            )
        )
    stmt = stmt.group_by(MevRelCheck.status)
    counts = {status: int(n) for status, n in (await session.execute(stmt)).all()}
    return {"all": sum(counts.values()), **counts}


def checks_csv(items: list[dict]) -> bytes:
    return _csv(
        ["校核号", "数据集", "规则包", "状态", "总记录", "已校核", "错误数", "警告数", "REL 得分", "创建时间"],
        [
            [
                it.get("check_id"),
                it.get("dataset_id"),
                f"{it.get('rule_set_id')}@{it.get('rule_set_version')}",
                it.get("status"),
                it.get("total_records"),
                it.get("checked_records"),
                it.get("violation_count_error"),
                it.get("violation_count_warn"),
                it.get("score"),
                it.get("created_at"),
            ]
            for it in items
        ],
    )


async def check_analysis(session: AsyncSession, check_id: str) -> dict:
    """详情页聚合：统计条、按规则聚合、参考值比对（观测 vs 期望）。"""
    check = (await session.execute(select(MevRelCheck).where(MevRelCheck.check_id == check_id))).scalar_one_or_none()
    if check is None:
        from app.common.errors import MODULE_REL, not_found

        raise not_found(MODULE_REL, "可靠性校核")
    violations = (
        (await session.execute(select(MevRelViolation).where(MevRelViolation.check_id == check_id))).scalars().all()
    )
    by_rule = Counter((v.rule_id, v.severity) for v in violations)
    rule_rows = [
        {"rule_id": rule_id, "severity": severity, "count": count}
        for (rule_id, severity), count in sorted(by_rule.items(), key=lambda kv: -kv[1])
    ]
    reference_rows = [
        {
            "rule_id": v.rule_id,
            "field_path": v.field_path,
            "record_fingerprint": v.record_fingerprint,
            "observed": v.observed,
            "expected": v.expected,
            "message": v.message,
            "severity": v.severity,
        }
        for v in violations
        if "reference" in (v.rule_id or "") or v.expected is not None
    ]
    elapsed = None
    if check.finished_at is not None and check.created_at is not None:
        elapsed = round((check.finished_at - check.created_at).total_seconds(), 3)
    return {
        "check": service._check_dict(check),
        "summary": {
            "error_count": int(check.violation_count_error or 0),
            "warn_count": int(check.violation_count_warn or 0),
            "total_records": int(check.total_records or 0),
            "checked_records": int(check.checked_records or 0),
            "elapsed_seconds": elapsed,
            "rel_score": service._check_dict(check).get("score"),
        },
        "by_rule": rule_rows,
        "reference_comparison": reference_rows,
    }


async def rerun_check(session: AsyncSession, ctx: RequestContext, check_id: str) -> dict:
    """按原数据集/规则包重新校核（新建一条，历史只追加）。"""
    check = (await session.execute(select(MevRelCheck).where(MevRelCheck.check_id == check_id))).scalar_one_or_none()
    if check is None:
        from app.common.errors import MODULE_REL, not_found

        raise not_found(MODULE_REL, "可靠性校核")
    body = RelCheckCreate(
        dataset_id=check.dataset_id,
        checks=list(check.checks or []),
        rule_set_id=check.rule_set_id,
        rule_set_version=check.rule_set_version,
        eval_task_id=check.eval_task_id,
    )
    return await service.create_check(session, ctx=ctx, body=body, idem=None)


def violations_csv(items: list[dict]) -> bytes:
    return _csv(
        ["违规号", "规则", "严重度", "字段", "记录指纹", "观测值", "期望值", "说明", "发生时间"],
        [
            [
                it.get("violation_id"),
                it.get("rule_id"),
                it.get("severity"),
                it.get("field_path"),
                it.get("record_fingerprint"),
                it.get("observed"),
                it.get("expected"),
                it.get("message"),
                it.get("occurred_at"),
            ]
            for it in items
        ],
    )


SOURCE_TYPE_LABELS = {
    "standard": "标准",
    "handbook": "手册",
    "cert_ref_material": "标准物质",
    "literature": "文献",
}


async def reference_values_stats(session: AsyncSession) -> dict:
    """参考值库统计条：总数、按来源类型分布与最近更新时间（原型列表卡副标题）。"""
    rows = (
        await session.execute(
            select(MevReferenceValue.source_type, func.count())
            .select_from(MevReferenceValue)
            .group_by(MevReferenceValue.source_type)
        )
    ).all()
    by_source = {str(source): int(count) for source, count in rows}
    latest = (await session.execute(select(func.max(MevReferenceValue.created_at)))).scalar()
    return {
        "all": sum(by_source.values()),
        "by_source": by_source,
        "source_labels": SOURCE_TYPE_LABELS,
        "updated_at": latest.isoformat() if latest is not None else None,
    }


def reference_values_csv(items: list[dict]) -> bytes:
    return _csv(
        [
            "领域",
            "材料体系",
            "性能指标",
            "参考值",
            "不确定度",
            "单位",
            "试验条件",
            "来源类型",
            "来源",
            "模板字段",
            "有效期起",
            "有效期止",
        ],
        [
            [
                it.get("domain"),
                it.get("material_system"),
                it.get("property"),
                it.get("value"),
                it.get("uncertainty"),
                it.get("unit"),
                it.get("conditions"),
                SOURCE_TYPE_LABELS.get(str(it.get("source_type")), it.get("source_type")),
                it.get("source_ref"),
                it.get("template_field"),
                it.get("valid_from"),
                it.get("valid_to"),
            ]
            for it in items
        ],
    )


async def batch_import_reference_values(session: AsyncSession, *, ctx: RequestContext, body) -> dict:
    """批量导入：逐行复用单条入库（含重复判定与审计），失败行汇总回传。"""
    from app.common.errors import BizError

    created_rows: list[dict] = []
    rejected: list[dict] = []
    for index, item in enumerate(body.items, start=1):
        try:
            created_rows.append(await service.create_reference_value(session, ctx=ctx, body=item))
        except BizError as exc:
            rejected.append(
                {
                    "row": index,
                    "material_system": item.material_system,
                    "property": item.property,
                    "source_ref": item.source_ref,
                    "code": exc.code,
                    "message": exc.message,
                }
            )
    return {"created": len(created_rows), "rejected": rejected, "items": created_rows}
