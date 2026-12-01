"""可靠性模块路由（前缀 /api/v1/rel；路由总表 §9.3）。

权限：写校核 mateval:evaluate；参考值库维护 mateval:config；读一律 require_read。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.rel import service
from app.modules.rel.schemas import ReferenceLookup, ReferenceValueCreate, ReferenceValueUpdate, RelCheckCreate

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
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_checks(
        session, request=request, ctx=ctx, page=page, page_size=page_size, dataset_id=dataset_id, status=status
    )
    return paged(items, total, page, page_size)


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
    session=Depends(get_db),
    ctx: RequestContext = Depends(require_read),
):
    items, total = await service.list_reference_values(
        session, page=page, page_size=page_size, domain=domain, material_system=material_system, property_name=property
    )
    return paged(items, total, page, page_size)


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
