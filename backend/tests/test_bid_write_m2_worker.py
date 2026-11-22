"""批廿一 M2-c:worker 接线(fields 持久化/自动预审查/generate_and_record)
+ generate / export-precheck 端点。夹具形态同 test_bid_write_routers(独立子
应用+双 override;两表+SkillRun 定点建)。"""

import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, str(Path(__file__).parent))

from app.extensions.bid_write import crud, models, worker
from app.extensions.bid_write import routers as R
from app.extensions.database import Base, get_db


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as c:
        await c.run_sync(
            Base.metadata.create_all,
            tables=[
                models.WriteTask.__table__,
                models.MatrixRow.__table__,
                R._SkillRun.__table__,
                models.MaterialEntity.__table__,
                models.MaterialProfile.__table__,
                models.BidWritePolicy.__table__,
                models.TaskDocument.__table__,
                models.BidWriteDocumentRevision.__table__,
                models.BidWriteFormatProfile.__table__,
                models.BidWriteRevisionFormatProfile.__table__,
            ],
        )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        yield s
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db):
    app = FastAPI()
    app.include_router(R.router)
    app.dependency_overrides[R.current_owner] = lambda: "u1"
    app.dependency_overrides[get_db] = lambda: db
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


def _fake_extract_with_boq(docs, field_paths):
    """带 boq 的抽取桩:matrix+生成都有实体面(金额链可走通)。"""
    return {
        "fields": {
            "tender.boq_items": [
                {"id": "1.1", "name": "设备安装", "qty": 2, "unit": "套"},
                {"id": "1.2", "name": "调试", "qty": 1, "unit": "项"},
            ],
            "tender.required_validity_days": 90,
            "tender.deposit_required": True,
            "tender.attachment_requirements": [{"no": "1", "name": "营业执照", "mandatory": "★", "clause": "3.1"}],
            "tender.bid_deadline": "2026-12-01",
        },
        "provenance": {},
        "confidence": {},
    }


async def _ready_task(db, monkeypatch):
    """推进到 matrix_ready 的任务(engine_meta.fields 已持久化+自动预审查已跑)。"""
    from app.extensions.bid_review import parse

    task = await crud.create_task(db, "u1")
    meta = dict(task.engine_meta or {})
    meta["docs"] = [{"doc_id": "t.txt", "role": "tender", "kind": "text", "slug": "t", "status": "raw"}]
    task.engine_meta = meta
    await db.commit()

    async def fake_ocr(db_):
        return None

    async def fake_parse_raw(owner, task_id, entry, ocr_fn):
        return {**entry, "status": "parsed"}

    monkeypatch.setattr(parse, "build_ocr_fn", fake_ocr)
    monkeypatch.setattr(parse, "parse_raw", fake_parse_raw)
    monkeypatch.setattr(parse, "docs_from_entries", lambda o, t_, e: [{"doc_id": "t.txt", "role": "tender", "text": "全文"}])
    return await worker.advance_write_task(db, task.id, "u1", extract_fn=_fake_extract_with_boq)


@pytest.mark.asyncio
async def test_advance_persists_fields_and_autoruns(db, monkeypatch):
    """meta["fields"] 持久化;matrix_ready 落库即自动预审查(skill_run 行存在,
    material 缺→blocked True 诚实,BL-001 D0 首败短路进 reasons)。"""
    task = await _ready_task(db, monkeypatch)
    assert task.status == "matrix_ready"
    refreshed = await crud.get_task(db, task.id, "u1")
    assert refreshed.engine_meta["fields"]["tender.required_validity_days"] == 90
    run = await crud.latest_skill_run(db, task_id=task.id, owner_id="u1")
    assert run is not None and run.blocked is True  # 素材缺→BL-001 D0 阻断=诚实
    assert "SK-BL-001" in (run.verdict or {}).get("reasons", [])
    assert (run.verdict or {}).get("results")  # gaps 断言维度消费面
    # 批三十四:首次生成自动装配正文 AST(不是演示文档)
    doc = await crud.get_document(db, task_id=task.id, owner_id="u1")
    assert doc is not None and doc.schema_version == "0.3.0"
    titles = [((node.get("attrs") or {}).get("title")) for node in doc.ast["content"] if node.get("type") == "section"]
    assert titles == ["一、投标函", "二、开标一览表", "三、商务响应表", "四、附件索引"]


@pytest.mark.asyncio
async def test_generate_endpoint_records(client, db, monkeypatch):
    """POST generate(knobs 入 meta)+ verdict 落库;409=未就绪面。"""
    task = await _ready_task(db, monkeypatch)
    r = await client.post(f"/api/extensions/bid-write/tasks/{task.id}/generate", json={"unit_prices": {"1.1": "800000", "1.2": "400000"}, "sign_date": "2026-11-20"})
    assert r.status_code == 200
    body = r.json()
    assert body["blocked"] is True and "SK-BL-001" in body["verdict"]["reasons"]  # material 缺=诚实
    # 批廿五 P1-δ:L4-008 参与(响应表投影 bid.response_sections+tender 快照合并)hyb det
    # 零命中→水印摘除(None);L4 advisory-only,blocked 独立不翻转(上方仍 True)。
    assert body["verdict"]["watermark"] is None
    assert (body["verdict"]["l4"] or {}).get("participants") == ["L4-008"]
    refreshed = await crud.get_task(db, task.id, "u1")
    assert refreshed.engine_meta["knobs"]["unit_prices"] == {"1.1": "800000", "1.2": "400000"}
    # 未就绪 409
    t2 = await crud.create_task(db, "u1")
    r2 = await client.post(f"/api/extensions/bid-write/tasks/{t2.id}/generate", json={})
    assert r2.status_code == 409


