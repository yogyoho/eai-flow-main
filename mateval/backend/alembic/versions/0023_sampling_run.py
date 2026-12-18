"""P-20 抽样执行记录。

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mev_sampling_run",
        sa.Column("run_id", sa.Text, primary_key=True),
        sa.Column("plan_id", sa.Text, nullable=False),
        sa.Column("plan_version", sa.Text, nullable=False),
        sa.Column("dataset_id", sa.Text, nullable=False),
        sa.Column("task_id", sa.Text),
        sa.Column("snapshot_id", sa.Text),
        sa.Column("sample_size", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("selected_keys", sa.JSON, nullable=False),
        sa.Column("strata_summary", sa.JSON, nullable=False),
        sa.Column("key_item_results", sa.JSON, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="completed"),
        sa.Column("created_by", sa.Uuid),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('completed','failed')", name="ck_sampling_run_status"),
    )
    op.create_index("idx_sampling_run_task", "mev_sampling_run", ["task_id", "created_at"])
    op.create_index("idx_sampling_run_dataset", "mev_sampling_run", ["dataset_id", "created_at"])


def downgrade() -> None:
    op.drop_table("mev_sampling_run")
