"""AI Document service for extensions module."""

import json
import logging
import mimetypes
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.extensions.models import AIDocument, ProjectMember
from app.extensions.schemas import (
    AIDocumentCreate,
    AIDocumentResponse,
    AIDocumentUpdate,
)

if TYPE_CHECKING:
    # Type-only import — avoids a runtime import cycle at module load time.
    from app.extensions.auth.engine import FilterRule

logger = logging.getLogger(__name__)


# EAI-CUSTOM: 跨用户编辑 mtime 乐观锁失败信号（router 映射 HTTP 409）
class _StaleWrite(Exception):
    """文件已被他人修改（client 持有的 mtime 过期）。"""


# EAI-CUSTOM (2026-12-04 性能优化): list_personal_outputs 的进程内扫描缓存。
# key = (uid, threads_dir)；value = {signature, at, entries}。TTL 内签名一致即
# 命中（见 list_personal_outputs 内注释）。单进程语义——多 worker 部署时每个
# worker 独立缓存，TTL 60s 内的新文档可见性一致。
_PERSONAL_SCAN_CACHE: dict[str, dict] = {}
_PERSONAL_SCAN_TTL_SECONDS = 60


def _rglob_files_with_retry(outputs_dir: Path, attempts: int = 3) -> list[Path]:
    """rglob 全量列举 + OSError 退避重试（bug-4260）。

    Windows 上刚写盘的文件会被 Defender/索引器短暂锁住（sharing violation），
    容器侧 9P mount 也有瞬态 ENOENT——pathlib 的 glob 设计为静默吞 OSError，
    直接 rglob 会让文档瞬间从列表消失（flag 与 detail 两次列举的锁定窗口不同，
    还会出现 total 与 threads 不一致）。未捕获的 FileNotFoundError（目录确不存在）
    视为终态返回空；其余 OSError 退避重试，三次后按当前可见结果返回。
    """
    import time as _time

    last: list[Path] = []
    for attempt in range(attempts):
        try:
            return list(outputs_dir.rglob("*"))
        except FileNotFoundError:
            return []
        except OSError:
            if attempt == attempts - 1:
                return last
            _time.sleep(0.05 * (attempt + 1))
    return last


def _is_file_stable(p: Path, attempts: int = 3) -> bool:
    """is_file() 的抗锁版本：PermissionError/OSError 重试，FileNotFound 终态 False。"""
    import stat as _stat
    import time as _time

    for attempt in range(attempts):
        try:
            return _stat.S_ISREG(p.stat().st_mode)
        except FileNotFoundError:
            return False
        except OSError:
            if attempt == attempts - 1:
                return False
            _time.sleep(0.05 * (attempt + 1))
    return False


def _stat_stable(p: Path, attempts: int = 3):
    """stat() 的抗锁版本：OSError 退避重试，FileNotFound 抛终态（调用方按缺失处理）。"""
    import time as _time

    for attempt in range(attempts):
        try:
            return p.stat()
        except FileNotFoundError:
            raise
        except OSError:
            if attempt == attempts - 1:
                raise
            _time.sleep(0.05 * (attempt + 1))
    raise OSError(f"stat unstable after retries: {p}")


