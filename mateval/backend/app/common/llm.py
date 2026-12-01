"""平台 LLM 客户端（详细设计 §10.7）。

两通道口径：
- direct（缺省）：OpenAI 兼容 `POST {base_url}/chat/completions`，与平台 config.yaml
  MODELS 指向同一推理端点（平台网内无独立 LLM 容器，各服务直连同一端点）；
  `Authorization: Bearer` 仅在配置 api_key 时携带（兼容免鉴权自托管端点）。
  参考：backend/app/extensions/bid_review/parse.py::_ocr_openai_vision。
- gateway：经网关跑 Agent（POST /api/threads → /runs/wait，头 X-DeerFlow-Internal-Token）。
  用于解释生成与整改建议（优先通道）；一期未接入 → 显式不可用，调用方按
  §10.7 链路降级（Agent → 直连 → 空，不得编造）。

降级矩阵（§12.2）：LLM 不可用 → 文本检测器判不可评、解释为空并标注；不得阻断流水线。
"""

from __future__ import annotations

from typing import Any

import httpx

_LLM_TIMEOUT_SECONDS = 120.0
# logit 截断域，避免 p=0/1 时 logit 发散
_P_CLAMP = (1e-4, 1.0 - 1e-4)


class LlmUnavailable(Exception):
    """LLM 通道不可用（未配置 / 不可达 / 非 200）。调用方按降级矩阵处理。"""


def _settings():
    from app.config import get_settings

    return get_settings()


def llm_direct_ready() -> bool:
    """直连通道是否可用（配置齐备即视为可用，实际可达性在调用时判定）。"""
    s = _settings()
    return bool(s.llm_base_url and s.llm_model)


