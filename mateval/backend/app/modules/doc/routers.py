"""文档解析路由（前缀 /api/v1/doc；DOC 生产端 P2）。

权限：``POST /parse-and-attach`` 与数据快照上传同款（``mateval:evaluate``），
高值数据集由 data 模块的 ``_require_highvalue`` 把关；不新增权限点。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require
from app.common.errors import MODULE_DOC, biz
from app.common.responses import ok
from app.db.engine import get_db
from app.modules.doc import service

router = APIRouter(prefix="/api/v1/doc", tags=["文档解析"])


@router.post("/parse-and-attach")
async def parse_and_attach(
    request: Request,
    file: UploadFile = File(...),
    dataset_id: str = Form(...),
    modality: str = Form("mixed"),
    session: AsyncSession = Depends(get_db),
    ctx: RequestContext = Depends(require("mateval:evaluate")),
):
    """上传说明文档（docx/pdf）→ 解析为 document_parse → 随数据快照落库。

    返回快照 ID、产物与抽取披露（dropped / low_confidence / truncated），
    供前端渲染「哪些字段自动抽取、哪些需人工补」。
    """
    data = await file.read()
    if not data:
        raise biz(MODULE_DOC, 400, 1, "文件内容为空", [{"field": "file"}])
    return ok(
        await service.parse_and_attach(
            session,
            ctx=ctx,
            request=request,
            data=data,
            filename=file.filename or "document",
            dataset_id=dataset_id,
            modality=modality,
        )
    )