class AIDocumentService:
    """AI Document service."""

    @staticmethod
    async def list_docs(
        db: AsyncSession,
        user_id: UUID,
        folder: str | None = None,
        folder_id: UUID | None = None,
        starred: bool | None = None,
        shared: bool | None = None,
        doc_type: str | None = None,
        project_scope: str | None = None,
        project_id: UUID | None = None,
        q: str | None = None,
        skip: int = 0,
        limit: int = 12,
        scope: "FilterRule | None" = None,
    ) -> tuple[list[AIDocument], int]:
        """List documents with filters.

        Shows user's own documents plus documents from projects the user is a member of.
        project_scope: "personal" = no project, "project" = has project, None = both.
        project_id: filter to a specific project (takes precedence over project_scope).

        EAI-CUSTOM (Task 13): When *scope* is provided (router path), the visibility
        predicate is taken from the ABAC data-scope engine. For roles bound to
        doc_owner + doc_project_member (the default for every role carrying
        doc:read), the produced SQL is identical to the hand-rolled clause below:
            (user_id == caller) OR (project_id IN member_projects)
        — identity.member_projects is populated from the same ProjectMember query.
        When *scope* is None (tests, internal callers), the original hand-rolled
        clause runs unchanged for backward compatibility.
        """
        if scope is not None:
            # Route through the scope engine so deny_data_scopes can later narrow
            # document visibility. Superadmin gets allow_all via with_data_scope.
            column_map = {
                "user_id": AIDocument.user_id,
                "project_id": AIDocument.project_id,
            }
            visibility_filter = scope.to_sqlalchemy(AIDocument, column_map)
        else:
            # Backward-compat branch — original hand-rolled visibility clause.
            own_docs = AIDocument.user_id == user_id
            my_project_ids = select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
            project_docs = AIDocument.project_id.in_(my_project_ids)
            visibility_filter = or_(own_docs, project_docs)

        query = select(AIDocument).where(visibility_filter)
        count_query = select(func.count(AIDocument.id)).where(visibility_filter)

        if folder is not None:
            query = query.where(AIDocument.folder == folder)
            count_query = count_query.where(AIDocument.folder == folder)

        if folder_id is not None:
            query = query.where(AIDocument.folder_id == folder_id)
            count_query = count_query.where(AIDocument.folder_id == folder_id)

        if starred is not None:
            query = query.where(AIDocument.is_starred == starred)
            count_query = count_query.where(AIDocument.is_starred == starred)

        if shared is not None:
            query = query.where(AIDocument.is_shared == shared)
            count_query = count_query.where(AIDocument.is_shared == shared)

        if doc_type is not None:
            query = query.where(AIDocument.doc_type == doc_type)
            count_query = count_query.where(AIDocument.doc_type == doc_type)

        if project_scope == "personal":
            query = query.where(AIDocument.project_id.is_(None))
            count_query = count_query.where(AIDocument.project_id.is_(None))
        elif project_scope == "project":
            query = query.where(AIDocument.project_id.isnot(None))
            count_query = count_query.where(AIDocument.project_id.isnot(None))

        if project_id is not None:
            query = query.where(AIDocument.project_id == project_id)
            count_query = count_query.where(AIDocument.project_id == project_id)

        if q is not None:
            search_filter = AIDocument.title.ilike(f"%{q}%")
            query = query.where(search_filter)
            count_query = count_query.where(search_filter)

        query = query.offset(skip).limit(limit).order_by(AIDocument.updated_at.desc())

        result = await db.execute(query)
        documents = result.scalars().all()

        count_result = await db.execute(count_query)
        total = count_result.scalar() or 0

        return list(documents), total

    @staticmethod
    async def get_by_id(db: AsyncSession, doc_id: UUID, user_id: UUID) -> AIDocument | None:
        """Get document by ID — accessible by owner or project member.

        Backward-compat hand-rolled visibility clause; retained for internal
        callers/tests that don't have a scope in hand. Router by-id endpoints
        should call ``get_by_id_scoped`` instead so ``deny_data_scopes`` can
        narrow by-id visibility (mirrors Task 13's ``list_docs`` wiring).
        """
        own_docs = AIDocument.user_id == user_id
        my_project_ids = select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
        project_docs = AIDocument.project_id.in_(my_project_ids)
        stmt = select(AIDocument).where(AIDocument.id == doc_id, or_(own_docs, project_docs))
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_id_scoped(
        db: AsyncSession,
        doc_id: UUID,
        scope: "FilterRule",
    ) -> AIDocument | None:
        """Load a document by id ONLY if *scope* permits it.

        EAI-CUSTOM (Task L2 / follow-up to Task 13): unifies by-id access with
        ``list_docs``'s ``with_data_scope("docmgr")`` FilterRule so list and
        by-id enforce identical visibility. For roles bound to
        ``doc_owner`` + ``doc_project_member`` (the default for every role
        carrying ``doc:read``), the compiled SQL is identical to the prior
        hand-rolled clause:
            (user_id == caller) OR (project_id IN member_projects)
        Superadmin gets ``allow_all`` via ``with_data_scope``. Returns None if
        the document does not exist or is out of scope; callers raise 404 to
        avoid existence leakage. Mirrors ``_load_kb_scoped`` in
        ``app/extensions/knowledge/routers.py``.
        """
        column_map = {
            "user_id": AIDocument.user_id,
            "project_id": AIDocument.project_id,
        }
        stmt = select(AIDocument).where(AIDocument.id == doc_id).where(scope.to_sqlalchemy(AIDocument, column_map))
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def create(db: AsyncSession, user_id: UUID, data: AIDocumentCreate) -> AIDocument:
        """Create a new document."""
        # Auto-detect project_id from thread if not explicitly provided
        project_id = data.project_id
        if not project_id and data.source_thread_id:
            project_id = await AIDocumentService._detect_project_from_thread(db, data.source_thread_id)

        # File the doc into the per-thread subfolder when it originates from a
        # chat thread, so it appears in 文档空间 instead of being homeless.
        folder_id = None
        folder_str = data.folder
        if data.source_thread_id:
            folder_name = await AIDocumentService._get_thread_title(db, data.source_thread_id)
            folder_id, folder_str = await AIDocumentService._ensure_subfolder(
                db,
                user_id,
                folder_name,
                project_id,
            )

        document = AIDocument(
            user_id=user_id,
            title=data.title,
            content=data.content,
            folder=folder_str,
            folder_id=folder_id,
            source_thread_id=data.source_thread_id,
            project_id=project_id,
            doc_type=data.doc_type,
            file_ref_path=data.file_ref_path,
            file_size=data.file_size,
            file_mime=data.file_mime,
        )
        db.add(document)
        await db.commit()
        await db.refresh(document)
        return document

    @staticmethod
    async def update(db: AsyncSession, doc: AIDocument, data: AIDocumentUpdate) -> AIDocument:
        """Update an existing document."""
        if data.title is not None:
            doc.title = data.title
        if data.content is not None:
            doc.content = data.content
        if data.folder is not None:
            doc.folder = data.folder
        if data.is_starred is not None:
            doc.is_starred = data.is_starred
        if data.is_shared is not None:
            doc.is_shared = data.is_shared
        if data.status is not None:
            doc.status = data.status
        if data.doc_type is not None:
            doc.doc_type = data.doc_type
        if data.file_ref_path is not None:
            doc.file_ref_path = data.file_ref_path
        if data.file_size is not None:
            doc.file_size = data.file_size
        if data.file_mime is not None:
            doc.file_mime = data.file_mime

        await db.commit()
        await db.refresh(doc)
        return doc

    @staticmethod
    async def delete(db: AsyncSession, doc: AIDocument) -> None:
        """Delete a document."""
        await db.delete(doc)
        await db.commit()

    @staticmethod
    async def list_folders(
        db: AsyncSession,
        user_id: UUID,
        project_scope: str | None = None,
        scope: "FilterRule | None" = None,
    ) -> list[str]:
        """List all folders for a user (own + project docs)."""
        if scope is not None:
            # EAI-CUSTOM (F3): 与 list_docs 同一 scope 引擎，deny_data_scopes 可窄化文件夹
            column_map = {
                "user_id": AIDocument.user_id,
                "project_id": AIDocument.project_id,
            }
            visibility_filter = scope.to_sqlalchemy(AIDocument, column_map)
        else:
            own_docs = AIDocument.user_id == user_id
            my_project_ids = select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
            project_docs = AIDocument.project_id.in_(my_project_ids)
            visibility_filter = or_(own_docs, project_docs)

        stmt = select(AIDocument.folder).where(visibility_filter)

        if project_scope == "personal":
            stmt = stmt.where(AIDocument.project_id.is_(None))
        elif project_scope == "project":
            stmt = stmt.where(AIDocument.project_id.isnot(None))

        stmt = stmt.distinct()
        result = await db.execute(stmt)
        folders = [row[0] for row in result.all()]
        return folders

    @staticmethod
    async def to_response(doc: AIDocument) -> AIDocumentResponse:
        """Convert document model to response."""
        return AIDocumentResponse(
            id=doc.id,
            user_id=doc.user_id,
            source_thread_id=doc.source_thread_id,
            project_id=doc.project_id,
            title=doc.title,
            content=doc.content,
            folder=doc.folder,
            folder_id=doc.folder_id,
            is_starred=doc.is_starred,
            is_shared=doc.is_shared,
            status=doc.status,
            doc_type=doc.doc_type,
            file_ref_path=doc.file_ref_path,
            file_size=doc.file_size,
            file_mime=doc.file_mime,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
        )

    @staticmethod
    async def to_detail_response(doc: AIDocument) -> AIDocumentResponse:
        """Convert document model to detailed response (includes content)."""
        return await AIDocumentService.to_response(doc)

    @staticmethod
    def _is_text_mime(mime: str | None) -> bool:
        """文本 mime 判定：text/* 及常见文本 application 类型；None/'' → False。

        EAI-CUSTOM: 从直接映射重构中恢复的助手（原被删，检测逻辑前移到前端 isBinaryFile）。
        """
        if not mime:
            return False
        if mime.startswith("text/"):
            return True
        return mime in {
            "application/json",
            "application/xml",
            "application/javascript",
            "application/x-yaml",
            "application/x-sh",
            "application/x-python",
            "image/svg+xml",
        }

    @staticmethod
    async def move_to_documents(db: AsyncSession, doc: AIDocument) -> AIDocument:
        """Move a file_ref document to '我的文档' by reading file content into DB."""
        if doc.doc_type != "file_ref":
            return doc
        if doc.file_ref_path and os.path.exists(doc.file_ref_path):
            if AIDocumentService._is_text_mime(doc.file_mime):
                with open(doc.file_ref_path, encoding="utf-8", errors="replace") as f:
                    doc.content = f.read()
            else:
                doc.content = json.dumps({"type": "binary_ref", "file_ref_path": doc.file_ref_path, "file_mime": doc.file_mime})
        else:
            doc.content = json.dumps({"type": "file_missing", "file_ref_path": doc.file_ref_path})

        doc.doc_type = "document"
        await db.commit()
        await db.refresh(doc)
        return doc

    @staticmethod
    async def batch_delete(db: AsyncSession, user_id: UUID, doc_ids: list[UUID]) -> int:
        """Delete multiple documents. Returns count deleted."""
        if not doc_ids:
            return 0
        if len(doc_ids) > 50:
            raise ValueError("Batch delete limited to 50 documents")
        stmt = select(AIDocument).where(
            AIDocument.user_id == user_id,
            AIDocument.id.in_(doc_ids),
        )
        result = await db.execute(stmt)
        docs = result.scalars().all()
        count = 0
        for doc in docs:
            await db.delete(doc)
            count += 1
        await db.commit()
        return count

    @staticmethod
    async def rename(db: AsyncSession, doc: AIDocument, new_title: str) -> AIDocument:
        """Rename a document. For file_ref, also rename physical file."""
        if doc.doc_type == "file_ref" and doc.file_ref_path:
            old_path = Path(doc.file_ref_path)
            if old_path.exists():
                new_path = old_path.parent / new_title
                old_path.rename(new_path)
                doc.file_ref_path = str(new_path)
        doc.title = new_title
        await db.commit()
        await db.refresh(doc)
        return doc

    @staticmethod
    async def read_file_content(doc: AIDocument) -> str | None:
        """Read file content for preview. Returns None for missing files."""
        if not doc.file_ref_path or not os.path.exists(doc.file_ref_path):
            return None
        file_size = os.path.getsize(doc.file_ref_path)
        if file_size > 10 * 1024 * 1024:  # 10MB limit
            return None
        with open(doc.file_ref_path, encoding="utf-8", errors="replace") as f:
            return f.read()

    @staticmethod
    async def _get_thread_title(db: AsyncSession, thread_id: str) -> str:
        """Get thread display name.

        The ``threads_meta`` table lives in the Gateway SQLite database, not
        the extensions PostgreSQL database that *db* is connected to.  Querying
        it through *db* would abort the PostgreSQL transaction.  Read from the
        Gateway's SQLite file directly instead.
        """
        try:
            import sqlite3

            from deerflow.config.paths import Paths

            paths = Paths()
            db_path = paths.base_dir / "data" / "deerflow.db"
            if db_path.exists():
                conn = sqlite3.connect(str(db_path))
                try:
                    row = conn.execute(
                        "SELECT display_name FROM threads_meta WHERE thread_id = ?",
                        (thread_id,),
                    ).fetchone()
                    if row and row[0]:
                        return row[0]
                finally:
                    conn.close()
        except Exception:
            pass

        return thread_id[:8]

    @staticmethod
    async def list_personal_outputs(
        db: AsyncSession,
        user_id: UUID,
        skip: int = 0,
        limit: int = 20,
    ) -> dict:
        """分页扫描线程 outputs/：先按 created_at 排序全部线程（不扫文件），

        切片后只对分页内的线程扫描文件详情。返回 {threads, total, has_more, next_skip}。
        total 只数有可见文件的非空线程（与前端文件夹数一致，bug-2232）；
        has_more/next_skip 按候选目录数推进（驱动翻页，与 total 单位不同）。

        EAI-CUSTOM (2026-12-04 性能优化): 扫描结果进程内缓存。threads 树在 9P
        bind mount 上（单文件操作 1-2ms），全量扫描 78 目录 ≈2-4s/次，docmgr
        每次访问/翻页都触发。缓存 key = (uid, threads_dir)，签名 =
        sorted[(tid, outputs_dir mtime)]（仅 stat，~0.1s）；签名未变且未过 TTL
        时复用上次扫描的排序候选与 has_visible 标记，跳过 rglob 全量 pass。
        目录/文件增删会改 outputs 目录 mtime → 即时失效重扫；纯内容编辑（不改
        文件集合）最多延迟 TTL 秒反映（列表只展示文件名集合，不受影响）。
        """
        import sqlite3
        import time as _time
        from datetime import datetime as _dt

        from deerflow.config.paths import Paths
        from deerflow.runtime.user_context import get_effective_user_id

        paths = Paths()
        effective_uid = get_effective_user_id()
        threads_dir = paths.base_dir / "users" / effective_uid / "threads"
        if not threads_dir.is_dir():
            threads_dir = paths.base_dir / "users" / str(user_id) / "threads"
        if not threads_dir.is_dir():
            return {"threads": [], "total": 0, "has_more": False, "next_skip": 0}

        # EAI-CUSTOM: 廉价签名——只 iterdir + 逐 outputs 目录 stat（~0.1s），
        # 目录/文件增删都会体现为 mtime 变化。
        sig_pairs: list[tuple[str, float | None]] = []
        for thread_dir in threads_dir.iterdir():
            if not thread_dir.is_dir():
                continue
            outputs_dir = thread_dir / "user-data" / "outputs"
            try:
                mt: float | None = outputs_dir.stat().st_mtime if outputs_dir.is_dir() else None
            except OSError:
                mt = None
            sig_pairs.append((thread_dir.name, mt))
        sig_pairs.sort()
        signature = tuple(sig_pairs)
        cache_key = f"{effective_uid}:{threads_dir}"
        cached = _PERSONAL_SCAN_CACHE.get(cache_key)
        now_mono = _time.monotonic()

        if cached is not None and cached["signature"] == signature and (now_mono - cached["at"]) < _PERSONAL_SCAN_TTL_SECONDS:
            # 缓存命中：直接复用排序候选 + has_visible 标记
            all_threads = cached["entries"]
        else:
            # created_at + display_name from threads_meta（一次 sqlite 查询）
            display_names: dict[str, str] = {}
            thread_created: dict[str, str] = {}
            try:
                meta_db = paths.base_dir / "data" / "deerflow.db"
                if meta_db.exists():
                    conn = sqlite3.connect(str(meta_db))
                    try:
                        rows = conn.execute("SELECT thread_id, display_name, created_at FROM threads_meta").fetchall()
                        for tid, dn, ca in rows:
                            if dn:
                                display_names[tid] = dn
                            if ca:
                                thread_created[tid] = ca
                    finally:
                        conn.close()
            except Exception:
                pass

            # 第一遍：收集所有线程目录（只检查 outputs 目录存在，不扫文件）+ 排序
            all_threads = []
            for thread_dir in threads_dir.iterdir():
                if not thread_dir.is_dir():
                    continue
                if not (thread_dir / "user-data" / "outputs").is_dir():
                    continue
                tid = thread_dir.name
                try:
                    outputs_mtime = (thread_dir / "user-data" / "outputs").stat().st_mtime
                except OSError:
                    outputs_mtime = 0.0
                all_threads.append(
                    {
                        "thread_id": tid,
                        "thread_dir": thread_dir,
                        "_created_at": thread_created.get(tid, ""),
                        # bug-3071：sqlite→postgres 切换后 threads_meta 不再更新（created_at 全空，
                        # 排序退化为 thread_id 字典序、新线程被埋中段）。回退键 = outputs 目录 mtime
                        # （最近产出时间，与「最近生成在前」直觉一致）。
                        "_outputs_mtime": outputs_mtime,
                        "display_name": display_names.get(tid, ""),
                    }
                )

            def _sort_key(t: dict) -> float:
                ca = t.get("_created_at")
                if ca:
                    try:
                        if isinstance(ca, (int, float)):
                            return float(ca)
                        return _dt.fromisoformat(str(ca).replace("Z", "+00:00")).timestamp()
                    except Exception:
                        pass
                return float(t.get("_outputs_mtime") or 0.0)  # bug-3071 回退键

            # EAI-CUSTOM: 排除绑定项目的线程（项目产物只出现在项目区，不回流个人区）
            project_tids = await AIDocumentService._personal_project_thread_ids(db)
            if project_tids:
                all_threads = [t for t in all_threads if t["thread_id"] not in project_tids]

            # 次级 key thread_id 保证排序稳定（created_at 相同/为空时分页不重复/遗漏）
            all_threads.sort(key=lambda t: (_sort_key(t), t["thread_id"]), reverse=True)

            def _has_visible_file(outputs_dir: Path) -> bool:
                """outputs 目录里是否存在非隐藏文件（与下方文件收集的过滤口径一致）。"""
                for fp in _rglob_files_with_retry(outputs_dir):
                    if _is_file_stable(fp) and not any(p.startswith(".") for p in fp.relative_to(outputs_dir).parts):
                        return True
                return False

            # EAI-CUSTOM (bug-2232): has_visible 标记与文件详情随扫描一次性算好并进
            # 缓存——total 的 rglob 全量 pass 与详情走查（两大成本项，9P 上 2-4s/次）
            # 只在缓存未命中时发生。star/share 是用户态元数据，保持每调用新鲜覆盖。
            details_by_tid: dict[str, dict] = {}
            for t in all_threads:
                outputs_dir = t["thread_dir"] / "user-data" / "outputs"
                visible = _has_visible_file(outputs_dir)
                t["_has_visible"] = visible
                if not visible:
                    continue
                tid = t["thread_id"]
                files: list[dict] = []
                for fp in sorted(_rglob_files_with_retry(outputs_dir)):
                    if not _is_file_stable(fp):
                        continue
                    rel = str(fp.relative_to(outputs_dir))
                    if any(p.startswith(".") for p in Path(rel).parts):
                        continue
                    try:
                        st = _stat_stable(fp)
                    except FileNotFoundError:
                        continue
                    mime, _ = mimetypes.guess_type(fp.name)
                    files.append(
                        {
                            "name": fp.name,
                            "rel_path": rel,
                            "size": st.st_size,
                            "mime": mime or "application/octet-stream",
                            "modified_at": datetime.fromtimestamp(st.st_mtime, tz=UTC),
                        }
                    )
                if not files:
                    continue
                display_name = t["display_name"] or None
                if not display_name:
                    for f in files:
                        if f["name"].endswith(".md"):
                            display_name = f["name"].removesuffix(".md")
                            break
                if not display_name:
                    display_name = Path(files[0]["name"]).stem
                if not display_name:
                    display_name = tid[:8]
                details_by_tid[tid] = {"display_name": display_name, "files": files}

            _PERSONAL_SCAN_CACHE[cache_key] = {
                "signature": signature,
                "at": now_mono,
                "entries": all_threads,
                "details": details_by_tid,
            }

        # EAI-CUSTOM: 项目排除改在缓存命中路径上做（project_tids 来自 PG，单查询
        # 毫秒级，保持每调用新鲜——项目绑定关系不进缓存）。
        project_tids = await AIDocumentService._personal_project_thread_ids(db)
        if project_tids:
            all_threads = [t for t in all_threads if t["thread_id"] not in project_tids]

        # EAI-CUSTOM (bug-2232): total 只数「有可见文件」的线程，与前端可见文件夹数一致
        # （旧实现按候选目录数计，空 outputs 线程不渲染但被计入 → 「共 64 个」对不上 38 个文件夹）。
        # has_more/next_skip 仍按候选数推进——两个计数单位不同，混用会让翻页提前终止。
        scanned = len(all_threads)
        total = sum(1 for t in all_threads if t["_has_visible"])
        page = all_threads[skip : skip + limit]
        has_more = skip + limit < scanned

        if not page:
            return {"threads": [], "total": total, "has_more": has_more, "next_skip": skip}

        # star/share：用户态元数据（收藏/共享），保持每调用新鲜
        page_tids = [t["thread_id"] for t in page]
        star_share: dict[tuple[str, str], tuple[bool, bool]] = {}
        try:
            from app.extensions.models import PersonalDocMeta

            meta_rows = await db.execute(
                select(PersonalDocMeta).where(
                    PersonalDocMeta.user_id == user_id,
                    PersonalDocMeta.thread_id.in_(page_tids),
                ),
            )
            for m in meta_rows.scalars().all():
                star_share[(m.thread_id, m.rel_path)] = (m.is_starred, m.is_shared)
        except Exception:
            pass

        # EAI-CUSTOM (2026-12-04 性能优化): 组装走缓存的文件详情快照 + 新鲜的
        # star/share 覆盖——每调用不再发生任何 rglob/stat（9P 上 2-4s → <50ms）。
        details_by_tid = _PERSONAL_SCAN_CACHE.get(cache_key, {}).get("details", {})
        result: list[dict] = []
        for t in page:
            tid = t["thread_id"]
            d = details_by_tid.get(tid)
            if d is None:
                continue  # 空目录/隐藏-only 不显示
            files = [
                {
                    **f,
                    "starred": star_share.get((tid, f["rel_path"]), (False, False))[0],
                    "shared": star_share.get((tid, f["rel_path"]), (False, False))[1],
                }
                for f in d["files"]
            ]
            result.append(
                {
                    "thread_id": tid,
                    "display_name": d["display_name"],
                    "files": files,
                }
            )

        # EAI-CUSTOM (bug-2225): next_skip 按 len(page)（本轮扫描数）而非 len(result)（过滤
        # 空 outputs 后的返回数）推进，否则前端游标滞后→窗口重叠→整窗无新增时滚动加载卡死
        return {"threads": result, "total": total, "has_more": has_more, "next_skip": skip + len(page)}

    # ── EAI-CUSTOM: 项目 outputs 跨用户聚合（不动 harness） ──────────────────

    @staticmethod
    async def _project_members(db: AsyncSession, project_id) -> list:
        """本项目全部 ProjectMember 行（含 user_id / thread_id）。失败返回空列表。"""
        try:
            from app.extensions.models import ProjectMember

            rows = await db.execute(select(ProjectMember).where(ProjectMember.project_id == project_id))
            return list(rows.scalars().all())
        except Exception:
            return []

    @staticmethod
    async def _resolve_member_username(db: AsyncSession, user_id) -> str:
        """Resolve display username for a member; fall back to str(user_id)."""
        try:
            from app.extensions.models import User

            user = await db.get(User, user_id)
            return getattr(user, "username", None) or str(user_id)
        except Exception:
            return str(user_id)

    @staticmethod
    async def _personal_project_thread_ids(db: AsyncSession) -> set[str]:
        """所有绑项目的 thread_id 集合（用于个人区排除）。失败返回空集。"""
        try:
            from app.extensions.models import ProjectMember

            rows = await db.execute(select(ProjectMember.thread_id).where(ProjectMember.thread_id.isnot(None)))
            return {tid for tid in rows.scalars().all() if tid}
        except Exception:
            return set()

    @staticmethod
    async def list_project_outputs(
        db: AsyncSession,
        project_id: UUID,
        caller_user_id: UUID,
    ) -> dict:
        """聚合本项目所有成员线程的 outputs/ 文件（跨 user 桶，服务器全盘读）。

        返回 {files: [{name, rel_path, size, mime, modified_at, member, thread_id}]}。
        非 member 抛 PermissionError（router 映射 403）。
        """
        from datetime import UTC, datetime
        from pathlib import Path

        from deerflow.config.paths import Paths

        members = await AIDocumentService._project_members(db, project_id)
        if not any(getattr(m, "user_id", None) == caller_user_id for m in members):
            raise PermissionError("not a project member")

        paths = Paths()
        users_dir = paths.base_dir / "users"

        username_cache: dict = {}

        async def _username(uid) -> str:
            if uid not in username_cache:
                username_cache[uid] = await AIDocumentService._resolve_member_username(db, uid)
            return username_cache[uid]

        files: list[dict] = []
        for m in members:
            tid = getattr(m, "thread_id", None)
            if not tid:
                continue
            # 找到真正含该 thread 的 user 桶（thread_id 全局唯一）
            resolved = None
            if users_dir.is_dir():
                for bucket in sorted(users_dir.iterdir()):
                    cand = bucket / "threads" / tid / "user-data" / "outputs"
                    if cand.is_dir():
                        resolved = cand
                        break
            if resolved is None:
                continue
            for fp in sorted(resolved.rglob("*")):
                if not fp.is_file():
                    continue
                rel = str(fp.relative_to(resolved))
                if any(p.startswith(".") for p in Path(rel).parts):
                    continue
                st = fp.stat()
                mime, _ = mimetypes.guess_type(fp.name)
                files.append(
                    {
                        "name": fp.name,
                        "rel_path": rel,
                        "size": st.st_size,
                        "mime": mime or "application/octet-stream",
                        "modified_at": datetime.fromtimestamp(st.st_mtime, tz=UTC),
                        "member": await _username(getattr(m, "user_id", None)),
                        "thread_id": tid,
                    }
                )

        files.sort(key=lambda f: f["modified_at"], reverse=True)
        return {"files": files, "total": len(files)}

    @staticmethod
    def _locate_thread_outputs(thread_id: str):
        """按 thread_id 扫描所有 user 桶，定位该线程的 outputs 目录。

        thread_id 全局唯一，不依赖 member.user_id（agent 运行时 user_id 可能 ≠
        项目 member user_id）。复用 project/service.sync_project_thread_docs 的
        fallback 扫描模式。返回 Path 或 None。
        """
        from deerflow.config.paths import Paths

        users_dir = Paths().base_dir / "users"
        if not users_dir.is_dir():
            return None
        for bucket in sorted(users_dir.iterdir()):
            cand = bucket / "threads" / thread_id / "user-data" / "outputs"
            if cand.is_dir():
                return cand
        return None

    @staticmethod
    async def write_project_output(
        db: AsyncSession,
        project_id: UUID,
        thread_id: str,
        rel_path: str,
        content: str,
        editor_user_id: UUID,
        if_mtime: float | None = None,
    ) -> float:
        """服务器调解写回文件原物理路径（跨用户编辑）。带 mtime 乐观锁。

        if_mtime 非空时与当前文件 mtime 比对，不一致（>1s）抛 _StaleWrite。
        写成功后创建一条 ProjectDocVersion 快照，并返回新 mtime（供下次写回乐观锁）。
        """
        import asyncio

        base = AIDocumentService._locate_thread_outputs(thread_id)
        if base is None:
            raise FileNotFoundError(f"thread outputs dir not found: {thread_id}")

        target = (base / rel_path).resolve()
        # 防路径穿越：target 必须落在 outputs 目录内（用 parents 成员判定，
        # 避免 startswith 对 outputs_archive 等「前缀兄弟目录」的误判绕过）
        base_resolved = base.resolve()
        if target != base_resolved and base_resolved not in target.parents:
            raise ValueError(f"path escape detected: {rel_path}")

        # mtime 乐观锁
        if if_mtime is not None:
            cur_mtime = await asyncio.to_thread(lambda: target.stat().st_mtime)
            # 容忍 1s 文件系统精度差
            if abs(cur_mtime - if_mtime) > 1.0:
                raise _StaleWrite("file modified by another editor")

        await asyncio.to_thread(lambda: target.write_text(content, encoding="utf-8"))
        # 保存编辑版本快照（跨用户编辑历史）
        await AIDocumentService.create_project_version(
            db,
            project_id,
            thread_id,
            rel_path,
            content,
            editor_user_id,
        )
        return await asyncio.to_thread(lambda: target.stat().st_mtime)

    @staticmethod
    async def read_project_output(
        db: AsyncSession,
        project_id: UUID,
        thread_id: str,
        rel_path: str,
    ) -> dict:
        """读单个项目 outputs 文件内容 + mtime（跨用户；router 已鉴权成员资格）。

        返回 {"content": str, "mtime": float}，mtime 供前端回传做写回乐观锁。
        artifacts API 是 owner-scoped，组员无法跨用户读他人线程 → 本方法直读物理路径。
        """
        import asyncio

        base = AIDocumentService._locate_thread_outputs(thread_id)
        if base is None:
            raise FileNotFoundError(f"thread outputs dir not found: {thread_id}")
        target = (base / rel_path).resolve()
        # 防路径穿越：target 必须落在 outputs 目录内（parents 成员判定，避免前缀兄弟目录绕过）
        base_resolved = base.resolve()
        if target != base_resolved and base_resolved not in target.parents:
            raise ValueError(f"path escape detected: {rel_path}")
        if not target.is_file():
            raise FileNotFoundError(f"file not found: {rel_path}")

        content = await asyncio.to_thread(lambda: target.read_text(encoding="utf-8"))
        mtime = await asyncio.to_thread(lambda: target.stat().st_mtime)
        return {"content": content, "mtime": mtime}

    _PROJECT_VERSION_LIMIT = 20

    @staticmethod
    async def create_project_version(
        db: AsyncSession,
        project_id: UUID,
        thread_id: str,
        rel_path: str,
        content: str,
        editor_user_id: UUID,
        label: str | None = None,
    ) -> UUID:
        """Create a content snapshot; cap per-file history at 20 (delete oldest)."""
        from sqlalchemy import delete as sa_delete

        from app.extensions.models import ProjectDocVersion

        version = ProjectDocVersion(
            project_id=project_id,
            thread_id=thread_id,
            rel_path=rel_path,
            content=content,
            editor_user_id=editor_user_id,
            label=label,
        )
        db.add(version)
        await db.flush()
        # 每文件保留最新 N 条，超出的旧版本删除
        stmt = (
            select(ProjectDocVersion.id)
            .where(
                ProjectDocVersion.project_id == project_id,
                ProjectDocVersion.thread_id == thread_id,
                ProjectDocVersion.rel_path == rel_path,
            )
            .order_by(ProjectDocVersion.created_at.desc())
            .offset(AIDocumentService._PROJECT_VERSION_LIMIT)
        )
        old_ids = (await db.execute(stmt)).scalars().all()
        if old_ids:
            await db.execute(sa_delete(ProjectDocVersion).where(ProjectDocVersion.id.in_(old_ids)))
        return version.id

    @staticmethod
    async def list_project_versions(
        db: AsyncSession,
        project_id: UUID,
        thread_id: str,
        rel_path: str,
    ) -> list[dict]:
        """List versions newest-first with content preview."""
        from app.extensions.models import ProjectDocVersion

        rows = (
            (
                await db.execute(
                    select(ProjectDocVersion)
                    .where(
                        ProjectDocVersion.project_id == project_id,
                        ProjectDocVersion.thread_id == thread_id,
                        ProjectDocVersion.rel_path == rel_path,
                    )
                    .order_by(ProjectDocVersion.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        return [
            {
                "id": v.id,
                "label": v.label,
                "created_at": v.created_at,
                "editor_user_id": v.editor_user_id,
                "preview": (v.content or "")[:120],
                "content_length": len(v.content or ""),
            }
            for v in rows
        ]

    @staticmethod
    async def get_project_version(
        db: AsyncSession,
        project_id: UUID,
        version_id: UUID,
    ) -> dict | None:
        """Fetch a single version scoped by project."""
        from app.extensions.models import ProjectDocVersion

        v = (
            await db.execute(
                select(ProjectDocVersion).where(
                    ProjectDocVersion.id == version_id,
                    ProjectDocVersion.project_id == project_id,
                )
            )
        ).scalar_one_or_none()
        if v is None:
            return None
        return {
            "id": v.id,
            "label": v.label,
            "created_at": v.created_at,
            "content": v.content,
            "thread_id": v.thread_id,
            "rel_path": v.rel_path,
            "editor_user_id": v.editor_user_id,
        }

    @staticmethod
    async def restore_project_version(
        db: AsyncSession,
        project_id: UUID,
        version_id: UUID,
        editor_user_id: UUID,
    ) -> dict | None:
        """Restore: write the version's content back to the outputs file (creates a new snapshot)."""
        from app.extensions.models import ProjectDocVersion

        v = (
            await db.execute(
                select(ProjectDocVersion).where(
                    ProjectDocVersion.id == version_id,
                    ProjectDocVersion.project_id == project_id,
                )
            )
        ).scalar_one_or_none()
        if v is None:
            return None
        await AIDocumentService.write_project_output(
            db,
            v.project_id,
            v.thread_id,
            v.rel_path,
            v.content,
            editor_user_id,
        )
        return {"content": v.content, "thread_id": v.thread_id, "rel_path": v.rel_path}

    @staticmethod
    async def upsert_personal_star(
        db: AsyncSession,
        user_id: UUID,
        thread_id: str,
        rel_path: str,
        starred: bool,
    ) -> None:
        from sqlalchemy.dialects.postgresql import insert

        from app.extensions.models import PersonalDocMeta

        stmt = (
            insert(PersonalDocMeta)
            .values(
                user_id=user_id,
                thread_id=thread_id,
                rel_path=rel_path,
                is_starred=starred,
            )
            .on_conflict_do_update(
                constraint="uq_personal_meta_user_thread_path",
                set_={"is_starred": starred, "updated_at": func.now()},
            )
        )
        await db.execute(stmt)
        if not starred:
            row = (
                await db.execute(
                    select(PersonalDocMeta).where(
                        PersonalDocMeta.user_id == user_id,
                        PersonalDocMeta.thread_id == thread_id,
                        PersonalDocMeta.rel_path == rel_path,
                    )
                )
            ).scalar_one_or_none()
            if row and not row.is_shared:
                await db.delete(row)

    @staticmethod
    async def upsert_personal_share(
        db: AsyncSession,
        user_id: UUID,
        thread_id: str,
        rel_path: str,
        shared: bool,
    ) -> None:
        from sqlalchemy.dialects.postgresql import insert

        from app.extensions.models import PersonalDocMeta

        stmt = (
            insert(PersonalDocMeta)
            .values(
                user_id=user_id,
                thread_id=thread_id,
                rel_path=rel_path,
                is_shared=shared,
            )
            .on_conflict_do_update(
                constraint="uq_personal_meta_user_thread_path",
                set_={"is_shared": shared, "updated_at": func.now()},
            )
        )
        await db.execute(stmt)
        if not shared:
            row = (
                await db.execute(
                    select(PersonalDocMeta).where(
                        PersonalDocMeta.user_id == user_id,
                        PersonalDocMeta.thread_id == thread_id,
                        PersonalDocMeta.rel_path == rel_path,
                    )
                )
            ).scalar_one_or_none()
            if row and not row.is_starred:
                await db.delete(row)

    @staticmethod
    async def list_starred_personal(db: AsyncSession, user_id: UUID) -> list[dict]:
        from app.extensions.models import PersonalDocMeta

        rows = (
            (
                await db.execute(
                    select(PersonalDocMeta).where(
                        PersonalDocMeta.user_id == user_id,
                        PersonalDocMeta.is_starred.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        return [{"thread_id": r.thread_id, "rel_path": r.rel_path} for r in rows]

    @staticmethod
    async def write_personal_output(
        db: AsyncSession,
        user_id: UUID,
        thread_id: str,
        rel_path: str,
        content: str,
    ) -> None:
        """写回线程 outputs/ 文件（编辑器保存）。"""
        import asyncio

        from deerflow.config.paths import Paths
        from deerflow.runtime.user_context import get_effective_user_id

        paths = Paths()
        effective_uid = get_effective_user_id()
        base = paths.base_dir / "users" / effective_uid / "threads" / thread_id / "user-data" / "outputs"
        if not base.is_dir():
            base = paths.base_dir / "users" / str(user_id) / "threads" / thread_id / "user-data" / "outputs"
        if not base.is_dir():
            base.mkdir(parents=True, exist_ok=True)  # auto-create for standalone docs

        target = (base / rel_path).resolve()
        # 防路径穿越：target 必须在 outputs 目录内（parents 成员判定，避免 startswith
        # 对 outputs_archive 等「前缀兄弟目录」的误判绕过）
        base_resolved = base.resolve()
        if target != base_resolved and base_resolved not in target.parents:
            raise ValueError(f"path escape detected: {rel_path}")

        await asyncio.to_thread(lambda: target.write_text(content, encoding="utf-8"))

    # ── EAI-CUSTOM (C10): 个人文档版本历史 ────────────────────────────────

    _PERSONAL_VERSION_LIMIT = 20

    @staticmethod
    async def create_personal_version(
        db: AsyncSession,
        user_id: UUID,
        thread_id: str,
        rel_path: str,
        content: str,
        label: str | None = None,
    ) -> UUID:
        """Create a content snapshot; cap per-file history at 20 (delete oldest)."""
        from sqlalchemy import delete as sa_delete

        from app.extensions.models import PersonalDocVersion

        version = PersonalDocVersion(
            user_id=user_id,
            thread_id=thread_id,
            rel_path=rel_path,
            content=content,
            label=label,
        )
        db.add(version)
        await db.flush()
        # 每文件保留最新 N 条，超出的旧版本删除
        stmt = (
            select(PersonalDocVersion.id)
            .where(
                PersonalDocVersion.user_id == user_id,
                PersonalDocVersion.thread_id == thread_id,
                PersonalDocVersion.rel_path == rel_path,
            )
            .order_by(PersonalDocVersion.created_at.desc())
            .offset(AIDocumentService._PERSONAL_VERSION_LIMIT)
        )
        old_ids = (await db.execute(stmt)).scalars().all()
        if old_ids:
            await db.execute(sa_delete(PersonalDocVersion).where(PersonalDocVersion.id.in_(old_ids)))
        return version.id

    @staticmethod
    async def list_personal_versions(
        db: AsyncSession,
        user_id: UUID,
        thread_id: str,
        rel_path: str,
    ) -> list[dict]:
        """List versions newest-first with content preview."""
        from app.extensions.models import PersonalDocVersion

        rows = (
            (
                await db.execute(
                    select(PersonalDocVersion)
                    .where(
                        PersonalDocVersion.user_id == user_id,
                        PersonalDocVersion.thread_id == thread_id,
                        PersonalDocVersion.rel_path == rel_path,
                    )
                    .order_by(PersonalDocVersion.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        return [
            {
                "id": v.id,
                "label": v.label,
                "created_at": v.created_at,
                "preview": (v.content or "")[:120],
                "content_length": len(v.content or ""),
            }
            for v in rows
        ]

    @staticmethod
    async def get_personal_version(
        db: AsyncSession,
        user_id: UUID,
        version_id: UUID,
    ) -> dict | None:
        """Fetch a single version scoped by user."""
        from app.extensions.models import PersonalDocVersion

        v = (
            await db.execute(
                select(PersonalDocVersion).where(
                    PersonalDocVersion.id == version_id,
                    PersonalDocVersion.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if v is None:
            return None
        return {
            "id": v.id,
            "label": v.label,
            "created_at": v.created_at,
            "content": v.content,
            "thread_id": v.thread_id,
            "rel_path": v.rel_path,
        }

    @staticmethod
    async def restore_personal_version(
        db: AsyncSession,
        user_id: UUID,
        version_id: UUID,
    ) -> dict | None:
        """Restore: write the version's content back to the outputs file."""
        from app.extensions.models import PersonalDocVersion

        v = (
            await db.execute(
                select(PersonalDocVersion).where(
                    PersonalDocVersion.id == version_id,
                    PersonalDocVersion.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if v is None:
            return None
        await AIDocumentService.write_personal_output(db, user_id, v.thread_id, v.rel_path, v.content)
        return {"content": v.content, "thread_id": v.thread_id, "rel_path": v.rel_path}

    @staticmethod
    async def sync_thread_files(
        db: AsyncSession,
        user_id: UUID,
        thread_id: str,
        sandbox_dir: str,
    ) -> dict:
        """Sync sandbox files for a thread into document space as file_ref records."""
        folder_name = await AIDocumentService._get_thread_title(db, thread_id)
        project_id = await AIDocumentService._detect_project_from_thread(db, thread_id)
        synced = 0
        skipped = 0
        max_per_sync = 100

        sandbox_path = Path(sandbox_dir)
        if not sandbox_path.exists():
            return {"synced": 0, "skipped": 0}

        # 线程无标题时 _get_thread_title 回退成 thread_id[:8]（无意义 id 片段，
        # 用户在文档空间认不出）。改用 outputs 里首个 .md 文件名作文件夹名。
        if folder_name == thread_id[:8]:
            for fp in sorted(sandbox_path.rglob("*")):
                if fp.is_file() and fp.suffix.lower() == ".md":
                    rel = fp.relative_to(sandbox_path)
                    if not any(p.startswith(".") for p in rel.parts):
                        folder_name = fp.stem
                        break

        # Resolve (or create) the per-thread subfolder under the personal/project
        # root so docs are filed into the folder tree — not left homeless. Without
        # this, docs get folder_id=NULL and never appear in 文档空间.
        folder_id, folder_name = await AIDocumentService._ensure_subfolder(
            db,
            user_id,
            folder_name,
            project_id,
        )

        for filepath in sandbox_path.rglob("*"):
            if not filepath.is_file():
                continue
            # Skip framework-internal files under hidden paths (notably
            # .tool-results/, where tool_output_budget_middleware auto-dumps large
            # MCP tool returns). These are intermediates, not deliverables — syncing
            # them pollutes 文档空间 with raw tool-output blobs (bug-410).
            if any(p.startswith(".") for p in filepath.relative_to(sandbox_path).parts):
                continue
            if synced >= max_per_sync:
                break

            abs_path = str(filepath)
            file_size = filepath.stat().st_size
            mime_type, _ = mimetypes.guess_type(filepath.name)
            if mime_type is None:
                mime_type = "application/octet-stream"

            # Check for existing file_ref with same path and thread
            existing = await db.execute(
                select(AIDocument).where(
                    AIDocument.user_id == user_id,
                    AIDocument.file_ref_path == abs_path,
                    AIDocument.source_thread_id == thread_id,
                )
            )
            if existing.scalar_one_or_none():
                skipped += 1
                continue

            doc = AIDocument(
                user_id=user_id,
                title=filepath.name,
                folder=folder_name,
                folder_id=folder_id,
                source_thread_id=thread_id,
                project_id=project_id,
                doc_type="file_ref",
                file_ref_path=abs_path,
                file_size=file_size,
                file_mime=mime_type,
                status="active",
            )
            db.add(doc)
            synced += 1

        await db.commit()
        return {"synced": synced, "skipped": skipped}

    @staticmethod
    async def _detect_project_from_thread(db: AsyncSession, thread_id: str) -> UUID | None:
        """Detect project_id from a thread_id by checking project_members."""
        stmt = select(ProjectMember.project_id).where(ProjectMember.thread_id == thread_id).limit(1)
        result = await db.execute(stmt)
        row = result.scalar_one_or_none()
        return row

    # ── Auto-sync: present_files → docmgr ──────────────────────────────

    @staticmethod
    async def _ensure_subfolder(
        db: AsyncSession,
        user_id: UUID,
        folder_name: str,
        project_id: UUID | None,
    ) -> tuple[UUID | None, str]:
        """Find or create a subfolder named *folder_name* under the appropriate root.

        Returns (folder_id, folder_string) — folder_id may be None if no root
        folder exists or user not in extensions DB (falls back to folder_string only).
        """
        from sqlalchemy.exc import IntegrityError as SAIntegrityError

        from app.extensions.models import Folder

        # Find root folder (project or personal)
        if project_id:
            root_stmt = (
                select(Folder)
                .where(
                    Folder.project_id == project_id,
                    Folder.parent_id.is_(None),
                )
                .limit(1)
            )
        else:
            root_stmt = (
                select(Folder)
                .where(
                    Folder.owner_id == user_id,
                    Folder.project_id.is_(None),
                    Folder.parent_id.is_(None),
                )
                .limit(1)
            )

        root_result = await db.execute(root_stmt)
        root_folder = root_result.scalar_one_or_none()
        if root_folder is None:
            if project_id:
                return None, folder_name
            try:
                root_folder = Folder(
                    name="我的文档",
                    owner_id=user_id,
                    project_id=None,
                    parent_id=None,
                    is_system=False,
                )
                db.add(root_folder)
                await db.flush()
            except SAIntegrityError:
                # user_id not in extensions users table (dual-auth: core user_id ≠
                # extensions user_id). Roll back folder creation, fall back to
                # folder_id=None — document still visible in 文档空间, just unfiled.
                await db.rollback()
                logger.info("_ensure_subfolder: user %s not in extensions DB, skipping folder", user_id)
                return None, folder_name

        # Find or create subfolder under root
        sub_stmt = (
            select(Folder)
            .where(
                Folder.parent_id == root_folder.id,
                Folder.name == folder_name,
            )
            .limit(1)
        )
        sub_result = await db.execute(sub_stmt)
        sub_folder = sub_result.scalar_one_or_none()

        if sub_folder is None:
            try:
                sub_folder = Folder(
                    name=folder_name,
                    parent_id=root_folder.id,
                    project_id=project_id,
                    owner_id=user_id,
                    is_system=False,
                )
                db.add(sub_folder)
                await db.flush()
            except SAIntegrityError:
                await db.rollback()
                return None, folder_name

        return sub_folder.id, folder_name

    @staticmethod
    async def sync_outputs_to_docmgr(
        user_id: str,
        thread_id: str,
        virtual_paths: list[str],
    ) -> dict[str, any] | None:
        """Sync presented files into document space (called from present_files callback).

        Receives virtual paths (e.g. /mnt/user-data/outputs/report.md), resolves
        them to physical paths, and creates file_ref AIDocument records.
        """
        from app.extensions.database import get_db_context
        from deerflow.config.paths import get_paths

        try:
            user_uuid = UUID(user_id)
        except (ValueError, TypeError):
            logger.warning("sync_outputs_to_docmgr: invalid user_id=%s", user_id)
            return None

        # 双 auth 系统: 核心 auth user_id 可能不在 extensions users 表。
        # 如果不在，回退到 admin 用户（保证文件能在文档空间显示）。
        from app.extensions.models import User

        paths = get_paths()
        synced = 0
        skipped = 0

        try:
            async with get_db_context() as db:
                try:
                    # 检查 user_id 是否在 extensions users 表
                    user_check = await db.execute(select(User).where(User.id == user_uuid))
                    if user_check.scalar_one_or_none() is None:
                        # 回退到 admin 用户
                        admin_result = await db.execute(select(User).where(User.email == "admin@eai-flow.com"))
                        admin_user = admin_result.scalar_one_or_none()
                        if admin_user:
                            logger.info(
                                "sync_outputs_to_docmgr: user %s not in extensions DB, falling back to admin %s",
                                user_id,
                                admin_user.id,
                            )
                            user_uuid = admin_user.id
                        else:
                            logger.warning("sync_outputs_to_docmgr: no admin user found, cannot sync")
                            return None

                    folder_name = await AIDocumentService._get_thread_title(db, thread_id)
                    project_id = await AIDocumentService._detect_project_from_thread(db, thread_id)
                    folder_id, folder_str = await AIDocumentService._ensure_subfolder(
                        db,
                        user_uuid,
                        folder_name,
                        project_id,
                    )

                    for vpath in virtual_paths:
                        # Resolve virtual path to physical path
                        try:
                            try:
                                phys_path = paths.resolve_virtual_path(thread_id, vpath, user_id=user_id)
                            except TypeError:
                                phys_path = paths.resolve_virtual_path(thread_id, vpath)
                        except Exception:
                            logger.debug("Cannot resolve virtual path %s: skipping", vpath, exc_info=True)
                            continue

                        phys_str = str(phys_path)
                        if not phys_path.exists():
                            logger.debug("File does not exist, skipping: %s", phys_str)
                            continue

                        # Dedup by file_ref_path + source_thread_id
                        existing = await db.execute(
                            select(AIDocument).where(
                                AIDocument.user_id == user_uuid,
                                AIDocument.file_ref_path == phys_str,
                                AIDocument.source_thread_id == thread_id,
                            )
                        )
                        if existing.scalar_one_or_none():
                            skipped += 1
                            continue

                        file_size = phys_path.stat().st_size
                        mime_type, _ = mimetypes.guess_type(phys_path.name)
                        if mime_type is None:
                            mime_type = "application/octet-stream"

                        doc = AIDocument(
                            user_id=user_uuid,
                            title=phys_path.name,
                            folder=folder_str,
                            folder_id=folder_id,
                            source_thread_id=thread_id,
                            project_id=project_id,
                            doc_type="file_ref",
                            file_ref_path=phys_str,
                            file_size=file_size,
                            file_mime=mime_type,
                            status="active",
                        )
                        db.add(doc)
                        synced += 1

                    await db.commit()
                except Exception:
                    await db.rollback()
                    raise
        except Exception:
            logger.exception(
                "sync_outputs_to_docmgr failed (thread=%s, user=%s)",
                thread_id,
                user_id,
            )
            return None

        logger.info(
            "sync_outputs_to_docmgr: thread=%s synced=%d skipped=%d",
            thread_id,
            synced,
            skipped,
        )
        return {"synced": synced, "skipped": skipped}
