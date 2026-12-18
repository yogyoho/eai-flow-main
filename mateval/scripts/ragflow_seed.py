#!/usr/bin/env python3
"""把 MatEval 的指标与判定口径写入 RAGFlow，供报告解释检索引用（stdlib，无第三方依赖）。

幂等：同名知识库已存在则复用，同名文档已存在则不重复上传；`--reparse` 可强制重新解析。
解析完成后做一次检索自检，输出 dataset_id —— 把它写进 `MATEVAL_RAGFLOW_DATASET_ID`，
`POST /eval/reports/{id}/explain?with_citations=true` 就会带回 `citations[]`。

用法（宿主直跑，RAGFlow 端口映射在 9380）：

    RAGFLOW_API_KEY=... python mateval/scripts/ragflow_seed.py
    RAGFLOW_BASE_URL=http://ragflow:9380 RAGFLOW_API_KEY=... python mateval/scripts/ragflow_seed.py

选项：`--dataset-name`（默认 mateval-indicators）、`--doc`（默认 deploy/ragflow/mateval-indicators.md）、
`--embedding-model`（默认 bge-m3:latest@ollama@Ollama，须与 RAGFlow 已拉取的模型一致）、`--reparse`、
`--skip-parse`（只登记不解析）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

DEFAULT_DOC = Path(__file__).resolve().parents[1] / "deploy" / "ragflow" / "mateval-indicators.md"
DEFAULT_EMBEDDING = "bge-m3:latest@ollama@Ollama"
PARSE_DONE = "3"
PARSE_FAILED = "4"
DONE_INGESTION = {"COMPLETED", "SUCCESS", "SUCCEEDED"}
FAILED_INGESTION = {"FAILED", "CANCELED", "CANCELLED", "ERROR"}


def _ingestion_status(doc: dict) -> str:
    return str(doc.get("ingestion_status") or "").upper()


def _finished(doc: dict) -> bool:
    """RAGFlow 1.0 用 ingestion_status=COMPLETED + progress=1；旧版用 run='3'。两者都认。"""
    if _ingestion_status(doc) in DONE_INGESTION:
        return True
    if _ingestion_status(doc) in FAILED_INGESTION:
        return True
    if str(doc.get("run") or "") in (PARSE_DONE, PARSE_FAILED):
        return True
    return str(doc.get("status") or "") == "1" and doc.get("progress") == 1


def _base() -> str:
    return (os.environ.get("RAGFLOW_BASE_URL") or "http://localhost:9380").rstrip("/")


def _api_key() -> str:
    key = (os.environ.get("RAGFLOW_API_KEY") or "").strip()
    if not key:
        raise SystemExit("缺少 RAGFLOW_API_KEY（RAGFlow 页面 → 用户设置 → API Key）")
    return key


def call(method: str, path: str, *, data: bytes | None = None, content_type: str = "application/json") -> dict:
    """单次请求；RAGFlow 约定 `code == 0` 为成功，其余把 message 抛出来。"""
    req = urllib.request.Request(
        f"{_base()}{path}",
        data=data,
        headers={"Authorization": f"Bearer {_api_key()}", "Content-Type": content_type},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"RAGFlow HTTP {exc.code}：{detail}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"RAGFlow 不可达（{_base()}）：{exc.reason}") from exc
    if payload.get("code") not in (0, None):
        raise SystemExit(f"RAGFlow 返回失败：{payload.get('message') or payload}")
    return payload


def list_datasets() -> list[dict]:
    found: list[dict] = []
    page = 1
    while True:
        payload = call("GET", f"/api/v1/datasets?page={page}&page_size=100")
        items = payload.get("data") or []
        if not isinstance(items, list) or not items:
            break
        found.extend(item for item in items if isinstance(item, dict))
        if len(items) < 100:
            break
        page += 1
    return found


def create_dataset(name: str, embedding_model: str, description: str) -> dict:
    """按 RAGFlow 1.0 API 建库：`parse_type=1` 表示内置解析器，`parser_id=naive` 走通用分块。

    该版本创建接口对多余字段直接 400（没有 description），所以描述在创建后用 PUT 补。
    """
    body = {"name": name, "embedding_model": embedding_model, "parser_id": "naive", "parse_type": 1}
    payload = call("POST", "/api/v1/datasets", data=json.dumps(body).encode("utf-8"))
    data = payload.get("data")
    if not isinstance(data, dict) or not data.get("id"):
        raise SystemExit(f"创建知识库未返回 id：{payload}")
    dataset_id = str(data["id"])
    if description:
        # 描述是可选补充信息，失败不影响后续上传/解析。
        try:
            call("PUT", f"/api/v1/datasets/{dataset_id}", data=json.dumps({"description": description}).encode("utf-8"))
        except SystemExit as exc:
            print(f"  （描述写入失败，忽略：{exc}）")
    return data


def list_documents(dataset_id: str) -> list[dict]:
    found: list[dict] = []
    page = 1
    while True:
        payload = call("GET", f"/api/v1/datasets/{dataset_id}/documents?page={page}&size=100")
        data = payload.get("data")
        docs = data.get("docs", []) if isinstance(data, dict) else []
        if not isinstance(docs, list) or not docs:
            break
        found.extend(doc for doc in docs if isinstance(doc, dict))
        total = data.get("total") if isinstance(data, dict) else None
        if not isinstance(total, int) or page * 100 >= total:
            break
        page += 1
    return found


def upload_document(dataset_id: str, name: str, content: bytes) -> str:
    boundary = f"----mateval_seed_{uuid.uuid4().hex}"
    body = (
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: text/markdown; charset=utf-8\r\n\r\n"
        ).encode()
        + content
        + f"\r\n--{boundary}--\r\n".encode()
    )
    payload = call(
        "POST",
        f"/api/v1/datasets/{dataset_id}/documents",
        data=body,
        content_type=f"multipart/form-data; boundary={boundary}",
    )
    docs = payload.get("data")
    if isinstance(docs, list) and docs:
        docs = docs[0]
    doc_id = docs.get("id") if isinstance(docs, dict) else None
    if not doc_id:
        raise SystemExit(f"上传文档未返回 id：{payload}")
    return str(doc_id)


def parse_documents(dataset_id: str, doc_ids: list[str]) -> None:
    call(
        "POST",
        f"/api/v1/datasets/{dataset_id}/chunks",
        data=json.dumps({"document_ids": doc_ids}).encode("utf-8"),
    )


def wait_parsed(dataset_id: str, doc_name: str, *, timeout: int = 300) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        docs = list_documents(dataset_id)
        last = next((doc for doc in docs if doc.get("name") == doc_name), last)
        status = _ingestion_status(last) or f"run={last.get('run') or '-'}"
        print(
            f"  解析中 status={status} progress={last.get('progress') if last.get('progress') is not None else '-'}",
            flush=True,
        )
        if _ingestion_status(last) in FAILED_INGESTION or str(last.get("run") or "") == PARSE_FAILED:
            raise SystemExit(f"解析失败：{last.get('progress_msg') or last}")
        if _finished(last):
            return last
        time.sleep(3)
    raise SystemExit(f"解析超时（{timeout}s）：{last.get('progress_msg') or last}")


def retrieval_selftest(dataset_id: str, question: str, limit: int = 3) -> list[dict]:
    body = {"question": question, "dataset_ids": [dataset_id], "top_k": limit, "page_size": limit}
    payload = call("POST", "/api/v1/retrieval", data=json.dumps(body).encode("utf-8"))
    data = payload.get("data")
    chunks = (data or {}).get("chunks") if isinstance(data, dict) else None
    if not isinstance(chunks, list):
        chunks = (data or {}).get("records") if isinstance(data, dict) else []
    return [chunk for chunk in chunks or [] if isinstance(chunk, dict)]


def main() -> int:
    parser = argparse.ArgumentParser(description="把 MatEval 指标口径写入 RAGFlow 知识库")
    parser.add_argument("--dataset-name", default="mateval-indicators")
    parser.add_argument("--doc", default=str(DEFAULT_DOC))
    parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING)
    parser.add_argument("--reparse", action="store_true", help="文档已存在也重新解析")
    parser.add_argument("--skip-parse", action="store_true", help="只登记知识库与文档，不触发解析")
    args = parser.parse_args()

    doc_path = Path(args.doc)
    if not doc_path.is_file():
        raise SystemExit(f"找不到待写入文档：{doc_path}")
    content = doc_path.read_bytes()

    print(f"RAGFlow：{_base()}")
    dataset = next((item for item in list_datasets() if item.get("name") == args.dataset_name), None)
    if dataset is None:
        print(f"新建知识库：{args.dataset_name}（embedding={args.embedding_model}）")
        dataset = create_dataset(
            args.dataset_name, args.embedding_model, "MatEval 指标定义、聚合公式、门控与判定口径（解释引用源）"
        )
    else:
        print(f"复用知识库：{args.dataset_name}（{dataset.get('id')}）")
    dataset_id = str(dataset["id"])

    existing = next((doc for doc in list_documents(dataset_id) if doc.get("name") == doc_path.name), None)
    if existing is None:
        print(f"上传文档：{doc_path.name}（{len(content)} bytes）")
        doc_id = upload_document(dataset_id, doc_path.name, content)
    else:
        doc_id = str(existing.get("id") or "")
        print(f"文档已存在：{doc_path.name}（{doc_id}）")

    if not args.skip_parse and doc_id:
        needs_parse = args.reparse or existing is None or not _finished(existing or {})
        if needs_parse:
            print("触发解析 …")
            parse_documents(dataset_id, [doc_id])
            parsed = wait_parsed(dataset_id, doc_path.name)
            print(f"解析完成：chunk_count={parsed.get('chunk_count')} run={parsed.get('run')}")
        else:
            print("文档已解析，跳过（--reparse 可强制重跑）")

    chunks = retrieval_selftest(dataset_id, "总分如何计算，等级如何切分，门控命中怎么处理")
    print(f"检索自检：命中 {len(chunks)} 条")
    for index, chunk in enumerate(chunks, start=1):
        snippet = str(chunk.get("content") or chunk.get("content_with_weight") or "").strip().replace("\n", " ")
        print(f"  [{index}] score={chunk.get('similarity') or chunk.get('score')} {snippet[:80]}…")

    print("\n完成。部署时设置：")
    print(f"  MATEVAL_RAGFLOW_DATASET_ID={dataset_id}")
    print(f"  RAGFLOW_BASE_URL={_base()}")
    print("  RAGFLOW_API_KEY=<与本次调用相同>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
