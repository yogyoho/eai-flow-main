"""文档解析服务（DOC 生产端 P2）：抽取 → 硬门 → 落数据快照（复用 data 模块）。

- 抽取核在 ``app.common.doc_extract``（分流 / 防幻觉硬门 / 置信门）；
- 落库复用 ``data.service.create_snapshot``（append-only、绑定数据集指纹、自带审计
  与 commit）；抽取 0 字段 → 422 且不落产物（DOC 保持 N/A，转 P1 人工路径）；
- 权限与数据快照上传同款（``mateval:evaluate``），不新增权限面。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.common.doc_extract import parse_document
from app.common.errors import MODULE_DOC, biz


async def parse_and_attach(
    session: AsyncSession,
    *,
    ctx: RequestContext,
    request: Any | None,
    data: bytes,
    filename: str,
    dataset_id: str,
    modality: str = "mixed",
) -> dict[str, Any]:
    """解析文档并随数据快照落库；返回快照 + 产物 + 抽取披露。"""
    result = await parse_document(data, filename)
    if not result.has_parse:
        raise biz(
            MODULE_DOC,
            422,
            4,
            "抽取结果为空：字段未达置信门或文档不含可抽取内容，未落产物"
            "（可转 doc-engine 模板路径人工复核后经适配器上报）",
            [result.disclosure],
        )

    from app.modules.data import service as data_service
    from app.modules.data.schemas import SnapshotUploadIn

    body = SnapshotUploadIn(
        dataset_id=dataset_id,
        modality=modality,
        records=[{"text": "材料数据说明文档"}],
        metadata={
            "document_parse": result.document_parse,
            "producer": result.producer,
            "extraction": result.disclosure,
        },
    )
    snapshot = await data_service.create_snapshot(session, ctx=ctx, body=body, request=request, source="doc-parse")
    return {
        **snapshot,
        "producer": result.producer,
        "document_parse": result.document_parse,
        "extraction": result.disclosure,
    }
