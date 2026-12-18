"""P-16 复现要素模板标识；历史快照 NULL 视为 general@1.0。

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE mev_repro_snapshot ADD COLUMN IF NOT EXISTS template_ref text")


def downgrade() -> None:
    op.execute("ALTER TABLE mev_repro_snapshot DROP COLUMN IF EXISTS template_ref")
