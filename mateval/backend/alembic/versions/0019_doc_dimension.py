"""P-18 DOC 报告级门槛维度。

契约：`2026-12-16-mateval-p18-doc-dimension-contract.md`。

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS doc_score numeric(6,4)")
        op.execute("ALTER TABLE mev_indicator_card DROP CONSTRAINT IF EXISTS ck_card_dim")
        op.execute(
            "ALTER TABLE mev_indicator_card ADD CONSTRAINT ck_card_dim "
            "CHECK (dim_l1 IN ('TRU','GEN','REL','REP','AIU','DOC'))"
        )
    else:
        op.add_column("mev_eval_report", sa.Column("doc_score", sa.Numeric(6, 4)))


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE mev_indicator_card DROP CONSTRAINT IF EXISTS ck_card_dim")
        op.execute(
            "ALTER TABLE mev_indicator_card ADD CONSTRAINT ck_card_dim "
            "CHECK (dim_l1 IN ('TRU','GEN','REL','REP','AIU'))"
        )
    op.drop_column("mev_eval_report", "doc_score")
