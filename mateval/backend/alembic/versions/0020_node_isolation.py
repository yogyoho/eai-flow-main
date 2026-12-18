"""P-30 节点隔离规则（只增列，不改变既有 RLS）。

契约：`2026-12-16-mateval-p30-node-isolation-contract.md`。

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE mev_node_registry ADD COLUMN IF NOT EXISTS tenant_id text")
        op.execute("ALTER TABLE mev_node_registry ADD COLUMN IF NOT EXISTS data_domain_refs jsonb")
        op.execute("ALTER TABLE mev_node_registry ADD COLUMN IF NOT EXISTS isolation_rules jsonb")
        op.execute("ALTER TABLE mev_node_registry ADD COLUMN IF NOT EXISTS access_reviewed_at timestamptz")
        op.execute("ALTER TABLE mev_node_registry ADD COLUMN IF NOT EXISTS access_reviewed_by uuid")
    else:
        op.add_column("mev_node_registry", sa.Column("tenant_id", sa.Text))
        op.add_column("mev_node_registry", sa.Column("data_domain_refs", sa.JSON))
        op.add_column("mev_node_registry", sa.Column("isolation_rules", sa.JSON))
        op.add_column("mev_node_registry", sa.Column("access_reviewed_at", sa.DateTime(timezone=True)))
        op.add_column("mev_node_registry", sa.Column("access_reviewed_by", sa.Uuid))


def downgrade() -> None:
    for column in ("access_reviewed_by", "access_reviewed_at", "isolation_rules", "data_domain_refs", "tenant_id"):
        op.drop_column("mev_node_registry", column)
