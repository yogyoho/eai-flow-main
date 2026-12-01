"""RAGFlow 检索客户端的解析与降级口径（二期设计 §6.2）。

重点：不同 RAGFlow 版本返回的字段名不一致（content/content_with_weight/text、
document_name/document_keyword、page/page_no/positions），解析要宽容但不得编造；
未配置 → disabled、不可达/非 200 → unavailable，都不阻断解释正文。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.common import ragflow


def _settings(**overrides):
    base = {
        "ragflow_base_url": "http://ragflow.test",
        "ragflow_api_key": "key",
        "ragflow_dataset_id": "ds-1",
        "eai_timeout_seconds": 10,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self._payload = payload

    @property
    def text(self) -> str:
        return str(self._payload)[:200]

    def json(self) -> dict:
        return self._payload


class _FakeClient:
    def __init__(self, *, response: _FakeResponse | None = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[tuple[str, dict, dict]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> bool:
        return False

    async def post(self, url: str, json: dict, headers: dict) -> _FakeResponse:
        self.calls.append((url, json, headers))
        if self.error is not None:
            raise self.error
        assert self.response is not None
        return self.response


def _install(monkeypatch, client: _FakeClient, settings) -> None:
    monkeypatch.setattr(ragflow, "get_settings", lambda: settings)
    monkeypatch.setattr(ragflow.httpx, "AsyncClient", lambda **_: client)


def test_citation_prefers_content_and_reads_positions():
    chunk = {
        "content": "  片段正文  ",
        "content_with_weight": "加权后的片段",
        "document_keyword": "标准条款.pdf",
        "positions": [[7, 1, 2, 3, 4]],
        "similarity": 0.42,
    }
    citation = ragflow._citation(chunk)
    assert citation == {"doc": "标准条款.pdf", "page": 7, "snippet": "片段正文", "score": 0.42}


def test_citation_falls_back_when_only_weighted_content_exists():
    citation = ragflow._citation({"content_with_weight": "加权正文", "docnm_kwd": "b.txt", "page_no": 1})
    assert citation["snippet"] == "加权正文"
    assert citation["doc"] == "b.txt"
    assert citation["page"] == 1


def test_citation_accepts_doc_meta_page():
    chunk = {"text": "正文", "docnm_kwd": "a.md", "doc_meta": {"page_no": 3}}
    citation = ragflow._citation(chunk)
    assert citation["doc"] == "a.md"
    assert citation["page"] == 3


def test_retrieve_returns_disabled_without_configuration(monkeypatch):
    _install(monkeypatch, _FakeClient(), _settings(ragflow_dataset_id=""))
    citations, status = _run(ragflow.retrieve("问题"))
    assert (citations, status) == ([], "disabled")


def test_retrieve_builds_citations_from_chunks(monkeypatch):
    payload = {
        "code": 0,
        "data": {
            "chunks": [
                {"content": "总分按维度加权求和", "document_name": "指标.md", "page": 2, "score": 0.6},
                {"content": "", "document_name": "空.md"},
            ]
        },
    }
    client = _FakeClient(response=_FakeResponse(200, payload))
    _install(monkeypatch, client, _settings())

    citations, status = _run(ragflow.retrieve("总分怎么算"))

    assert status == "ok"
    assert citations == [{"doc": "指标.md", "page": 2, "snippet": "总分按维度加权求和", "score": 0.6}]
    url, body, headers = client.calls[0]
    assert url == "http://ragflow.test/api/v1/retrieval"
    assert body["dataset_ids"] == ["ds-1"] and body["top_k"] == 5
    assert headers["Authorization"] == "Bearer key"


def test_retrieve_http_error_is_unavailable(monkeypatch):
    client = _FakeClient(response=_FakeResponse(502, {"message": "bad gateway"}))
    _install(monkeypatch, client, _settings())
    citations, status = _run(ragflow.retrieve("问题"))
    assert (citations, status) == ([], "unavailable")


def test_retrieve_connection_error_is_unavailable(monkeypatch):
    client = _FakeClient(error=ragflow.httpx.ConnectError("boom"))
    _install(monkeypatch, client, _settings())
    citations, status = _run(ragflow.retrieve("问题"))
    assert (citations, status) == ([], "unavailable")


@pytest.mark.parametrize("data", [{}, {"chunks": []}, {"records": [{"content": "  "}]}])
def test_retrieve_without_usable_chunks_is_ok_and_empty(monkeypatch, data):
    _install(monkeypatch, _FakeClient(response=_FakeResponse(200, {"code": 0, "data": data})), _settings())
    citations, status = _run(ragflow.retrieve("问题"))
    assert citations == []
    assert status == "ok"


def _run(coro):
    import asyncio

    return asyncio.run(coro)
