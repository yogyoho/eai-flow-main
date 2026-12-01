"""把材料评价词表写入 OntoStudio materials 域（幂等，可重复执行）。

为什么是脚本而不是接口：materials 域与 market 域同模式——行同驻 `dg_entities` /
`dg_relations`，写入路径只有本脚本与人工审核动作，不额外开 HTTP 写入口。
MatEval 只读消费（MCP `search_objects` / `get_links`）。

幂等键：实体 `(domain, etype, norm_name)`（库内唯一索引 `uq_dg_entities_natural`），
关系 `(subject_id, predicate, object_id)`。重复执行只更新 canonical_name/attrs。

fail-closed：词表里的 etype / predicate 必须已在注册表（`materials.yaml`）声明，
否则直接退出——避免「脚本写进去、本体读不出来」的静默漂移。

用法（容器内，或宿主带 ONTOLOGY_DB_URL）::

    python scripts/seed_materials_vocabulary.py
    python scripts/seed_materials_vocabulary.py --dry-run
    python scripts/seed_materials_vocabulary.py --vocabulary scripts/materials_vocabulary.yaml
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.doc_graph.tables import DgEntity, DgRelation
from app.ontology.registry import REGISTRY_DIR, load_registry

DOMAIN = "materials"
OBJECT_TYPE = "materials_entity"
RELATION_TYPE = "materials_relation"
DEFAULT_VOCABULARY = Path(__file__).parent / "materials_vocabulary.yaml"


def _load_vocabulary(path: Path) -> dict[str, Any]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entities = payload.get("entities") or []
    if not entities:
        raise SystemExit(f"词表为空：{path}")
    seen: set[str] = set()
    for item in entities:
        key = item.get("key")
        if not key or key in seen:
            raise SystemExit(f"词表实体 key 缺失或重复：{key!r}")
        seen.add(key)
        for field in ("etype", "canonical_name", "norm_name"):
            if not item.get(field):
                raise SystemExit(f"{key} 缺字段 {field}")
    for rel in payload.get("relations") or []:
        for side in ("subject", "object"):
            if rel.get(side) not in seen:
                raise SystemExit(f"关系引用了未声明的实体 key：{rel.get(side)!r}")
    return payload


def _check_against_registry(payload: dict[str, Any]) -> None:
    """词表只允许声明注册表里已有的 etype / predicate。"""
    reg = load_registry(REGISTRY_DIR)
    obj = reg.object_types.get(OBJECT_TYPE)
    rel = reg.object_types.get(RELATION_TYPE)
    if obj is None or rel is None:
        raise SystemExit(f"注册表缺 {OBJECT_TYPE}/{RELATION_TYPE}（先加载 materials.yaml）")
    etype_enum = next((p.enum for p in obj.properties if p.name == "etype"), None) or []
    predicate_enum = next((p.enum for p in rel.properties if p.name == "predicate"), None) or []
    bad_etypes = {e["etype"] for e in payload["entities"]} - set(etype_enum)
    bad_predicates = {r["predicate"] for r in payload.get("relations") or []} - set(predicate_enum)
    if bad_etypes or bad_predicates:
        raise SystemExit(f"词表与注册表不一致：etype={sorted(bad_etypes)} predicate={sorted(bad_predicates)}")


def _entity_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for item in payload["entities"]:
        rows.append(
            {
                "domain": DOMAIN,
                "etype": item["etype"],
                "canonical_name": str(item["canonical_name"]),
                "norm_name": str(item["norm_name"]),
                "attrs": item.get("attrs") or {},
                "confidence": 1.0,
                "status": "active",
            }
        )
    return rows


async def _seed(payload: dict[str, Any], *, dry_run: bool) -> dict[str, int]:
    rows = _entity_rows(payload)
    if dry_run:
        return {"entities": len(rows), "relations": len(payload.get("relations") or [])}

    from app.ontology.connectors import _ext_url

    engine = create_async_engine(_ext_url(), poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            stmt = pg_insert(DgEntity).values(rows)
            stmt = stmt.on_conflict_do_update(
                index_elements=["domain", "etype", "norm_name"],
                set_={
                    "canonical_name": stmt.excluded.canonical_name,
                    "attrs": stmt.excluded.attrs,
                    "status": stmt.excluded.status,
                },
            )
            await conn.execute(stmt)

            # key → id：词表 key 自带 etype，用 (etype, norm_name) 在库内定位。
            known = (await conn.execute(select(DgEntity.id, DgEntity.etype, DgEntity.norm_name).where(DgEntity.domain == DOMAIN))).all()
            by_natural = {(row.etype, row.norm_name): row.id for row in known}
            key_to_id: dict[str, Any] = {}
            for item in payload["entities"]:
                natural = (item["etype"], str(item["norm_name"]))
                if natural not in by_natural:
                    raise SystemExit(f"实体写入后未找到：{item['key']} {natural}")
                key_to_id[item["key"]] = by_natural[natural]

            existing = {
                (row.subject_id, row.predicate, row.object_id)
                for row in (await conn.execute(select(DgRelation.subject_id, DgRelation.predicate, DgRelation.object_id).join(DgEntity, DgEntity.id == DgRelation.subject_id).where(DgEntity.domain == DOMAIN))).all()
            }
            inserted = 0
            for rel in payload.get("relations") or []:
                triple = (key_to_id[rel["subject"]], rel["predicate"], key_to_id[rel["object"]])
                if triple in existing:
                    continue
                await conn.execute(
                    DgRelation.__table__.insert().values(
                        subject_id=triple[0],
                        predicate=triple[1],
                        object_id=triple[2],
                        attrs=rel.get("attrs") or {},
                        confidence=1.0,
                    )
                )
                existing.add(triple)
                inserted += 1
    finally:
        await engine.dispose()
    return {"entities": len(rows), "relations": len(payload.get("relations") or []), "relations_inserted": inserted}


def main() -> int:
    parser = argparse.ArgumentParser(description="把材料评价词表写入 OntoStudio materials 域（幂等）")
    parser.add_argument("--vocabulary", default=str(DEFAULT_VOCABULARY))
    parser.add_argument("--dry-run", action="store_true", help="只校验词表与注册表，不写库")
    args = parser.parse_args()

    path = Path(args.vocabulary)
    if not path.is_file():
        raise SystemExit(f"找不到词表：{path}")
    payload = _load_vocabulary(path)
    _check_against_registry(payload)
    summary = asyncio.run(_seed(payload, dry_run=args.dry_run))
    print(json.dumps({"ok": True, "domain": DOMAIN, "dry_run": args.dry_run, **summary}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
