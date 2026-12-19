"""MatEval 首启种子数据装配（幂等：已存在即跳过）。

- CLI：``python -m app.bootstrap``（先补建缺失表，再落种子，输出计数摘要）；
- 供 main lifespan 调用：``await seed_if_empty()`` —— 在 lifespan 的
  ``auto_create_schema`` 建表之后、``yield`` 之前调用一次即可（main.py 由
  汇总任务接入，本文件不改 main.py）。

种子内容见 app/modules/evalconfig/seed_data.py：原型 P-18 口径的 23 个 active 算子、
23 张指标卡（全部 published，TRU 6 / GEN 3 / REL 6 / REP 3 / AIU 3 / DOC 2）、
5 个配置集（4 published + 字典引用校验所依赖的发布态）、指标字典 2026.12.5
（23 张已发布卡快照）。created_by/approved_by 统一使用系统账号常量。
已部署库中的旧字典（2026.11.1～2026.12.3）与旧卡片/旧算子行原样保留。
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
    REFERENCE_VALUES,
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
                is_key=item["is_key"],
                evaluation_level=item["evaluation_level"],
                sampling_mode=item["sampling_mode"],
                applicability=item["applicability"],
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


async def _seed_clauses(session: AsyncSession) -> int:
    """P-19 条款台账：17 条（15 mapped + 2 pending）；映射按条款一次性落库，幂等。

    映射已按 23 张指标卡口径复核（REL-06↔Q3、AIU-03↔Q4、AIU-01↔M2、REP-01↔M4）；
    TC609-Q7/Q8 保持 pending（正式文本未核对），pending 条款禁止映射，页面整行锁定。
    """
    from app.models.meta import MevClauseIndicatorMap, MevClauseRegistry, MevIndicatorCard
    from app.modules.evalconfig.seed_data import (
        CLAUSE_DRAFT_NOTE,
        CLAUSE_DRAFT_SOURCE,
        CLAUSE_PENDING_NOTE,
        CLAUSE_STANDARD_ID,
        CLAUSE_STANDARD_VERSION,
        CLAUSES,
    )

    published = {
        indicator_id: version
        for indicator_id, version in (
            await session.execute(
                select(MevIndicatorCard.indicator_id, MevIndicatorCard.version)
                .where(MevIndicatorCard.status == "published")
                .order_by(MevIndicatorCard.version)
            )
        ).all()
    }
    inserted = 0
    now = datetime.now(UTC)
    for item in CLAUSES:
        if await session.get(MevClauseRegistry, item["clause_id"]) is not None:
            continue
        mapped = item["status"] == "mapped"
        session.add(
            MevClauseRegistry(
                clause_id=item["clause_id"],
                standard_id=CLAUSE_STANDARD_ID,
                standard_version=CLAUSE_STANDARD_VERSION,
                dimension=item["dimension"],
                sub_indicator=item["sub_indicator"],
                intent=item["intent"],
                source_ref=CLAUSE_DRAFT_SOURCE if mapped else None,
                note=CLAUSE_DRAFT_NOTE if mapped else CLAUSE_PENDING_NOTE,
                status=item["status"],
                created_by=SYSTEM_UUID,
                created_at=now,
                updated_at=now,
            )
        )
        await session.flush()
        for relation, codes in (("primary", item["primary"]), ("supporting", item["supporting"])):
            for code in codes:
                session.add(
                    MevClauseIndicatorMap(
                        clause_id=item["clause_id"],
                        indicator_id=code,
                        indicator_version=published.get(code, ""),
                        relation=relation,
                        created_at=now,
                    )
                )
        inserted += 1
    return inserted


async def _seed_sampling_plans(session: AsyncSession) -> int:
    """P-20 抽样方案示例：固定 draft；样本量与分层分配复用服务层公式。"""
    from app.models.meta import MevSamplingPlan
    from app.modules.evalconfig.seed_data import SAMPLING_PLANS
    from app.modules.sampling.service import compute_sampling

    inserted = 0
    now = datetime.now(UTC)
    for item in SAMPLING_PLANS:
        exists = await session.get(MevSamplingPlan, {"plan_id": item["plan_id"], "version": item["version"]})
        if exists is not None:
            continue
        computed = compute_sampling(item)
        session.add(
            MevSamplingPlan(
                plan_id=item["plan_id"],
                version=item["version"],
                name=item["name"],
                domain=item["domain"],
                dataset_id=item["dataset_id"],
                linked_indicator=item["linked_indicator"],
                sampling_method=item["sampling_method"],
                round_no=item["round_no"],
                strata_dimensions=computed["strata_dimensions"],
                strata=computed["strata"],
                key_items=computed["key_items"],
                population_size=computed["population_size"],
                confidence=computed["confidence"],
                margin=computed["margin"],
                min_per_stratum=computed["min_per_stratum"],
                extra_samples=computed["extra_samples"],
                sample_size=computed["sample_size"],
                total_samples=computed["total_samples"],
                status="draft",
                note=item["note"],
                created_by=SYSTEM_UUID,
                created_at=now,
                updated_at=now,
            )
        )
        inserted += 1
    return inserted


async def _seed_metric_targets(session: AsyncSession) -> int:
    """P-29 考核目标：目标值待考核办法确认，confirmed=false。"""
    from app.models.ops import MevMetricTarget
    from app.modules.metrics.service import SOURCE_SQL

    rows = [
        ("availability_rate", "数据可用率", "gte", 0.90, "%", "可检索且通过完整性校验的数据集 ÷ 在册数据集", False),
        ("coverage_rate", "评价覆盖率", "gte", 0.85, "%", "已完成评价（任务成功）的数据集 ÷ 在册数据集", False),
        ("adoption_rate", "报告采纳率", "gte", 0.60, "%", "被引用/复用/用于训练的数据集 ÷ 已发布报告所涉数据集", False),
        ("review_kappa", "复核一致性 κ", "gte", 0.75, "", "人工复核结论与系统判定的一致性（Cohen's κ）", False),
        ("avg_turnaround_hours", "平均评价时长", "lte", 24.0, "h", "任务创建至报告发布的中位时长", False),
    ]
    inserted = 0
    now = datetime.now(UTC)
    for key, label, direction, target, unit, definition, confirmed in rows:
        if await session.get(MevMetricTarget, key) is not None:
            continue
        session.add(
            MevMetricTarget(
                metric_key=key,
                label=label,
                direction=direction,
                target=target,
                unit=unit,
                definition=definition,
                source_sql=SOURCE_SQL.get(key),
                confirmed=confirmed,
                note="目标值待与考核办法确认" if not confirmed else None,
                updated_at=now,
            )
        )
        inserted += 1
    return inserted


async def _seed_reference_values(session: AsyncSession) -> int:
    """P0-1 参考值库种子：常用牌号力学性能（幂等：同 domain+system+property+source 跳过）。"""
    from app.models.rel import MevReferenceValue

    inserted = 0
    for domain, system, prop, value, uncertainty, unit, field, source in REFERENCE_VALUES:
        exists = (
            await session.execute(
                select(MevReferenceValue).where(
                    MevReferenceValue.domain == domain,
                    MevReferenceValue.material_system == system,
                    MevReferenceValue.property == prop,
                    MevReferenceValue.source_ref == source,
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            continue
        session.add(
            MevReferenceValue(
                domain=domain,
                material_system=system,
                property=prop,
                value=value,
                uncertainty=uncertainty,
                unit=unit,
                conditions={},
                template_field=field,
                source_type="standard",
                source_ref=source,
                created_by=SYSTEM_UUID,
            )
        )
        inserted += 1
    return inserted


async def seed_if_empty() -> dict[str, int]:
    """按依赖顺序落种子（算子 → 指标卡 → 配置集 → 字典 → 条款台账），返回各类新增计数。"""
    from app.db.engine import new_session

    summary: dict[str, int] = {}
    async with new_session() as session:
        await _ensure_schema(session)
        summary["operators"] = await _seed_operators(session)
        summary["indicators"] = await _seed_indicator_cards(session)
        summary["config_profiles"] = await _seed_config_profiles(session)
        summary["dict_releases"] = await _seed_dict_release(session)
        summary["dict_items"] = await _seed_dict_items(session)
        summary["clauses"] = await _seed_clauses(session)
        summary["sampling_plans"] = await _seed_sampling_plans(session)
        summary["metric_targets"] = await _seed_metric_targets(session)
        summary["reference_values"] = await _seed_reference_values(session)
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
    ("domain", "superalloy", "高温合金", 60),
    ("domain", "aluminum", "铝合金", 70),
    ("domain", "titanium", "钛合金", 80),
    ("domain", "composite", "纤维复合材料", 90),
    ("domain", "polymer", "聚合物", 100),
    ("domain", "ceramic", "陶瓷材料", 110),
    ("domain", "semiconductor", "半导体材料", 120),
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
    # 性能指标（参考值库与指标卡共用的中文名映射）
    ("ref_property", "tensile_strength", "拉伸强度", 10),
    ("ref_property", "yield_strength", "屈服强度", 20),
    ("ref_property", "elongation", "延伸率", 30),
    ("ref_property", "hardness", "硬度", 40),
    ("ref_property", "density", "密度", 50),
    ("ref_property", "interlaminar_shear_strength", "层间剪切强度", 60),
    ("ref_property", "impact_toughness", "冲击韧性", 70),
    ("ref_property", "fatigue_life", "疲劳寿命", 80),
    ("ref_property", "creep_life", "蠕变寿命", 90),
    ("ref_property", "elastic_modulus", "弹性模量", 100),
    ("ref_property", "thermal_conductivity", "热导率", 110),
    ("ref_property", "corrosion_rate", "腐蚀速率", 120),
]


async def _seed_dict_items(session: AsyncSession) -> int:
    from app.models.meta import MevDictItem

    inserted = 0
    existing = {
        (r[0], r[1]) for r in (await session.execute(select(MevDictItem.dict_type, MevDictItem.item_code))).all()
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
        "MatEval 种子数据：算子 +{operators}，指标卡 +{indicators}（23 张已发布，原型 P-18 口径），"
        "配置集 +{config_profiles}，字典 +{dict_releases}（0 表示已存在，跳过），条款台账 +{clauses}，"
        "抽样方案 +{sampling_plans}".format(**summary)
    )


if __name__ == "__main__":
    asyncio.run(_amain())
