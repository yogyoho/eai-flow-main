"""bid_write 工作台 API(批十九 T5)——挂 gateway ``/api/extensions/bid-write``:

  POST /tasks                       multipart 上传招标文件建任务(后台直推 advance)
  GET  /tasks                       任务列表(owner 过滤)
  GET  /tasks/{id}                  任务详情(含 progress)
  GET  /tasks/{id}/matrix           响应矩阵行(F1;labels=词汇表回显)
  PATCH /tasks/{id}/matrix/{clause_id}  行级人工卡点(strategy/status/note;
                                    ★行 negative 直通 422;blocked 行未确认前
                                    禁跳 confirmed)
  GET  /tasks/{id}/gaps             缺口三态(F2;M0 素材库缺位→全部「无对应素材」,
                                    诚实伪零,素材六类实体批二十兑现)+断言维度
                                    (M1-c:最近执行行 pending/skipped/门禁裁决)
  POST /tasks/{id}/assert           编辑器真执行器(批三十;只读 AST→任务 ctx→43 条断言,
                                    不落 skill_run;422=ast 根非法/row_id 重复)
  GET  /tasks/{id}/approval         最新修订 + workflow subject 审批实例(owner/审批人可读)
  POST /tasks/{id}/approval/submit  冻结正文修订并启动审批(owner;409=待审批/已批准/哈希不符)
  POST /tasks/{id}/approval/action  指定审批人批准/驳回(403=非审批人;409=重复动作)
  GET  /tasks/{id}/revisions        修订账本(不含 AST)
  GET  /tasks/{id}/revisions/{rid}  单条修订(含 AST;hash_ok 发现篡改)

owner 隔离:与 bid_review/routers.py 同款模块级 current_owner(require_permission)。
"""

import asyncio
import logging
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.extensions.auth.middleware import require_permission
from app.extensions.bid_review import parse
from app.extensions.bid_write import (
    approval,
    contracts,
    crud,
    export,
    schemas,
    worker,
)
from app.extensions.bid_write.evidence import evidence_refs_verified
from app.extensions.bid_write.executor.models import SkillRun as _SkillRun  # noqa: F401 — import 注册共享 Base metadata(bug-4303 律)
from app.extensions.database import get_db
from app.extensions.schemas import CurrentUser

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/extensions/bid-write", tags=["Bid Write"])


async def current_owner(user: CurrentUser = Depends(require_permission("system:access"))) -> str:
    return str(user.id)


async def _task_for_read(db: AsyncSession, task_id: str, user_id: str):
    """Task owner or an assigned bid-write reviewer may read the workbench.

    Mutation endpoints keep using ``crud.get_task`` (owner-only).
    """

    task = await crud.get_task_by_id(db, task_id)
    if task is None:
        return None
    if task.owner_id == user_id:
        return task
    if await crud.user_is_bid_write_reviewer(db, task_id, user_id):
        return task
    return None


def _matrix_row_out(row, task):
    """读取投影：旧任务矩阵行缺少 conf/verified 时，从任务的抽取快照回填展示。

    这里只做读取层兼容，不回写历史数据库，避免 GET 请求产生副作用；新任务在
    matrix.assemble_matrix 装配时已直接写入这两个字段。
    """

    out = schemas.MatrixRowOut.model_validate(row)
    meta = task.engine_meta if isinstance(task.engine_meta, dict) else {}
    raw_conf = meta.get("fields_conf")
    fields_conf = raw_conf if isinstance(raw_conf, dict) else {}
    entry = fields_conf.get(row.source_path) or {}
    conf = out.conf
    if conf is None:
        source_conf = entry.get("conf")
        if isinstance(source_conf, (int, float)) and not isinstance(source_conf, bool):
            conf = float(source_conf)
    verified = out.verified or bool(entry.get("verified"))
    if conf == out.conf and verified == out.verified:
        return out
    return out.model_copy(update={"conf": conf, "verified": verified})


def _enqueue(task) -> None:
    """后台直推(模块级,测试打桩点):POST /tasks 返回前起后台 advance。"""
    asyncio.create_task(_advance_background(task.id, task.owner_id))


