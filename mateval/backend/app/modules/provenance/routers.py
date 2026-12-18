"""P-28 报告留痕路由（前缀 /api/v1/eval/reports）。

权限：读 require_read；登记特征/段落/人工修改 mateval:config。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common.responses import created, ok
from app.db.engine import get_db
from app.modules.provenance import service
from app.modules.provenance.schemas import (
    FeatureBatchIn,
    LlmSectionBatchIn,
    SectionEditIn,
)

router = APIRouter(prefix="/api/v1/eval/reports", tags=["报告留痕"])


@router.get("/{report_id}/provenance")
async def get_provenance(
    report_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_provenance(ctx, request, session, report_id))


@router.get("/{report_id}/provenance/export")
async def export_provenance(
    report_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    content = await service.export_csv(ctx, request, session, report_id)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="report-provenance.csv"'},
    )


@router.post("/{report_id}/feature-attrs")
async def add_features(
    report_id: str,
    request: Request,
    body: FeatureBatchIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    data = await service.add_features(ctx, request, session, report_id, body)
    return created(data, f"特征贡献已登记：新增 {data['inserted']}，跳过 {data['skipped']}")


@router.post("/{report_id}/llm-sections")
async def add_sections(
    report_id: str,
    request: Request,
    body: LlmSectionBatchIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    data = await service.add_sections(ctx, request, session, report_id, body)
    return created(data, f"LLM 段落已登记 {data['inserted']} 段")


@router.post("/{report_id}/llm-sections/{section_no}/edit")
async def edit_section(
    report_id: str,
    section_no: int,
    request: Request,
    body: SectionEditIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    data = await service.edit_section(ctx, request, session, report_id, section_no, body)
    return ok(data, "已保存新版本，原版本保留")
