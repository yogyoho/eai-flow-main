"""MatEval 鉴权（详细设计 §5）。

三类调用方：
1. 浏览器会话：Cookie `access_token`（网关签发的 HS256 JWT，claims={sub,exp,iat,ver}）或
   `Authorization: Bearer <JWT>` → 本地验签 → 携 **Cookie 头**（不是 Bearer，见 F-02）委托网关
   GET /api/permissions/me → 权限点 / is_admin / identity；
2. 平台内服务：`X-Internal-Auth: <MATEVAL_INTERNAL_TOKEN>`（常量时间比较）→ 服务身份；
3. 节点代理与外部系统：`Authorization: Bearer mev_<token>`（逐节点令牌，库内存哈希）。

失败方向：无令牌 / 验签失败 / 过期 → 401；网关 401/403 → 401；网关不可达或 5xx → 503；
其他 4xx 或响应畸形 → 502。任何情况都不放行。

会话通道的 POST/PUT/DELETE/PATCH 另校验 CSRF 双提交（X-CSRF-Token == csrf_token Cookie）。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastapi import HTTPException, Request

from app.config import get_settings


@dataclass
class RequestContext:
    user_id: str
    username: str
    actor_type: str = "user"  # user / service / node_agent
    permissions: list[str] = field(default_factory=list)
    pages: list[str] = field(default_factory=list)
    nav: list[str] = field(default_factory=list)
    is_admin: bool = False
    identity: dict[str, Any] = field(default_factory=dict)
    token: str = ""
    auth_mode: str = "eai"

    def can(self, permission: str) -> bool:
        return self.is_admin or permission in self.permissions


class Authz:
    """鉴权与权限委托（照 workflow/backend/app/deps.py 的 Cookie 委托模式）。"""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, RequestContext]] = {}
        self._lock = __import__("asyncio").Lock()

    # ── 取令牌 ──
    @staticmethod
    def extract_token(request: Request) -> str | None:
        s = get_settings()
        authorization = request.headers.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
            if token:
                return token
        token = request.cookies.get(s.access_token_cookie)
        if token:
            return token
        token = request.headers.get("x-access-token")
        return token.strip() if token and token.strip() else None

    @staticmethod
    def _unauthorized(message: str = "未提供登录凭证") -> HTTPException:
        return HTTPException(status_code=401, detail=message)

    # ── 本地验签（fail-closed：密钥未配置或过弱 → 503） ──
    def decode(self, token: str) -> dict[str, Any]:
        import jwt as pyjwt

        s = get_settings()
        secret = s.effective_jwt_secret
        if not secret:
            raise HTTPException(
                status_code=503, detail="鉴权未配置：请设置 MATEVAL_JWT_SECRET（或网关同名 AUTH_JWT_SECRET）"
            )
        if len(secret) < 32:
            raise HTTPException(status_code=503, detail="鉴权密钥过弱：长度须不少于 32 字节")
        try:
            payload = pyjwt.decode(token, secret, algorithms=[s.jwt_algorithm])
        except Exception as exc:
            raise self._unauthorized("登录凭证无效或已过期") from exc
        if not payload.get("sub"):
            raise self._unauthorized("登录凭证缺少用户标识")
        return payload

    # ── 网关委托：Cookie 头（绝不用 Bearer，见详细设计 F-02） ──
    async def fetch_eai_me(self, token: str) -> dict[str, Any]:
        s = get_settings()
        headers = {"Accept": "application/json", "Cookie": f"{s.access_token_cookie}={token}"}
        url = s.eai_base_url.rstrip("/") + "/api/permissions/me"
        try:
            async with httpx.AsyncClient(timeout=s.eai_timeout_seconds) as client:
                response = await client.get(url, headers=headers)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail="无法连接统一权限中心") from exc
        if response.status_code in (401, 403):
            raise self._unauthorized("统一权限中心拒绝访问")
        if response.status_code >= 500:
            raise HTTPException(status_code=503, detail="统一权限中心暂不可用")
        if response.status_code >= 400:
            raise HTTPException(status_code=502, detail="统一权限中心返回异常")
        try:
            data = response.json()
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="统一权限中心响应格式错误") from exc
        if not isinstance(data, dict):
            raise HTTPException(status_code=502, detail="统一权限中心响应格式错误")
        return data

    # ── 缓存（按令牌 sha256；TTL 内不重验） ──
    async def resolve(self, token: str) -> RequestContext:
        cache_key = hashlib.sha256(token.encode()).hexdigest()
        now = time.monotonic()
        async with self._lock:
            if len(self._cache) > 1024:
                for key, (expires, _) in list(self._cache.items()):
                    if expires <= now:
                        del self._cache[key]
            cached = self._cache.get(cache_key)
        s = get_settings()
        if cached and cached[0] > now:
            return cached[1]
        payload = self.decode(token)
        self.note_sub(str(payload["sub"]))
        data = await self.fetch_eai_me(token)
        ctx = RequestContext(
            user_id=str(data.get("identity", {}).get("user_id") or payload["sub"]),
            username=str(data.get("username") or data.get("full_name") or "unknown"),
            actor_type="user",
            permissions=list(data.get("permissions") or []),
            pages=list(data.get("pages") or []),
            nav=list(data.get("nav") or []),
            is_admin=bool(data.get("is_admin")),
            identity=data.get("identity") or {},
            token=token,
        )
        async with self._lock:
            self._cache[cache_key] = (now + s.permission_cache_ttl_seconds, ctx)
        return ctx

    _last_sub: str = ""

    def note_sub(self, sub: str) -> None:
        Authz._last_sub = sub

    # ── 服务令牌（逐节点令牌 mev_…；平台内共享令牌走 X-Internal-Auth） ──
    @staticmethod
    def check_internal_token(request: Request) -> bool:
        s = get_settings()
        if not s.internal_token:
            return False
        provided = request.headers.get("x-internal-auth", "")
        return bool(provided) and hmac.compare_digest(s.internal_token, provided)

    def service_context(self, request: Request) -> RequestContext:
        if not self.check_internal_token(request):
            raise HTTPException(status_code=403, detail="内部令牌缺失或不匹配")
        return RequestContext(
            user_id=request.headers.get("x-on-behalf-of-user-id", ""),
            username="service",
            actor_type="service",
            permissions=["*"],
            is_admin=True,
            auth_mode="service",
        )


_authz: Authz | None = None


def get_authz() -> Authz:
    global _authz
    if _authz is None:
        _authz = Authz()
    return _authz


def new_node_token() -> tuple[str, str]:
    """生成节点令牌：返回 (令牌明文, sha256)。"""
    token = "mev_" + secrets.token_urlsafe(32)
    return token, hashlib.sha256(token.encode()).hexdigest()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def get_context(request: Request) -> RequestContext:
    """FastAPI 依赖：全部业务路由挂载（/health 豁免）。"""
    s = get_settings()
    authz = get_authz()
    if authz.check_internal_token(request):
        ctx = authz.service_context(request)
    else:
        token = authz.extract_token(request)
        if not token:
            raise authz._unauthorized()
        if token.startswith("mev_"):
            raise authz._unauthorized("节点令牌只能用于节点代理接口")
        ctx = await authz.resolve(token)
    from app.common.context import set_actor, set_trace_id

    set_actor(ctx.user_id, ctx.actor_type)
    set_trace_id(request.headers.get("x-request-id") or secrets.token_hex(8))
    _ = s
    return ctx


def require_perm(permission: str):
    """依赖工厂：要求指定权限点。实现见 app.auth.deps.require。"""
    from app.auth.deps import require

    return require(permission)


def csrf_enforced(request: Request, ctx: RequestContext) -> None:
    """会话通道写操作的 CSRF 双提交校验（网关 csrf_middleware.py 同款）。"""
    if request.method not in {"POST", "PUT", "DELETE", "PATCH"}:
        return
    if ctx.actor_type != "user":
        return
    s = get_settings()
    if not s.csrf_enforce:
        return
    header = request.headers.get("x-csrf-token", "")
    cookie = request.cookies.get("csrf_token", "")
    if not header or not cookie or not hmac.compare_digest(header, cookie):
        raise HTTPException(status_code=403, detail="CSRF 校验失败")
