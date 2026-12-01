"""可靠性模块路由（前缀 /api/v1/rel；路由总表 §9.3）。

权限：写校核 mateval:evaluate；参考值库维护 mateval:config；读一律 require_read。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.rel import extras, service
from app.modules.rel.schemas import (
    ReferenceLookup,
    ReferenceValueBatchIn,
    ReferenceValueCreate,
    ReferenceValueUpdate,
    RelCheckCreate,
)

router = APIRouter(prefix="/api/v1/rel", tags=["可靠性"])


def _idem(idempotency_key: str | None, body: RelCheckCreate) -> tuple[str, str] | None:
    if not idempotency_key:
        return None
    from app.common.idempotency import request_hash

    return (f"rel:{idempotency_key}", request_hash(body.model_dump()))


@router.post("/checks")
async def create_check(
    body: RelCheckCreate,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    key = _idem(idempotency_key, body)
    if key:
        from app.common import idempotency as idem

        hit = await idem.check(session, key[0], key[1])
        if hit:
            return ok(hit["data"], status_code=hit["status_code"])
    data = await service.create_check(session, ctx=ctx, body=body, idem=key)
    return created(data)


@router.get("/checks")
async def list_checks(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    dataset_id: str | None = None,
    status: str | None = None,
    rule_set_id: str | None = None,
    keyword: str | None = None,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_checks(
        session,
        request=request,
        ctx=ctx,
        page=page,
        page_size=page_size,
        dataset_id=dataset_id,
        status=status,
        rule_set_id=rule_set_id,
        keyword=keyword,
    )
    return paged(items, total, page, page_size)


@router.get("/checks/stats")
async def checks_stats(
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    """校核状态计数（全部/执行中/已完成/不可评）。"""
    return ok(await extras.checks_summary(session, request, ctx))


@router.get("/checks/export")
async def export_checks(
    request: Request,
    dataset_id: str | None = None,
    status: str | None = None,
    rule_set_id: str | None = None,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, _ = await service.list_checks(
        session,
        request=request,
        ctx=ctx,
        page=1,
        page_size=5000,
        dataset_id=dataset_id,
        status=status,
        rule_set_id=rule_set_id,
    )
    return Response(
        content=extras.checks_csv(items),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="rel-checks.csv"'},
    )


@router.get("/checks/{check_id}")
async def get_check(
    check_id: str,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.get_check(session, request=request, ctx=ctx, check_id=check_id))


@router.get("/checks/{check_id}/violations")
async def list_violations(
    check_id: str,
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_violations(
        session, request=request, ctx=ctx, check_id=check_id, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.get("/checks/{check_id}/analysis")
async def check_analysis(
    check_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    """详情聚合：统计条、按规则聚合、参考值比对（观测 vs 期望）。"""
    _ = ctx
    return ok(await extras.check_analysis(session, check_id))


@router.post("/checks/{check_id}/rerun")
async def rerun_check(
    check_id: str,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
):
    """按原数据集与规则包重新校核（新建一条，历史只追加）。"""
    return created(await extras.rerun_check(session, ctx, check_id))


@router.get("/checks/{check_id}/violations/export")
async def export_violations(
    check_id: str,
    request: Request,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, _ = await service.list_violations(
        session, request=request, ctx=ctx, check_id=check_id, page=1, page_size=5000
    )
    return Response(
        content=extras.violations_csv(items),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="rel-violations.csv"'},
    )


@router.get("/rule-sets")
async def list_rule_sets(
    include_deprecated: bool = False,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.list_rule_sets(session, include_deprecated=include_deprecated))


@router.post("/reference-values/lookup")
async def lookup_reference_values(
    body: ReferenceLookup,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    return ok(await service.lookup_reference_values(session, body=body))


@router.get("/reference-values")
async def list_reference_values(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    domain: str | None = None,
    material_system: str | None = None,
    property: str | None = None,
    source_type: str | None = None,
    keyword: str | None = None,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_reference_values(
        session,
        page=page,
        page_size=page_size,
        domain=domain,
        material_system=material_system,
        property_name=property,
        source_type=source_type,
        keyword=keyword,
    )
    return paged(items, total, page, page_size)


@router.get("/reference-values/stats")
async def reference_values_stats(
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    """参考值库统计：总数、按来源类型分布与最近入库时间。"""
    return ok(await extras.reference_values_stats(session))


@router.get("/reference-values/export")
async def export_reference_values(
    domain: str | None = None,
    material_system: str | None = None,
    property: str | None = None,
    source_type: str | None = None,
    keyword: str | None = None,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, _ = await service.list_reference_values(
        session,
        page=1,
        page_size=5000,
        domain=domain,
        material_system=material_system,
        property_name=property,
        source_type=source_type,
        keyword=keyword,
    )
    return Response(
        content=extras.reference_values_csv(items),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="reference-values.csv"'},
    )


@router.post("/reference-values/batch")
async def batch_import_reference_values(
    body: ReferenceValueBatchIn,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:config")),
):
    """批量导入参考值：逐行入库，重复/非法行汇总回传（部分成功）。"""
    return ok(await extras.batch_import_reference_values(session, ctx=ctx, body=body))


@router.post("/reference-values")
async def create_reference_value(
    body: ReferenceValueCreate,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:config")),
):
    return created(await service.create_reference_value(session, ctx=ctx, body=body))


@router.put("/reference-values")
async def update_reference_value(
    body: ReferenceValueUpdate,
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:config")),
):
    return ok(await service.update_reference_value(session, ctx=ctx, body=body))


@router.delete("/reference-values")
async def delete_reference_value(
    id: int = Query(..., description="参考值主键"),
    session=Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:config")),
):
    return ok(await service.delete_reference_value(session, ctx=ctx, ref_id=id))
