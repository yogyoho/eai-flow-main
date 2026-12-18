"""P-28 报告留痕服务：特征贡献与 LLM 段落锚点，均只追加。

人工修改写新 version_no，保留原文；发布前存在无锚点段落则阻断。
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common import audit
from app.models.eval import MevReportFeatureAttr, MevReportLlmSection
from app.modules.engine.service import _get_scoped_report

SYSTEM_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


def _now() -> datetime:
    return datetime.now(UTC)


def _user_uuid(raw: Any) -> uuid.UUID:
    try:
        return uuid.UUID(str(raw))
    except (TypeError, ValueError, AttributeError):
        return SYSTEM_USER_ID


def _feature_dto(row: MevReportFeatureAttr) -> dict[str, Any]:
    return {
        "id": int(row.id),
        "feature": row.feature,
        "indicator_id": row.indicator_id,
        "contribution": float(row.contribution) if row.contribution is not None else None,
        "direction": row.direction,
        "method": row.method,
        "rank": row.rank,
        "note": row.note,
        "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else row.created_at,
    }


def _section_dto(row: MevReportLlmSection) -> dict[str, Any]:
    return {
        "id": int(row.id),
        "section_no": int(row.section_no),
        "version_no": int(row.version_no),
        "title": row.title,
        "text": row.text,
        "anchors": row.anchors or [],
        "has_anchor": bool(row.has_anchor),
        "edit_note": row.edit_note,
        "edited_by": str(row.edited_by) if row.edited_by else None,
        "created_at": row.created_at.isoformat() if isinstance(row.created_at, datetime) else row.created_at,
    }


async def _latest_sections(session: AsyncSession, report_id: str) -> list[MevReportLlmSection]:
    rows = (
        (
            await session.execute(
                select(MevReportLlmSection)
                .where(MevReportLlmSection.report_id == report_id)
                .order_by(MevReportLlmSection.section_no.asc(), MevReportLlmSection.version_no.desc())
            )
        )
        .scalars()
        .all()
    )
    latest: dict[int, MevReportLlmSection] = {}
    for row in rows:
        latest.setdefault(int(row.section_no), row)
    return [latest[key] for key in sorted(latest)]


async def get_provenance(ctx: RequestContext, request: Any, session: AsyncSession, report_id: str) -> dict[str, Any]:
    report = await _get_scoped_report(ctx, request, session, report_id)
    features = (
        (
            await session.execute(
                select(MevReportFeatureAttr)
                .where(MevReportFeatureAttr.report_id == report_id)
                .order_by(MevReportFeatureAttr.rank.asc().nulls_last(), MevReportFeatureAttr.id.asc())
            )
        )
        .scalars()
        .all()
    )
    sections = await _latest_sections(session, report_id)
    total_versions = int(
        (
            await session.execute(
                select(func.count()).select_from(MevReportLlmSection).where(MevReportLlmSection.report_id == report_id)
            )
        ).scalar_one()
    )
    no_anchor = [row.section_no for row in sections if not row.has_anchor]
    return {
        "report_id": report_id,
        "dataset_id": report.dataset_id,
        "report_status": report.status,
        "llm_report_uri": report.llm_report_uri,
        "explanation_confirmed_by": str(report.explanation_confirmed_by) if report.explanation_confirmed_by else None,
        "clause_refs": report.clause_refs or [],
        "report_feature_contribution": report.feature_contribution or {},
        "features": [_feature_dto(row) for row in features],
        "sections": [_section_dto(row) for row in sections],
        "no_anchor_sections": no_anchor,
        "edited_sections": sum(1 for row in sections if int(row.version_no) > 1),
        "section_versions": total_versions,
        "anchor_coverage": round((len(sections) - len(no_anchor)) / len(sections), 4) if sections else None,
    }


async def add_features(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    report_id: str,
    body: Any,
) -> dict[str, Any]:
    await _get_scoped_report(ctx, request, session, report_id)
    existing = {
        (row.feature, row.method)
        for row in (
            await session.execute(select(MevReportFeatureAttr).where(MevReportFeatureAttr.report_id == report_id))
        )
        .scalars()
        .all()
    }
    inserted = 0
    skipped = 0
    for item in body.items:
        key = (item.feature.strip(), item.method)
        if key in existing:
            skipped += 1
            continue
        session.add(
            MevReportFeatureAttr(
                report_id=report_id,
                feature=key[0],
                indicator_id=item.indicator_id,
                contribution=item.contribution,
                direction=item.direction,
                method=item.method,
                rank=item.rank,
                note=item.note,
                created_at=_now(),
            )
        )
        existing.add(key)
        inserted += 1
    await audit.record(
        session,
        action="report.feature_attr",
        target_type="eval_report",
        target_id=report_id,
        detail={"inserted": inserted, "skipped": skipped},
    )
    await session.commit()
    return {"inserted": inserted, "skipped": skipped}


async def add_sections(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    report_id: str,
    body: Any,
) -> dict[str, Any]:
    await _get_scoped_report(ctx, request, session, report_id)
    inserted = 0
    for item in body.items:
        max_version = int(
            (
                await session.execute(
                    select(func.max(MevReportLlmSection.version_no)).where(
                        MevReportLlmSection.report_id == report_id,
                        MevReportLlmSection.section_no == item.section_no,
                    )
                )
            ).scalar_one()
            or 0
        )
        anchors = [anchor.model_dump() for anchor in item.anchors]
        session.add(
            MevReportLlmSection(
                report_id=report_id,
                section_no=item.section_no,
                version_no=max_version + 1,
                title=item.title,
                text=item.text,
                anchors=anchors,
                has_anchor=bool(anchors),
                edited_by=_user_uuid(ctx.user_id),
                created_at=_now(),
            )
        )
        inserted += 1
    await audit.record(
        session,
        action="report.llm_section",
        target_type="eval_report",
        target_id=report_id,
        detail={"inserted": inserted},
    )
    await session.commit()
    return {"inserted": inserted}


async def edit_section(
    ctx: RequestContext,
    request: Any,
    session: AsyncSession,
    report_id: str,
    section_no: int,
    body: Any,
) -> dict[str, Any]:
    await _get_scoped_report(ctx, request, session, report_id)
    max_version = int(
        (
            await session.execute(
                select(func.max(MevReportLlmSection.version_no)).where(
                    MevReportLlmSection.report_id == report_id,
                    MevReportLlmSection.section_no == section_no,
                )
            )
        ).scalar_one()
        or 0
    )
    anchors = [anchor.model_dump() for anchor in body.anchors]
    row = MevReportLlmSection(
        report_id=report_id,
        section_no=section_no,
        version_no=max_version + 1,
        title=body.title,
        text=body.text,
        anchors=anchors,
        has_anchor=bool(anchors),
        edited_by=_user_uuid(ctx.user_id),
        edit_note=body.edit_note.strip(),
        created_at=_now(),
    )
    session.add(row)
    await audit.record(
        session,
        action="report.llm_section.edit",
        target_type="eval_report",
        target_id=report_id,
        detail={"section_no": section_no, "version_no": row.version_no, "note": row.edit_note},
    )
    await session.flush()
    data = _section_dto(row)
    await session.commit()
    return data


async def export_csv(ctx: RequestContext, request: Any, session: AsyncSession, report_id: str) -> str:
    data = await get_provenance(ctx, request, session, report_id)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["类型", "名称/段落", "指标/版本", "贡献或正文", "方向/锚点", "方法/备注", "时间"])
    for item in data["features"]:
        writer.writerow(
            [
                "特征贡献",
                item["feature"],
                item["indicator_id"] or "",
                item["contribution"] if item["contribution"] is not None else "",
                item["direction"],
                item["method"],
                item["created_at"] or "",
            ]
        )
    for item in data["sections"]:
        writer.writerow(
            [
                "LLM 段落",
                f"§{item['section_no']} {item['title'] or ''}".strip(),
                f"v{item['version_no']}",
                item["text"],
                ";".join(f"{anchor['type']}:{anchor['ref']}" for anchor in item["anchors"]) or "无锚点",
                item["edit_note"] or "",
                item["created_at"] or "",
            ]
        )
    return "\ufeff" + buffer.getvalue()
