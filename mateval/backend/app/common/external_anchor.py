"""外部锚定适配器（二期设计 §5.2）。

外部锚定把「链区间 Merkle 根」交给 MatEval 之外的信任源（时间戳服务、公证/存证
平台、区块链网关），拿回可离线复核的回执。本期只实现通用 HTTP 适配器：

    POST $MATEVAL_EXTERNAL_ANCHOR_URL
    {"merkle_root": "sha256:…", "from_seq": 1, "to_seq": 42, "algorithm": "sha256-merkle"}

响应需包含 `receipt_id`（或 `id` / `txid` / `token`）作为外部引用；完整响应存
`mev_proof_anchor.external_receipt`。未配置（mode=none）或不可达时抛
`ExternalAnchorUnavailable`，调用方返回 422 且**不落批次**——绝不伪造回执。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx


class ExternalAnchorUnavailable(Exception):
    """外部锚定未配置 / 不可达 / 回执缺失。调用方不得把失败当成功。"""


@dataclass
class ExternalAnchorReceipt:
    provider: str
    external_ref: str
    receipt: dict[str, Any]


def _settings():
    from app.config import get_settings

    return get_settings()


async def submit(merkle_root: str, *, from_seq: int, to_seq: int) -> ExternalAnchorReceipt:
    """提交 Merkle 根到外部锚定服务；失败抛 ExternalAnchorUnavailable。"""
    s = _settings()
    mode = (s.external_anchor_mode or "none").strip().lower()
    if mode == "none":
        raise ExternalAnchorUnavailable(
            "外部锚定未启用：请配置 MATEVAL_EXTERNAL_ANCHOR_MODE=http 与 MATEVAL_EXTERNAL_ANCHOR_URL"
        )
    if mode != "http":
        raise ExternalAnchorUnavailable(f"不支持的外部锚定模式：{mode}（本期仅支持 http）")
    if not s.external_anchor_url:
        raise ExternalAnchorUnavailable("外部锚定地址为空：请配置 MATEVAL_EXTERNAL_ANCHOR_URL")

    payload = {
        "merkle_root": merkle_root,
        "from_seq": from_seq,
        "to_seq": to_seq,
        "algorithm": "sha256-merkle",
    }
    headers = {"Accept": "application/json"}
    if s.external_anchor_token:
        headers["Authorization"] = f"Bearer {s.external_anchor_token}"
    try:
        async with httpx.AsyncClient(timeout=s.external_anchor_timeout) as client:
            response = await client.post(s.external_anchor_url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise ExternalAnchorUnavailable(f"外部锚定服务不可达：{type(exc).__name__}: {exc}") from exc
    if response.status_code >= 400:
        raise ExternalAnchorUnavailable(f"外部锚定服务返回 {response.status_code}：{response.text[:200]}")
    try:
        data = response.json()
    except ValueError as exc:
        raise ExternalAnchorUnavailable("外部锚定服务响应不是 JSON") from exc
    if not isinstance(data, dict):
        raise ExternalAnchorUnavailable("外部锚定服务响应格式错误")
    ref = data.get("receipt_id") or data.get("id") or data.get("txid") or data.get("token")
    if not ref:
        raise ExternalAnchorUnavailable("外部锚定回执缺少 receipt_id/id/txid/token")
    return ExternalAnchorReceipt(provider=mode, external_ref=str(ref), receipt=data)


__all__ = ["ExternalAnchorReceipt", "ExternalAnchorUnavailable", "submit"]
