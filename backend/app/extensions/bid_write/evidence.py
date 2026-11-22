"""证据引用契约（P0-4，2026-11-22）。

统一形：``{"path": str, "quote": str, "page": int | None}``。
- path 必须是可追溯来源标识：``ent:<素材实体 id>`` / ``doc:<文档 id>`` /
  ``sec:<章节 id>`` / ``tender`` 或 ``tender.<字段>``。
- quote 必须是非空原文引文；page 有值时必须是正整数。
- ``ent:`` 引用必须能在本任务素材实体表中解析；``doc:`` 引文必须在已解析
  招标文件原文（及指定页）中逐字命中；``sec:`` / ``tender.*`` 做来源存在性
  与结构约束，避免把未登记的自由文本当成证据。

写入口（矩阵 PATCH / 素材 CRUD）用 Pydantic 模型拒收旧字符串；执行器
（SK-RT-007 / 编辑器锚点）复用本模块的纯函数，保证同一条契约不漂移。
"""

from __future__ import annotations

import re
from typing import Any

EVIDENCE_PATH_RE = re.compile(r"^(?:(?:ent|doc|sec):\S+|tender(?:\.[A-Za-z0-9_]+)*)$")
_EVIDENCE_SPACE_RE = re.compile(r"\s+")


def normalize_evidence_text(text: Any) -> str:
    """原文比对口径：去空白后再比较，避免 PDF/Word 换行差异造成假失败。"""
    return _EVIDENCE_SPACE_RE.sub("", str(text or ""))


def evidence_ref_problem(
    ref: Any,
    entities: dict | None = None,
    tender: dict | None = None,
    sources: dict | None = None,
) -> str | None:
    """返回单条引用的首个问题；合法返回 None。"""
    if not isinstance(ref, dict):
        return "引用必须是对象（path/quote/page）"
    path = str(ref.get("path") or "").strip()
    quote = str(ref.get("quote") or "").strip()
    if not path:
        return "path 为空"
    if not EVIDENCE_PATH_RE.fullmatch(path):
        return f"path 格式非法（需 ent:/doc:/sec:/tender.*）: {path}"
    if not quote:
        return "quote 为空"
    page = ref.get("page")
    if page is not None and (isinstance(page, bool) or not isinstance(page, int) or page < 1):
        return "page 必须为正整数"
    if path.startswith("ent:") and entities is not None and path not in entities:
        return f"素材实体不存在: {path}"
    if path.startswith("tender.") and tender is not None and path not in tender:
        return f"招标字段不存在: {path}"
    if path.startswith("doc:") and sources is not None:
        doc_id = path[4:]
        texts = sources.get("texts") or {}
        full_text = texts.get(doc_id)
        if full_text is None:
            return f"文档不存在: {doc_id}"
        if normalize_evidence_text(quote) not in normalize_evidence_text(full_text):
            return f"引文未在文档 {doc_id} 原文中出现"
        if page is not None:
            page_text = ((sources.get("pages") or {}).get(doc_id) or {}).get(page)
            if page_text is None:
                return f"文档 {doc_id} 没有第 {page} 页文本"
            if normalize_evidence_text(quote) not in normalize_evidence_text(page_text):
                return f"引文不在文档 {doc_id} 第 {page} 页"
    return None


def evidence_refs_problem(
    refs: Any,
    entities: dict | None = None,
    tender: dict | None = None,
    sources: dict | None = None,
    *,
    require_nonempty: bool = True,
) -> str | None:
    """返回整组引用的首个问题；行级证据默认要求非空。"""
    if not isinstance(refs, list):
        return "evidence_refs 必须是数组"
    if require_nonempty and not refs:
        return "evidence_refs 为空"
    for index, ref in enumerate(refs, 1):
        problem = evidence_ref_problem(ref, entities, tender, sources)
        if problem:
            return f"第 {index} 条{problem}"
    return None


def evidence_refs_verified(refs: Any) -> bool:
    """素材「有佐证」：至少一条且每条都通过结构校验。"""
    return (
        bool(refs)
        and evidence_refs_problem(
            refs,
            require_nonempty=False,
        )
        is None
    )
