"""评价引擎路由（前缀 /api/v1/eval；详细设计 §9.3 评价行）。

权限：创建/取消/复算 mateval:evaluate；报告查看 mateval:read；发布 mateval:publish；
解释确认 mateval:review；抽检 mateval:ops。路由保持薄：参数收发 + 服务层调用。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common import idempotency
from app.common.idempotency import request_hash
from app.common.responses import accepted, created, ok, paged
from app.db.engine import get_db
from app.modules.engine import service
from app.modules.engine.schemas import (
    EvalTaskCreate,
    RecomputeCreate,
    RecordResultBatchIn,
    ReportVerdictsIn,
    SampleRecomputeCreate,
    TaskBatchCreate,
)

router = APIRouter(prefix="/api/v1/eval", tags=["eval"])


def _idem(request: Request, body: Any, scope: str) -> tuple[str, str] | None:
    key = request.headers.get("idempotency-key")
    if not key:
        return None
    payload = body if isinstance(body, (dict, list)) else body.model_dump(mode="json")
    return f"{scope}:{key}", request_hash(payload)


async def _idem_hit(session: AsyncSession, idem: tuple[str, str] | None):
    if idem is None:
        return None
    return await idempotency.check(session, idem[0], idem[1])


@router.post("/tasks")
async def create_task(
    payload: EvalTaskCreate,
    request: Request,
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    session: AsyncSession = Depends(get_db),
):
    """发起评价任务（支持 Idempotency-Key 头或 body.idempotency_key）。"""
    idem_key = payload.idempotency_key or request.headers.get("idempotency-key")
    data = await service.create_task(ctx, request, session, payload, idem_key)
    return accepted(
        data["task_id"],
        data.get("status", "pending"),
        data.get("status_url", f"/api/v1/eval/tasks/{data['task_id']}"),
        extra={"driver": data.get("driver")},
    )


@router.post("/tasks/batch")
async def batch_create_tasks(
    payload: TaskBatchCreate,
    request: Request,
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    session: AsyncSession = Depends(get_db),
):
    """批量发起评价（数据集列表多选）：逐条成功/失败，不回滚已创建任务。"""
    return ok(await service.batch_create_tasks(ctx, request, session, payload))


@router.get("/tasks")
async def list_tasks(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    status: str | None = None,
    dataset_id: str | None = None,
    trigger_type: str | None = None,
    keyword: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_tasks(
        ctx,
        request,
        session,
        page=page,
        page_size=page_size,
        status=status,
        dataset_id=dataset_id,
        trigger_type=trigger_type,
        keyword=keyword,
        created_from=created_from,
        created_to=created_to,
    )
    return paged(items, total, page, page_size)


@router.get("/tasks/stats")
async def task_stats(
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """任务统计条（全量口径）：进行中/待复核/已挂起/今日成功/今日失败。"""
    return ok(await service.task_stats(ctx, request, session))


@router.get("/tasks/export")
async def export_tasks(
    request: Request,
    status: str | None = None,
    dataset_id: str | None = None,
    trigger_type: str | None = None,
    keyword: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """导出当前筛选条件下的任务清单（CSV，最多 5000 行）。"""
    items, _ = await service.list_tasks(
        ctx,
        request,
        session,
        page=1,
        page_size=5000,
        status=status,
        dataset_id=dataset_id,
        trigger_type=trigger_type,
        keyword=keyword,
        created_from=created_from,
        created_to=created_to,
    )
    content = service.export_tasks_csv(items)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="eval-tasks.csv"'},
    )


@router.get("/tasks/{task_id}")
async def get_task(
    task_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_task(ctx, request, session, task_id))


@router.get("/tasks/{task_id}/stages")
async def get_task_stages(
    task_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    detail = await service.get_task(ctx, request, session, task_id)
    return ok({"task_id": task_id, "stages": detail["stages"]})


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.cancel_task(ctx, session, task_id))


@router.get("/tasks/{task_id}/logs")
async def task_logs(
    task_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """脱敏任务日志（阶段流转合成）与 Temporal 工作流 ID。"""
    return ok(await service.task_logs(ctx, request, session, task_id))


@router.get("/tasks/{task_id}/operators")
async def task_operators(
    task_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """算子执行表：算子@版本、资源类别、耗时、状态与输出指标数。"""
    return ok(await service.task_operators(ctx, request, session, task_id))


@router.post("/tasks/{task_id}/retry")
async def retry_task(
    task_id: str,
    request: Request,
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    session: AsyncSession = Depends(get_db),
):
    """失败/超时/已取消任务按原数据集重试。"""
    data = await service.retry_task(ctx, request, session, task_id)
    return accepted(
        data["task_id"],
        data.get("status", "pending"),
        data.get("status_url", f"/api/v1/eval/tasks/{data['task_id']}"),
        extra={"driver": data.get("driver")},
    )


@router.get("/tasks/{task_id}/results")
async def list_results(
    task_id: str,
    request: Request,
    page: int = 1,
    page_size: int = 20,
    dim: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_results(ctx, request, session, task_id, page=page, page_size=page_size, dim=dim)
    return paged(items, total, page, page_size)


@router.post("/tasks/{task_id}/records")
async def ingest_record_results(
    task_id: str,
    payload: RecordResultBatchIn,
    request: Request,
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    session: AsyncSession = Depends(get_db),
):
    """P-17 写入记录级结果；A/B 口径字段由服务端派生。"""
    idem = _idem(request, payload, "eval:records")
    hit = await _idem_hit(session, idem)
    if hit is not None:
        return created(hit["data"])
    return created(await service.ingest_record_results(ctx, request, session, task_id, payload, idem))


@router.get("/tasks/{task_id}/records")
async def list_record_results(
    task_id: str,
    request: Request,
    indicator_id: str,
    exception_type: str | None = None,
    record_key: str | None = None,
    rule_id: str | None = None,
    page: int = 1,
    page_size: int = 50,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(
        await service.list_record_results(
            ctx,
            request,
            session,
            task_id,
            indicator_id=indicator_id,
            exception_type=exception_type,
            record_key=record_key,
            rule_id=rule_id,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/tasks/{task_id}/records/{record_key}")
async def get_record_result(
    task_id: str,
    record_key: str,
    request: Request,
    indicator_id: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_record_result(ctx, request, session, task_id, indicator_id, record_key))


@router.get("/reports")
async def list_reports(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    grade: str | None = None,
    dataset_id: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    node_id: str | None = None,
    gate: str | None = None,
    published_from: datetime | None = None,
    published_to: datetime | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_reports(
        ctx,
        request,
        session,
        page=page,
        page_size=page_size,
        grade=grade,
        dataset_id=dataset_id,
        status=status,
        keyword=keyword,
        node_id=node_id,
        gate=gate,
        published_from=published_from,
        published_to=published_to,
    )
    return paged(items, total, page, page_size)


@router.get("/reports/stats")
async def report_stats(
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """报告统计条（全量口径）：生效/复核中/草稿/近 30 天门控命中/平均置信度。"""
    return ok(await service.report_stats(ctx, request, session))


@router.get("/reports/export")
async def export_reports(
    request: Request,
    grade: str | None = None,
    dataset_id: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    node_id: str | None = None,
    gate: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """导出当前筛选下的报告清单（CSV，最多 5000 行）。"""
    items, _total = await service.list_reports(
        ctx,
        request,
        session,
        page=1,
        page_size=5000,
        grade=grade,
        dataset_id=dataset_id,
        status=status,
        keyword=keyword,
        node_id=node_id,
        gate=gate,
    )
    return Response(
        content=service.export_reports_csv(items),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="eval-reports.csv"'},
    )


@router.get("/reports/{report_id}")
async def get_report(
    report_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_report(ctx, request, session, report_id))


@router.post("/reports/{report_id}/verdicts")
async def update_report_verdicts(
    report_id: str,
    payload: ReportVerdictsIn,
    request: Request,
    ctx: RequestContext = Depends(require("mateval:review")),
    session: AsyncSession = Depends(get_db),
):
    """PATCH P0：写报告双层判定与条款/特征贡献字段（未发布报告；完整性不通过强制真实性 na）。"""
    return ok(await service.update_report_verdicts(ctx, request, session, report_id, payload))


@router.get("/reports/{report_id}/file")
async def get_report_file(
    report_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """证据包 JSON 下载（attachment）。"""
    content, filename = await service.report_file(ctx, request, session, report_id)
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/reports/{report_id}/print")
async def report_print(
    report_id: str,
    request: Request,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """报告打印视图（HTML）：浏览器打印到 PDF 即“导出 PDF”。"""
    content, _filename = await service.report_print_html(ctx, request, session, report_id)
    return Response(content=content, media_type="text/html; charset=utf-8")


@router.post("/reports/{report_id}/publish")
async def publish_report(
    report_id: str,
    ctx: RequestContext = Depends(require("mateval:publish")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.publish_report(ctx, session, report_id))


@router.post("/reports/{report_id}/recompute")
async def recompute_report(
    report_id: str,
    payload: RecomputeCreate,
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    session: AsyncSession = Depends(get_db),
):
    data = await service.recompute(ctx, session, report_id, payload)
    return accepted(
        data["task_id"],
        data.get("status", "pending"),
        data.get("status_url", f"/api/v1/eval/tasks/{data['task_id']}"),
        extra={"carried_from_task_id": data.get("carried_from_task_id"), "driver": data.get("driver")},
    )


@router.post("/reports/{report_id}/explain")
async def explain_report(
    report_id: str,
    request: Request,
    with_citations: bool = Query(False),
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """生成/刷新报告解释（二期 §6.2）：可选 RAGFlow 引用与 LLM 通道标注。"""
    return ok(await service.explain_report(ctx, request, session, report_id, with_citations=with_citations))


@router.post("/reports/{report_id}/explanation/confirm")
async def confirm_explanation(
    report_id: str,
    ctx: RequestContext = Depends(require("mateval:review")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.confirm_explanation(ctx, session, report_id))


@router.post("/recompute/sample")
async def sample_recompute(
    payload: SampleRecomputeCreate,
    ctx: RequestContext = Depends(require("mateval:ops")),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.sample_recompute(ctx, session, payload.ratio))


@router.get("/operators/registry")
async def operator_registry(ctx: RequestContext = Depends(require_read)):
    """内置算子注册表自检（一期读库算子清单）。"""
    from app.modules.engine import operators

    return ok({"operator_version": operators.OPERATOR_VERSION, "implemented": sorted(operators.REGISTRY.keys())})
