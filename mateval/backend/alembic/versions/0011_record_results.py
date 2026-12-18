"""P-17 记录级结果（契约 `2026-12-16-mateval-p17-record-results-contract.md`）。

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _upgrade_pg()
    else:
        _upgrade_sqlite()


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_record_result_guard ON mev_record_result")
        op.execute("DROP FUNCTION IF EXISTS mev_trg_record_result_guard()")
    op.drop_table("mev_record_result")


def _upgrade_pg() -> None:
    op.execute(
        """
        CREATE TABLE mev_record_result (
          record_result_id      text NOT NULL,
          task_id               text NOT NULL REFERENCES mev_eval_task (task_id),
          dataset_id            text NOT NULL REFERENCES mev_dataset (dataset_id),
          indicator_id          text NOT NULL,
          indicator_version     text NOT NULL,
          record_key            text NOT NULL,
          field_path            text NOT NULL DEFAULT '',
          observed              jsonb,
          expected              jsonb,
          score                 numeric(6,4),
          verdict               text NOT NULL,
          rule_id               text,
          rule_version          text,
          evidence_uri          text,
          evidence_fingerprint  text,
          include_in_denominator boolean NOT NULL DEFAULT true,
          key_downgrade         boolean NOT NULL DEFAULT false,
          source                text NOT NULL DEFAULT 'pipeline',
          computed_at           timestamptz NOT NULL,
          created_at            timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (record_result_id),
          CONSTRAINT uk_record_result UNIQUE (task_id, indicator_id, record_key, field_path),
          CONSTRAINT ck_record_verdict CHECK
            (verdict IN ('pass','abnormal','key_missing','insufficient')),
          CONSTRAINT ck_record_insufficient CHECK
            (verdict <> 'insufficient' OR include_in_denominator = false),
          CONSTRAINT ck_record_downgrade CHECK
            (key_downgrade = false OR verdict = 'key_missing'),
          CONSTRAINT ck_record_source CHECK (source IN ('pipeline','manual'))
        )
        """
    )
    op.execute("CREATE INDEX idx_record_task_indicator ON mev_record_result (task_id, indicator_id, verdict)")
    op.execute("CREATE INDEX idx_record_task_key ON mev_record_result (task_id, indicator_id, record_key)")
    op.execute(
        r"""
        CREATE FUNCTION mev_trg_record_result_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'mev_record_result is append-only' USING ERRCODE = 'restrict_violation';
        END $$;
        """
    )
    op.execute(
        "CREATE TRIGGER trg_record_result_guard BEFORE UPDATE OR DELETE ON mev_record_result "
        "FOR EACH ROW EXECUTE FUNCTION mev_trg_record_result_guard();"
    )
    op.execute("GRANT SELECT, INSERT ON mev_record_result TO mev_app")
    op.execute("GRANT SELECT, INSERT ON mev_record_result TO mev_ingest")
    op.execute("GRANT SELECT ON mev_record_result TO mev_auditor")
    op.execute("GRANT ALL ON mev_record_result TO mev_worker")


def _upgrade_sqlite() -> None:
    op.create_table(
        "mev_record_result",
        sa.Column("record_result_id", sa.Text, primary_key=True),
        sa.Column("task_id", sa.Text, sa.ForeignKey("mev_eval_task.task_id"), nullable=False),
        sa.Column("dataset_id", sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False),
        sa.Column("indicator_id", sa.Text, nullable=False),
        sa.Column("indicator_version", sa.Text, nullable=False),
        sa.Column("record_key", sa.Text, nullable=False),
        sa.Column("field_path", sa.Text, nullable=False, server_default=""),
        sa.Column("observed", sa.JSON),
        sa.Column("expected", sa.JSON),
        sa.Column("score", sa.Numeric(6, 4)),
        sa.Column("verdict", sa.Text, nullable=False),
        sa.Column("rule_id", sa.Text),
        sa.Column("rule_version", sa.Text),
        sa.Column("evidence_uri", sa.Text),
        sa.Column("evidence_fingerprint", sa.Text),
        sa.Column("include_in_denominator", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("key_downgrade", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("source", sa.Text, nullable=False, server_default="pipeline"),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("task_id", "indicator_id", "record_key", "field_path", name="uk_record_result"),
        sa.CheckConstraint(
            "verdict IN ('pass','abnormal','key_missing','insufficient')",
            name="ck_record_verdict",
        ),
        sa.CheckConstraint(
            "verdict <> 'insufficient' OR include_in_denominator = false",
            name="ck_record_insufficient",
        ),
        sa.CheckConstraint(
            "key_downgrade = false OR verdict = 'key_missing'",
            name="ck_record_downgrade",
        ),
        sa.CheckConstraint("source IN ('pipeline','manual')", name="ck_record_source"),
    )
    op.create_index("idx_record_task_indicator", "mev_record_result", ["task_id", "indicator_id", "verdict"])
    op.create_index("idx_record_task_key", "mev_record_result", ["task_id", "indicator_id", "record_key"])
