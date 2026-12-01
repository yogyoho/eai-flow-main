"""规则治理的聚合与导出端点（原型 config-indicators / config-operators / config-profiles）。

列表与变更逻辑在 ``service``；本文件只补统计条与字典导出。指标卡发布后冻结，
导出即当前筛选下的只读快照（含状态计数），不改动任何版本。
"""

from __future__ import annotations

import csv
import io

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.meta import MevConfigProfile, MevIndicatorCard, MevOperator
from app.modules.evalconfig import service


def _csv(header: list[str], rows: list[list[object]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    for row in rows:
        writer.writerow(row)
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


async def indicator_stats(session: AsyncSession) -> dict:
    """指标卡统计条：按状态与维度计数 + 当前字典版本（列表卡副标题）。"""
    status_rows = (
        await session.execute(
            select(MevIndicatorCard.status, func.count())
            .select_from(MevIndicatorCard)
            .group_by(MevIndicatorCard.status)
        )
    ).all()
    by_status = {str(status): int(count) for status, count in status_rows}
    dim_rows = (
        await session.execute(
            select(MevIndicatorCard.dim_l1, func.count())
            .select_from(MevIndicatorCard)
            .group_by(MevIndicatorCard.dim_l1)
        )
    ).all()
    by_dim = {str(dim): int(count) for dim, count in dim_rows}
    return {
        "all": sum(by_status.values()),
        "by_status": by_status,
        "by_dim": by_dim,
    }


def indicators_csv(items: list[dict]) -> bytes:
    return _csv(
        [
            "指标号",
            "版本",
            "名称",
            "一级维度",
            "二级维度",
            "口径",
            "公式",
            "绑定算子",
            "默认权重",
            "审计级别",
            "不适用规则",
            "状态",
            "发布时间",
        ],
        [
            [
                it.get("indicator_id"),
                it.get("version"),
                it.get("name"),
                it.get("dim_l1"),
                it.get("dim_l2"),
                it.get("definition"),
                it.get("formula"),
                (f"{it.get('operator_id')}@{it.get('operator_version')}" if it.get("operator_id") else ""),
                it.get("default_weight"),
                it.get("audit_level"),
                it.get("na_rule"),
                it.get("status"),
                it.get("published_at"),
            ]
            for it in items
        ],
    )


async def operator_stats(session: AsyncSession) -> dict:
    """算子清单统计：按状态与维度范围计数（列表页签计数）。"""
    status_rows = (
        await session.execute(
            select(MevOperator.status, func.count()).select_from(MevOperator).group_by(MevOperator.status)
        )
    ).all()
    by_status = {str(status): int(count) for status, count in status_rows}
    return {"all": sum(by_status.values()), "by_status": by_status}


async def export_indicators(
    session: AsyncSession,
    *,
    dim_l1: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> bytes:
    items, _ = await service.list_indicators(
        session, dim_l1=dim_l1, status=status, keyword=keyword, page=1, page_size=5000
    )
    return indicators_csv(items)


def operators_csv(items: list[dict]) -> bytes:
    return _csv(
        [
            "算子标识",
            "版本",
            "名称",
            "适用维度",
            "资源类型",
            "GPU",
            "入口",
            "镜像 digest",
            "状态",
            "灰度比例",
            "注册时间",
            "退役时间",
        ],
        [
            [
                it.get("operator_id"),
                it.get("version"),
                it.get("name"),
                "/".join(it.get("dim_scope") or []),
                it.get("resource_class"),
                "是" if it.get("needs_gpu") else "否",
                it.get("entrypoint"),
                it.get("image_ref"),
                it.get("status"),
                it.get("gray_percent"),
                it.get("registered_at"),
                it.get("retired_at"),
            ]
            for it in items
        ],
    )


async def export_operators(
    session: AsyncSession,
    *,
    operator_id: str | None = None,
    status: str | None = None,
    dim: str | None = None,
) -> bytes:
    items, _ = await service.list_operators(
        session, operator_id=operator_id, status=status, dim=dim, page=1, page_size=5000
    )
    return operators_csv(items)


async def profile_stats(session: AsyncSession) -> dict:
    """配置集统计：按状态与类型计数（列表副标题与页签计数）。"""
    status_rows = (
        await session.execute(
            select(MevConfigProfile.status, func.count())
            .select_from(MevConfigProfile)
            .group_by(MevConfigProfile.status)
        )
    ).all()
    by_status = {str(status): int(count) for status, count in status_rows}
    type_rows = (
        await session.execute(
            select(MevConfigProfile.profile_type, func.count())
            .select_from(MevConfigProfile)
            .group_by(MevConfigProfile.profile_type)
        )
    ).all()
    by_type = {str(ptype): int(count) for ptype, count in type_rows}
    return {"all": sum(by_status.values()), "by_status": by_status, "by_type": by_type}


def profiles_csv(items: list[dict]) -> bytes:
    return _csv(
        [
            "配置集标识",
            "版本",
            "类型",
            "领域",
            "场景",
            "状态",
            "载荷哈希",
            "变更说明",
            "起草人",
            "提交时间",
            "审批人",
            "审批时间",
            "驳回原因",
            "创建时间",
        ],
        [
            [
                it.get("profile_id"),
                it.get("version"),
                it.get("profile_type"),
                it.get("domain"),
                it.get("scenario"),
                it.get("status"),
                it.get("payload_hash"),
                it.get("change_note"),
                it.get("created_by"),
                it.get("submitted_at"),
                it.get("approved_by"),
                it.get("approved_at"),
                it.get("reject_reason"),
                it.get("created_at"),
            ]
            for it in items
        ],
    )


async def export_profiles(
    session: AsyncSession,
    *,
    profile_type: str | None = None,
    domain: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> bytes:
    items, _ = await service.list_profiles(
        session,
        profile_type=profile_type,
        domain=domain,
        status=status,
        keyword=keyword,
        page=1,
        page_size=5000,
    )
    return profiles_csv(items)
