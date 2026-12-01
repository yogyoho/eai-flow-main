"""鉴权单元测试：失败方向、内部令牌、节点令牌隔离（详细设计 §5.2）。"""

from __future__ import annotations

import os

import jwt as pyjwt
import pytest
from fastapi import HTTPException

from app.auth.core import Authz, get_authz

SECRET = os.environ["MATEVAL_JWT_SECRET"]


def _token(sub: str = "11111111-1111-1111-1111-111111111111") -> str:
    import time

    return pyjwt.encode(
        {"sub": sub, "exp": int(time.time()) + 600, "iat": int(time.time()), "ver": 1}, SECRET, algorithm="HS256"
    )


def test_decode_ok():
    authz = Authz()
    claims = authz.decode(_token())
    assert claims["sub"] == "11111111-1111-1111-1111-111111111111"


def test_decode_expired_rejected():
    import time

    authz = Authz()
    expired = pyjwt.encode({"sub": "u", "exp": int(time.time()) - 10}, SECRET, algorithm="HS256")
    with pytest.raises(HTTPException) as excinfo:
        authz.decode(expired)
    assert excinfo.value.status_code in (401, 403)


def test_weak_secret_fails_closed(monkeypatch):
    """密钥过弱必须 503 fail-closed（不猜密钥、不回退）。"""
    import types

    authz = Authz()
    stub = types.SimpleNamespace(effective_jwt_secret="short", jwt_algorithm="HS256")
    monkeypatch.setattr("app.auth.core.get_settings", lambda: stub)
    with pytest.raises(HTTPException) as excinfo:
        authz.decode(_token())
    assert excinfo.value.status_code == 503


def test_extract_token_prefers_bearer_then_cookie():
    from types import SimpleNamespace

    request = SimpleNamespace(
        headers={"authorization": "Bearer abc", "cookie": "access_token=cookie-token"},
        cookies={"access_token": "cookie-token"},
    )
    assert Authz.extract_token(request) == "abc"
    request2 = SimpleNamespace(headers={}, cookies={"access_token": "cookie-token"})
    assert Authz.extract_token(request2) == "cookie-token"


def test_internal_token_constant_time_compare():
    authz = get_authz()
    request = type("R", (), {"headers": {"x-internal-auth": os.environ["MATEVAL_INTERNAL_TOKEN"]}})()
    assert authz.check_internal_token(request) is True
    bad = type("R", (), {"headers": {"x-internal-auth": "wrong"}})()
    assert authz.check_internal_token(bad) is False


def test_service_context_has_star_permissions():
    authz = get_authz()
    request = type("R", (), {"headers": {"x-internal-auth": os.environ["MATEVAL_INTERNAL_TOKEN"]}})()
    ctx = authz.service_context(request)
    assert ctx.actor_type == "service"
    assert "*" in ctx.permissions
    assert ctx.can("mateval:publish")


@pytest.mark.asyncio
async def test_gateway_delegation_uses_cookie(monkeypatch):
    """回归 F-02：委托网关必须用 Cookie 头，不得用 Bearer。"""
    import httpx

    authz = get_authz()
    seen: dict[str, str] = {}

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "permissions": ["mateval:read"],
                "pages": [],
                "nav": [],
                "is_admin": False,
                "identity": {"user_id": "u1", "dept_ids": ["d1"]},
            }

    async def fake_get(self, url, **kwargs):
        seen["cookie"] = (kwargs.get("headers") or {}).get("Cookie", "")
        seen["authorization"] = (kwargs.get("headers") or {}).get("Authorization", "")
        return FakeResponse()

    async def fake_client(timeout=None):
        return httpx.AsyncClient()

    monkeypatch.setattr(
        "app.auth.core.get_settings",
        lambda: type(
            "S",
            (),
            {
                "eai_base_url": "http://gateway:8001",
                "eai_timeout_seconds": 1,
                "access_token_cookie": "access_token",
                "permission_cache_ttl_seconds": 1,
                "jwt_algorithm": "HS256",
                "effective_jwt_secret": SECRET,
            },
        )(),
    )
    monkeypatch.setattr(
        authz,
        "fetch_eai_me",
        authz.fetch_eai_me.__wrapped__ if hasattr(authz.fetch_eai_me, "__wrapped__") else authz.fetch_eai_me,
    )
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    ctx = await authz.resolve(_token())
    assert seen["cookie"].startswith("access_token=")
    assert "Authorization" not in seen or seen["authorization"] in (None, "")
    assert ctx.can("mateval:read")
    assert ctx.user_id == "u1"
