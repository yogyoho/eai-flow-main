"""路由依赖：鉴权 + 权限点校验 + CSRF + 数据范围。"""

from __future__ import annotations

from fastapi import Request

from app.auth.core import RequestContext, csrf_enforced, get_authz, get_context
from app.common.errors import forbidden


async def current_context(request: Request) -> RequestContext:
    ctx = await get_context(request)
    if ctx.actor_type == "user":
        csrf_enforced(request, ctx)
    return ctx


def require(permission: str):
    """依赖工厂：要求指定权限点。读接口一般用 require_read。"""

    async def _dep(request: Request) -> RequestContext:
        ctx = await current_context(request)
        if not ctx.can(permission):
            raise forbidden("mateval", permission)
        return ctx

    return _dep


async def require_read(request: Request) -> RequestContext:
    ctx = await current_context(request)
    if not ctx.can("mateval:read") and not ctx.can("*"):
        raise forbidden("mateval", "mateval:read")
    return ctx


async def require_service(request: Request) -> RequestContext:
    """平台内服务 / 节点代理通道（机器）。"""
    return get_authz().service_context(request)


class Scope:
    """数据范围：来自网关 /api/permissions/scope?resource=mateval，TTL 缓存。

    allow_all → 不过滤；none_allow / 取不到 → 全拒（none_allow 兜底）；
    in(owner_dept_id) → 值集合映射为节点集合。
    """

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, str]] = {}

    async def node_filter(self, request: Request, ctx: RequestContext) -> str | None:
        """返回节点过滤 SQL 片段的参数（node_ids 列表）或 None（不过滤）/ 空列表（全拒）。"""
        if ctx.is_admin:
            return None
        s = __import__("app.config", fromlist=["get_settings"]).get_settings()
        cache_key = hashlib.sha256((ctx.token + "|scope").encode()).hexdigest()
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and cached[0] > now:
            return self._interpret(cached[1], ctx)
        url = s.eai_base_url.rstrip("/") + "/api/permissions/scope"
        try:
            async with httpx.AsyncClient(timeout=s.eai_timeout_seconds) as client:
                resp = await client.get(
                    url, params={"resource": "mateval"}, headers={"Cookie": f"{s.access_token_cookie}={ctx.token}"}
                )
            if resp.status_code != 200:
                return []
            rule = (resp.json() or {}).get("rule") or {}
        except Exception:
            return []
        value = rule.get("operator") == "allow_all" and "allow_all" or None
        if value is None and rule:
            value = rule  # 原样缓存，interpret 里解析
        ttl = __import__("app.config", fromlist=["get_settings"]).get_settings().permission_cache_ttl_seconds
        self._cache[cache_key] = (
            now + ttl,
            value if isinstance(value, str) else "rule:" + __import__("json").dumps(rule, ensure_ascii=False),
        )
        return self._interpret(self._cache[cache_key][1], ctx)

    @staticmethod
    def _interpret(cached: str, ctx: RequestContext) -> list[str] | None:
        if cached == "allow_all":
            return None
        if cached.startswith("rule:"):
            import json

            rule = json.loads(cached[5:])
            # 只识别 in(owner_dept_id)；其余算子一律全拒
            if rule.get("operator") == "in" and rule.get("field") == "owner_dept_id":
                depts = set(rule.get("value") or [])
                dept_ids = set(ctx.identity.get("dept_ids") or []) | (
                    {ctx.identity.get("dept_id")} if ctx.identity.get("dept_id") else set()
                )
                if depts & dept_ids:
                    return ["*dept*"]  # 交给服务层按 owner_dept_id ∈ 值集过滤
                return []
            return []
        return []


import hashlib  # noqa: E402
import time  # noqa: E402

import httpx  # noqa: E402

_scope = Scope()


async def dataset_scope(request: Request, ctx: RequestContext) -> list[str] | None:
    """节点过滤：None=不过滤；[]=全拒；否则为节点标识白名单（"*dept*" 表示按部门映射）。"""
    return await _scope.node_filter(request, ctx)
