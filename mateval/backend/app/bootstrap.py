"""MatEval 首启种子数据装配（幂等：已存在即跳过）。

- CLI：``python -m app.bootstrap``（先补建缺失表，再落种子，输出计数摘要）；
- 供 main lifespan 调用：``await seed_if_empty()`` —— 在 lifespan 的
  ``auto_create_schema`` 建表之后、``yield`` 之前调用一次即可（main.py 由
  汇总任务接入，本文件不改 main.py）。

种子内容见 app/modules/evalconfig/seed_data.py：21 个 active 算子、22 张指标卡
（21 published + GEN-03 草稿）、5 个配置集（4 published + 字典引用校验所依赖的
发布态）、指标字典 2026.11.1（21 张已发布卡快照）。created_by/approved_by 统一
使用系统账号常量。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.evalconfig.seed_data import (
    CONFIG_PROFILES,
    DICT_NOTE,
    DICT_VERSION,
    OPERATORS,
    SYSTEM_USER_ID,
    dict_cards,
    indicator_cards,
)

logger = logging.getLogger("mateval.bootstrap")
SYSTEM_UUID = uuid.UUID(SYSTEM_USER_ID)  # created_by / approved_by / published_by 常量（sa.Uuid 需 UUID 对象）


async def _ensure_schema(session: AsyncSession) -> None:
    """补建缺失表（checkfirst，幂等；生产建表走 alembic，此处兜底）。"""
    import app.models  # noqa: F401  在 create_all 前注册全部模型
    from app.db.base import Base
    from app.db.engine import get_engine

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _next_id(session: AsyncSession, model: Any) -> int | None:
    """SQLite 兜底取号：BigInteger 主键在 SQLite 上没有 IDENTITY 自增，显式 max(id)+1。

    PG 上返回 None（走 GENERATED ALWAYS AS IDENTITY，禁止显式插值）。
    """
    from app.db.engine import is_postgres

    if is_postgres():
        return None
    current = (await session.execute(select(func.max(model.id)))).scalar_one()
    return int(current or 0) + 1


async def _seed_operators(session: AsyncSession) -> int:
    from app.models.meta import MevOperator

    inserted = 0
    for item in OPERATORS:
        exists = await session.get(MevOperator, {"operator_id": item["operator_id"], "version": item["version"]})
        if exists is not None:
            continue
        session.add(
            MevOperator(
                operator_id=item["operator_id"],
                version=item["version"],
                name=item["name"],
                dim_scope=item["dim_scope"],
                input_schema=item["input_schema"],
                output_schema=item["output_schema"],
                entrypoint=item["entrypoint"],
                resource_class=item["resource_class"],
                needs_gpu=item["needs_gpu"],
                timeout_seconds=item["timeout_seconds"],
                status=item["status"],
                gray_percent=None,
                registered_at=datetime.now(UTC),
                created_by=SYSTEM_UUID,
            )
        )
        inserted += 1
    return inserted


async def _seed_indicator_cards(session: AsyncSession) -> int:
    from app.models.meta import MevIndicatorCard

    inserted = 0
    now = datetime.now(UTC)
    next_id = await _next_id(session, MevIndicatorCard)
    for item in indicator_cards():
        exists = (
            await session.execute(
                select(MevIndicatorCard).where(
                    MevIndicatorCard.indicator_id == item["indicator_id"],
                    MevIndicatorCard.version == item["version"],
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            continue
        session.add(
            MevIndicatorCard(
                id=next_id,  # SQLite 无 IDENTITY 自增（BigInteger 主键），显式取号；PG 上为 None
                indicator_id=item["indicator_id"],
                version=item["version"],
                dim_l1=item["dim_l1"],
                dim_l2=item["dim_l2"],
                name=item["name"],
                definition=item["definition"],
                formula=item["formula"],
                operator_id=item["operator_id"],
                operator_version=item["operator_version"],
                inputs=item["inputs"],
                value_domain=item["value_domain"],
                thresholds=item["thresholds"],
                na_rule=item["na_rule"],
                default_weight=item["default_weight"],
                audit_level=item["audit_level"],
                status=item["status"],
                published_at=now if item["status"] == "published" else None,
                created_by=SYSTEM_UUID,
                created_at=now,
                updated_at=now,
            )
        )
        inserted += 1
        if next_id is not None:
            next_id += 1
    return inserted


async def _seed_config_profiles(session: AsyncSession) -> int:
    from app.common.hashing import sha256_of
    from app.models.meta import MevConfigProfile

    inserted = 0
    now = datetime.now(UTC)
    next_id = await _next_id(session, MevConfigProfile)
    for item in CONFIG_PROFILES:
        exists = (
            await session.execute(
                select(MevConfigProfile).where(
                    MevConfigProfile.profile_type == item["profile_type"],
                    MevConfigProfile.profile_id == item["profile_id"],
                    MevConfigProfile.version == item["version"],
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            continue
        session.add(
            MevConfigProfile(
                id=next_id,  # SQLite 无 IDENTITY 自增（BigInteger 主键），显式取号；PG 上为 None
                profile_type=item["profile_type"],
                profile_id=item["profile_id"],
                version=item["version"],
                domain=item["domain"],
                scenario=item["scenario"],
                payload=item["payload"],
                payload_hash=sha256_of(item["payload"]),
                change_note=item["change_note"],
                status="published",
                created_by=SYSTEM_UUID,
                submitted_by=SYSTEM_UUID,
                submitted_at=now,
                approved_by=SYSTEM_UUID,
                approved_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        inserted += 1
        if next_id is not None:
            next_id += 1
    return inserted


async def _seed_dict_release(session: AsyncSession) -> int:
    from app.common.hashing import sha256_of
    from app.models.meta import MevDictRelease

    exists = await session.get(MevDictRelease, DICT_VERSION)
    if exists is not None:
        return 0
    cards = dict_cards()
    session.add(
        MevDictRelease(
            dict_ver=DICT_VERSION,
            cards=cards,
            cards_hash=sha256_of(cards),
            note=DICT_NOTE,
            status="published",
            published_by=SYSTEM_UUID,
            published_at=datetime.now(UTC),
        )
    )
    return 1


async def seed_if_empty() -> dict[str, int]:
    """按依赖顺序落种子（算子 → 指标卡 → 配置集 → 字典），返回各类新增计数。"""
    from app.db.engine import new_session

    summary: dict[str, int] = {}
    async with new_session() as session:
        await _ensure_schema(session)
        summary["operators"] = await _seed_operators(session)
        summary["indicators"] = await _seed_indicator_cards(session)
        summary["config_profiles"] = await _seed_config_profiles(session)
        summary["dict_releases"] = await _seed_dict_release(session)
        summary["dict_items"] = await _seed_dict_items(session)
        await session.commit()
    logger.info("种子数据落库完成：%s", summary)
    return summary


# 通用分类字典种子（领域 / 分级 / 等级 / 凭证类型 / 触发方式）；
# 与迁移 0002 的预置行一致，幂等：存在即跳过（auto_create_schema 路径也生效）。
DICT_ITEMS_SEED: list[tuple[str, str, str, int]] = [
    ("domain", "steel", "钢铁", 10),
    ("domain", "nonferrous", "有色金属", 20),
    ("domain", "inorganic", "无机非金属", 30),
    ("domain", "fiber", "纤维复合材料", 40),
    ("domain", "frontier", "前沿材料", 50),
    ("data_class", "public", "公开", 10),
    ("data_class", "internal", "内部", 20),
    ("data_class", "high_value", "高值", 30),
    ("grade", "A", "A 级（优）", 10),
    ("grade", "B", "B 级（良）", 20),
    ("grade", "C", "C 级（合格）", 30),
    ("grade", "D", "D 级（差）", 40),
    ("cred_type", "org_qualification", "机构资质", 10),
    ("cred_type", "instrument_calibration", "仪器检定", 20),
    ("cred_type", "literature_doi", "文献 DOI", 30),
    ("cred_type", "node_signature", "节点签名", 40),
    ("task_trigger", "manual", "手动", 10),
    ("task_trigger", "scheduled", "定期", 20),
    ("task_trigger", "inbound", "入库", 30),
    ("task_trigger", "recompute", "复算", 40),
    ("task_trigger", "appeal", "申诉", 50),
    ("task_trigger", "repro", "复现", 60),
]


async def _seed_dict_items(session: AsyncSession) -> int:
    from app.models.meta import MevDictItem

    inserted = 0
    existing = {
        (r[0], r[1])
        for r in (await session.execute(select(MevDictItem.dict_type, MevDictItem.item_code))).all()
    }
    now = datetime.now(UTC)
    for dict_type, item_code, label, sort_no in DICT_ITEMS_SEED:
        if (dict_type, item_code) in existing:
            continue
        session.add(
            MevDictItem(
                dict_type=dict_type,
                item_code=item_code,
                item_label=label,
                sort_no=sort_no,
                created_at=now,
                updated_at=now,
            )
        )
        inserted += 1
    return inserted


async def _amain() -> None:
    from app.db.engine import dispose_engine

    summary = await seed_if_empty()
    await dispose_engine()
    print(
        "MatEval 种子数据：算子 +{operators}，指标卡 +{indicators}（含 GEN-03 草稿，共 22 张），"
        "配置集 +{config_profiles}，字典 +{dict_releases}（0 表示已存在，跳过）".format(**summary)
    )


if __name__ == "__main__":
    asyncio.run(_amain())
