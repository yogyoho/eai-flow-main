"""P-29 考核指标：目标配置与日快照。

契约：`2026-12-16-mateval-p29-acceptance-metrics-contract.md`。

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _upgrade_pg()
    else:
        _upgrade_sqlite()


def downgrade() -> None:
    op.drop_table("mev_metric_daily")
    op.drop_table("mev_metric_target")


def _upgrade_pg() -> None:
    op.execute(
        """
        CREATE TABLE mev_metric_target (
          metric_key  text PRIMARY KEY,
          label       text NOT NULL,
          direction   text NOT NULL DEFAULT 'gte',
          target      numeric(12,4) NOT NULL,
          unit        text NOT NULL DEFAULT '',
          definition  text NOT NULL,
          source_sql  text,
          confirmed   boolean NOT NULL DEFAULT false,
          note        text,
          updated_at  timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT ck_metric_target_direction CHECK (direction IN ('gte','lte'))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE mev_metric_daily (
          id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          metric_date  date NOT NULL,
          metric_key   text NOT NULL,
          scope_type   text NOT NULL DEFAULT 'global',
          scope_id     text NOT NULL DEFAULT '',
          value        numeric(12,4),
          target       numeric(12,4),
          numerator    integer,
          denominator  integer,
          source_table text,
          sql_ref      text,
          computed_at  timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT ck_metric_daily_scope CHECK (scope_type IN ('global','tenant','node'))
        )
        """
    )
    op.execute("CREATE INDEX idx_metric_daily_key_date ON mev_metric_daily (metric_key, metric_date)")
    op.execute("CREATE INDEX idx_metric_daily_scope ON mev_metric_daily (scope_type, scope_id, metric_date)")
    op.execute("GRANT SELECT, INSERT, UPDATE ON mev_metric_target TO mev_app")
    op.execute("GRANT SELECT, INSERT ON mev_metric_daily TO mev_app")
    op.execute("GRANT SELECT ON mev_metric_target, mev_metric_daily TO mev_ingest, mev_auditor")
    op.execute("GRANT ALL ON mev_metric_target, mev_metric_daily TO mev_worker")


def _upgrade_sqlite() -> None:
    op.create_table(
        "mev_metric_target",
        sa.Column("metric_key", sa.Text, primary_key=True),
        sa.Column("label", sa.Text, nullable=False),
        sa.Column("direction", sa.Text, nullable=False, server_default="gte"),
        sa.Column("target", sa.Numeric(12, 4), nullable=False),
        sa.Column("unit", sa.Text, nullable=False, server_default=""),
        sa.Column("definition", sa.Text, nullable=False),
        sa.Column("source_sql", sa.Text),
        sa.Column("confirmed", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("note", sa.Text),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("direction IN ('gte','lte')", name="ck_metric_target_direction"),
    )
    op.create_table(
        "mev_metric_daily",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("metric_date", sa.Date, nullable=False),
        sa.Column("metric_key", sa.Text, nullable=False),
        sa.Column("scope_type", sa.Text, nullable=False, server_default="global"),
        sa.Column("scope_id", sa.Text, nullable=False, server_default=""),
        sa.Column("value", sa.Numeric(12, 4)),
        sa.Column("target", sa.Numeric(12, 4)),
        sa.Column("numerator", sa.Integer),
        sa.Column("denominator", sa.Integer),
        sa.Column("source_table", sa.Text),
        sa.Column("sql_ref", sa.Text),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("scope_type IN ('global','tenant','node')", name="ck_metric_daily_scope"),
    )
    op.create_index("idx_metric_daily_key_date", "mev_metric_daily", ["metric_key", "metric_date"])
    op.create_index("idx_metric_daily_scope", "mev_metric_daily", ["scope_type", "scope_id", "metric_date"])
