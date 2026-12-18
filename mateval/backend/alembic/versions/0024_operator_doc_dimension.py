"""Allow DOC dimension operators.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("ALTER TABLE mev_operator DROP CONSTRAINT IF EXISTS ck_operator_dim")
    op.execute(
        """
        ALTER TABLE mev_operator ADD CONSTRAINT ck_operator_dim CHECK (
          dim_scope <@ '["TRU","GEN","REL","REP","AIU","DOC"]'::jsonb
          AND jsonb_array_length(dim_scope) > 0
        )
        """
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("ALTER TABLE mev_operator DROP CONSTRAINT IF EXISTS ck_operator_dim")
    op.execute(
        """
        ALTER TABLE mev_operator ADD CONSTRAINT ck_operator_dim CHECK (
          dim_scope <@ '["TRU","GEN","REL","REP","AIU"]'::jsonb
          AND jsonb_array_length(dim_scope) > 0
        )
        """
    )
