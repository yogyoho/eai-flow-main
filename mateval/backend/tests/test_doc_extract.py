"""DOC 生产端 P2 抽取核：路径分流、防幻觉硬门、置信门与 API 落库。

LLM / OCR 全部用替身（不依赖真实服务）；模板 docx 复用 test_docx_parse 的最小
OOXML 构造器。口径：模板命中走确定性解析不调 LLM；抽取值须过 quote 硬门与置信门；
0 字段不落产物；API 把产物随快照落库并回传披露。
"""

from __future__ import annotations

import json

import pytest

from app.common.doc_extract import parse_document
from app.common.errors import BizError

H = {"X-Internal-Auth": "mateval-test-internal-token"}

from tests.test_docx_parse import _docx, _filled_template_paragraphs, _paragraph_xml  # noqa: E402


def _fake_chat(payload: dict | str, channel: str = "direct"):
    async def _chat(messages, **kwargs):
        assert kwargs.get("json_mode") is True, "抽取必须走 json_mode"
        content = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        return {"content": content, "logprobs": None, "model": "test", "channel": channel}

    return _chat


def _llm_payload(**overrides) -> dict:
    base = {
        "basic": {
            "title": {"value": "镍基高温合金试验报告", "quote": "镍基高温合金试验报告", "confidence": 0.95},
        },
        "content": {
            "conclusion": {"value": "数据适用于室温力学性能评价", "quote": "适用于室温力学性能评价", "confidence": 0.9},
        },
    }
    base.update(overrides)
    return base


def _non_template_docx() -> bytes:
    return _docx(
        [
            _paragraph_xml("试验报告"),
            _paragraph_xml("本报告针对镍基高温合金试验报告给出结果。"),
            _paragraph_xml("数据适用于室温力学性能评价。"),
        ]
    )


class TestPathSplit:
    async def test_template_docx_is_deterministic_and_never_calls_llm(self):
        async def _forbidden(*args, **kwargs):
            raise AssertionError("模板命中不得调用 LLM")

        result = await parse_document(_docx(_filled_template_paragraphs()), "doc.docx", chat_fn=_forbidden)

        assert result.producer == "doc-engine"
        assert result.has_parse
        assert result.disclosure["path"] == "template_contract"

    async def test_non_template_docx_goes_llm(self):
        calls: list[list] = []

        async def _chat(messages, **kwargs):
            calls.append(messages)
            return await _fake_chat(_llm_payload())(messages, **kwargs)

        result = await parse_document(_non_template_docx(), "doc.docx", chat_fn=_chat)

        assert result.producer == "ocr_llm"
        assert result.document_parse["basic"]["title"] == "镍基高温合金试验报告"
        assert calls, "非模板 docx 必须经 LLM 抽取"

    async def test_pdf_goes_ocr_then_llm(self):
        from app.common.ocr import OcrResult

        async def _fake_ocr(data, *, filename):
            assert data.startswith(b"%PDF")
            return OcrResult(text="试验报告：镍基高温合金试验报告。适用于室温力学性能评价。", pages=[{"page_no": 1}])

        result = await parse_document(b"%PDF-1.4 fake", "doc.pdf", ocr_fn=_fake_ocr, chat_fn=_fake_chat(_llm_payload()))

        assert result.has_parse
        assert result.disclosure["ocr_pages"] == 1

    async def test_unsupported_type_is_rejected(self):
        with pytest.raises(BizError):
            await parse_document(b"plain text", "doc.txt")