async def _gateway_chat(
    messages: list[dict[str, str]],
    *,
    temperature: float,
    max_tokens: int,
    timeout: float,
) -> dict[str, Any]:
    """Agent 通道：建线程 → runs/wait；解析最终消息文本。"""
    s = _settings()
    base = s.eai_base_url.rstrip("/")
    if not s.deerflow_internal_token:
        raise LlmUnavailable("LLM gateway 未配置 DEER_FLOW_INTERNAL_AUTH_TOKEN")
    headers = {
        "Content-Type": "application/json",
        "X-DeerFlow-Internal-Token": s.deerflow_internal_token,
        "X-DeerFlow-Owner-User-Id": "mateval-service",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            thread = await client.post(f"{base}/api/threads", json={"metadata": {"source": "mateval"}}, headers=headers)
            if thread.status_code >= 400:
                raise LlmUnavailable(f"LLM gateway 建线程失败（HTTP {thread.status_code}）")
            thread_id = str((thread.json() or {}).get("thread_id") or (thread.json() or {}).get("id") or "")
            if not thread_id:
                raise LlmUnavailable("LLM gateway 建线程返回缺少 thread_id")
            run = await client.post(
                f"{base}/api/threads/{thread_id}/runs/wait",
                json={
                    "input": {"messages": messages},
                    "config": {"temperature": temperature, "max_tokens": max_tokens},
                },
                headers=headers,
            )
    except httpx.HTTPError as exc:
        raise LlmUnavailable(f"LLM gateway 不可达：{type(exc).__name__}") from exc
    if run.status_code >= 400:
        raise LlmUnavailable(f"LLM gateway 运行失败（HTTP {run.status_code}）")
    body = run.json() or {}
    content = _extract_gateway_content(body)
    if not content:
        raise LlmUnavailable("LLM gateway 返回缺少消息内容")
    return {"content": content, "logprobs": None, "model": f"gateway:{s.llm_model or 'agent'}", "channel": "gateway"}


def _extract_gateway_content(body: dict[str, Any]) -> str:
    values = body.get("values") if isinstance(body.get("values"), dict) else body
    messages = values.get("messages") or body.get("messages") or []
    for message in reversed(messages):
        if not isinstance(message, dict):
            continue
        role = message.get("role") or (message.get("type") or "")
        if role not in ("assistant", "ai"):
            continue
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            parts = [p.get("text") for p in content if isinstance(p, dict) and p.get("text")]
            if parts:
                return "".join(parts)
    output = values.get("output")
    return output if isinstance(output, str) else ""


async def chat(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float = 0.0,
    max_tokens: int = 1024,
    json_mode: bool = False,
    logprobs: bool = False,
    top_logprobs: int = 0,
    timeout: float = _LLM_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """OpenAI 兼容补全；返回 {"content", "logprobs", "model", "channel"}。

    - logprobs=True 时返回 choices[0].logprobs.content（逐 token logprob，困惑度探针用）；
    - gateway 模式优先走 Agent 通道，失败回退 direct（结果标注 channel=direct-fallback）；
    - 未配置 / 不可达 / 非 200 → LlmUnavailable。
    """
    s = _settings()
    if s.llm_mode == "gateway":
        try:
            # 困惑度探针需要 logprobs，Agent 通道不提供 → 直接按不可用处理并回退直连
            if logprobs:
                raise LlmUnavailable("Agent 通道不返回 logprobs")
            return await _gateway_chat(messages, temperature=temperature, max_tokens=max_tokens, timeout=timeout)
        except LlmUnavailable:
            if not llm_direct_ready():
                raise
            entry = await _direct_chat(
                messages,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=json_mode,
                logprobs=logprobs,
                top_logprobs=top_logprobs,
                timeout=timeout,
            )
            entry["channel"] = "direct-fallback"
            return entry
    if not llm_direct_ready():
        raise LlmUnavailable("LLM 直连未配置（MATEVAL_LLM_BASE_URL / MATEVAL_LLM_MODEL 为空）")
    entry = await _direct_chat(
        messages,
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
        json_mode=json_mode,
        logprobs=logprobs,
        top_logprobs=top_logprobs,
        timeout=timeout,
    )
    entry["channel"] = "direct"
    return entry


async def _direct_chat(
    messages: list[dict[str, str]],
    *,
    model: str | None,
    temperature: float,
    max_tokens: int,
    json_mode: bool,
    logprobs: bool,
    top_logprobs: int,
    timeout: float,
) -> dict[str, Any]:
    s = _settings()
    payload: dict[str, Any] = {
        "model": model or s.llm_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if logprobs:
        payload["logprobs"] = True
        payload["top_logprobs"] = max(1, top_logprobs or 1)

    headers = {"Content-Type": "application/json"}
    if s.llm_api_key:
        headers["Authorization"] = f"Bearer {s.llm_api_key}"

    url = s.llm_base_url.rstrip("/") + "/chat/completions"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise LlmUnavailable(f"LLM 端点不可达：{type(exc).__name__}") from exc
    if resp.status_code != 200:
        raise LlmUnavailable(f"LLM 返回 HTTP {resp.status_code}")

    choice = (resp.json().get("choices") or [{}])[0]
    token_logprobs = None
    if logprobs:
        raw = choice.get("logprobs") or {}
        token_logprobs = [
            {"token": item.get("token"), "logprob": item.get("logprob")} for item in (raw.get("content") or [])
        ]
    return {
        "content": ((choice.get("message") or {}).get("content") or ""),
        "logprobs": token_logprobs,
        "model": resp.json().get("model") or payload["model"],
    }


def mean_logprob(entry: dict[str, Any]) -> float | None:
    """一次补全的平均 token logprob；无 token 明细返回 None。"""
    items = entry.get("logprobs") or []
    values = [item.get("logprob") for item in items if isinstance(item.get("logprob"), (int, float))]
    if not values:
        return None
    return sum(values) / len(values)


def perplexity(mean_lp: float) -> float:
    """平均 logprob（自然对数）→ 困惑度。"""
    import math

    return math.exp(-max(mean_lp, _P_CLAMP[0]))
