"""Tests for personal-outputs endpoint and star/share metadata."""

from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.extensions.docmgr.service import AIDocumentService


class TestListPersonalOutputs:
    @pytest.mark.asyncio
    async def test_empty_when_no_threads_dir(self, tmp_path: Path):
        user_id = uuid4()
        with patch("deerflow.config.paths.Paths") as mock_paths:
            mock_paths.return_value.base_dir = tmp_path
            result = await AIDocumentService.list_personal_outputs(
                AsyncMock(),
                user_id,
            )
        assert result["threads"] == [] and result["total"] == 0

    @pytest.mark.asyncio
    async def test_skips_thread_without_outputs_dir(self, tmp_path: Path):
        user_id = uuid4()
        threads_dir = tmp_path / "users" / str(user_id) / "threads"
        (threads_dir / "t1").mkdir(parents=True)
        with patch("deerflow.config.paths.Paths") as mock_paths:
            mock_paths.return_value.base_dir = tmp_path
            result = await AIDocumentService.list_personal_outputs(
                AsyncMock(),
                user_id,
            )
        assert result["threads"] == [] and result["total"] == 0

    @pytest.mark.asyncio
    async def test_total_counts_only_threads_with_visible_files(self, tmp_path: Path):
        """bug-2232 回归：total 只数非空线程（与前端可见文件夹数一致），
        空 outputs 候选线程不进 total；has_more 仍按候选目录数（两个计数单位不同）。"""
        user_id = uuid4()
        threads_dir = tmp_path / "users" / str(user_id) / "threads"
        (threads_dir / "tid-2" / "user-data" / "outputs").mkdir(parents=True)  # 空 outputs
        (threads_dir / "tid-1" / "user-data" / "outputs").mkdir(parents=True)
        (threads_dir / "tid-1" / "user-data" / "outputs" / "a.md").write_text("# a")

        with patch("deerflow.config.paths.Paths") as mock_paths:
            mock_paths.return_value.base_dir = tmp_path
            result = await AIDocumentService.list_personal_outputs(AsyncMock(), user_id, skip=0, limit=1)

        assert result["total"] == 1, "total 不得计入空 outputs 线程"
        assert result["has_more"] is True, "候选 2 个、扫描 1 个后仍应可翻页"
        assert result["next_skip"] == 1
        # bug-3071 mtime 倒序 → 首页扫到最新的 tid-1（有文件）
        assert [t["thread_id"] for t in result["threads"]] == ["tid-1"]

    @pytest.mark.asyncio
    async def test_returns_files_for_thread_with_outputs(self, tmp_path: Path):
        user_id = uuid4()
        threads_dir = tmp_path / "users" / str(user_id) / "threads"
        outputs_dir = threads_dir / "tid-1" / "user-data" / "outputs"
        outputs_dir.mkdir(parents=True)
        (outputs_dir / "report.md").write_text("# Report")
        (outputs_dir / "data.csv").write_text("a,b\n1,2")

        with patch("deerflow.config.paths.Paths") as mock_paths:
            mock_paths.return_value.base_dir = tmp_path
            result = await AIDocumentService.list_personal_outputs(
                AsyncMock(),
                user_id,
            )
        assert len(result["threads"]) == 1
        assert result["total"] == 1
        assert result["threads"][0]["thread_id"] == "tid-1"
        names = {f["name"] for f in result["threads"][0]["files"]}
        assert names == {"report.md", "data.csv"}

    @pytest.mark.asyncio
    async def test_skips_hidden_paths(self, tmp_path: Path):
        user_id = uuid4()
        threads_dir = tmp_path / "users" / str(user_id) / "threads"
        outputs_dir = threads_dir / "tid-1" / "user-data" / "outputs"
        hidden_dir = outputs_dir / ".tool-results"
        hidden_dir.mkdir(parents=True)
        (hidden_dir / "large.json").write_text("{}")
        (outputs_dir / "visible.md").write_text("# ok")

        with patch("deerflow.config.paths.Paths") as mock_paths:
            mock_paths.return_value.base_dir = tmp_path
            result = await AIDocumentService.list_personal_outputs(
                AsyncMock(),
                user_id,
            )
        names = {f["name"] for f in result["threads"][0]["files"]}
        assert "visible.md" in names
        assert "large.json" not in names

    @pytest.mark.asyncio
    async def test_fallback_display_name_from_md_file(self, tmp_path: Path):
        """线程无标题 -> fallback 用首个 .md 文件名。"""
        user_id = uuid4()
        threads_dir = tmp_path / "users" / str(user_id) / "threads"
        outputs_dir = threads_dir / "tid-1" / "user-data" / "outputs"
        outputs_dir.mkdir(parents=True)
        (outputs_dir / "基地项目消防设计专篇.md").write_text("# doc")

        with patch("deerflow.config.paths.Paths") as mock_paths:
            mock_paths.return_value.base_dir = tmp_path
            result = await AIDocumentService.list_personal_outputs(
                AsyncMock(),
                user_id,
            )
        assert result["threads"][0]["display_name"] == "基地项目消防设计专篇"

    @pytest.mark.asyncio
    async def test_next_skip_advances_by_scanned_count_past_empty_threads(self, tmp_path: Path):
        """bug-2225 回归：空 outputs 线程被过滤后返回数 < 扫描数，游标必须按扫描数推进。

        构造 tid-3(有文件) / tid-2(空 outputs) / tid-1(有文件)（无 threads_meta 时按
        outputs mtime 倒序——bug-3071：sqlite→postgres 切换后 threads_meta 停更，
        created_at 全空，回退键=outputs 目录 mtime；目录按 tid-3/tid-2/tid-1 顺序创建，
        tid-1 的文件最后写入 → mtime 最新在前），limit=2。第一页扫描 [tid-1, tid-3]
        两个非空线程全返回，next_skip 必须是 2——旧逻辑按返回数推进会让窗口重叠，
        整窗无新增时滚动加载永久卡死。
        """
        user_id = uuid4()
        threads_dir = tmp_path / "users" / str(user_id) / "threads"
        (threads_dir / "tid-3" / "user-data" / "outputs").mkdir(parents=True)
        (threads_dir / "tid-3" / "user-data" / "outputs" / "a.md").write_text("# a")
        (threads_dir / "tid-2" / "user-data" / "outputs").mkdir(parents=True)  # 空 outputs
        (threads_dir / "tid-1" / "user-data" / "outputs").mkdir(parents=True)
        (threads_dir / "tid-1" / "user-data" / "outputs" / "b.md").write_text("# b")
        # 排序断言依赖 outputs 目录 mtime 相对顺序；三目录若落进同一 FS 时钟 tick
        # （Windows ~10-15ms），mtime 全等时顺序由 iterdir 枚举序（NTFS 字母序，
        # tid-1 最前）决定，本断言（只收 tid-1）会随机翻车——2026-12-04 缓存上线
        # 后实测 ~1/6。显式钉 mtime：tid-1(最新) > tid-2 > tid-3(最旧)。
        import os as _os

        _os.utime(threads_dir / "tid-3" / "user-data" / "outputs", (1000, 1000))
        _os.utime(threads_dir / "tid-2" / "user-data" / "outputs", (2000, 2000))
        _os.utime(threads_dir / "tid-1" / "user-data" / "outputs", (3000, 3000))

        with patch("deerflow.config.paths.Paths") as mock_paths:
            mock_paths.return_value.base_dir = tmp_path

            # 第一页：扫描 2 个线程，仅返回 1 个非空
            page1 = await AIDocumentService.list_personal_outputs(AsyncMock(), user_id, skip=0, limit=2)
            assert page1["next_skip"] == 2, "游标必须按扫描数(2)而非返回数(1)推进"
            assert [t["thread_id"] for t in page1["threads"]] == ["tid-1"]
            assert page1["has_more"] is True

            # 按 next_skip 翻页到达剩余窗口（构造更多空线程时旧逻辑会整窗无新增而卡死）
            page2 = await AIDocumentService.list_personal_outputs(AsyncMock(), user_id, skip=page1["next_skip"], limit=2)
            assert page2["next_skip"] == 3
            assert [t["thread_id"] for t in page2["threads"]] == ["tid-3"]
            assert page2["has_more"] is False

    @pytest.mark.asyncio
    async def test_pagination_never_stalls_on_all_empty_window(self, tmp_path: Path):
        """bug-2225 回归（卡死形态）：整页全是空 outputs 线程时，按 next_skip 翻页仍前进。

        旧前端算法（按返回数推进）在此数据上 skip 永远停在 0，has_more=true，
        滚动加载永远拉不出 tid-1 的文件。
        """
        user_id = uuid4()
        threads_dir = tmp_path / "users" / str(user_id) / "threads"
        for i in range(2, 7):  # tid-6..tid-2 空，tid-1 有文件（thread_id 倒序 → 空的排前）
            (threads_dir / f"tid-{i}" / "user-data" / "outputs").mkdir(parents=True)
        (threads_dir / "tid-1" / "user-data" / "outputs").mkdir(parents=True)
        (threads_dir / "tid-1" / "user-data" / "outputs" / "x.md").write_text("# x")
        # 同上：显式钉 mtime 消除同 tick 目录的排序运气（tid-1 最旧 → 空线程排前）
        import os as _os

        for i in range(2, 7):
            _os.utime(threads_dir / f"tid-{i}" / "user-data" / "outputs", (1000 + i, 1000 + i))
        _os.utime(threads_dir / "tid-1" / "user-data" / "outputs", (500, 500))

        with patch("deerflow.config.paths.Paths") as mock_paths:
            mock_paths.return_value.base_dir = tmp_path
            skip, seen, hops = 0, set(), 0
            while hops < 10:
                hops += 1
                page = await AIDocumentService.list_personal_outputs(AsyncMock(), user_id, skip=skip, limit=2)
                seen.update(t["thread_id"] for t in page["threads"])
                if not page["has_more"]:
                    break
                assert page["next_skip"] > skip, f"卡死：skip={skip} 无法前进"
                skip = page["next_skip"]
            assert seen == {"tid-1"}, "按 next_skip 翻页必须能到达全部非空线程"
            assert hops < 10


    @pytest.mark.asyncio
    async def test_cache_invalidates_when_new_thread_appears(self, tmp_path: Path):
        """2026-12-04 性能缓存回归：签名未变时复用扫描，新线程目录出现必须
        改变签名 → 立即重扫可见（不许 TTL 窗口内隐藏新文档）。
        顺带覆盖缓存命中路径：同签名重复调用的结果必须与首次一致。"""
        user_id = uuid4()
        threads_dir = tmp_path / "users" / str(user_id) / "threads"
        (threads_dir / "tid-1" / "user-data" / "outputs").mkdir(parents=True)
        (threads_dir / "tid-1" / "user-data" / "outputs" / "a.md").write_text("# a")

        with patch("deerflow.config.paths.Paths") as mock_paths:
            mock_paths.return_value.base_dir = tmp_path
            first = await AIDocumentService.list_personal_outputs(AsyncMock(), user_id)
            assert first["total"] == 1

            # 缓存命中：同签名重复调用结果一致
            again = await AIDocumentService.list_personal_outputs(AsyncMock(), user_id)
            assert again["total"] == first["total"]
            assert [t["thread_id"] for t in again["threads"]] == [t["thread_id"] for t in first["threads"]]

            # 新线程出现（t2 带文件）→ outputs 目录集合 mtime 变化 → 签名失效 → 重扫
            (threads_dir / "tid-2" / "user-data" / "outputs").mkdir(parents=True)
            (threads_dir / "tid-2" / "user-data" / "outputs" / "b.md").write_text("# b")
            second = await AIDocumentService.list_personal_outputs(AsyncMock(), user_id)
            ids = {t["thread_id"] for t in second["threads"]}
            assert "tid-2" in ids, "缓存失效路径失灵：新文档线程在 TTL 窗口内不可见"
            assert second["total"] == 2

            # 已有线程新增文件（outputs 目录 mtime 变化）→ 同样必须重扫可见
            (threads_dir / "tid-1" / "user-data" / "outputs" / "c.md").write_text("# c")
            third = await AIDocumentService.list_personal_outputs(AsyncMock(), user_id)
            t1_files = next(t for t in third["threads"] if t["thread_id"] == "tid-1")["files"]
            assert {f["name"] for f in t1_files} == {"a.md", "c.md"}, "已有线程新增文件未被缓存失效捕获"


class TestPersonalOutputsResponseContract:
    def test_response_model_serializes_next_skip(self):
        """bug-4954 回归：691f376b8 给 service 返回值加了 next_skip 游标，但
        PersonalOutputsResponse 漏声明该字段——FastAPI response_model 会静默剥离
        未声明字段（不报错、不进日志），首窗全空时前端游标回退 threads.length=0
        永久卡死，「我的文档」列表全空白。路由契约必须携带游标。"""
        from app.extensions.schemas import PersonalOutputsResponse

        dumped = PersonalOutputsResponse.model_validate({"threads": [], "total": 47, "has_more": True, "next_skip": 20}).model_dump()
        assert dumped["next_skip"] == 20, "response_model 剥离了 next_skip——首窗空时前端游标会永久卡 0"


class TestPersonalDocMetaModel:
    def test_model_tablename(self):
        from app.extensions.models import PersonalDocMeta

        assert PersonalDocMeta.__tablename__ == "personal_doc_meta"
