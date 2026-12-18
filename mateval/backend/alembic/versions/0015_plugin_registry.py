"""P-21 插件管理与审核（契约：`2026-12-16-mateval-p21-plugin-registry-contract.md`）。

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _upgrade_pg()
    else:
        _upgrade_sqlite()


def downgrade() -> None:
    op.drop_table("mev_plugin_regression")
    op.drop_table("mev_plugin")


def _upgrade_pg() -> None:
    op.execute(
        """
        CREATE TABLE mev_plugin (
          plugin_id       text NOT NULL,
          version         text NOT NULL,
          name            text NOT NULL,
          kind            text NOT NULL,
          status          text NOT NULL DEFAULT 'parsed',
          generated_by    text NOT NULL DEFAULT 'human',
          author          text,
          description     text,
          manifest        jsonb NOT NULL DEFAULT '{}'::jsonb,
          code_uri        text,
          code_digest     text,
          signature       text,
          sandbox         jsonb NOT NULL DEFAULT '{}'::jsonb,
          reviewed_by     uuid,
          reviewed_at     timestamptz,
          review_note     text,
          published_at    timestamptz,
          retired_at      timestamptz,
          retire_reason   text,
          created_by      uuid NOT NULL,
          created_at      timestamptz NOT NULL DEFAULT now(),
          updated_at      timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (plugin_id, version),
          CONSTRAINT ck_plugin_kind CHECK (kind IN ('parser','validator','detector','adapter')),
          CONSTRAINT ck_plugin_status CHECK
            (status IN ('parsed','in_review','reviewed','regression_failed',
                        'regression_passed','published','retired','rejected')),
          CONSTRAINT ck_plugin_generated_by CHECK (generated_by IN ('human','llm')),
          CONSTRAINT ck_plugin_publish CHECK
            (status NOT IN ('published','regression_passed') OR reviewed_at IS NOT NULL)
        )
        """
    )
    op.execute("CREATE INDEX idx_plugin_kind_status ON mev_plugin (kind, status)")
    op.execute("CREATE INDEX idx_plugin_generated ON mev_plugin (generated_by, status)")
    op.execute(
        """
        CREATE TABLE mev_plugin_regression (
          id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          plugin_id         text NOT NULL,
          version           text NOT NULL,
          suite_id          text NOT NULL,
          total             integer NOT NULL,
          passed            integer NOT NULL,
          failed            integer NOT NULL,
          passed_rate       numeric(5,4) NOT NULL,
          duration_seconds  numeric(8,2),
          detail            jsonb NOT NULL DEFAULT '[]'::jsonb,
          run_by            uuid,
          run_at            timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT fk_plugin_regression FOREIGN KEY (plugin_id, version)
            REFERENCES mev_plugin (plugin_id, version),
          CONSTRAINT ck_plugin_regression_counts CHECK
            (total >= 0 AND passed >= 0 AND failed >= 0 AND passed + failed = total),
          CONSTRAINT ck_plugin_regression_rate CHECK (passed_rate >= 0 AND passed_rate <= 1)
        )
        """
    )
    op.execute("CREATE INDEX idx_plugin_regression ON mev_plugin_regression (plugin_id, version, run_at)")
    op.execute("GRANT SELECT, INSERT, UPDATE ON mev_plugin TO mev_app")
    op.execute("GRANT SELECT, INSERT ON mev_plugin_regression TO mev_app")
    op.execute("GRANT SELECT ON mev_plugin, mev_plugin_regression TO mev_ingest, mev_auditor")
    op.execute("GRANT ALL ON mev_plugin, mev_plugin_regression TO mev_worker")


def _upgrade_sqlite() -> None:
    op.create_table(
        "mev_plugin",
        sa.Column("plugin_id", sa.Text, primary_key=True),
        sa.Column("version", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="parsed"),
        sa.Column("generated_by", sa.Text, nullable=False, server_default="human"),
        sa.Column("author", sa.Text),
        sa.Column("description", sa.Text),
        sa.Column("manifest", sa.JSON, nullable=False),
        sa.Column("code_uri", sa.Text),
        sa.Column("code_digest", sa.Text),
        sa.Column("signature", sa.Text),
        sa.Column("sandbox", sa.JSON, nullable=False),
        sa.Column("reviewed_by", sa.Uuid),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_note", sa.Text),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
        sa.Column("retire_reason", sa.Text),
        sa.Column("created_by", sa.Uuid, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('parser','validator','detector','adapter')", name="ck_plugin_kind"),
        sa.CheckConstraint(
            "status IN ('parsed','in_review','reviewed','regression_failed',"
            "'regression_passed','published','retired','rejected')",
            name="ck_plugin_status",
        ),
        sa.CheckConstraint("generated_by IN ('human','llm')", name="ck_plugin_generated_by"),
        sa.CheckConstraint(
            "status NOT IN ('published','regression_passed') OR reviewed_at IS NOT NULL",
            name="ck_plugin_publish",
        ),
    )
    op.create_index("idx_plugin_kind_status", "mev_plugin", ["kind", "status"])
    op.create_index("idx_plugin_generated", "mev_plugin", ["generated_by", "status"])
    op.create_table(
        "mev_plugin_regression",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("plugin_id", sa.Text, nullable=False),
        sa.Column("version", sa.Text, nullable=False),
        sa.Column("suite_id", sa.Text, nullable=False),
        sa.Column("total", sa.Integer, nullable=False),
        sa.Column("passed", sa.Integer, nullable=False),
        sa.Column("failed", sa.Integer, nullable=False),
        sa.Column("passed_rate", sa.Numeric(5, 4), nullable=False),
        sa.Column("duration_seconds", sa.Numeric(8, 2)),
        sa.Column("detail", sa.JSON, nullable=False),
        sa.Column("run_by", sa.Uuid),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["plugin_id", "version"],
            ["mev_plugin.plugin_id", "mev_plugin.version"],
            name="fk_plugin_regression",
        ),
        sa.CheckConstraint(
            "total >= 0 AND passed >= 0 AND failed >= 0 AND passed + failed = total",
            name="ck_plugin_regression_counts",
        ),
        sa.CheckConstraint("passed_rate >= 0 AND passed_rate <= 1", name="ck_plugin_regression_rate"),
    )
    op.create_index("idx_plugin_regression", "mev_plugin_regression", ["plugin_id", "version", "run_at"])
