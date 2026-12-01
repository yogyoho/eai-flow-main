"""节点代理与执行租约（二期设计 §3.3）。

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-02

- `mev_node_registry` 增补代理能力、版本与最近心跳，用于在线判定与任务匹配；
- `mev_repro_task` 增补租约列：领取方、到期时间与续租次数。租约是控制列，
  允许 UPDATE；偏差明细 `mev_repro_deviation` 仍只追加。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE mev_node_registry ADD COLUMN IF NOT EXISTS capabilities JSONB")
    op.execute("ALTER TABLE mev_node_registry ADD COLUMN IF NOT EXISTS agent_version TEXT")
    op.execute("ALTER TABLE mev_node_registry ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ")

    op.execute("ALTER TABLE mev_repro_task ADD COLUMN IF NOT EXISTS lease_owner TEXT")
    op.execute("ALTER TABLE mev_repro_task ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ")
    op.execute(
        "ALTER TABLE mev_repro_task ADD COLUMN IF NOT EXISTS lease_renewals INTEGER NOT NULL DEFAULT 0"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_repro_lease ON mev_repro_task(status, lease_expires_at)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_repro_lease")
    op.execute("ALTER TABLE mev_repro_task DROP COLUMN IF EXISTS lease_renewals")
    op.execute("ALTER TABLE mev_repro_task DROP COLUMN IF EXISTS lease_expires_at")
    op.execute("ALTER TABLE mev_repro_task DROP COLUMN IF EXISTS lease_owner")
    op.execute("ALTER TABLE mev_node_registry DROP COLUMN IF EXISTS last_seen_at")
    op.execute("ALTER TABLE mev_node_registry DROP COLUMN IF EXISTS agent_version")
    op.execute("ALTER TABLE mev_node_registry DROP COLUMN IF EXISTS capabilities")
