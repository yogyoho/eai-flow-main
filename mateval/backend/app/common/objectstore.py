"""对象存储抽象：一期本地卷（内容寻址），二期 S3 兼容。

- put_bytes(kind, data) → (key, sha256)；key 形如 mev/<kind>/<sha256hex>
- read(key) → bytes；open_url(key) → 带时效的下载地址（本地卷由 /api/v1/files 签发令牌）
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.common.errors import biz


class LocalObjectStore:
    def __init__(self, root: str, presign_ttl: int = 900) -> None:
        self.root = Path(root)
        self.presign_ttl = presign_ttl

    def _path(self, key: str) -> Path:
        safe = Path(key)
        if ".." in safe.parts or safe.is_absolute():
            raise biz("COM", 400, 1, "非法的对象键")
        return self.root / safe

    def put_bytes(self, kind: str, data: bytes, suffix: str = ".json") -> tuple[str, str]:
        digest = hashlib.sha256(data).hexdigest()
        key = f"mev/{kind}/{digest}{suffix}"
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(data)
        return key, "sha256:" + digest

    def put_file(self, kind: str, source_path: str) -> tuple[str, str]:
        data = Path(source_path).read_bytes()
        return self.put_bytes(kind, data, suffix=Path(source_path).suffix or ".bin")

    def read(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise biz("COM", 404, 1, "对象不存在")
        return path.read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def presign_token(self, key: str) -> str:
        expires = int((datetime.now(UTC) + timedelta(seconds=self.presign_ttl)).timestamp())
        return f"{expires}:{self._sig(key, expires)}"

    def verify_presign(self, key: str, token: str) -> bool:
        """校验下载令牌：HMAC 绑定服务端密钥（internal token / JWT secret），过期即拒。"""
        try:
            expires_str, sig = token.split(":", 1)
            expires = int(expires_str)
        except ValueError:
            return False
        if expires < int(datetime.now(UTC).timestamp()):
            return False
        return hmac.compare_digest(self._sig(key, expires), sig)

    def _sig(self, key: str, expires: int) -> str:
        from app.config import get_settings

        secret = get_settings().effective_jwt_secret or get_settings().internal_token or "mateval-dev-secret"
        return hmac.new(secret.encode("utf-8"), f"{key}:{expires}".encode(), hashlib.sha256).hexdigest()[:32]


_store: LocalObjectStore | None = None


def get_object_store() -> LocalObjectStore:
    global _store
    if _store is None:
        from app.config import get_settings

        s = get_settings()
        _store = LocalObjectStore(s.data_dir, s.presign_ttl_seconds)
        _store._path("mev").parent.mkdir(parents=True, exist_ok=True)
    return _store


def presign_url(key: str, token: str) -> str:
    return f"/api/v1/files/{key}?token={token}"