@pytest.mark.asyncio
async def test_generate_regenerate_document_overwrites(client, db, monkeypatch):
    """批卅六:regenerate_document=True 受控重建已有正文(无修订面);
    knobs 不被控制面污染;旋钮变更后正文内容随重建更新。"""
    task = await _ready_task(db, monkeypatch)
    r1 = await client.post(
        f"/api/extensions/bid-write/tasks/{task.id}/generate",
        json={"sign_date": "2026-11-20"},
    )
    assert r1.status_code == 200
    before = await crud.get_document(db, task_id=task.id, owner_id="u1")
    assert before is not None
    # 同一 AsyncSession identity map:put 后 before.ast 与 after.ast 是同一 dict,
    # 快照必须深拷贝,否则自比恒等
    import copy as _copy

    ast_before = _copy.deepcopy(before.ast)

    r2 = await client.post(
        f"/api/extensions/bid-write/tasks/{task.id}/generate",
        json={"sign_date": "2026-12-31", "regenerate_document": True},
    )
    assert r2.status_code == 200
    after = await crud.get_document(db, task_id=task.id, owner_id="u1")
    assert after is not None
    assert after.ast != ast_before  # 旋钮变更+重建 → 正文内容随重建更新
    refreshed = await crud.get_task(db, task.id, "u1")
    assert refreshed.engine_meta["knobs"]["sign_date"] == "2026-12-31"
    assert "regenerate_document" not in refreshed.engine_meta["knobs"]


@pytest.mark.asyncio
async def test_generate_regenerate_refused_when_revision_exists(client, db, monkeypatch):
    """批卅六:存在审批修订时 regenerate_document=True → 409,正文保持原样。"""
    from app.extensions.bid_write import approval as approval_mod

    task = await _ready_task(db, monkeypatch)
    r1 = await client.post(f"/api/extensions/bid-write/tasks/{task.id}/generate", json={})
    assert r1.status_code == 200
    doc_before = await crud.get_document(db, task_id=task.id, owner_id="u1")
    assert doc_before is not None
    ast_snapshot = doc_before.ast
    rev = models.BidWriteDocumentRevision(
        task_id=task.id,
        owner_id="u1",
        revision_no=1,
        ast=ast_snapshot,
        schema_version="0.3.0",
        doc_hash=approval_mod.canonical_hash(ast_snapshot),
        assertion_snapshot={},
        status="submitted",
    )
    db.add(rev)
    await db.commit()
    r2 = await client.post(
        f"/api/extensions/bid-write/tasks/{task.id}/generate",
        json={"regenerate_document": True},
    )
    assert r2.status_code == 409
    assert "审批修订" in r2.json()["detail"]
    doc_after = await crud.get_document(db, task_id=task.id, owner_id="u1")
    assert doc_after is not None and doc_after.ast == ast_snapshot


@pytest.mark.asyncio
async def test_export_precheck_readonly(client, db, monkeypatch):
    """export-precheck 只读重算:不落新 skill_run;watermark/reasons/计数面齐。"""
    task = await _ready_task(db, monkeypatch)
    before = await crud.latest_skill_run(db, task_id=task.id, owner_id="u1")
    r = await client.post(f"/api/extensions/bid-write/tasks/{task.id}/export-precheck")
    assert r.status_code == 200
    body = r.json()
    assert body["watermark"] == "商务风险未确认"
    assert "SK-BL-001" in body["reasons"] and body["blocked"] is True
    assert body["assertion_counts"]
    after = await crud.latest_skill_run(db, task_id=task.id, owner_id="u1")
    assert (before.id,) == (after.id,)  # 只读无新行


def test_matrix_evidence_refs_skips_list_and_synthesized_provenance():
    """列表摘要/合成 quote 不得冒充每一行的可复核原文证据。"""
    row = SimpleNamespace(
        evidence_refs=[],
        source_path="tender.attachment_requirements",
    )
    provenance = {
        "tender.attachment_requirements": {
            "doc_id": "t.txt",
            "quote": "营业执照",
            "synthesized": True,
        }
    }
    fields = {"tender.attachment_requirements": [{"name": "营业执照"}]}
    assert worker._matrix_evidence_refs(row, provenance, fields) == []

    scalar = SimpleNamespace(
        evidence_refs=[],
        source_path="tender.deposit_required",
    )
    provenance["tender.deposit_required"] = {
        "doc_id": "t.txt",
        "quote": "比选保证金：10000元",
        "page": 2,
    }
    fields["tender.deposit_required"] = 10000
    assert worker._matrix_evidence_refs(scalar, provenance, fields) == [{"path": "doc:t.txt", "quote": "比选保证金：10000元", "page": 2}]
