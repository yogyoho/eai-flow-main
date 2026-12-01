"""通用分类数据字典（单表多类目）。

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-28

- mev_dict_item：dict_type + item_code 复合主键；中文 label；启停；排序；
- 预置种子（幂等 ON CONFLICT DO NOTHING）：数据领域 / 数据分级 / 评价等级 / 凭证类型 / 任务触发方式；
- 业务表仍存 item_code（与既有枚举值兼容），展示层经字典 API 取中文 label。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE mev_dict_item (
      dict_type   text NOT NULL,                 -- 字典分类代码（domain / data_class / grade ...）
      item_code   text NOT NULL,                 -- 项代码（业务存储值，如 frontier / high_value / A）
      item_label  text NOT NULL,                 -- 中文显示名
      parent_code text,                          -- 可选父级代码（级联字典预留）
      sort_no     integer NOT NULL DEFAULT 0,
      enabled     boolean NOT NULL DEFAULT true,
      remark      text,
      created_at  timestamptz NOT NULL DEFAULT now(),
      updated_at  timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (dict_type, item_code)
    )
    """)
    op.execute("CREATE INDEX idx_dict_type_enabled ON mev_dict_item (dict_type, enabled)")
    op.execute(
        """
    INSERT INTO mev_dict_item (dict_type, item_code, item_label, sort_no, remark) VALUES
      ('domain', 'steel',      '钢铁',        10, NULL),
      ('domain', 'nonferrous', '有色金属',    20, NULL),
      ('domain', 'inorganic',  '无机非金属',  30, NULL),
      ('domain', 'fiber',      '纤维复合材料', 40, NULL),
      ('domain', 'frontier',   '前沿材料',    50, NULL),
      ('data_class', 'public',    '公开', 10, NULL),
      ('data_class', 'internal',  '内部', 20, NULL),
      ('data_class', 'high_value','高值', 30, NULL),
      ('grade', 'A', 'A 级（优）',    10, '总分 ≥ 0.90'),
      ('grade', 'B', 'B 级（良）',    20, '总分 ≥ 0.75'),
      ('grade', 'C', 'C 级（合格）',  30, '总分 ≥ 0.60'),
      ('grade', 'D', 'D 级（差）',    40, '总分 < 0.60 或门控命中'),
      ('cred_type', 'org_qualification',      '机构资质',   10, NULL),
      ('cred_type', 'instrument_calibration', '仪器检定',   20, NULL),
      ('cred_type', 'literature_doi',         '文献 DOI',   30, NULL),
      ('cred_type', 'node_signature',         '节点签名',   40, NULL),
      ('task_trigger', 'manual',    '手动',   10, NULL),
      ('task_trigger', 'scheduled', '定期',   20, NULL),
      ('task_trigger', 'inbound',   '入库',   30, NULL),
      ('task_trigger', 'recompute', '复算',   40, NULL),
      ('task_trigger', 'appeal',    '申诉',   50, NULL),
      ('task_trigger', 'repro',     '复现',   60, NULL)
    ON CONFLICT (dict_type, item_code) DO NOTHING
    """
    )


def downgrade() -> None:
    raise NotImplementedError("事实与字典不回滚（详见 0001 downgrade 说明）")
