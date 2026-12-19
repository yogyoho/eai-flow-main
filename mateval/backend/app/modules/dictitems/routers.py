"""通用分类数据字典（单表多类目）API。

权限：读 require_read；写 mateval:config（字典属运营配置，走配置域审批外的直接维护——
项级变更不影响评价结果与报告锁定，审计留痕即可）。
分类目录 DICT_TYPES 为常量登记：新增分类 = 登记常量 + 本表补行，无需加表。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.core import RequestContext
from app.auth.deps import require, require_read
from app.common import audit
from app.common.errors import MODULE_COM, biz, not_found
from app.common.responses import ok
from app.db.engine import get_db
from app.models.meta import MevDictItem

router = APIRouter(prefix="/api/v1/dict-items", tags=["数据字典"])

# 字典分类目录：代码 → 中文名（管理页左侧分类树；新增分类在此登记）
DICT_TYPES: dict[str, str] = {
    "domain": "数据领域",
    "data_class": "数据分级",
    "grade": "评价等级",
    "cred_type": "凭证类型",
    "task_trigger": "任务触发方式",
    "ref_property": "性能指标",
}


async def _get_item(session: AsyncSession, dict_type: str, item_code: str) -> MevDictItem | None:
    return (
        await session.execute(
            select(MevDictItem).where(MevDictItem.dict_type == dict_type, MevDictItem.item_code == item_code)
        )
    ).scalar_one_or_none()


@router.get("")
async def list_dict_items(
    request: Request,
    dict_type: str | None = Query(default=None, description="字典分类；缺省返回全部分类"),
    include_disabled: bool = Query(default=False, description="含停用项（管理页用；默认只返回启用项）"),
    _ctx: RequestContext = Depends(require_read),
    session: AsyncSession = Depends(get_db),
):
    """字典项列表：按分类与排序号组织；展示层取 label，业务层存 code。"""
    if dict_type is not None and dict_type not in DICT_TYPES:
        raise not_found(MODULE_COM, "字典分类")
    query = select(MevDictItem).order_by(
        MevDictItem.dict_type.asc(), MevDictItem.sort_no.asc(), MevDictItem.item_code.asc()
    )
    if dict_type is not None:
        query = query.where(MevDictItem.dict_type == dict_type)
    if not include_disabled:
        query = query.where(MevDictItem.enabled.is_(True))
    rows = (await session.execute(query)).scalars().all()
    items = [_item_dict(r) for r in rows]
    return ok(
        {
            "types": [{"type": k, "label": v} for k, v in DICT_TYPES.items()],
            "items": items,
            "total": len(items),
        }
    )


@router.post("")
async def create_dict_item(
    request: Request,
    body: dict[str, Any],
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    """新增字典项：dict_type + item_code 唯一；重复 → 409。"""
    dict_type = str(body.get("dict_type") or "")
    item_code = str(body.get("item_code") or "").strip()
    item_label = str(body.get("item_label") or "").strip()
    if dict_type not in DICT_TYPES:
        raise biz(MODULE_COM, 400, 10, "未知字典分类", [{"field": "dict_type", "value": dict_type}])
    if not item_code or not item_label:
        raise biz(MODULE_COM, 400, 11, "项代码与中文显示名必填", [{"field": "item_code"}, {"field": "item_label"}])
    if await _get_item(session, dict_type, item_code) is not None:
        raise biz(MODULE_COM, 409, 12, "字典项已存在", [{"field": "item_code", "value": item_code}])
    row = MevDictItem(
        dict_type=dict_type,
        item_code=item_code,
        item_label=item_label,
        parent_code=body.get("parent_code"),
        sort_no=int(body.get("sort_no") or 0),
        enabled=bool(body.get("enabled", True)),
        remark=body.get("remark"),
    )
    session.add(row)
    await audit.record(
        session,
        action="dict.item.create",
        target_type="dict_item",
        target_id=f"{dict_type}:{item_code}",
        detail={"label": item_label, "sort_no": row.sort_no},
    )
    await session.commit()
    return ok(_item_dict(row), message="已创建")


@router.put("/{dict_type}/{item_code}")
async def update_dict_item(
    request: Request,
    dict_type: str,
    item_code: str,
    body: dict[str, Any],
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    """更新字典项：label / sort_no / enabled / remark / parent_code（code 与分类不可改）。"""
    row = await _get_item(session, dict_type, item_code)
    if row is None:
        raise not_found(MODULE_COM, "字典项")
    if "item_label" in body:
        label = str(body.get("item_label") or "").strip()
        if not label:
            raise biz(MODULE_COM, 400, 11, "中文显示名必填", [{"field": "item_label"}])
        row.item_label = label
    if "sort_no" in body:
        row.sort_no = int(body.get("sort_no") or 0)
    if "enabled" in body:
        row.enabled = bool(body["enabled"])
    if "remark" in body:
        row.remark = body.get("remark")
    from datetime import UTC, datetime

    row.updated_at = datetime.now(UTC)
    if "parent_code" in body:
        row.parent_code = body.get("parent_code")
    await audit.record(
        session,
        action="dict.item.update",
        target_type="dict_item",
        target_id=f"{dict_type}:{item_code}",
        detail={k: body.get(k) for k in ("item_label", "sort_no", "enabled", "remark", "parent_code") if k in body},
    )
    await session.commit()
    return ok(_item_dict(row), message="已更新")


@router.delete("/{dict_type}/{item_code}")
async def delete_dict_item(
    request: Request,
    dict_type: str,
    item_code: str,
    ctx: RequestContext = Depends(require("mateval:config")),
    session: AsyncSession = Depends(get_db),
):
    """删除字典项（物理删；历史数据仍存 code，删除后该 code 无中文映射显示原码）。"""
    row = await _get_item(session, dict_type, item_code)
    if row is None:
        raise not_found(MODULE_COM, "字典项")
    await session.delete(row)
    await audit.record(
        session,
        action="dict.item.delete",
        target_type="dict_item",
        target_id=f"{dict_type}:{item_code}",
        detail={"label": row.item_label},
    )
    await session.commit()
    return ok({"deleted": f"{dict_type}:{item_code}"}, message="已删除")


def _item_dict(row: MevDictItem) -> dict[str, Any]:
    return {
        "dict_type": row.dict_type,
        "type_label": DICT_TYPES.get(row.dict_type, row.dict_type),
        "item_code": row.item_code,
        "item_label": row.item_label,
        "parent_code": row.parent_code,
        "sort_no": row.sort_no,
        "enabled": row.enabled,
        "remark": row.remark,
        "updated_at": row.updated_at.isoformat(timespec="seconds") if row.updated_at else None,
    }
