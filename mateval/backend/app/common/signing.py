"""存证锚定签名（详细设计 §7.1：私钥不进库）。

密钥来源 `MATEVAL_SIGNING_KEY_FILE`，支持两种格式：
- Ed25519 PEM（`-----BEGIN PRIVATE KEY-----`）；
- 64 位 hex 的 32 字节种子。

未配置密钥时 `sign()` 返回 `("none", None)`，锚定只落 Merkle 根与头哈希，页面如实
标注“签名待补”；不伪造签名，也不把未签名当作已验证。
"""

from __future__ import annotations

import logging
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

logger = logging.getLogger("mateval.signing")

ALG = "ed25519"


def _load_key(path: str) -> Ed25519PrivateKey | None:
    if not path:
        return None
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        logger.warning("存证签名私钥不可读（%s）：%s", path, exc)
        return None
    try:
        if b"-----BEGIN" in raw:
            key = serialization.load_pem_private_key(raw, password=None)
            return key if isinstance(key, Ed25519PrivateKey) else None
        text = raw.decode("ascii").strip()
        if len(text) == 64:
            return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(text))
    except (ValueError, TypeError) as exc:
        logger.warning("存证签名私钥解析失败（%s）：%s", path, exc)
    return None


def load_private_key() -> Ed25519PrivateKey | None:
    from app.config import get_settings

    return _load_key(get_settings().signing_key_file)


def sign(message: str) -> tuple[str, str | None]:
    """返回 (算法, 签名 hex)。未配置密钥时返回 ("none", None)。"""
    key = load_private_key()
    if key is None:
        return "none", None
    return ALG, key.sign(message.encode("utf-8")).hex()


def verify_signature(message: str, signature_hex: str | None, algorithm: str | None) -> bool | None:
    """校验签名：未签名或算法未知返回 None（未知，不当作失败）。"""
    if not signature_hex or algorithm != ALG:
        return None
    key = load_private_key()
    if key is None:
        return None
    public = key.public_key()
    try:
        public.verify(bytes.fromhex(signature_hex), message.encode("utf-8"))
        return True
    except Exception:  # noqa: BLE001 —— 验签失败一律 False
        return False


__all__ = ["ALG", "Ed25519PublicKey", "load_private_key", "sign", "verify_signature"]
