"""外部锚定回执字段（二期设计 §5.2）。

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-02

`external_ref` 已在 0001 预留，这里补两个二期字段：
- `external_provider`：外部锚定提供方（http / manual），用于区分人工回填；
- `external_receipt`：完整外部回执 JSON（可离线复核），不参与链哈希。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE mev_proof_anchor ADD COLUMN IF NOT EXISTS external_provider TEXT")
    op.execute("ALTER TABLE mev_proof_anchor ADD COLUMN IF NOT EXISTS external_receipt JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE mev_proof_anchor DROP COLUMN IF EXISTS external_receipt")
    op.execute("ALTER TABLE mev_proof_anchor DROP COLUMN IF EXISTS external_provider")
