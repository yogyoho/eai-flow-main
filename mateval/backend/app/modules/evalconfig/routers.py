"""评价配置路由（详细设计 §9.3 路由总表·评价模块前半）。

权限：读 require_read；起草 mateval:config；审批/发布/弃用 mateval:approve。
写接口支持 Idempotency-Key（同键同载荷返回首次响应，同键不同载荷 409）。
"""

from __future__ import annotations

import functools

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common import idempotency
from app.common.responses import created, ok, paged
from app.db.engine import get_db
from app.modules.evalconfig import extras, service
from app.modules.evalconfig.schemas import (
    ConfigProfileIn,
    DeprecateIn,
    DictReleaseIn,
    IndicatorCardIn,
    OperatorGrayIn,
    OperatorIn,
    RejectIn,
    SubmitIn,
)

router = APIRouter(prefix="/api/v1", tags=["评价配置"])


async def _idem(session: AsyncSession, request: Request, body: dict | None) -> tuple[str | None, str | None]:
    """幂等预检：命中直接短路返回首次响应；未命中返回 (idem_key, req_hash) 供同事务落库。"""
    key = request.headers.get("Idempotency-Key")
    if not key:
        return None, None
    req_hash = idempotency.request_hash(body if body is not None else {})
    hit = await idempotency.check(session, key, req_hash)
    if hit is not None:
        raise _IdemHit(hit)
    return key, req_hash


class _IdemHit(Exception):
    def __init__(self, hit: dict) -> None:
        self.status_code = hit["status_code"]
        self.data = hit["data"]


def _idem_guard(coro):  # noqa: ANN001
    """短路返回已缓存的幂等响应；wraps 保留原签名供 FastAPI 依赖注入。"""

    @functools.wraps(coro)
    async def wrapper(*args, **kwargs):
        try:
            return await coro(*args, **kwargs)
        except _IdemHit as hit:
            return ok(hit.data, status_code=hit.status_code)

    return wrapper


# ── 指标卡 ────────────────────────────────────────────────


