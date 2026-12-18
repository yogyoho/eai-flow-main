"""P-19 标准条款台账与指标映射（契约：`2026-12-16-mateval-p19-clause-registry-contract.md`）。

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _upgrade_pg()
    else:
        _upgrade_sqlite()


def downgrade() -> None:
    op.drop_table("mev_clause_indicator_map")
    op.drop_table("mev_clause_registry")


def _upgrade_pg() -> None:
    op.execute(
        """
        CREATE TABLE mev_clause_registry (
          clause_id          text PRIMARY KEY,
          standard_id        text NOT NULL,
          standard_version   text NOT NULL,
          dimension          text NOT NULL,
          sub_indicator      text NOT NULL,
          intent             text NOT NULL,
          source_ref         text,
          note               text,
          status             text NOT NULL DEFAULT 'pending',
          verified_by        uuid,
          verified_at        timestamptz,
          created_by         uuid NOT NULL,
          created_at         timestamptz NOT NULL DEFAULT now(),
          updated_at         timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT ck_clause_dimension CHECK
            (dimension IN ('document','data_quality','model_application')),
          CONSTRAINT ck_clause_status CHECK
            (status IN ('pending','mapped','verified','deprecated')),
          CONSTRAINT ck_clause_verified CHECK
            (status <> 'verified' OR (source_ref IS NOT NULL AND btrim(source_ref) <> ''))
        )
        """
    )
    op.execute("CREATE INDEX idx_clause_standard ON mev_clause_registry (standard_id, standard_version, status)")
    op.execute("CREATE INDEX idx_clause_dimension ON mev_clause_registry (dimension, status)")
    op.execute(
        """
        CREATE TABLE mev_clause_indicator_map (
          id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          clause_id          text NOT NULL REFERENCES mev_clause_registry (clause_id),
          indicator_id       text NOT NULL,
          indicator_version  text NOT NULL DEFAULT '',
          relation           text NOT NULL,
          created_at         timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT uk_clause_indicator UNIQUE
            (clause_id, indicator_id, indicator_version, relation),
          CONSTRAINT ck_clause_map_relation CHECK (relation IN ('primary','supporting'))
        )
        """
    )
    op.execute("CREATE INDEX idx_clause_map_clause ON mev_clause_indicator_map (clause_id, relation)")
    op.execute("GRANT SELECT, INSERT, UPDATE ON mev_clause_registry TO mev_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON mev_clause_indicator_map TO mev_app")
    op.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO mev_app")
    op.execute("GRANT SELECT ON mev_clause_registry, mev_clause_indicator_map TO mev_ingest, mev_auditor")
    op.execute("GRANT ALL ON mev_clause_registry, mev_clause_indicator_map TO mev_worker")


def _upgrade_sqlite() -> None:
    op.create_table(
        "mev_clause_registry",
        sa.Column("clause_id", sa.Text, primary_key=True),
        sa.Column("standard_id", sa.Text, nullable=False),
        sa.Column("standard_version", sa.Text, nullable=False),
        sa.Column("dimension", sa.Text, nullable=False),
        sa.Column("sub_indicator", sa.Text, nullable=False),
        sa.Column("intent", sa.Text, nullable=False),
        sa.Column("source_ref", sa.Text),
        sa.Column("note", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default="pending"),
        sa.Column("verified_by", sa.Uuid),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Uuid, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "dimension IN ('document','data_quality','model_application')",
            name="ck_clause_dimension",
        ),
        sa.CheckConstraint(
            "status IN ('pending','mapped','verified','deprecated')",
            name="ck_clause_status",
        ),
        sa.CheckConstraint(
            "status <> 'verified' OR (source_ref IS NOT NULL AND trim(source_ref) <> '')",
            name="ck_clause_verified",
        ),
    )
    op.create_index("idx_clause_standard", "mev_clause_registry", ["standard_id", "standard_version", "status"])
    op.create_index("idx_clause_dimension", "mev_clause_registry", ["dimension", "status"])
    op.create_table(
        "mev_clause_indicator_map",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("clause_id", sa.Text, sa.ForeignKey("mev_clause_registry.clause_id"), nullable=False),
        sa.Column("indicator_id", sa.Text, nullable=False),
        sa.Column("indicator_version", sa.Text, nullable=False, server_default=""),
        sa.Column("relation", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("clause_id", "indicator_id", "indicator_version", "relation", name="uk_clause_indicator"),
        sa.CheckConstraint("relation IN ('primary','supporting')", name="ck_clause_map_relation"),
    )
    op.create_index("idx_clause_map_clause", "mev_clause_indicator_map", ["clause_id", "relation"])
