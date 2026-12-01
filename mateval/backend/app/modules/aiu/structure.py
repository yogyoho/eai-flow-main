"""AIU-02 结构化率（详细设计 §7.6）。

口径：结构化率衡量「非结构化来源被解析/映射成结构化记录」的比例，分母只取非 tabular
快照（text / image / mixed），tabular 本就是结构化来源，不进分母。

证据优先级（判不了就 N/A，不拿 0/1 分冒充）：

1. 快照 ``metadata.structured_records`` 声明了解析/映射产出的条数 → 按声明值计；
   声明值超过样本数时按样本数截断（脏数据不能把分数抬到 1 以上）。
2. 全部未声明时，用同数据集同指纹的 tabular 快照作为解析产物推导
   ``structured = min(tabular.sample_count, 非结构化样本合计)``；tabular 快照
   ``metadata.derived_from`` 指向某个非结构化快照时优先取它，否则取最新一份并标注
   ``assumed_parsed=true``（说明是推断，不是来源自报）。

部分声明、部分未声明时只对已声明快照计分，未声明的列入 ``unevaluable`` 并如实披露，
不让「不知道为什么」的记录拉低分数。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.data import MevDataSnapshot

UNSTRUCTURED_MODALITIES = frozenset({"text", "image", "mixed"})
TABULAR_MODALITY = "tabular"


@dataclass
class StructureOutcome:
    """结构化率结论；score=None 即不可评（绝不伪造分数）。"""

    score: float | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None
    hits: list[str] = field(default_factory=list)


def _declared_count(value: Any) -> int | None:
    """metadata.structured_records 只接受非负整数（含整值浮点），其余按未声明。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value >= 0 and value.is_integer():
        return int(value)
    return None


def _sample_count(snapshot: dict[str, Any]) -> int:
    value = snapshot.get("sample_count")
    return int(value) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def snapshot_view(row: MevDataSnapshot) -> dict[str, Any]:
    """库行 → 纯量 dict（纯函数只吃 dict，便于单测）。"""
    return {
        "snapshot_id": row.snapshot_id,
        "modality": row.modality,
        "sample_count": int(row.sample_count or 0),
        "metadata": row.metadata_json or {},
        "created_at": row.created_at,
    }


def structure_metric(snapshots: list[dict[str, Any]]) -> StructureOutcome:
    """按声明 → 表格产物推导的顺序计算结构化率；快照按 created_at 倒序传入。"""
    unstructured = [s for s in snapshots if s.get("modality") in UNSTRUCTURED_MODALITIES and _sample_count(s) > 0]
    if not unstructured:
        return StructureOutcome(
            detail={"evidence": "none", "unstructured_snapshots": 0},
            reason="无非结构化来源（数据已全部结构化）",
        )

    declared: list[tuple[dict[str, Any], int]] = []
    undeclared: list[dict[str, Any]] = []
    for snapshot in unstructured:
        count = _declared_count((snapshot.get("metadata") or {}).get("structured_records"))
        if count is None:
            undeclared.append(snapshot)
        else:
            declared.append((snapshot, count))

    if declared:
        total = 0
        structured = 0
        items: list[dict[str, Any]] = []
        for snapshot, count in declared:
            samples = _sample_count(snapshot)
            got = min(count, samples)
            total += samples
            structured += got
            items.append(
                {
                    "snapshot_id": snapshot["snapshot_id"],
                    "modality": snapshot.get("modality"),
                    "total": samples,
                    "structured": got,
                    "declared": count,
                }
            )
        detail = {
            "evidence": "snapshot_metadata",
            "total_records": total,
            "structured_records": structured,
            "snapshots": items,
            "unevaluable": [s["snapshot_id"] for s in undeclared],
        }
        if total <= 0:
            return StructureOutcome(detail=detail, reason="非结构化样本数为 0，结构化率不可评")
        hits = [f"unstructured_records:{total - structured}"] if structured < total else []
        return StructureOutcome(score=structured / total, detail=detail, hits=hits)

    tables = [s for s in snapshots if s.get("modality") == TABULAR_MODALITY and _sample_count(s) > 0]
    if not tables:
        return StructureOutcome(
            detail={
                "evidence": "none",
                "unstructured": [
                    {
                        "snapshot_id": s["snapshot_id"],
                        "modality": s.get("modality"),
                        "total": _sample_count(s),
                    }
                    for s in undeclared
                ],
            },
            reason="无非结构化来源的解析/映射产物（缺 structured_records 声明或表格快照；补齐即可评）",
        )

    source_ids = {s["snapshot_id"] for s in unstructured}
    preferred = [t for t in tables if (t.get("metadata") or {}).get("derived_from") in source_ids]
    table = preferred[0] if preferred else tables[0]
    total = sum(_sample_count(s) for s in unstructured)
    structured = min(_sample_count(table), total)
    detail = {
        "evidence": "parsed_snapshot",
        "total_records": total,
        "structured_records": structured,
        "tabular_snapshot_id": table["snapshot_id"],
        "tabular_derived_from": (table.get("metadata") or {}).get("derived_from"),
        "assumed_parsed": not preferred,
        "unstructured": [
            {"snapshot_id": s["snapshot_id"], "modality": s.get("modality"), "total": _sample_count(s)}
            for s in unstructured
        ],
    }
    if total <= 0:
        return StructureOutcome(detail=detail, reason="非结构化样本数为 0，结构化率不可评")
    hits = [f"unstructured_records:{total - structured}"] if structured < total else []
    return StructureOutcome(score=structured / total, detail=detail, hits=hits)


async def load_structure_snapshots(
    session: AsyncSession, dataset_id: str, dataset_fingerprint: str | None = None
) -> list[dict[str, Any]]:
    """该数据集（可选限定当前指纹）的全部快照，按 created_at 倒序。

    限定指纹与任务的锁定口径一致：指标只对当前版本的数据负责，历史指纹的解析产物
    不参与本次计分。
    """
    stmt = select(MevDataSnapshot).where(MevDataSnapshot.dataset_id == dataset_id)
    if dataset_fingerprint:
        stmt = stmt.where(MevDataSnapshot.dataset_fingerprint == dataset_fingerprint)
    rows = (await session.execute(stmt.order_by(MevDataSnapshot.created_at.desc()))).scalars().all()
    return [snapshot_view(row) for row in rows]