@router.get("/indicators")
async def list_indicators(
    page: int = 1,
    page_size: int = 20,
    dim_l1: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_indicators(
        session, dim_l1=dim_l1, status=status, keyword=keyword, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.get("/indicators/stats")
async def indicator_stats(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """指标卡统计：按状态与维度计数（维度菜单与列表副标题）。"""
    return ok(await extras.indicator_stats(session))


@router.get("/indicators/export")
async def export_indicators(
    dim_l1: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    content = await extras.export_indicators(session, dim_l1=dim_l1, status=status, keyword=keyword)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="indicator-cards.csv"'},
    )


@router.post("/indicators")
@_idem_guard
async def create_indicator(
    request: Request,
    body: IndicatorCardIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    data = await service.create_indicator(session, ctx, body, idem_key=key, req_hash=req_hash)
    return created(data)


@router.get("/indicators/{indicator_id}/versions/{version}")
async def get_indicator(
    indicator_id: str,
    version: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_indicator(session, indicator_id, version))


@router.post("/indicators/{indicator_id}/versions/{version}/publish")
@_idem_guard
async def publish_indicator(
    request: Request,
    indicator_id: str,
    version: str,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash = await _idem(session, request, None)
    data = await service.publish_indicator(session, ctx, indicator_id, version, idem_key=key, req_hash=req_hash)
    return ok(data, "已发布")


@router.post("/indicators/{indicator_id}/versions/{version}/deprecate")
@_idem_guard
async def deprecate_indicator(
    request: Request,
    indicator_id: str,
    version: str,
    body: DeprecateIn | None = None,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash = await _idem(session, request, body.model_dump(mode="json", exclude_none=True) if body else None)
    data = await service.deprecate_indicator(session, ctx, indicator_id, version, idem_key=key, req_hash=req_hash)
    return ok(data, "已弃用")


# ── 算子 ────────────────────────────────────────────────


@router.get("/operators")
async def list_operators(
    page: int = 1,
    page_size: int = 20,
    operator_id: str | None = None,
    status: str | None = None,
    dim: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_operators(
        session, operator_id=operator_id, status=status, dim=dim, page=page, page_size=page_size
    )
    return paged(items, total, page, page_size)


@router.get("/operators/stats")
async def operator_stats(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """算子清单统计：按状态计数。"""
    return ok(await extras.operator_stats(session))


@router.get("/operators/export")
async def export_operators(
    operator_id: str | None = None,
    status: str | None = None,
    dim: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    content = await extras.export_operators(session, operator_id=operator_id, status=status, dim=dim)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="operators.csv"'},
    )


@router.post("/operators")
@_idem_guard
async def create_operator(
    request: Request,
    body: OperatorIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    data = await service.create_operator(session, ctx, body, idem_key=key, req_hash=req_hash)
    return created(data)


_ACTION_LABELS = {"activate": "启用", "gray": "转灰度", "retire": "退役"}


async def _operator_action(
    request: Request,
    action: str,
    operator_id: str,
    version: str,
    ctx: RequestContext,
    session: AsyncSession,
    gray_percent: int | None = None,
    body_dict: dict | None = None,
):
    key, req_hash = await _idem(session, request, body_dict)
    data = await service.transition_operator(
        session, ctx, operator_id, version, action, gray_percent=gray_percent, idem_key=key, req_hash=req_hash
    )
    return ok(data, f"算子已{_ACTION_LABELS[action]}")


@router.post("/operators/{operator_id}/versions/{version}/activate")
@_idem_guard
async def activate_operator(
    request: Request,
    operator_id: str,
    version: str,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    return await _operator_action(request, "activate", operator_id, version, ctx, session)


@router.post("/operators/{operator_id}/versions/{version}/gray")
@_idem_guard
async def gray_operator(
    request: Request,
    operator_id: str,
    version: str,
    body: OperatorGrayIn,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    return await _operator_action(
        request,
        "gray",
        operator_id,
        version,
        ctx,
        session,
        gray_percent=body.gray_percent,
        body_dict=body.model_dump(mode="json"),
    )


@router.post("/operators/{operator_id}/versions/{version}/retire")
@_idem_guard
async def retire_operator(
    request: Request,
    operator_id: str,
    version: str,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    return await _operator_action(request, "retire", operator_id, version, ctx, session)


# ── 配置集 ────────────────────────────────────────────────


@router.get("/config-profiles")
async def list_config_profiles(
    page: int = 1,
    page_size: int = 20,
    profile_type: str | None = None,
    domain: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_profiles(
        session,
        profile_type=profile_type,
        domain=domain,
        status=status,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )
    return paged(items, total, page, page_size)


@router.get("/config-profiles/stats")
async def config_profile_stats(
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """配置集统计：按状态与类型计数。"""
    return ok(await extras.profile_stats(session))


@router.get("/config-profiles/export")
async def export_config_profiles(
    profile_type: str | None = None,
    domain: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    content = await extras.export_profiles(
        session, profile_type=profile_type, domain=domain, status=status, keyword=keyword
    )
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="config-profiles.csv"'},
    )


@router.post("/config-profiles")
@_idem_guard
async def create_config_profile(
    request: Request,
    body: ConfigProfileIn,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    data = await service.create_profile(session, ctx, body, idem_key=key, req_hash=req_hash)
    return created(data)


@router.get("/config-profiles/{profile_id}/{version}")
async def get_config_profile(
    profile_id: str,
    version: str,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    return ok(await service.get_profile(session, profile_id, version))


@router.post("/config-profiles/{profile_id}/{version}/submit")
@_idem_guard
async def submit_config_profile(
    request: Request,
    profile_id: str,
    version: str,
    body: SubmitIn | None = None,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash = await _idem(session, request, body.model_dump(mode="json", exclude_none=True) if body else None)
    data = await service.submit_profile(session, ctx, profile_id, version, body, idem_key=key, req_hash=req_hash)
    return ok(data, "已提交审批")


@router.post("/config-profiles/{profile_id}/{version}/approve")
@_idem_guard
async def approve_config_profile(
    request: Request,
    profile_id: str,
    version: str,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash = await _idem(session, request, None)
    data = await service.approve_profile(session, ctx, profile_id, version, idem_key=key, req_hash=req_hash)
    return ok(data, "已发布")


@router.post("/config-profiles/{profile_id}/{version}/reject")
@_idem_guard
async def reject_config_profile(
    request: Request,
    profile_id: str,
    version: str,
    body: RejectIn,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    data = await service.reject_profile(session, ctx, profile_id, version, body.reason, idem_key=key, req_hash=req_hash)
    return ok(data, "已驳回")


@router.post("/config-profiles/{profile_id}/{version}/deprecate")
@_idem_guard
async def deprecate_config_profile(
    request: Request,
    profile_id: str,
    version: str,
    body: DeprecateIn | None = None,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash = await _idem(session, request, body.model_dump(mode="json", exclude_none=True) if body else None)
    data = await service.deprecate_profile(session, ctx, profile_id, version, idem_key=key, req_hash=req_hash)
    return ok(data, "已弃用")


# ── 指标字典 ──────────────────────────────────────────────


@router.get("/dict-releases")
async def list_dict_releases(
    page: int = 1,
    page_size: int = 20,
    ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    items, total = await service.list_dict_releases(session, page=page, page_size=page_size)
    return paged(items, total, page, page_size)


@router.post("/dict-releases")
@_idem_guard
async def create_dict_release(
    request: Request,
    body: DictReleaseIn,
    ctx: RequestContext = Depends(require("mateval:approve")),
    session: AsyncSession = Depends(get_db),
):
    key, req_hash = await _idem(session, request, body.model_dump(mode="json", exclude_none=True))
    data = await service.create_dict_release(session, ctx, body, idem_key=key, req_hash=req_hash)
    return created(data)