async def _advance_background(task_id: str, owner_id: str) -> None:
    from app.extensions.database import get_session_factory

    factory = get_session_factory()
    async with factory() as db:
        try:
            task = await crud.get_task(db, task_id, owner_id)
            if task is None:
                return
            await worker.advance_write_task(db, task_id, owner_id)
        except Exception as exc:
            logger.exception("bid_write task %s background advance crashed", task_id)
            await worker._infra_fail(task_id, exc, owner_hint=owner_id)


@router.post("/tasks", response_model=schemas.WriteTaskOut)
async def create_task(
    tender_files: list[UploadFile] = File(...),
    project_name: str = Form(""),
    lot_name: str = Form(""),
    tender_no: str = Form(""),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(current_owner),
):
    """创建商务写作任务(仅招标文件;投标稿属审查模块)。上传字节复用 bid_review
    parse.save_raw(raw 不进 DB),worker 解析链同款。空上传 422(FastAPI File 必填)。"""
    task = await crud.create_task(
        db,
        owner_id=owner_id,
        project_name=project_name.strip() or None,
        lot_name=lot_name.strip() or None,
        tender_no=tender_no.strip() or None,
    )
    entries = []
    for f in tender_files:
        entries.append(parse.save_raw(owner_id, task.id, "tender", f.filename or "tender-doc", await f.read()))
    meta = dict(task.engine_meta or {})
    meta["docs"] = entries
    meta["schema_version"] = contracts.SCHEMA_VERSION
    task.engine_meta = meta  # 重新赋值以标记 JSON 列 dirty
    await db.commit()
    await db.refresh(task)
    _enqueue(task)
    return task


async def _task_out_with_matrix_counts(db: AsyncSession, task, owner_id: str):
    """列表与详情共用同一计数口径;详情缺计数会让导出门禁误报「暂无数据」。"""
    out = schemas.WriteTaskOut.model_validate(task)
    rows = await crud.list_matrix(db, task_id=task.id, owner_id=owner_id)
    out.engine_meta = {
        **out.engine_meta,
        "matrix_counts": {
            "total": len(rows),
            "star": sum(1 for r in rows if r.star),
            "blocked": sum(1 for r in rows if r.status == "blocked"),
        },
    }
    return out


