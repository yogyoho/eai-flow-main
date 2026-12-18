"""P-20 抽样方案（契约：`2026-12-16-mateval-p20-sampling-plan-contract.md`）。

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _upgrade_pg()
    else:
        _upgrade_sqlite()


def downgrade() -> None:
    op.drop_column("mev_eval_task", "sampling_plan_version")
    op.drop_column("mev_eval_task", "sampling_plan_id")
    op.drop_table("mev_sampling_plan")


def _upgrade_pg() -> None:
    op.execute(
        """
        CREATE TABLE mev_sampling_plan (
          plan_id             text NOT NULL,
          version             text NOT NULL,
          name                text NOT NULL,
          domain              text,
          dataset_id          text,
          linked_indicator    text,
          sampling_method     text NOT NULL DEFAULT 'stratified_random',
          round_no            text,
          strata_dimensions   jsonb NOT NULL DEFAULT '[]'::jsonb,
          strata              jsonb NOT NULL DEFAULT '[]'::jsonb,
          key_items           jsonb NOT NULL DEFAULT '[]'::jsonb,
          population_size     integer,
          confidence          numeric(4,3) NOT NULL,
          margin              numeric(4,3) NOT NULL,
          min_per_stratum     integer NOT NULL DEFAULT 30,
          extra_samples       integer NOT NULL DEFAULT 0,
          sample_size         integer NOT NULL,
          total_samples       integer NOT NULL,
          status              text NOT NULL DEFAULT 'draft',
          note                text,
          created_by          uuid NOT NULL,
          created_at          timestamptz NOT NULL DEFAULT now(),
          updated_at          timestamptz NOT NULL DEFAULT now(),
          submitted_by        uuid,
          submitted_at        timestamptz,
          reviewed_by         uuid,
          reviewed_at         timestamptz,
          review_note         text,
          PRIMARY KEY (plan_id, version),
          CONSTRAINT ck_sampling_status CHECK
            (status IN ('draft','in_review','published','rejected','deprecated')),
          CONSTRAINT ck_sampling_method CHECK
            (sampling_method IN ('stratified_random','simple_random')),
          CONSTRAINT ck_sampling_confidence CHECK (confidence IN (0.900, 0.950, 0.990)),
          CONSTRAINT ck_sampling_margin CHECK (margin > 0 AND margin <= 0.5),
          CONSTRAINT ck_sampling_counts CHECK
            (sample_size >= 0 AND extra_samples >= 0 AND total_samples = sample_size + extra_samples),
          CONSTRAINT ck_sampling_published CHECK
            (status <> 'published' OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL))
        )
        """
    )
    op.execute("CREATE INDEX idx_sampling_status ON mev_sampling_plan (status, domain)")
    op.execute("ALTER TABLE mev_eval_task ADD COLUMN IF NOT EXISTS sampling_plan_id text")
    op.execute("ALTER TABLE mev_eval_task ADD COLUMN IF NOT EXISTS sampling_plan_version text")
    op.execute("GRANT SELECT, INSERT, UPDATE ON mev_sampling_plan TO mev_app")
    op.execute("GRANT SELECT ON mev_sampling_plan TO mev_ingest, mev_auditor")
    op.execute("GRANT ALL ON mev_sampling_plan TO mev_worker")


def _upgrade_sqlite() -> None:
    op.create_table(
        "mev_sampling_plan",
        sa.Column("plan_id", sa.Text, primary_key=True),
        sa.Column("version", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("domain", sa.Text),
        sa.Column("dataset_id", sa.Text),
        sa.Column("linked_indicator", sa.Text),
        sa.Column("sampling_method", sa.Text, nullable=False, server_default="stratified_random"),
        sa.Column("round_no", sa.Text),
        sa.Column("strata_dimensions", sa.JSON, nullable=False),
        sa.Column("strata", sa.JSON, nullable=False),
        sa.Column("key_items", sa.JSON, nullable=False),
        sa.Column("population_size", sa.Integer),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=False),
        sa.Column("margin", sa.Numeric(4, 3), nullable=False),
        sa.Column("min_per_stratum", sa.Integer, nullable=False, server_default=sa.text("30")),
        sa.Column("extra_samples", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("sample_size", sa.Integer, nullable=False),
        sa.Column("total_samples", sa.Integer, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("note", sa.Text),
        sa.Column("created_by", sa.Uuid, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("submitted_by", sa.Uuid),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("reviewed_by", sa.Uuid),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_note", sa.Text),
        sa.CheckConstraint(
            "status IN ('draft','in_review','published','rejected','deprecated')",
            name="ck_sampling_status",
        ),
        sa.CheckConstraint(
            "sampling_method IN ('stratified_random','simple_random')",
            name="ck_sampling_method",
        ),
        sa.CheckConstraint("confidence IN (0.900, 0.950, 0.990)", name="ck_sampling_confidence"),
        sa.CheckConstraint("margin > 0 AND margin <= 0.5", name="ck_sampling_margin"),
        sa.CheckConstraint(
            "sample_size >= 0 AND extra_samples >= 0 AND total_samples = sample_size + extra_samples",
            name="ck_sampling_counts",
        ),
        sa.CheckConstraint(
            "status <> 'published' OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="ck_sampling_published",
        ),
    )
    op.create_index("idx_sampling_status", "mev_sampling_plan", ["status", "domain"])
    op.add_column("mev_eval_task", sa.Column("sampling_plan_id", sa.Text))
    op.add_column("mev_eval_task", sa.Column("sampling_plan_version", sa.Text))
