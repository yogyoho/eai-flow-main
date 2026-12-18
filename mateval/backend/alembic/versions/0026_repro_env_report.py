"""复现任务回传实际环境画像（REP-01 声明-实际强校验）。

`mev_repro_task` 增加两列 nullable 回传字段：实际执行镜像 digest 与实际环境
（依赖锁定）指纹。执行器未回传（旧任务 / 供给器路径）时为 NULL，
REP-01 算子的强校验部分如实判"不可比"，只按声明要素齐备计分，不伪造一致性。

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    ("actual_image_ref", "text", sa.Text),
    ("actual_env_fingerprint", "text", sa.Text),
)


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for name, pg_type, _ in COLUMNS:
            op.execute(f"ALTER TABLE mev_repro_task ADD COLUMN IF NOT EXISTS {name} {pg_type}")
    else:
        for name, _, sa_type in COLUMNS:
            op.add_column("mev_repro_task", sa.Column(name, sa_type))


def downgrade() -> None:
    for name, _, _ in reversed(COLUMNS):
        op.drop_column("mev_repro_task", name)
