"""评价报告写入抽样方案、运行记录、样本量与覆盖层。

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    ("sampling_plan_id", "text", sa.Text),
    ("sampling_plan_version", "text", sa.Text),
    ("sampling_run_id", "text", sa.Text),
    ("sample_size", "integer", sa.Integer),
    ("sampling_coverage", "jsonb", sa.JSON),
)


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for name, pg_type, _ in COLUMNS:
            op.execute(f"ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS {name} {pg_type}")
    else:
        for name, _, sa_type in COLUMNS:
            op.add_column("mev_eval_report", sa.Column(name, sa_type))


def downgrade() -> None:
    for name, _, _ in reversed(COLUMNS):
        op.drop_column("mev_eval_report", name)
