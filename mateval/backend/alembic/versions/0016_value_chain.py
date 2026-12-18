"""P-23～P-26 价值链路：四臂实验、贡献记录、重跑稳定性。

契约：`2026-12-16-mateval-p23-p26-value-chain-contract.md`。

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _upgrade_pg()
    else:
        _upgrade_sqlite()


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_contribution_guard ON mev_value_contribution")
        op.execute("DROP FUNCTION IF EXISTS mev_trg_contribution_guard()")
    op.drop_table("mev_value_rerun_stat")
    op.drop_table("mev_value_contribution")
    op.drop_table("mev_value_benchmark_run")


def _upgrade_pg() -> None:
    op.execute(
        """
        CREATE TABLE mev_value_benchmark_run (
          benchmark_id      text PRIMARY KEY,
          dataset_id        text NOT NULL REFERENCES mev_dataset (dataset_id),
          scenario          text NOT NULL,
          reference_model   text NOT NULL,
          test_split_id     text NOT NULL,
          test_split_frozen boolean NOT NULL DEFAULT false,
          test_split_note   text,
          train_pipeline    text NOT NULL,
          budget            jsonb NOT NULL DEFAULT '{}'::jsonb,
          arms              jsonb NOT NULL DEFAULT '{}'::jsonb,
          repeat_cnt        integer NOT NULL DEFAULT 1,
          random_seed       text NOT NULL,
          metrics           jsonb NOT NULL DEFAULT '[]'::jsonb,
          check_result      jsonb NOT NULL DEFAULT '{}'::jsonb,
          status            text NOT NULL DEFAULT 'draft',
          created_by        uuid,
          created_at        timestamptz NOT NULL DEFAULT now(),
          started_at        timestamptz,
          completed_at      timestamptz,
          CONSTRAINT ck_bench_run_scenario CHECK (scenario IN ('training','trading','regulation')),
          CONSTRAINT ck_bench_run_status CHECK
            (status IN ('draft','checked','running','completed','rejected')),
          CONSTRAINT ck_bench_run_repeat CHECK (repeat_cnt >= 1)
        )
        """
    )
    op.execute("CREATE INDEX idx_bench_run_dataset ON mev_value_benchmark_run (dataset_id, created_at DESC)")
    op.execute("CREATE INDEX idx_bench_run_status ON mev_value_benchmark_run (status)")
    op.execute(
        """
        CREATE TABLE mev_value_contribution (
          contribution_id  text PRIMARY KEY,
          benchmark_id     text NOT NULL REFERENCES mev_value_benchmark_run (benchmark_id),
          dataset_id       text NOT NULL,
          metric           text NOT NULL,
          direction        text NOT NULL,
          before           numeric(12,6),
          after            numeric(12,6),
          same_size_ctrl   numeric(12,6),
          quality_ctrl     numeric(12,6),
          delta            numeric(12,6),
          net_contribution numeric(12,6),
          ci_low           numeric(12,6),
          ci_high          numeric(12,6),
          conclusion       text NOT NULL,
          verified         boolean NOT NULL DEFAULT false,
          created_at       timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT uk_contribution_metric UNIQUE (benchmark_id, metric),
          CONSTRAINT ck_contribution_direction CHECK (direction IN ('lower_better','higher_better')),
          CONSTRAINT ck_contribution_conclusion CHECK
            (conclusion IN ('confirmed','uncertain','expected','stable','coverage_added'))
        )
        """
    )
    op.execute("CREATE INDEX idx_contribution_dataset ON mev_value_contribution (dataset_id, created_at DESC)")
    op.execute(
        r"""
        CREATE FUNCTION mev_trg_contribution_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'mev_value_contribution is append-only' USING ERRCODE = 'restrict_violation';
        END $$;
        """
    )
    op.execute(
        "CREATE TRIGGER trg_contribution_guard BEFORE UPDATE OR DELETE ON mev_value_contribution "
        "FOR EACH ROW EXECUTE FUNCTION mev_trg_contribution_guard();"
    )
    op.execute(
        """
        CREATE TABLE mev_value_rerun_stat (
          rerun_id        text PRIMARY KEY,
          assess_id       text NOT NULL REFERENCES mev_value_assessment (assess_id),
          run_no          integer NOT NULL,
          value_score     numeric(6,4) NOT NULL,
          grade           text NOT NULL,
          outlier         boolean NOT NULL DEFAULT false,
          excluded_reason text,
          run_at          timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT uk_rerun_assess_run UNIQUE (assess_id, run_no),
          CONSTRAINT ck_rerun_grade CHECK (grade IN ('A','B','C','D')),
          CONSTRAINT ck_rerun_run_no CHECK (run_no >= 1)
        )
        """
    )
    op.execute("CREATE INDEX idx_rerun_assess ON mev_value_rerun_stat (assess_id, run_at DESC)")
    op.execute("GRANT SELECT, INSERT, UPDATE ON mev_value_benchmark_run TO mev_app")
    op.execute("GRANT SELECT, INSERT ON mev_value_contribution TO mev_app")
    op.execute("GRANT SELECT, INSERT ON mev_value_rerun_stat TO mev_app")
    op.execute(
        "GRANT SELECT ON mev_value_benchmark_run, mev_value_contribution, mev_value_rerun_stat "
        "TO mev_ingest, mev_auditor"
    )
    op.execute("GRANT ALL ON mev_value_benchmark_run, mev_value_contribution, mev_value_rerun_stat TO mev_worker")


def _upgrade_sqlite() -> None:
    op.create_table(
        "mev_value_benchmark_run",
        sa.Column("benchmark_id", sa.Text, primary_key=True),
        sa.Column("dataset_id", sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False),
        sa.Column("scenario", sa.Text, nullable=False),
        sa.Column("reference_model", sa.Text, nullable=False),
        sa.Column("test_split_id", sa.Text, nullable=False),
        sa.Column("test_split_frozen", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("test_split_note", sa.Text),
        sa.Column("train_pipeline", sa.Text, nullable=False),
        sa.Column("budget", sa.JSON, nullable=False),
        sa.Column("arms", sa.JSON, nullable=False),
        sa.Column("repeat_cnt", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.Column("random_seed", sa.Text, nullable=False),
        sa.Column("metrics", sa.JSON, nullable=False),
        sa.Column("check_result", sa.JSON, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("created_by", sa.Uuid),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("scenario IN ('training','trading','regulation')", name="ck_bench_run_scenario"),
        sa.CheckConstraint(
            "status IN ('draft','checked','running','completed','rejected')", name="ck_bench_run_status"
        ),
        sa.CheckConstraint("repeat_cnt >= 1", name="ck_bench_run_repeat"),
    )
    op.create_index("idx_bench_run_dataset", "mev_value_benchmark_run", ["dataset_id", "created_at"])
    op.create_index("idx_bench_run_status", "mev_value_benchmark_run", ["status"])
    op.create_table(
        "mev_value_contribution",
        sa.Column("contribution_id", sa.Text, primary_key=True),
        sa.Column(
            "benchmark_id",
            sa.Text,
            sa.ForeignKey("mev_value_benchmark_run.benchmark_id"),
            nullable=False,
        ),
        sa.Column("dataset_id", sa.Text, nullable=False),
        sa.Column("metric", sa.Text, nullable=False),
        sa.Column("direction", sa.Text, nullable=False),
        sa.Column("before", sa.Numeric(12, 6)),
        sa.Column("after", sa.Numeric(12, 6)),
        sa.Column("same_size_ctrl", sa.Numeric(12, 6)),
        sa.Column("quality_ctrl", sa.Numeric(12, 6)),
        sa.Column("delta", sa.Numeric(12, 6)),
        sa.Column("net_contribution", sa.Numeric(12, 6)),
        sa.Column("ci_low", sa.Numeric(12, 6)),
        sa.Column("ci_high", sa.Numeric(12, 6)),
        sa.Column("conclusion", sa.Text, nullable=False),
        sa.Column("verified", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("benchmark_id", "metric", name="uk_contribution_metric"),
        sa.CheckConstraint("direction IN ('lower_better','higher_better')", name="ck_contribution_direction"),
        sa.CheckConstraint(
            "conclusion IN ('confirmed','uncertain','expected','stable','coverage_added')",
            name="ck_contribution_conclusion",
        ),
    )
    op.create_index("idx_contribution_dataset", "mev_value_contribution", ["dataset_id", "created_at"])
    op.create_table(
        "mev_value_rerun_stat",
        sa.Column("rerun_id", sa.Text, primary_key=True),
        sa.Column(
            "assess_id",
            sa.Text,
            sa.ForeignKey("mev_value_assessment.assess_id"),
            nullable=False,
        ),
        sa.Column("run_no", sa.Integer, nullable=False),
        sa.Column("value_score", sa.Numeric(6, 4), nullable=False),
        sa.Column("grade", sa.Text, nullable=False),
        sa.Column("outlier", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("excluded_reason", sa.Text),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("assess_id", "run_no", name="uk_rerun_assess_run"),
        sa.CheckConstraint("grade IN ('A','B','C','D')", name="ck_rerun_grade"),
        sa.CheckConstraint("run_no >= 1", name="ck_rerun_run_no"),
    )
    op.create_index("idx_rerun_assess", "mev_value_rerun_stat", ["assess_id", "run_at"])
