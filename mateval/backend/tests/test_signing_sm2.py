"""SM2 双算法签名（§7.1 国密）：sign/verify 往返、篡改失败、与 Ed25519 并存。

测试密钥对为开发期一次性生成（gmssl 派生公钥）；settings 单例直接 monkeypatch，
与 repro runner 测试同款手法。
"""

from __future__ import annotations

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from gmssl import func, sm2

from app.common import signing
from app.config import get_settings

SM2_PRIVATE = "727264c13f90468f79d24609be7c7c5c1b4cad335e0b93431f3f4f71ee9a0da3"
SM2_PUBLIC = (
    "934ce5dcb24b91a910c047701427907f784e317fa3fbf9145be59254c32f379"
    "05bd2f5226594504bce540c202958b126101a5f153c6a203682662a36679c2036"
)


@pytest.fixture()
def sm2_settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "signing_alg", "sm2")
    monkeypatch.setattr(settings, "signing_sm2_private_key", SM2_PRIVATE)
    monkeypatch.setattr(settings, "signing_sm2_public_key", SM2_PUBLIC)
    monkeypatch.setattr(settings, "signing_key_file", "")
    return settings


@pytest.fixture()
def sm2_credential(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "credential_pubkey_file", "")
    monkeypatch.setattr(settings, "credential_sm2_pubkey", SM2_PUBLIC)
    return settings


def _verify_with_read_retry(message: str, signature_hex: str, alg: str) -> bool | None:
    """带一次重试的验签：新写的 .pem 在 Windows 上可能被杀软瞬时锁定，
    `_load_key` 读取失败会让 verify_signature 如实返回 None（未知）——
    2026-12-20 全量套件出现过一次该形态偶发。本测试的密钥必然已配置，
    None 只可能是瞬时读取失败，重试一次即可；持续 None 仍按原语义失败。"""
    result = signing.verify_signature(message, signature_hex, alg)
    if result is None:
        result = signing.verify_signature(message, signature_hex, alg)
    return result


class TestSm2SignVerify:
    def test_sign_returns_sm2_alg(self, sm2_settings):
        alg, signature = signing.sign("anchor-message")

        assert alg == "sm2"
        assert signature and len(signature) == 128, "SM2 签名为 r||s 共 128 hex"

    def test_verify_roundtrip(self, sm2_settings):
        message = "mev:proof:merkle-root"
        alg, signature = signing.sign(message)

        assert signing.verify_signature(message, signature, alg) is True

    def test_tampered_message_fails(self, sm2_settings):
        alg, signature = signing.sign("original")

        assert signing.verify_signature("tampered", signature, alg) is False

    def test_garbage_signature_is_false_not_crash(self, sm2_settings):
        assert signing.verify_signature("m", "zz-not-hex", "sm2") is False
        assert signing.verify_signature("m", "00", "sm2") is False

    def test_unknown_algorithm_is_unknown(self, sm2_settings):
        alg, signature = signing.sign("m")

        assert signing.verify_signature("m", signature, "rsa") is None
        assert signing.verify_signature("m", None, "sm2") is None


class TestDualAlgorithm:
    def test_ed25519_remains_default_without_config(self, monkeypatch):
        settings = get_settings()
        monkeypatch.setattr(settings, "signing_alg", "ed25519")
        monkeypatch.setattr(settings, "signing_sm2_private_key", "")
        monkeypatch.setattr(settings, "signing_sm2_public_key", "")
        monkeypatch.setattr(settings, "signing_key_file", "")

        assert signing.active_alg() == "ed25519"
        assert signing.sign("m") == ("none", None), "无密钥不伪造签名（维持既有口径）"

    def test_ed25519_historical_anchor_verifies_after_sm2_configured(self, sm2_settings, tmp_path, monkeypatch):
        """sm2 配置在位时，历史 Ed25519 锚定仍按其 signature_alg 走 Ed25519 验签。"""
        key = Ed25519PrivateKey.generate()
        pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        key_file = tmp_path / "ed25519.pem"
        key_file.write_bytes(pem)
        monkeypatch.setattr(get_settings(), "signing_key_file", str(key_file))

        message = "legacy-anchor"
        good = key.sign(message.encode()).hex()

        assert _verify_with_read_retry(message, good, "ed25519") is True
        assert _verify_with_read_retry(message, good[:-2] + "00", "ed25519") is False
        assert signing.verify_signature(message, good, "sm2") is False, "跨算法验不过（False，非未知）"


class TestCredentialSm2Verify:
    def test_verify_with_public_key_tries_sm2_when_ed25519_absent(self, sm2_credential):
        crypt = sm2.CryptSM2(public_key=SM2_PUBLIC, private_key=SM2_PRIVATE)
        message = signing.credential_message({"issuer": "测试机构"})
        signature = crypt.sign(message.encode("utf-8"), func.random_hex(64))

        assert signing.verify_with_public_key(message, signature) is True
        assert signing.verify_with_public_key(message + "x", signature) is False

    def test_no_keys_is_unknown(self, monkeypatch):
        settings = get_settings()
        monkeypatch.setattr(settings, "credential_pubkey_file", "")
        monkeypatch.setattr(settings, "credential_sm2_pubkey", "")

        assert signing.verify_with_public_key("m", "ab" * 32) is None
