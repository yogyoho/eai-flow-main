"""二期 Workflow 仲裁状态列（设计 §6.1）。

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE mev_dispute ADD COLUMN IF NOT EXISTS workflow_status TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE mev_dispute DROP COLUMN IF EXISTS workflow_status")
