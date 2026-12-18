"""P-07/P-08/P-10/P-12/P-13/P-14 路由（前缀 /api/v1/aiops）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.aiops import service
from app.modules.aiops.schemas import (
    AnomalyCreateIn,
    AnomalyReviewIn,
    ConsistencyCreateIn,
    CorpusBatchIn,
    RobustnessCreateIn,
    SplitFreezeIn,
    SplitGenerateIn,
    SplitMoveIn,
    TrainingArtifactIn,
    TrainingJobIn,
)

router = APIRouter(prefix="/api/v1/aiops", tags=["AI 鉴定运营"])


# ── P-07 样本库 ──────────────────────────────────────────────────────────────


@router.get("/corpus/summary")
async def corpus_summary(
    corpus_id: str = "corpus-sem-2026Q4",
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.corpus_summary(session, corpus_id))


@router.get("/corpus/samples")
async def list_corpus_samples(
    corpus_id: str = "corpus-sem-2026Q4",
    page: int = Query(1, ge=1),
    page_size: int = Query(15, ge=1, le=100),
    modality: str | None = None,
    category: str | None = None,
    license: str | None = None,
    batch: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_corpus_samples(
        session,
        corpus_id=corpus_id,
        page=page,
        page_size=page_size,
        modality=modality,
        category=category,
        license_=license,
        batch=batch,
        status=status,
        keyword=keyword,
    )
    return paged(items, total, page, page_size)


@router.post("/corpus/samples")
async def create_corpus_samples(
    body: CorpusBatchIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:assay")),
):
    return created(await service.create_corpus_samples(session, ctx, body))


# ── P-08 划分 ────────────────────────────────────────────────────────────────


@router.get("/splits")
async def list_splits(
    corpus_id: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_splits(session, corpus_id=corpus_id, page=page, page_size=page_size)
    return paged(items, total, page, page_size)


@router.post("/splits/generate")
async def generate_split(
    body: SplitGenerateIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:assay")),
):
    return created(await service.generate_split(session, ctx, body))


@router.get("/splits/{split_id}")
async def get_split(
    split_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_split(session, split_id))


@router.post("/splits/{split_id}/check")
async def check_split(
    split_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:assay")),
):
    return ok(await service.check_split(session, split_id))


@router.post("/splits/{split_id}/freeze")
async def freeze_split(
    split_id: str,
    body: SplitFreezeIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:assay")),
):
    return ok(await service.freeze_split(session, split_id, body.proof_no))


@router.post("/splits/{split_id}/groups/{group_key}/move")
async def move_split_group(
    split_id: str,
    group_key: str,
    body: SplitMoveIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:assay")),
):
    return ok(await service.move_split_group(session, ctx, split_id, group_key, body.target, body.proof_no))


# ── P-10 异常区域 ────────────────────────────────────────────────────────────


@router.get("/anomalies/samples")
async def list_anomaly_samples(
    assay_id: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_anomaly_samples(session, assay_id=assay_id, page=page, page_size=page_size)
    return paged(items, total, page, page_size)


@router.get("/anomalies/samples/{sample_key}")
async def get_anomaly_sample(
    sample_key: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_anomaly_sample(session, sample_key))


@router.post("/anomalies")
async def create_anomaly_regions(
    body: AnomalyCreateIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:assay")),
):
    return created(await service.create_anomaly_regions(session, ctx, body))


@router.post("/anomalies/samples/{sample_key}/review")
async def review_anomaly_sample(
    sample_key: str,
    body: AnomalyReviewIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:review")),
):
    return ok(await service.review_anomaly_sample(session, ctx, sample_key, body))


# ── P-12 一致性核验 ─────────────────────────────────────────────────────────


@router.get("/consistency")
async def list_consistency_checks(
    dataset_id: str | None = None,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_consistency_checks(
        session, dataset_id=dataset_id, status=status, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.post("/consistency")
async def create_consistency_check(
    body: ConsistencyCreateIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:assay")),
):
    return created(await service.create_consistency_check(session, ctx, body))


@router.get("/consistency/{check_id}")
async def get_consistency_check(
    check_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_consistency_check(session, check_id))


@router.post("/consistency/{check_id}/confirm")
async def confirm_consistency_check(
    check_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:review")),
):
    return ok(await service.confirm_consistency_check(session, ctx, check_id))


# ── P-13 训练任务 ───────────────────────────────────────────────────────────


@router.get("/training-jobs")
async def list_training_jobs(
    job_type: str | None = None,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_training_jobs(
        session, job_type=job_type, status=status, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.get("/training-jobs/summary")
async def training_summary(
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.training_summary(session))


@router.post("/training-jobs")
async def create_training_job(
    body: TrainingJobIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
):
    return created(await service.create_training_job(session, ctx, body))


@router.post("/training-jobs/{job_id}/retry")
async def retry_training_job(
    job_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
):
    return created(await service.retry_training_job(session, ctx, job_id))


@router.post("/training-jobs/{job_id}/cancel")
async def cancel_training_job(
    job_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
):
    return ok(await service.cancel_training_job(session, ctx, job_id))


@router.post("/training-jobs/{job_id}/artifact")
async def register_training_artifact(
    job_id: str,
    body: TrainingArtifactIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
):
    return ok(await service.register_training_artifact(session, ctx, job_id, body))


# ── P-14 鲁棒性报告 ─────────────────────────────────────────────────────────


@router.get("/robustness")
async def list_robustness_reports(
    model_ref: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_robustness_reports(session, model_ref=model_ref, page=page, page_size=page_size)
    return paged(items, total, page, page_size)


@router.post("/robustness")
async def create_robustness_report(
    body: RobustnessCreateIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:assay")),
):
    return created(await service.create_robustness_report(session, ctx, body))


@router.get("/robustness/{report_id}")
async def get_robustness_report(
    report_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_robustness_report(session, report_id))


@router.post("/robustness/{report_id}/confirm")
async def confirm_robustness_report(
    report_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:review")),
):
    return ok(await service.confirm_robustness_report(session, ctx, report_id))
