"""pytest 公共夹具：环境先于导入设置；应用走完整 lifespan（含 auto_create_schema）。

- 数据库：SQLite（文件级，位于 tmp）——需要 PostgreSQL 特有行为的测试打 integration 标记；
- 鉴权：设置内部令牌与足够强的 JWT 密钥；需要"网关已放行"的用例 monkeypatch
  `app.auth.core.get_authz().fetch_eai_me`。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_TEST_DB = _BACKEND_DIR / ".pytest" / "mateval_test.db"
_TEST_DB.parent.mkdir(exist_ok=True)
for _db_file in (_TEST_DB, Path(str(_TEST_DB) + "-wal"), Path(str(_TEST_DB) + "-shm")):
    if _db_file.exists():
        _db_file.unlink()  # WAL 附属文件一并清理，避免残留损坏

os.environ["MATEVAL_DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB.as_posix()}"
os.environ["MATEVAL_AUTO_CREATE_SCHEMA"] = "1"
os.environ["MATEVAL_JWT_SECRET"] = "mateval-test-secret-0123456789abcdef0123456789abcdef"
os.environ["JWT_ALGORITHM"] = "HS256"
os.environ["ACCESS_TOKEN_COOKIE"] = "access_token"
os.environ["MATEVAL_INTERNAL_TOKEN"] = "mateval-test-internal-token"
os.environ["MATEVAL_CSRF_ENFORCE"] = "0"
os.environ["MATEVAL_DATA_DIR"] = str(_BACKEND_DIR / ".pytest" / "data")
os.environ["MATEVAL_TEMPORAL_ENABLED"] = "0"
os.environ["MATEVAL_DOCS_ENABLED"] = "1"
os.environ["MATEVAL_REQUIRE_SIX_ELEMENTS"] = "0"

sys.path.insert(0, str(_BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402


@pytest.fixture(scope="session")
def client() -> TestClient:
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers() -> dict[str, str]:
    """服务通道头（内部令牌）：权限全开，供业务路由测试使用。"""
    return {"X-Internal-Auth": os.environ["MATEVAL_INTERNAL_TOKEN"]}
