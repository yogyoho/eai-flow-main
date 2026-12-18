"""P-27 模型注册与 P-28 报告留痕。

契约：`2026-12-16-mateval-p27-p28-model-provenance-contract.md`。

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _upgrade_pg()
    else:
        _upgrade_sqlite()


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for name in ("feature_attr", "llm_section"):
            op.execute(f"DROP TRIGGER IF EXISTS trg_{name}_guard ON mev_report_{name}")
            op.execute(f"DROP FUNCTION IF EXISTS mev_trg_{name}_guard()")
    op.drop_table("mev_report_llm_section")
    op.drop_table("mev_report_feature_attr")
    op.drop_table("mev_model_eval")
    op.drop_table("mev_model_registry")


def _upgrade_pg() -> None:
    op.execute(
        """
        CREATE TABLE mev_model_registry (
          model_id           text NOT NULL,
          version            text NOT NULL,
          name               text NOT NULL,
          kind               text,
          training_job_ref   text,
          training_data_ref  text,
          test_split_id      text,
          artifact_uri       text,
          artifact_digest    text NOT NULL,
          metrics            jsonb NOT NULL DEFAULT '{}'::jsonb,
          ece                numeric(6,4),
          brier              numeric(6,4),
          rule_consistency   numeric(6,4),
          usage_mode         text NOT NULL DEFAULT 'assistant',
          status             text NOT NULL DEFAULT 'draft',
          created_by         uuid,
          created_at         timestamptz NOT NULL DEFAULT now(),
          published_at       timestamptz,
          retired_at         timestamptz,
          PRIMARY KEY (model_id, version),
          CONSTRAINT uk_model_digest UNIQUE (artifact_digest),
          CONSTRAINT ck_model_usage_mode CHECK (usage_mode IN ('primary','assistant')),
          CONSTRAINT ck_model_status CHECK (status IN ('draft','evaluated','published','retired')),
          CONSTRAINT ck_model_publish CHECK
            (status <> 'published' OR (ece IS NOT NULL AND published_at IS NOT NULL)),
          CONSTRAINT ck_model_primary CHECK
            (usage_mode <> 'primary' OR (ece IS NOT NULL AND ece <= 0.08))
        )
        """
    )
    op.execute("CREATE INDEX idx_model_usage ON mev_model_registry (usage_mode, status)")
    op.execute(
        """
        CREATE TABLE mev_model_eval (
          eval_id            text PRIMARY KEY,
          model_id           text NOT NULL,
          version            text NOT NULL,
          test_split_id      text,
          metrics            jsonb NOT NULL DEFAULT '{}'::jsonb,
          calibration_curve  jsonb NOT NULL DEFAULT '[]'::jsonb,
          ece                numeric(6,4) NOT NULL,
          brier              numeric(6,4),
          rule_consistency   numeric(6,4),
          passed             boolean NOT NULL DEFAULT false,
          evaluated_by       uuid,
          evaluated_at       timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT fk_model_eval FOREIGN KEY (model_id, version)
            REFERENCES mev_model_registry (model_id, version),
          CONSTRAINT ck_model_eval_ece CHECK (ece >= 0 AND ece <= 1)
        )
        """
    )
    op.execute("CREATE INDEX idx_model_eval ON mev_model_eval (model_id, version, evaluated_at)")
    op.execute(
        """
        CREATE TABLE mev_report_feature_attr (
          id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          report_id     text NOT NULL REFERENCES mev_eval_report (report_id),
          feature       text NOT NULL,
          indicator_id  text,
          contribution  numeric(10,6),
          direction     text NOT NULL DEFAULT 'na',
          method        text NOT NULL DEFAULT 'shap',
          rank          integer,
          note          text,
          created_at    timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT uk_feature_attr UNIQUE (report_id, feature, method),
          CONSTRAINT ck_feature_attr_direction CHECK (direction IN ('positive','negative','na')),
          CONSTRAINT ck_feature_attr_method CHECK (method IN ('shap','permutation'))
        )
        """
    )
    op.execute("CREATE INDEX idx_feature_attr_report ON mev_report_feature_attr (report_id, rank)")
    op.execute(
        """
        CREATE TABLE mev_report_llm_section (
          id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          report_id   text NOT NULL REFERENCES mev_eval_report (report_id),
          section_no  integer NOT NULL,
          version_no  integer NOT NULL DEFAULT 1,
          title       text,
          text        text NOT NULL,
          anchors     jsonb NOT NULL DEFAULT '[]'::jsonb,
          has_anchor  boolean NOT NULL DEFAULT false,
          edited_by   uuid,
          edit_note   text,
          created_at  timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT uk_llm_section_version UNIQUE (report_id, section_no, version_no),
          CONSTRAINT ck_llm_section_no CHECK (section_no >= 1),
          CONSTRAINT ck_llm_section_version CHECK (version_no >= 1)
        )
        """
    )
    op.execute("CREATE INDEX idx_llm_section_report ON mev_report_llm_section (report_id, section_no, version_no DESC)")
    for name in ("feature_attr", "llm_section"):
        op.execute(
            f"""
            CREATE FUNCTION mev_trg_{name}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
              RAISE EXCEPTION 'mev_report_{name} is append-only' USING ERRCODE = 'restrict_violation';
            END $$;
            """
        )
        op.execute(
            f"CREATE TRIGGER trg_{name}_guard BEFORE UPDATE OR DELETE ON mev_report_{name} "
            f"FOR EACH ROW EXECUTE FUNCTION mev_trg_{name}_guard();"
        )
    op.execute("GRANT SELECT, INSERT, UPDATE ON mev_model_registry TO mev_app")
    op.execute("GRANT SELECT, INSERT ON mev_model_eval TO mev_app")
    op.execute("GRANT SELECT, INSERT ON mev_report_feature_attr, mev_report_llm_section TO mev_app")
    op.execute(
        "GRANT SELECT ON mev_model_registry, mev_model_eval, mev_report_feature_attr, mev_report_llm_section "
        "TO mev_ingest, mev_auditor"
    )
    op.execute(
        "GRANT ALL ON mev_model_registry, mev_model_eval, mev_report_feature_attr, mev_report_llm_section TO mev_worker"
    )


def _upgrade_sqlite() -> None:
    op.create_table(
        "mev_model_registry",
        sa.Column("model_id", sa.Text, primary_key=True),
        sa.Column("version", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("kind", sa.Text),
        sa.Column("training_job_ref", sa.Text),
        sa.Column("training_data_ref", sa.Text),
        sa.Column("test_split_id", sa.Text),
        sa.Column("artifact_uri", sa.Text),
        sa.Column("artifact_digest", sa.Text, nullable=False),
        sa.Column("metrics", sa.JSON, nullable=False),
        sa.Column("ece", sa.Numeric(6, 4)),
        sa.Column("brier", sa.Numeric(6, 4)),
        sa.Column("rule_consistency", sa.Numeric(6, 4)),
        sa.Column("usage_mode", sa.Text, nullable=False, server_default="assistant"),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("created_by", sa.Uuid),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("artifact_digest", name="uk_model_digest"),
        sa.CheckConstraint("usage_mode IN ('primary','assistant')", name="ck_model_usage_mode"),
        sa.CheckConstraint("status IN ('draft','evaluated','published','retired')", name="ck_model_status"),
        sa.CheckConstraint(
            "status <> 'published' OR (ece IS NOT NULL AND published_at IS NOT NULL)", name="ck_model_publish"
        ),
        sa.CheckConstraint("usage_mode <> 'primary' OR (ece IS NOT NULL AND ece <= 0.08)", name="ck_model_primary"),
    )
    op.create_index("idx_model_usage", "mev_model_registry", ["usage_mode", "status"])
    op.create_table(
        "mev_model_eval",
        sa.Column("eval_id", sa.Text, primary_key=True),
        sa.Column("model_id", sa.Text, nullable=False),
        sa.Column("version", sa.Text, nullable=False),
        sa.Column("test_split_id", sa.Text),
        sa.Column("metrics", sa.JSON, nullable=False),
        sa.Column("calibration_curve", sa.JSON, nullable=False),
        sa.Column("ece", sa.Numeric(6, 4), nullable=False),
        sa.Column("brier", sa.Numeric(6, 4)),
        sa.Column("rule_consistency", sa.Numeric(6, 4)),
        sa.Column("passed", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("evaluated_by", sa.Uuid),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["model_id", "version"],
            ["mev_model_registry.model_id", "mev_model_registry.version"],
            name="fk_model_eval",
        ),
        sa.CheckConstraint("ece >= 0 AND ece <= 1", name="ck_model_eval_ece"),
    )
    op.create_index("idx_model_eval", "mev_model_eval", ["model_id", "version", "evaluated_at"])
    op.create_table(
        "mev_report_feature_attr",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("report_id", sa.Text, sa.ForeignKey("mev_eval_report.report_id"), nullable=False),
        sa.Column("feature", sa.Text, nullable=False),
        sa.Column("indicator_id", sa.Text),
        sa.Column("contribution", sa.Numeric(10, 6)),
        sa.Column("direction", sa.Text, nullable=False, server_default="na"),
        sa.Column("method", sa.Text, nullable=False, server_default="shap"),
        sa.Column("rank", sa.Integer),
        sa.Column("note", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("report_id", "feature", "method", name="uk_feature_attr"),
        sa.CheckConstraint("direction IN ('positive','negative','na')", name="ck_feature_attr_direction"),
        sa.CheckConstraint("method IN ('shap','permutation')", name="ck_feature_attr_method"),
    )
    op.create_index("idx_feature_attr_report", "mev_report_feature_attr", ["report_id", "rank"])
    op.create_table(
        "mev_report_llm_section",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("report_id", sa.Text, sa.ForeignKey("mev_eval_report.report_id"), nullable=False),
        sa.Column("section_no", sa.Integer, nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.Column("title", sa.Text),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("anchors", sa.JSON, nullable=False),
        sa.Column("has_anchor", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("edited_by", sa.Uuid),
        sa.Column("edit_note", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("report_id", "section_no", "version_no", name="uk_llm_section_version"),
        sa.CheckConstraint("section_no >= 1", name="ck_llm_section_no"),
        sa.CheckConstraint("version_no >= 1", name="ck_llm_section_version"),
    )
    op.create_index("idx_llm_section_report", "mev_report_llm_section", ["report_id", "section_no", "version_no"])
