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


# ── 凭证签发方验签（二期 §5.3） ─────────────────────────────────────────────


def _load_public_key(path: str) -> Ed25519PublicKey | None:
    if not path:
        return None
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        logger.warning("凭证验签公钥不可读（%s）：%s", path, exc)
        return None
    try:
        if b"-----BEGIN" in raw:
            key = serialization.load_pem_public_key(raw)
            return key if isinstance(key, Ed25519PublicKey) else None
        text = raw.decode("ascii").strip()
        if len(text) == 64:
            return Ed25519PublicKey.from_public_bytes(bytes.fromhex(text))
    except (ValueError, TypeError) as exc:
        logger.warning("凭证验签公钥解析失败（%s）：%s", path, exc)
    return None


def load_credential_public_key() -> Ed25519PublicKey | None:
    from app.config import get_settings

    return _load_public_key(get_settings().credential_pubkey_file)


def credential_message(fields: dict) -> str:
    """凭证签名对象：字段规范化 JSON 的 sha256（与签发自述一致，可离线复核）。"""
    import hashlib
    import json

    material = json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def verify_with_public_key(message: str, signature_hex: str | None) -> bool | None:
    """用配置的签发方公钥验签：无签名/无公钥返回 None（unknown），失败 False。"""
    if not signature_hex:
        return None
    key = load_credential_public_key()
    if key is None:
        return None
    try:
        key.verify(bytes.fromhex(signature_hex), message.encode("utf-8"))
        return True
    except Exception:  # noqa: BLE001 —— 任何失败都按签名无效处理
        return False


__all__ = [
    "ALG",
    "Ed25519PublicKey",
    "credential_message",
    "load_credential_public_key",
    "load_private_key",
    "sign",
    "verify_signature",
    "verify_with_public_key",
]
