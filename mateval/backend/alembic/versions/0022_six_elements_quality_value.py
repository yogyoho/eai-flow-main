"""六要素登记、记录级等级上限、鉴定划分门禁、价值对照实验与指标卡关键项字段。

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DATASET_COLUMNS = (
    "source_subject",
    "sample_object",
    "instrument_software",
    "generation_conditions",
    "raw_record_ref",
    "processing_version",
)


def upgrade() -> None:
    for column in DATASET_COLUMNS:
        op.add_column("mev_dataset", sa.Column(column, sa.Text))

    op.add_column(
        "mev_eval_report",
        sa.Column("key_downgrade", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.add_column("mev_gen_assay", sa.Column("split_id", sa.Text))
    op.add_column("mev_value_assessment", sa.Column("benchmark_id", sa.Text))
    op.add_column(
        "mev_value_assessment",
        sa.Column("value_basis", sa.Text, nullable=False, server_default="expected"),
    )
    op.add_column(
        "mev_indicator_card",
        sa.Column("is_key", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "mev_indicator_card",
        sa.Column("evaluation_level", sa.Text, nullable=False, server_default="dataset"),
    )
    op.add_column(
        "mev_indicator_card",
        sa.Column("sampling_mode", sa.Text, nullable=False, server_default="full"),
    )
    op.add_column("mev_indicator_card", sa.Column("applicability", sa.JSON))


def downgrade() -> None:
    op.drop_column("mev_indicator_card", "applicability")
    op.drop_column("mev_indicator_card", "sampling_mode")
    op.drop_column("mev_indicator_card", "evaluation_level")
    op.drop_column("mev_indicator_card", "is_key")
    op.drop_column("mev_value_assessment", "value_basis")
    op.drop_column("mev_value_assessment", "benchmark_id")
    op.drop_column("mev_gen_assay", "split_id")
    op.drop_column("mev_eval_report", "key_downgrade")
    for column in reversed(DATASET_COLUMNS):
        op.drop_column("mev_dataset", column)