@router.get("/tasks")
async def list_tasks(db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    tasks = await crud.list_tasks(db, owner_id=owner_id)
    items = [await _task_out_with_matrix_counts(db, t, owner_id) for t in tasks]
    return {"items": items}


@router.get("/tasks/{task_id}", response_model=schemas.WriteTaskOut)
async def get_task(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return await _task_out_with_matrix_counts(db, task, owner_id)


@router.get("/tasks/{task_id}/matrix")
async def get_matrix(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    rows = await crud.list_matrix(db, task_id=task_id, owner_id=task.owner_id)
    return {
        "items": [_matrix_row_out(r, task) for r in rows],
        "schema_version": contracts.SCHEMA_VERSION,
        "vocab": {"strategies": contracts.MATRIX_STRATEGIES, "statuses": contracts.MATRIX_STATUSES, "kinds": contracts.ROW_KINDS},
    }


@router.patch("/tasks/{task_id}/matrix/{clause_id}")
async def patch_matrix_row(task_id: str, clause_id: str, body: schemas.MatrixRowPatch, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """行级人工卡点(F1 确认面):strategy/status/note/target_section/evidence_refs
    单行推进。校验:① strategy/status 枚举 422;② star 行 negative 必须带 note
    (无理由负偏离 422——规格 SK-RT-005 偏离闭环的前置);③ blocked 行直接
    confirmed 422(解阻须先补 note 再确认?M0 口径:确认即解阻,blocked→confirmed
    合法但必须带 note——低置信行无凭据确认=把裁决推给下游,422)。"""
    task = await crud.get_task(db, task_id=task_id, owner_id=owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    row = await crud.get_row(db, task_id=task_id, clause_id=clause_id, owner_id=owner_id)
    if row is None:
        raise HTTPException(status_code=404, detail="矩阵行不存在")
    if body.strategy is not None and body.strategy not in contracts.MATRIX_STRATEGIES:
        raise HTTPException(status_code=422, detail=f"strategy 非法:{body.strategy}(合法:{contracts.MATRIX_STRATEGIES})")
    if body.status is not None and body.status not in contracts.MATRIX_STATUSES:
        raise HTTPException(status_code=422, detail=f"status 非法:{body.status}(合法:{contracts.MATRIX_STATUSES})")
    if body.strategy == "negative" and row.star and not (body.note or "").strip() and not (row.note or "").strip():
        raise HTTPException(status_code=422, detail="★条款负偏离必须给偏离理由与替代方案(note)")
    if row.status == "blocked" and body.status == "confirmed" and not (body.note or "").strip():
        raise HTTPException(status_code=422, detail="该记录待人工核对，确认须填写核对依据（note）")
    if body.strategy is not None:
        row.strategy = body.strategy
    if body.status is not None:
        row.status = body.status
    if body.target_section is not None:
        row.target_section = body.target_section.strip()
    if body.note is not None:
        row.note = body.note
    if body.evidence_refs is not None:
        row.evidence_refs = [ref.model_dump() for ref in body.evidence_refs]
    await db.commit()
    await db.refresh(row)
    return _matrix_row_out(row, task)


@router.get("/tasks/{task_id}/gaps")
async def get_gaps(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """缺口三态(F2;M0 素材库缺位→要求面全部「无对应素材」,诚实伪零:
    有且可佐证/有但缺佐证两态在素材六类实体批二十落地后按 entity_ref 反查兑现)
    + 断言维度(批二十 M1-c):最近一次执行行的待补清单/SKIPPED 注记/门禁裁决;
    未执行过断言=断言维度 null(不造空绿)。"""
    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    owner_id = task.owner_id
    rows = await crud.list_matrix(db, task_id=task_id, owner_id=owner_id)
    # 批廿二 P1-α:素材三态兑现——attachment 行与 owner 素材库做名归一包含匹配
    # (att 行 requirement=「no=.. name=.. clause=..」拼接摘录,故用包含而非全等;
    # 与 attachment_index 名归一同律);verifiable=bool(evidence_refs) 派生;
    # clause 行素材不适用(material_state=null)。
    ents = await crud.list_material(db, owner_id)

    def _norm(s: str) -> str:
        return "".join(str(s or "").split()).lower()

    def _state(requirement: str):
        req = _norm(requirement)
        for e in ents:
            n = _norm(e.name)
            if n and (n in req or req in n):
                return ("有且可佐证" if evidence_refs_verified(e.evidence_refs) else "有但缺佐证"), f"ent:{e.id}"
        return "无对应素材", None

    items = []
    ready = 0
    for r in rows:
        if r.kind not in ("attachment", "clause"):
            continue
        if r.kind == "attachment":
            state, ref = _state(r.requirement)
            ready += state == "有且可佐证"
        else:
            state, ref = None, None
        items.append({"clause_id": r.clause_id, "kind": r.kind, "requirement": r.requirement, "star": r.star, "status": r.status, "material_state": state, "entity_ref": ref, "evidence_refs": r.evidence_refs})

    from app.extensions.bid_write.executor import report as exec_report

    run = await crud.latest_skill_run(db, task_id=task_id, owner_id=owner_id)
    assertions = None
    if run is not None:
        results = (run.verdict or {}).get("results") or []
        assertions = {
            "run_at": run.created_at.isoformat() if run.created_at else None,
            "skills": run.skills,
            "schema_version": run.schema_version,
            "blocked": run.blocked,
            "pending": exec_report.pending_from(results),
            "skipped": exec_report.skipped_from(results),
        }
    att = [i for i in items if i["kind"] == "attachment"]
    return {
        "items": items,
        "summary": {
            "total": len(items),
            "material_ready": ready,
            "material_missing": sum(1 for i in att if i["material_state"] == "无对应素材"),
            "material_unverified": sum(1 for i in att if i["material_state"] == "有但缺佐证"),
            "pending_note": "素材三态=有且可佐证/有但缺佐证/无对应素材(P1-α 兑现;素材库 /materials 维护)",
        },
        "assertions": assertions,
    }


def _write_doc_entry(task, doc_id: str) -> dict | None:
    return next((e for e in (task.engine_meta or {}).get("docs") or [] if isinstance(e, dict) and e.get("doc_id") == doc_id), None)


@router.get("/tasks/{task_id}/docs/{doc_id}/content")
async def get_write_doc_content(
    task_id: str,
    doc_id: str,
    quote: str = "",
    page: int | None = None,
    source: str = "",
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(current_owner),
):
    """溯源定位窗口(响应矩阵「溯源」按钮取数;审查端同款口径镜像):quote 空白
    折叠命中段 ±10 条窗口(docx)/pdf 真页码整页;只回窗口不回整本(D6);未命中
    404,前端如实呈现「未定位到原文」。read 面 owner 或指定审批人可读。"""
    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    entry = _write_doc_entry(task, doc_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    owner = task.owner_id  # 分片落盘键以任务 owner 为准,与请求者无关
    segs = parse.load_segments(owner, task_id, str(entry.get("slug") or ""))
    if not segs:
        raise HTTPException(status_code=404, detail="文档尚未解析完成")
    pool = [s for s in segs if s.get("source") == source] if source else segs
    hit = None
    if page is not None:
        hit = next((s for s in pool if s.get("page") == page), None)
    elif quote:
        q = "".join(quote.split())
        if q:
            hit = next((s for s in pool if q in "".join(str(s.get("text") or "").split())), None)
    if hit is None:
        raise HTTPException(status_code=404, detail="未定位到原文")
    if hit.get("page") is not None:
        win = [s for s in pool if s.get("page") == hit["page"]]
    else:
        win = parse.excerpt_window(pool, int(hit["seq"] or 0))
    return {
        "doc": {k: entry.get(k) for k in ("doc_id", "role", "kind", "pages", "chars", "assets", "status")},
        "page": hit.get("page"),
        "seq": hit.get("seq"),
        "segments": win,
    }


@router.get("/tasks/{task_id}/docs/{doc_id}/raw")
async def get_write_doc_raw(
    task_id: str,
    doc_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(current_owner),
):
    """返回上传的原始文件（inline）：溯源页用于和解析文本逐字/版式对照。"""
    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    entry = _write_doc_entry(task, doc_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    owner = task.owner_id
    path = parse.task_dir(owner, task_id) / "raw" / f"{entry.get('slug') or ''}.bin"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="原始文件不存在")

    import mimetypes

    media_type = mimetypes.guess_type(doc_id)[0] or "application/octet-stream"
    filename = doc_id if "." in doc_id else f"{doc_id}.{entry.get('kind') or 'bin'}"
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(filename)}",
        },
    )


@router.get("/tasks/{task_id}/docs/{doc_id}/assets/{asset_id}")
async def get_write_doc_asset(
    task_id: str,
    doc_id: str,
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(current_owner),
):
    """原图取数(OCR 扫描页原件预览;审查端同款防探测口径):asset 必须已被该
    文档 segments 引用,文件缺失 404。read 面 owner 或指定审批人可读。"""
    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    entry = _write_doc_entry(task, doc_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    owner = task.owner_id
    segs = parse.load_segments(owner, task_id, str(entry.get("slug") or ""))
    if asset_id not in {str(s.get("asset_id") or "") for s in segs}:
        raise HTTPException(status_code=404, detail="资产不存在")
    matches = list((parse.task_dir(owner, task_id) / "assets").glob(f"{asset_id}.*"))
    if not matches:
        raise HTTPException(status_code=404, detail="资产文件缺失")
    import mimetypes

    mt = mimetypes.guess_type(matches[0].name)[0] or "application/octet-stream"
    return FileResponse(matches[0], media_type=mt)


_AST_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


@router.get("/tasks/{task_id}/document")
async def get_task_document(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """正文 AST 读取(批廿八 M2 装饰联动数据面;方案 §三 唯一真值=AST)。
    未保存过=ast:null——前端回退演示文档(诚实面:不造空文档冒充生成产物)。"""
    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    doc = await crud.get_document(db, task_id=task_id, owner_id=task.owner_id)
    if doc is None:
        return {"ast": None, "schema_version": "", "updated_at": None}
    return {
        "ast": doc.ast,
        "schema_version": doc.schema_version,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }


@router.put("/tasks/{task_id}/document")
async def put_task_document(task_id: str, body: schemas.DocumentIn, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """正文 AST 保存(批廿八 M2 工作台保存接线)。校验:ast 根 type=="doc" +
    semver schema_version(422)——防把任意 JSON 当文档落库。编辑锁 TTL/version
    乐观锁(方案 §七)挂后续批;当前单写者幂等全量。"""
    task = await crud.get_task(db, task_id=task_id, owner_id=owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    latest = await crud.latest_revision(db, task_id, owner_id)
    if latest is not None and latest.status == "submitted":
        raise HTTPException(status_code=409, detail="正文正在审批中，禁止修改；驳回后可继续编辑")
    if latest is not None and latest.status == "approved":
        raise HTTPException(status_code=409, detail="正文已批准并锁定；如确需修改请从新修订流程重开")
    if await approval.has_pending_approval(db, task_id):
        raise HTTPException(status_code=409, detail="正文正在审批中，禁止修改；驳回后可继续编辑")
    if not isinstance(body.ast, dict) or body.ast.get("type") != "doc":
        raise HTTPException(status_code=422, detail='ast 根节点 type 必须为 "doc"')
    if not _AST_VERSION_RE.match(body.schema_version or ""):
        raise HTTPException(status_code=422, detail=f"schema_version 需为 semver(收到:{body.schema_version!r})")
    doc = await crud.put_document(db, task_id=task_id, owner_id=owner_id, ast=body.ast, schema_version=body.schema_version)
    return {
        "ast": doc.ast,
        "schema_version": doc.schema_version,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }


def _format_profile_payload(row) -> dict:
    if row is None:
        return {"profile": None, "profile_hash": "", "schema_version": "", "source": None, "updated_at": None}
    profile = row.profile if isinstance(row.profile, dict) else {}
    return {
        "profile": profile,
        "profile_hash": row.profile_hash,
        "schema_version": row.schema_version,
        "source": profile.get("source"),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.get("/tasks/{task_id}/format-profile")
async def get_task_format_profile(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """招标商务卷格式档案(owner/审批人可读;未提取过=profile:null)。"""
    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    row = await crud.get_format_profile(db, task_id=task_id, owner_id=task.owner_id)
    return _format_profile_payload(row)


@router.post("/tasks/{task_id}/format-profile/extract")
async def extract_task_format_profile(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """强制重新提取格式档案(owner;无招标 DOCX → 422;损坏 DOCX 返回 supported=false)。"""
    task = await crud.get_task(db, task_id=task_id, owner_id=owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    profile = await worker.extract_task_format_profiles(db, task, owner_id)
    if profile is None:
        raise HTTPException(status_code=422, detail="任务没有可提取格式的 DOCX 招标文件")
    row = await crud.get_format_profile(db, task_id=task_id, owner_id=task.owner_id)
    return _format_profile_payload(row)


@router.get("/tasks/{task_id}/approval")
async def get_task_approval(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """最新修订 + workflow 审批实例 + 当前用户可执行动作（owner/审批人均可读）。"""

    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return await approval.get_approval_state(db, task_id, task.owner_id, current_user=owner_id)


@router.post("/tasks/{task_id}/approval/submit")
async def submit_task_approval(task_id: str, body: schemas.ApprovalSubmitIn, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """冻结正文修订并启动 workflow subject 审批；仅任务 owner 可提交。"""

    task = await crud.get_task(db, task_id=task_id, owner_id=owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    ctx = await worker.build_task_ctx(db, task, owner_id)
    try:
        return await approval.submit_revision(db, task=task, owner_id=owner_id, body=body, ctx=ctx)
    except approval.ApprovalNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except approval.ApprovalForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except approval.ApprovalConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (approval.ApprovalError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/approval/action")
async def act_task_approval(task_id: str, body: schemas.ApprovalActionIn, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """指定审批人提交批准/驳回；非指定审批人 403，重复动作 409。"""

    task = await crud.get_task_by_id(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    try:
        return await approval.act_on_approval(
            db,
            task_id=task_id,
            owner_id=task.owner_id,
            instance_id=body.instance_id,
            reviewer_id=owner_id,
            action=body.action,
            comment=body.comment,
        )
    except approval.ApprovalNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except approval.ApprovalForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except approval.ApprovalConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (approval.ApprovalError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/tasks/{task_id}/revisions")
async def list_task_revisions(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """只读修订账本（不含 AST 正文，详情走单条端点）。"""

    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    rows = await crud.list_revisions(db, task_id, task.owner_id)
    frozen_map = await crud.get_revision_format_profiles(db, [row.id for row in rows])
    return {"items": [approval.revision_detail(row, include_ast=False, frozen=frozen_map.get(row.id)) for row in rows]}


@router.get("/tasks/{task_id}/revisions/{revision_id}")
async def get_task_revision(task_id: str, revision_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """单条修订详情（含冻结 AST；hash_ok 可发现快照被篡改）。"""

    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    revision = await crud.get_revision(db, revision_id, task_id, task.owner_id)
    if revision is None:
        raise HTTPException(status_code=404, detail="修订不存在")
    frozen = await crud.get_revision_format_profile(db, revision.id)
    return approval.revision_detail(revision, frozen=frozen)


@router.post("/tasks/{task_id}/revisions/{revision_id}/export")
async def export_task_revision(task_id: str, revision_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """批准修订 → DOCX 分册 + manifest ZIP（批三十三）。

    只消费冻结 revision：未批准/哈希篡改/提交快照 D0 阻断/当前导出 gate 阻断
    一律 409；成功响应头带 export id、bundle sha256、文件数与字节数。"""
    task = await crud.get_task(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    revision = await crud.get_revision(db, revision_id, task_id, owner_id)
    if revision is None:
        raise HTTPException(status_code=404, detail="修订不存在")
    try:
        bundle, record = await export.export_revision(db, task=task, revision=revision)
    except export.ExportConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await crud.set_lifecycle(db, task, "delivered")

    headers = {
        "Content-Disposition": f"attachment; filename=\"bid-write-delivery.zip\"; filename*=UTF-8''{quote(bundle.filename)}",
        "X-Export-Id": record.id,
        "X-Export-Sha256": bundle.sha256,
        "X-Export-Files": str(bundle.file_count),
        "X-Export-Bytes": str(bundle.total_bytes),
        "X-Export-Watermarked": "true" if bundle.watermark else "false",
    }
    return Response(content=bundle.payload, media_type="application/zip", headers=headers)


@router.get("/tasks/{task_id}/exports")
async def list_task_exports(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """成功导出审计历史（owner-only；不含文件 blob）。"""
    task = await crud.get_task(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    rows = await crud.list_exports(db, task_id, owner_id)
    return {
        "items": [
            {
                "id": row.id,
                "revision_id": row.revision_id,
                "doc_hash": row.doc_hash,
                "bundle_sha256": row.bundle_sha256,
                "file_count": row.file_count,
                "total_bytes": row.total_bytes,
                "watermark": row.watermark,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]
    }


@router.post("/tasks/{task_id}/assert")
async def assert_task_document(task_id: str, body: schemas.EditorAssertIn, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """编辑器真执行器(批三十):任务 ctx + 正文 AST 覆盖 → 真实 43 条断言执行,
    返回 states/skipped/results 侧信道。只读:不落 skill_run、不改文档。

    422=ast 根非法/row_id 重复;404=任务不存在或越权。执行器内部 ERROR 也照实
    返回(不静默假绿)。"""
    from app.extensions.bid_write.executor.editor import run_editor_assertions

    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not isinstance(body.ast, dict) or body.ast.get("type") != "doc":
        raise HTTPException(status_code=422, detail='ast 根节点 type 必须为 "doc"')
    ctx = await worker.build_task_ctx(db, task, task.owner_id)
    try:
        return run_editor_assertions(ctx, body.ast, skills=tuple(body.skills) if body.skills else None)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/registry")
async def get_assertion_registry(_owner_id: str = Depends(current_owner)):
    """断言注册表只读投影(写作前端「断言注册表」页):p0.yaml 加载期校验后的
    AssertionDef/levels/schema_version。静态内容禁热改;不返回任何可写句柄。"""
    from dataclasses import asdict

    from app.extensions.bid_write.executor import load_registry

    registry = load_registry()
    return {
        "schema_version": registry.schema_version,
        "levels": registry.levels,
        "items": [asdict(item) for item in registry.assertions],
    }


@router.post("/tasks/{task_id}/generate")
async def generate_task(task_id: str, body: schemas.GenerateKnobs | None = None, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """批廿一 M2:装配生成+断言/规则预审查+导出门禁+skill_run 落库。body 旋钮
    合并进 meta.knobs(None 键不覆盖);409=矩阵未就绪/修订存在拒绝重建面。"""
    task = await crud.get_task(db, task_id=task_id, owner_id=owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task.status != "matrix_ready":
        raise HTTPException(status_code=409, detail=f"矩阵未就绪(status={task.status})")
    if body is not None:
        regenerate = bool(body.regenerate_document)
        meta = dict(task.engine_meta or {})
        knobs = dict(meta.get("knobs") or {})
        # regenerate_document=控制面,不落 knobs(批卅六)
        knobs.update({k: v for k, v in body.model_dump().items() if v is not None and k != "regenerate_document"})
        meta["knobs"] = knobs
        task.engine_meta = meta
        await db.commit()
        await db.refresh(task)
    else:
        regenerate = False
    export = await worker.generate_and_record(db, task, owner_id)
    # 批三十四:首次生成即把四切片装配成可编辑正文;已有正文/修订时绝不覆盖。
    # 批卅六:③「重建正文」走 regenerate_document=True——无修订时受控重建,
    # 有修订→409(正文保持原样),工作台帮助与实际语义一致。
    try:
        await worker.ensure_generated_document(db, task, owner_id, overwrite=regenerate)
    except worker.DocumentRegenerateConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"verdict": export, "blocked": export["blocked"], "biz_no": task.biz_no, "status": task.status}


@router.post("/tasks/{task_id}/export-precheck")
async def export_precheck(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """批廿一 M2:导出前置校验只读重算(D0 断言+L1 fatal det 规则层→blocked/
    reasons/水印恒加);零落库无副作用。"""
    from app.extensions.bid_write.precheck import run_export_gate

    task = await crud.get_task(db, task_id=task_id, owner_id=owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task.status != "matrix_ready":
        raise HTTPException(status_code=409, detail=f"矩阵未就绪(status={task.status})")
    doc = await crud.get_document(db, task_id=task.id, owner_id=owner_id)
    if doc is None or not doc.ast:
        raise HTTPException(status_code=409, detail="正文尚未保存，不能执行导出前置校验")
    ctx = await worker.build_task_ctx(db, task, owner_id)
    # 必须把已保存正文覆盖到 ctx：否则校验的是自动生成稿，编辑器里的修改和
    # 审批提交的正文都不参与导出前检查，容易出现「检查通过但实际正文有问题」。
    return await run_export_gate(ctx, ast=doc.ast)


# ── 素材库六类实体(F2/P1-α 批廿二)────────────────────────────────────────


def _material_out(r) -> dict:
    return {
        "id": r.id,
        "entity_type": r.entity_type,
        "name": r.name,
        "fields": r.fields or {},
        "evidence_refs": r.evidence_refs or [],
        "verifiable": evidence_refs_verified(r.evidence_refs),
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("/materials")
async def list_materials(entity_type: str | None = None, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """owner 素材清单(可选类型过滤);verifiable=派生 bool(evidence_refs)。"""
    rows = await crud.list_material(db, owner_id, entity_type)
    return {"items": [_material_out(r) for r in rows]}


@router.post("/materials")
async def create_material(body: schemas.MaterialIn, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    try:
        row = await crud.create_material(
            db,
            owner_id,
            body.entity_type,
            body.name,
            fields=body.fields,
            evidence_refs=[ref.model_dump() for ref in body.evidence_refs],
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _material_out(row)


@router.patch("/materials/{material_id}")
async def patch_material(material_id: str, body: schemas.MaterialPatch, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    refs = [ref.model_dump() for ref in body.evidence_refs] if body.evidence_refs is not None else None
    try:
        row = await crud.update_material(
            db,
            material_id,
            owner_id,
            name=body.name,
            fields=body.fields,
            evidence_refs=refs,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="素材不存在")
    return _material_out(row)


@router.delete("/materials/{material_id}")
async def delete_material(material_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    if not await crud.delete_material(db, material_id, owner_id):
        raise HTTPException(status_code=404, detail="素材不存在")
    return {"deleted": True}


@router.get("/materials/profile")
async def get_material_profile(db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    prof = await crud.get_profile(db, owner_id)
    return {"profile": dict(prof.profile or {}) if prof is not None else {}}


@router.put("/materials/profile")
async def put_material_profile(body: schemas.ProfileIn, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    prof = await crud.upsert_profile(db, owner_id, body.profile)
    return {"profile": dict(prof.profile or {})}


# ── project.policy.* 配置面(P1-β 批廿三;owner 单例,镜像 profile 律)────────


@router.get("/policy")
async def get_policy(db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """owner policy 配置(缺→{} =零 policy 现行为)。"""
    return {"policy": await crud.get_policy(db, owner_id)}


@router.put("/policy")
async def put_policy(body: schemas.PolicyBody, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """合并语义(只改传入键);键白名单/税率越界 422(pydantic extra=forbid+ge/le)。"""
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    policy = await crud.upsert_policy(db, owner_id, patch)
    return {"policy": policy}


# ── 埋点六指标(P1-β 批廿三;spec §3)──────────────────────────────────────


@router.get("/tasks/{task_id}/metrics")
async def get_task_metrics(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """最近一次执行的埋点面;未执行过=null(不造空绿,同 gaps 断言维度口径)。"""
    task = await _task_for_read(db, task_id, owner_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    run = await crud.latest_skill_run(db, task_id=task_id, owner_id=task.owner_id)
    return {
        "metrics": (run.verdict or {}).get("metrics") if run is not None else None,
        "run_at": run.created_at.isoformat() if run is not None and run.created_at else None,
    }


@router.get("/metrics")
async def get_metrics_aggregate(db: AsyncSession = Depends(get_db), owner_id: str = Depends(current_owner)):
    """owner 聚合(P1-β):runs/latency p95·median/断言通过率均值/D0·D1 总计;
    取样窗口=最近 100 run;无 run 诚实零形(runs=0 余 null)。"""
    import math

    runs = await crud.list_skill_runs(db, owner_id)
    metrics = [(r.verdict or {}).get("metrics") or {} for r in runs]
    lat = sorted(m["latency_ms"] for m in metrics if isinstance(m.get("latency_ms"), int))
    rates = [m["assertion_pass_rate"] for m in metrics if m.get("assertion_pass_rate") is not None]

    def _pct(seq: list, q: float):
        if not seq:
            return None
        return seq[max(0, math.ceil(q * len(seq)) - 1)]

    return {
        "runs": len(runs),
        "latency_p95_ms": _pct(lat, 0.95),
        "latency_median_ms": _pct(lat, 0.5),
        "assertion_pass_rate_mean": round(sum(rates) / len(rates), 4) if rates else None,
        "d0_total": sum(m.get("d0_count") or 0 for m in metrics),
        "d1_total": sum(m.get("d1_count") or 0 for m in metrics),
    }
