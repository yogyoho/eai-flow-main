"""鉴定模块路由（前缀 /api/v1/gen；路由总表 §9.3）。

权限：创建鉴定 mateval:assay；人工复核 mateval:review；label-check 与读接口 require_read。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.gen import extras, service
from app.modules.gen.schemas import AssayCreate, AssayReview, LabelCheckRequest

router = APIRouter(prefix="/api/v1/gen", tags=["鉴定"])


@router.post("/assays")
async def create_assay(
    body: AssayCreate,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:assay")),
):
    return created(await service.create_assay(session, ctx=ctx, body=body))


@router.get("/assays")
async def list_assays(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    dataset_id: str | None = None,
    status: str | None = None,
    modality: str | None = None,
    verdict: str | None = None,
    review_status: str | None = None,
    keyword: str | None = None,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_assays(
        session,
        request=request,
        ctx=ctx,
        page=page,
        page_size=page_size,
        dataset_id=dataset_id,
        status=status,
        modality=modality,
        verdict=verdict,
        review_status=review_status,
        keyword=keyword,
    )
    return paged(items, total, page, page_size)


@router.get("/assays/summary")
async def assay_summary(
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    """鉴定页签计数（全部/待复核/冲突待裁定/已完成）。"""
    return ok(await service.assay_summary(session, request=request, ctx=ctx))


@router.get("/assays/{assay_id}")
async def get_assay(
    assay_id: str,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_assay(session, request=request, ctx=ctx, assay_id=assay_id))


@router.get("/assays/{assay_id}/analysis")
async def assay_analysis(
    assay_id: str,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    """误判率页签：复核集混淆矩阵、误判/漏判率与基准集公开指标。"""
    return ok(await extras.assay_analysis(session, request=request, ctx=ctx, assay_id=assay_id))


@router.get("/assays/{assay_id}/samples")
async def list_samples(
    assay_id: str,
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_samples(
        session, request=request, ctx=ctx, assay_id=assay_id, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.post("/assays/{assay_id}/review")
async def review_assay(
    assay_id: str,
    body: AssayReview,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:review")),
):
    return ok(await service.review_assay(session, ctx=ctx, request=request, assay_id=assay_id, body=body))


@router.post("/label-checks")
async def run_label_check(
    body: LabelCheckRequest,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.run_label_check(session, body=body))


@router.get("/detectors")
async def list_detectors(
    ctx: RequestContext = Depends(require_read),
):
    """检测器清单：状态按运行时能力动态标注（LLM 直连未配置的文本探针标不可用）。"""
    return ok(service.detector_registry())


@router.get("/detector-metrics")
async def list_detector_metrics(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    modality: str | None = None,
    detector_profile_id: str | None = None,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_detector_metrics(
        session, page=page, page_size=page_size, modality=modality, detector_profile_id=detector_profile_id
    )
    return paged(items, total, page, page_size)