class TestHardGate:
    async def test_unmatched_quote_is_dropped(self):
        payload = _llm_payload(
            basic={
                "title": {"value": "编造的标题", "quote": "原文里没有这句话", "confidence": 0.99},
            }
        )

        result = await parse_document(_non_template_docx(), "doc.docx", chat_fn=_fake_chat(payload))

        assert "title" not in result.document_parse.get("basic", {}), "quote 不在原文的值不得落产物"
        assert "basic.title" in result.disclosure["dropped_fields"]

    async def test_low_confidence_is_dropped_and_disclosed(self):
        payload = _llm_payload(
            content={
                "conclusion": {
                    "value": "数据适用于室温力学性能评价",
                    "quote": "适用于室温力学性能评价",
                    "confidence": 0.3,
                },
            }
        )

        result = await parse_document(_non_template_docx(), "doc.docx", chat_fn=_fake_chat(payload))

        assert "conclusion" not in result.document_parse.get("content", {}), "低置信字段不落产物"
        assert "content.conclusion" in result.disclosure["low_confidence_fields"]

    async def test_all_low_confidence_yields_empty_parse(self):
        payload = {
            "basic": {"title": {"value": "镍基高温合金试验报告", "quote": "镍基高温合金试验报告", "confidence": 0.1}},
        }

        result = await parse_document(_non_template_docx(), "doc.docx", chat_fn=_fake_chat(payload))

        assert not result.has_parse, "0 个可信字段 → 不落产物（DOC 保持 N/A）"

    async def test_invalid_llm_json_fails(self):
        async def _bad_chat(messages, **kwargs):
            return {"content": "这不是 JSON", "channel": "direct"}

        with pytest.raises(BizError):
            await parse_document(_non_template_docx(), "doc.docx", chat_fn=_bad_chat)

    async def test_input_truncation_is_disclosed(self):
        seen: dict = {}

        async def _chat(messages, **kwargs):
            seen["text"] = messages[-1]["content"]
            return await _fake_chat(_llm_payload())(messages, **kwargs)

        long_text = "很长的文档内容" * 3000  # > 12000 字符
        result = await parse_document(_docx([_paragraph_xml(long_text)]), "doc.docx", chat_fn=_chat)

        assert result.disclosure["truncated"] is True
        assert result.disclosure["input_chars"] == 12000

    async def test_template_placeholder_extracted_by_llm_is_rejected(self):
        """LLM 把模板占位说明抽成内容 → 在硬门拦下（占位不是数据）。"""
        payload = _llm_payload(
            content={
                "composition": {
                    "value": "(成分组成、配比与关键约束描述)",
                    "quote": "(成分组成、配比与关键约束描述)",
                    "confidence": 0.99,
                },
            }
        )

        result = await parse_document(_non_template_docx(), "doc.docx", chat_fn=_fake_chat(payload))

        assert "composition" not in result.document_parse.get("content", {})
        assert "content.composition" in result.disclosure["low_confidence_fields"]


# ── API：落库与回传披露 ────────────────────────────────────────────────────


def _dataset(client) -> str:
    import uuid

    suffix = uuid.uuid4().hex[:10]
    node = client.post(
        "/api/v1/ops/nodes",
        json={"node_id": f"docp2-{suffix}", "name": "P2 解析节点", "kind": "node", "domains": ["前沿材料"]},
        headers=H,
    ).json()["data"]
    ds = client.post(
        "/api/v1/trace/datasets",
        json={
            "node_id": node["node_id"],
            "domain": "frontier",
            "title": f"P2 解析数据集 {suffix}",
            "data_class": "internal",
            "fingerprint": "sha256:" + suffix.ljust(64, "0"),
        },
        headers=H,
    ).json()["data"]
    return ds["dataset_id"]


class TestApi:
    def test_parse_and_attach_creates_snapshot_with_document_parse(self, client):
        dataset_id = _dataset(client)
        resp = client.post(
            "/api/v1/doc/parse-and-attach",
            files={"file": ("doc.docx", _docx(_filled_template_paragraphs()), "application/octet-stream")},
            data={"dataset_id": dataset_id},
            headers=H,
        )
        assert resp.status_code in (200, 201), resp.text
        data = resp.json()["data"]
        assert data["producer"] == "doc-engine"
        assert data["document_parse"]["basic"]["title"] == "镍基高温合金力学性能数据集"

        snapshot_id = data["snapshot_id"]
        detail = client.get(f"/api/v1/data/snapshots/{snapshot_id}", headers=H).json()["data"]
        assert detail["metadata"]["document_parse"]["basic"]["title"] == "镍基高温合金力学性能数据集"
        assert detail["metadata"]["producer"] == "doc-engine"

    def test_empty_extract_is_rejected_without_snapshot(self, client, monkeypatch):
        dataset_id = _dataset(client)

        async def _low_chat(messages, **kwargs):
            payload = {"basic": {"title": {"value": "x", "quote": "x", "confidence": 0.1}}}
            return {"content": json.dumps(payload), "channel": "direct"}

        from app.common import doc_extract

        monkeypatch.setattr(doc_extract, "_llm_chat_default", lambda: _low_chat)

        resp = client.post(
            "/api/v1/doc/parse-and-attach",
            files={"file": ("doc.docx", _non_template_docx(), "application/octet-stream")},
            data={"dataset_id": dataset_id},
            headers=H,
        )
        assert resp.status_code == 422, resp.text
        assert "未落产物" in resp.text
