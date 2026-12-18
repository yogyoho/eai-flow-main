"""DOC 生产端 P2 抽取核：非模板 docx / PDF → LLM 抽取 → document_parse。

复用面（零新基建）：
- docx 段落提取与模板映射复用 ``app.common.docx_parse``；
- OCR 复用 ``app.common.ocr.ocr_pdf``（仅 PDF，限流 2 并发 / 300s）；
- LLM 复用 ``app.common.llm.chat``（json_mode，gateway→direct 降级链）。

分流（``parse_document``）：
- docx 命中模板契约（basic/content 至少一项可辨）→ ``docx_parse`` 确定性解析，
  producer="doc-engine"，**不调 LLM**（零成本零幻觉，与 P1 产物同构）；
- docx 未命中 / PDF → 全文文本 → LLM 单次抽取，producer="ocr_llm"。

防幻觉硬门与置信门（本模块的核心口径）：
- LLM 逐字段附原文引用 ``quote`` 与置信度 ``confidence``；服务端做归一化子串匹配，
  匹配失败的值**直接丢弃**并写入 ``disclosure.dropped_fields``——模型猜的值进不了产物；
- ``confidence < CONFIDENCE_THRESHOLD`` 的字段不落产物，写入 ``low_confidence_fields``
  （低置信是生产端能力缺陷：少给分，不给错分）；
- 抽取 0 字段 → ``document_parse`` 为空，调用方**不得落快照**（DOC 保持 N/A，转人工）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.common.docx_parse import (
    MAX_SECTION_CHARS,
    TEMPLATE_PLACEHOLDERS,
    build_document_parse,
    parse_paragraphs,
)
from app.common.errors import MODULE_DOC, biz

CONFIDENCE_THRESHOLD = 0.60
MAX_EXTRACT_CHARS = 12000
MAX_BASIC_VALUE_CHARS = 200

BASIC_FIELD_HINTS: dict[str, str] = {
    "title": "文档标题或数据集名称",
    "material_system": "材料体系（如镍基高温合金、Q690D）",
    "process": "制备工艺（如热等静压、固溶时效）",
    "test_standard": "测试标准（如 GB/T 228.1-2021）",
    "version": "版本号",
    "owner": "责任人或负责单位",
}
CONTENT_SECTION_HINTS: dict[str, str] = {
    "composition": "成分（组成、配比、关键约束）",
    "process": "工艺（流程、关键参数）",
    "performance": "性能（关键性能数据、测试结果）",
    "conclusion": "结论（适用性与使用限制）",
}

EXTRACT_SYSTEM_PROMPT = (
    "你是材料数据说明文档的结构化抽取器。只允许抽取文本中真实存在的内容："
    "逐字段附上原文引用 quote（原样摘录，不要改写）与置信度 confidence（0~1）；"
    "文本中没有的信息一律省略该字段，禁止编造、推断或补全；只输出 JSON。"
)

_PUNCT_RE = re.compile(
    r"[\s，。；：、（）()【】\[\]「」『』\"'“”‘’《》<>\-—·．.!?,;:]*",
)


def _normalize(text: str) -> str:
    """归一化（去空白与常见标点、小写），供 quote 子串匹配。"""
    return _PUNCT_RE.sub("", text).lower()


# 占位提示的归一化形态：LLM 把模板占位说明当"内容"抽出来时在此拦下（占位不是数据）。
_PLACEHOLDER_NORMS = frozenset(_normalize(p) for p in TEMPLATE_PLACEHOLDERS)


def _is_placeholder(value: str) -> bool:
    return _normalize(value) in _PLACEHOLDER_NORMS


def _llm_chat_default():
    from app.common.llm import chat

    return chat


def _ocr_pdf_default(data: bytes, *, filename: str):
    from app.common.ocr import ocr_pdf

    return ocr_pdf(data, filename=filename)


@dataclass
class ParseResult:
    """一次解析的产物与披露。``document_parse`` 为空即抽取失败，不得落快照。"""

    document_parse: dict[str, Any]
    producer: str
    disclosure: dict[str, Any] = field(default_factory=dict)

    @property
    def has_parse(self) -> bool:
        return bool(self.document_parse)


async def parse_document(data: bytes, filename: str, *, ocr_fn=None, chat_fn=None) -> ParseResult:
    """按文件类型分流：docx 模板命中走确定性解析，否则走 OCR/LLM 抽取。"""
    if data.startswith(b"PK"):
        paragraphs = parse_paragraphs(data)
        parse = build_document_parse(paragraphs)
        if parse:
            return ParseResult(
                parse,
                "doc-engine",
                {"path": "template_contract", "paragraphs": len(paragraphs)},
            )
        text = "\n".join(p.text for p in paragraphs if p.text)
        if not text.strip():
            raise biz(MODULE_DOC, 422, 3, "docx 中没有可提取文本（空文档或纯图片）")
        return await extract_from_text(text, chat_fn=chat_fn, ocr_pages=0)
    if data.startswith(b"%PDF"):
        ocr = await (ocr_fn or _ocr_pdf_default)(data, filename=filename)
        text = ocr.text
        if not text.strip():
            raise biz(MODULE_DOC, 422, 3, "OCR 未提取到文本（可能是纯扫描图像或空文档）")
        return await extract_from_text(text, chat_fn=chat_fn, ocr_pages=len(ocr.pages))
    raise biz(MODULE_DOC, 400, 2, "仅支持 docx / pdf 文件", [{"field": "file", "got": filename}])


def _parse_llm_json(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise biz(MODULE_DOC, 502, 2, "LLM 输出不是合法 JSON（不重试、不猜值）", [{"content": content[:200]}]) from exc
    if not isinstance(parsed, dict):
        raise biz(MODULE_DOC, 502, 2, "LLM 输出 JSON 不是对象")
    return parsed


def _gate_entry(entry: Any, normalized_source: str, *, dropped: list[str], low: list[str], key: str) -> str | None:
    """单字段硬门：quote 须命中原文（归一化子串）且置信达阈值；返回 value 或 None。"""
    if isinstance(entry, str):
        value, quote, confidence = entry, entry, None
    elif isinstance(entry, dict):
        value = entry.get("value")
        quote = entry.get("quote") or value
        confidence = entry.get("confidence")
    else:
        dropped.append(key)
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()[:MAX_SECTION_CHARS]
    if _is_placeholder(value):
        low.append(key)
        return None
    quote = quote if isinstance(quote, str) and quote.strip() else value
    if _normalize(quote) not in normalized_source:
        dropped.append(key)
        return None
    if confidence is not None and float(confidence) < CONFIDENCE_THRESHOLD:
        low.append(key)
        return None
    return value


def _extract_prompt(text: str) -> str:
    basic_lines = "\n".join(f"  - basic.{k}：{hint}" for k, hint in BASIC_FIELD_HINTS.items())
    content_lines = "\n".join(f"  - content.{k}：{hint}" for k, hint in CONTENT_SECTION_HINTS.items())
    return (
        "从以下材料数据说明文档文本中抽取字段。\n"
        f"字段清单：\n{basic_lines}\n{content_lines}\n\n"
        "输出 JSON（缺失字段省略键）：\n"
        '{"basic": {"<字段>": {"value": "...", "quote": "原文引用", "confidence": 0.9}}, '
        '"content": {"<章节>": {"value": "...", "quote": "原文引用", "confidence": 0.9}}}\n\n'
        "【文档文本开始】\n"
        f"{text}\n"
        "【文档文本结束】"
    )


async def extract_from_text(text: str, *, chat_fn=None, ocr_pages: int = 0) -> ParseResult:
    """全文文本 → LLM 单次抽取 → 硬门 + 置信门 → document_parse。"""
    chat = chat_fn or _llm_chat_default()
    truncated = len(text) > MAX_EXTRACT_CHARS
    input_text = text[:MAX_EXTRACT_CHARS]
    messages = [
        {"role": "system", "content": EXTRACT_SYSTEM_PROMPT},
        {"role": "user", "content": _extract_prompt(input_text)},
    ]
    entry = await chat(messages, json_mode=True, temperature=0.0, max_tokens=2000)
    extracted = _parse_llm_json(str(entry.get("content") or ""))

    normalized_source = _normalize(input_text)
    dropped: list[str] = []
    low: list[str] = []
    basic: dict[str, str] = {}
    content: dict[str, str] = {}

    raw_basic = extracted.get("basic")
    if isinstance(raw_basic, dict):
        for key, item in raw_basic.items():
            if key not in BASIC_FIELD_HINTS:
                continue
            value = _gate_entry(item, normalized_source, dropped=dropped, low=low, key=f"basic.{key}")
            if value:
                basic[key] = value[:MAX_BASIC_VALUE_CHARS]

    raw_content = extracted.get("content")
    if isinstance(raw_content, dict):
        for key, item in raw_content.items():
            if key not in CONTENT_SECTION_HINTS:
                continue
            value = _gate_entry(item, normalized_source, dropped=dropped, low=low, key=f"content.{key}")
            if value:
                content[key] = value

    document_parse: dict[str, Any] = {}
    if basic:
        document_parse["basic"] = basic
    if content:
        document_parse["content"] = content
    disclosure = {
        "path": "ocr_llm",
        "dropped_fields": dropped,
        "low_confidence_fields": low,
        "truncated": truncated,
        "input_chars": len(input_text),
        "ocr_pages": ocr_pages,
        "llm_channel": entry.get("channel"),
    }
    return ParseResult(document_parse, "ocr_llm", disclosure)
