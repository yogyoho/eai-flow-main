"""溯源 P0：数据级存证、版本谱系、交叉核验与报告双层判定（PATCH-V0.1）。

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-15

只加不改：既有表仅增可空列与新 CHECK；既有主键/分区/历史数据语义不变。
PG 使用原生 DDL（分区父表、部分索引、不可变触发器）；SQLite 使用 batch 模式
便于本地/测试。`mev_lineage_proof` / `mev_lineage_cross_check` 按时间列月
RANGE 分区并建默认分区。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_pg() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _pg_add_check(table: str, name: str, expr: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = '{name}') THEN
            ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({expr}) NOT VALID;
          END IF;
        END
        $$;
        """
    )
    op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}")


def _pg_drop_constraint(table: str, name: str) -> None:
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")


def upgrade() -> None:
    if _is_pg():
        _upgrade_pg()
    else:
        _upgrade_sqlite()


def downgrade() -> None:
    if _is_pg():
        _downgrade_pg()
    else:
        _downgrade_sqlite()


# ─────────────────────────────────────────────────────────────────────────────
# PostgreSQL
# ─────────────────────────────────────────────────────────────────────────────


def _upgrade_pg() -> None:
    # ── 既有表：只增列与 CHECK ─────────────────────────────────────────────
    op.execute("ALTER TABLE mev_dataset ADD COLUMN IF NOT EXISTS hash_algo text")
    _pg_add_check(
        "mev_dataset",
        "ck_dataset_hash_algo",
        "hash_algo IS NULL OR hash_algo IN ('sha256','sha3_256','sm3')",
    )

    op.execute("ALTER TABLE mev_dataset_version ADD COLUMN IF NOT EXISTS hash_algo text")
    op.execute("ALTER TABLE mev_dataset_version ADD COLUMN IF NOT EXISTS parent_version_no integer")
    op.execute("ALTER TABLE mev_dataset_version ADD COLUMN IF NOT EXISTS change_summary text")
    op.execute("ALTER TABLE mev_dataset_version ADD COLUMN IF NOT EXISTS change_type text")
    op.execute("ALTER TABLE mev_dataset_version ADD COLUMN IF NOT EXISTS proof_id text")
    _pg_add_check(
        "mev_dataset_version",
        "ck_dsver_hash_algo",
        "hash_algo IS NULL OR hash_algo IN ('sha256','sha3_256','sm3')",
    )
    _pg_add_check(
        "mev_dataset_version",
        "ck_dsver_change_type",
        "change_type IS NULL OR change_type IN ('append','correct','reprocess','retract')",
    )

    op.execute("ALTER TABLE mev_lineage_edge ADD COLUMN IF NOT EXISTS sub_type text")
    _pg_drop_constraint("mev_lineage_edge", "ck_edge_event")
    op.execute(
        """
        ALTER TABLE mev_lineage_edge ADD CONSTRAINT ck_edge_event CHECK (event_type IN
          ('collect','parse','transform','annotate','evaluate','authorize','publish',
           'extract','clean','crop','denoise')) NOT VALID
        """
    )
    op.execute("ALTER TABLE mev_lineage_edge VALIDATE CONSTRAINT ck_edge_event")

    op.execute("ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS file_integrity text")
    op.execute("ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS integrity_verdict text")
    op.execute("ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS authenticity_verdict text")
    op.execute("ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS evidence_sufficiency text")
    op.execute("ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS content_consistency text")
    op.execute("ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS applicability jsonb")
    op.execute("ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS clause_refs jsonb")
    op.execute("ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS feature_contribution jsonb")
    op.execute("ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS llm_report_uri text")
    _pg_add_check(
        "mev_eval_report",
        "ck_report_file_integrity",
        "file_integrity IS NULL OR file_integrity IN ('pass','fail','na')",
    )
    _pg_add_check(
        "mev_eval_report",
        "ck_report_integrity",
        "integrity_verdict IS NULL OR integrity_verdict IN ('pass','fail','na')",
    )
    _pg_add_check(
        "mev_eval_report",
        "ck_report_authenticity",
        "authenticity_verdict IS NULL OR authenticity_verdict IN ('pass','fail','na')",
    )
    _pg_add_check(
        "mev_eval_report",
        "ck_report_authenticity_gate",
        "integrity_verdict IS NULL OR integrity_verdict = 'pass' OR authenticity_verdict IS NULL "
        "OR authenticity_verdict = 'na'",
    )
    _pg_add_check(
        "mev_eval_report",
        "ck_report_evidence_sufficiency",
        "evidence_sufficiency IS NULL OR evidence_sufficiency IN ('full','partial','lacking','na')",
    )
    _pg_add_check(
        "mev_eval_report",
        "ck_report_content_consistency",
        "content_consistency IS NULL OR content_consistency IN ('consistent','partial','inconsistent','na')",
    )

    # ── 新表：mev_lineage_proof（按 notarized_at 月 RANGE 分区） ──────────────
    op.execute(
        """
        CREATE TABLE mev_lineage_proof (
          proof_id           text NOT NULL,
          dataset_id         text NOT NULL REFERENCES mev_dataset (dataset_id),
          dataset_version_no integer,
          merkle_root        text NOT NULL,
          leaf_count         integer NOT NULL,
          leaf_hashes        jsonb,
          leaf_hashes_uri    text,
          proof_path         jsonb NOT NULL,
          signature          text NOT NULL,
          signer_id          text NOT NULL,
          tsa_receipt        jsonb,
          notarized_by       text NOT NULL,
          notarized_at       timestamptz NOT NULL,
          verify_status      text NOT NULL DEFAULT 'unverified',
          verified_at        timestamptz,
          verify_detail      jsonb,
          created_at         timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (proof_id, notarized_at),
          CONSTRAINT ck_lineage_proof_leaf_count CHECK (leaf_count > 0),
          CONSTRAINT ck_lineage_proof_leaves CHECK (leaf_hashes IS NOT NULL OR leaf_hashes_uri IS NOT NULL),
          CONSTRAINT ck_lineage_proof_status CHECK
            (verify_status IN ('unverified','pass','fail','expired')),
          CONSTRAINT ck_lineage_proof_verified CHECK
            (verify_status = 'unverified' OR verified_at IS NOT NULL)
        ) PARTITION BY RANGE (notarized_at)
        """
    )
    op.execute("CREATE TABLE mev_lineage_proof_pdefault PARTITION OF mev_lineage_proof DEFAULT")
    op.execute(
        "CREATE INDEX idx_lineage_proof_not_pass ON mev_lineage_proof (dataset_id, verify_status) "
        "WHERE verify_status <> 'pass'"
    )
    op.execute(
        "CREATE INDEX idx_lineage_proof_dataset ON mev_lineage_proof (dataset_id, dataset_version_no)"
    )
    op.execute("CREATE INDEX idx_lineage_proof_root ON mev_lineage_proof (dataset_id, merkle_root)")

    # 分区父表的唯一约束必须含分区键；用触发器保证 (dataset_id, merkle_root) 跨分区唯一。
    op.execute(
        r"""
        CREATE FUNCTION mev_trg_lineage_proof_dedup() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF EXISTS (
            SELECT 1 FROM mev_lineage_proof
             WHERE dataset_id = NEW.dataset_id AND merkle_root = NEW.merkle_root
          ) THEN
            RAISE EXCEPTION 'duplicate lineage proof for dataset % root %',
              NEW.dataset_id, NEW.merkle_root USING ERRCODE = 'unique_violation';
          END IF;
          RETURN NEW;
        END $$;
        """
    )
    op.execute(
        "CREATE TRIGGER trg_lineage_proof_dedup BEFORE INSERT ON mev_lineage_proof "
        "FOR EACH ROW EXECUTE FUNCTION mev_trg_lineage_proof_dedup();"
    )
    op.execute(
        r"""
        CREATE FUNCTION mev_trg_lineage_proof_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE changed text[];
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'mev_lineage_proof is append-only' USING ERRCODE = 'restrict_violation';
          END IF;
          changed := mev_changed_cols(OLD, NEW);
          IF changed <@ ARRAY['verify_status','verified_at','verify_detail','tsa_receipt'] THEN
            RETURN NEW;
          END IF;
          RAISE EXCEPTION 'mev_lineage_proof only allows verify result columns to be updated'
            USING ERRCODE = 'restrict_violation';
        END $$;
        """
    )
    op.execute(
        "CREATE TRIGGER trg_lineage_proof_guard BEFORE UPDATE OR DELETE ON mev_lineage_proof "
        "FOR EACH ROW EXECUTE FUNCTION mev_trg_lineage_proof_guard();"
    )

    # ── 新表：mev_lineage_cross_check（按 occurred_at 月 RANGE 分区） ─────────
    op.execute(
        """
        CREATE TABLE mev_lineage_cross_check (
          check_id              text NOT NULL,
          dataset_id            text NOT NULL REFERENCES mev_dataset (dataset_id),
          record_key            text,
          evidence_kind         text NOT NULL,
          evidence_ref          text NOT NULL,
          compared_field        text,
          observed              jsonb NOT NULL,
          expected              jsonb NOT NULL,
          deviation             numeric(8,4),
          matched               boolean,
          tolerance_profile_ver text,
          mismatch_detail       jsonb,
          rag_hits              jsonb,
          verdict               text NOT NULL,
          evidence_uri          text NOT NULL,
          checked_by            text NOT NULL,
          occurred_at           timestamptz NOT NULL,
          PRIMARY KEY (check_id, occurred_at),
          CONSTRAINT uk_cross_check_dedup UNIQUE NULLS NOT DISTINCT
            (dataset_id, record_key, evidence_kind, compared_field, occurred_at),
          CONSTRAINT ck_cross_check_kind CHECK
            (evidence_kind IN ('exp_record','calc_log','literature')),
          CONSTRAINT ck_cross_check_verdict CHECK
            (verdict IN ('consistent','partial','inconsistent','insufficient')),
          CONSTRAINT ck_cross_check_tolerance CHECK
            (tolerance_profile_ver IS NULL OR tolerance_profile_ver <> 'latest'),
          CONSTRAINT ck_cross_check_matched CHECK
            (tolerance_profile_ver IS NOT NULL OR matched IS NULL)
        ) PARTITION BY RANGE (occurred_at)
        """
    )
    op.execute("CREATE TABLE mev_lineage_cross_check_pdefault PARTITION OF mev_lineage_cross_check DEFAULT")
    op.execute(
        "CREATE INDEX idx_cross_check_dataset ON mev_lineage_cross_check (dataset_id, occurred_at DESC)"
    )
    op.execute(
        r"""
        CREATE FUNCTION mev_trg_lineage_cross_check_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'mev_lineage_cross_check is append-only' USING ERRCODE = 'restrict_violation';
        END $$;
        """
    )
    op.execute(
        "CREATE TRIGGER trg_lineage_cross_check_guard BEFORE UPDATE OR DELETE ON mev_lineage_cross_check "
        "FOR EACH ROW EXECUTE FUNCTION mev_trg_lineage_cross_check_guard();"
    )

    # ── 授权（API 账号可读写新表，但不能改删交叉核验；存证仅验签列受控更新） ──
    op.execute("GRANT SELECT, INSERT, UPDATE ON mev_lineage_proof TO mev_app")
    op.execute("GRANT SELECT, INSERT ON mev_lineage_cross_check TO mev_app")
    op.execute("GRANT SELECT ON mev_lineage_proof, mev_lineage_cross_check TO mev_ingest, mev_auditor")
    op.execute("GRANT ALL ON mev_lineage_proof, mev_lineage_cross_check TO mev_worker")


def _downgrade_pg() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lineage_cross_check_guard ON mev_lineage_cross_check")
    op.execute("DROP FUNCTION IF EXISTS mev_trg_lineage_cross_check_guard()")
    op.execute("DROP TABLE IF EXISTS mev_lineage_cross_check CASCADE")

    op.execute("DROP TRIGGER IF EXISTS trg_lineage_proof_guard ON mev_lineage_proof")
    op.execute("DROP TRIGGER IF EXISTS trg_lineage_proof_dedup ON mev_lineage_proof")
    op.execute("DROP FUNCTION IF EXISTS mev_trg_lineage_proof_guard()")
    op.execute("DROP FUNCTION IF EXISTS mev_trg_lineage_proof_dedup()")
    op.execute("DROP TABLE IF EXISTS mev_lineage_proof CASCADE")

    for name in (
        "ck_report_content_consistency",
        "ck_report_evidence_sufficiency",
        "ck_report_authenticity_gate",
        "ck_report_authenticity",
        "ck_report_integrity",
        "ck_report_file_integrity",
    ):
        _pg_drop_constraint("mev_eval_report", name)
    for col in (
        "llm_report_uri",
        "feature_contribution",
        "clause_refs",
        "applicability",
        "content_consistency",
        "evidence_sufficiency",
        "authenticity_verdict",
        "integrity_verdict",
        "file_integrity",
    ):
        op.execute(f"ALTER TABLE mev_eval_report DROP COLUMN IF EXISTS {col}")

    _pg_drop_constraint("mev_lineage_edge", "ck_edge_event")
    op.execute(
        """
        ALTER TABLE mev_lineage_edge ADD CONSTRAINT ck_edge_event CHECK (event_type IN
          ('collect','parse','transform','annotate','evaluate','authorize','publish'))
        """
    )
    op.execute("ALTER TABLE mev_lineage_edge DROP COLUMN IF EXISTS sub_type")

    for name in ("ck_dsver_change_type", "ck_dsver_hash_algo"):
        _pg_drop_constraint("mev_dataset_version", name)
    for col in ("proof_id", "change_type", "change_summary", "parent_version_no", "hash_algo"):
        op.execute(f"ALTER TABLE mev_dataset_version DROP COLUMN IF EXISTS {col}")

    _pg_drop_constraint("mev_dataset", "ck_dataset_hash_algo")
    op.execute("ALTER TABLE mev_dataset DROP COLUMN IF EXISTS hash_algo")


# ─────────────────────────────────────────────────────────────────────────────
# SQLite（本地/测试）
# ─────────────────────────────────────────────────────────────────────────────


def _upgrade_sqlite() -> None:
    with op.batch_alter_table("mev_dataset") as batch:
        batch.add_column(sa.Column("hash_algo", sa.Text))
        batch.create_check_constraint(
            "ck_dataset_hash_algo", "hash_algo IS NULL OR hash_algo IN ('sha256','sha3_256','sm3')"
        )
    with op.batch_alter_table("mev_dataset_version") as batch:
        batch.add_column(sa.Column("hash_algo", sa.Text))
        batch.add_column(sa.Column("parent_version_no", sa.Integer))
        batch.add_column(sa.Column("change_summary", sa.Text))
        batch.add_column(sa.Column("change_type", sa.Text))
        batch.add_column(sa.Column("proof_id", sa.Text))
        batch.create_check_constraint(
            "ck_dsver_hash_algo", "hash_algo IS NULL OR hash_algo IN ('sha256','sha3_256','sm3')"
        )
        batch.create_check_constraint(
            "ck_dsver_change_type",
            "change_type IS NULL OR change_type IN ('append','correct','reprocess','retract')",
        )
    with op.batch_alter_table("mev_lineage_edge") as batch:
        batch.add_column(sa.Column("sub_type", sa.Text))
        batch.drop_constraint("ck_edge_event", type_="check")
        batch.create_check_constraint(
            "ck_edge_event",
            "event_type IN ('collect','parse','transform','annotate','evaluate','authorize','publish',"
            "'extract','clean','crop','denoise')",
        )
    with op.batch_alter_table("mev_eval_report") as batch:
        for col in (
            "file_integrity",
            "integrity_verdict",
            "authenticity_verdict",
            "evidence_sufficiency",
            "content_consistency",
        ):
            batch.add_column(sa.Column(col, sa.Text))
        for col in ("applicability", "clause_refs", "feature_contribution"):
            batch.add_column(sa.Column(col, sa.JSON))
        batch.add_column(sa.Column("llm_report_uri", sa.Text))
        batch.create_check_constraint(
            "ck_report_file_integrity", "file_integrity IS NULL OR file_integrity IN ('pass','fail','na')"
        )
        batch.create_check_constraint(
            "ck_report_integrity", "integrity_verdict IS NULL OR integrity_verdict IN ('pass','fail','na')"
        )
        batch.create_check_constraint(
            "ck_report_authenticity",
            "authenticity_verdict IS NULL OR authenticity_verdict IN ('pass','fail','na')",
        )
        batch.create_check_constraint(
            "ck_report_authenticity_gate",
            "integrity_verdict IS NULL OR integrity_verdict = 'pass' OR authenticity_verdict IS NULL "
            "OR authenticity_verdict = 'na'",
        )
        batch.create_check_constraint(
            "ck_report_evidence_sufficiency",
            "evidence_sufficiency IS NULL OR evidence_sufficiency IN ('full','partial','lacking','na')",
        )
        batch.create_check_constraint(
            "ck_report_content_consistency",
            "content_consistency IS NULL OR content_consistency IN ('consistent','partial','inconsistent','na')",
        )

    op.create_table(
        "mev_lineage_proof",
        sa.Column("proof_id", sa.Text, nullable=False),
        sa.Column("dataset_id", sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False),
        sa.Column("dataset_version_no", sa.Integer),
        sa.Column("merkle_root", sa.Text, nullable=False),
        sa.Column("leaf_count", sa.Integer, nullable=False),
        sa.Column("leaf_hashes", sa.JSON),
        sa.Column("leaf_hashes_uri", sa.Text),
        sa.Column("proof_path", sa.JSON, nullable=False),
        sa.Column("signature", sa.Text, nullable=False),
        sa.Column("signer_id", sa.Text, nullable=False),
        sa.Column("tsa_receipt", sa.JSON),
        sa.Column("notarized_by", sa.Text, nullable=False),
        sa.Column("notarized_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verify_status", sa.Text, nullable=False, server_default="unverified"),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("verify_detail", sa.JSON),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("proof_id", "notarized_at", name="pk_lineage_proof"),
        sa.UniqueConstraint("dataset_id", "merkle_root", name="uk_lineage_proof_root"),
        sa.CheckConstraint("leaf_count > 0", name="ck_lineage_proof_leaf_count"),
        sa.CheckConstraint(
            "leaf_hashes IS NOT NULL OR leaf_hashes_uri IS NOT NULL", name="ck_lineage_proof_leaves"
        ),
        sa.CheckConstraint(
            "verify_status IN ('unverified','pass','fail','expired')", name="ck_lineage_proof_status"
        ),
        sa.CheckConstraint(
            "verify_status = 'unverified' OR verified_at IS NOT NULL", name="ck_lineage_proof_verified"
        ),
    )
    op.create_index(
        "idx_lineage_proof_not_pass",
        "mev_lineage_proof",
        ["dataset_id", "verify_status"],
        sqlite_where=sa.text("verify_status <> 'pass'"),
    )
    op.create_index("idx_lineage_proof_dataset", "mev_lineage_proof", ["dataset_id", "dataset_version_no"])

    op.create_table(
        "mev_lineage_cross_check",
        sa.Column("check_id", sa.Text, nullable=False),
        sa.Column("dataset_id", sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False),
        sa.Column("record_key", sa.Text),
        sa.Column("evidence_kind", sa.Text, nullable=False),
        sa.Column("evidence_ref", sa.Text, nullable=False),
        sa.Column("compared_field", sa.Text),
        sa.Column("observed", sa.JSON, nullable=False),
        sa.Column("expected", sa.JSON, nullable=False),
        sa.Column("deviation", sa.Numeric(8, 4)),
        sa.Column("matched", sa.Boolean),
        sa.Column("tolerance_profile_ver", sa.Text),
        sa.Column("mismatch_detail", sa.JSON),
        sa.Column("rag_hits", sa.JSON),
        sa.Column("verdict", sa.Text, nullable=False),
        sa.Column("evidence_uri", sa.Text, nullable=False),
        sa.Column("checked_by", sa.Text, nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("check_id", "occurred_at", name="pk_lineage_cross_check"),
        sa.UniqueConstraint(
            "dataset_id",
            "record_key",
            "evidence_kind",
            "compared_field",
            "occurred_at",
            name="uk_cross_check_dedup",
        ),
        sa.CheckConstraint("evidence_kind IN ('exp_record','calc_log','literature')", name="ck_cross_check_kind"),
        sa.CheckConstraint(
            "verdict IN ('consistent','partial','inconsistent','insufficient')", name="ck_cross_check_verdict"
        ),
        sa.CheckConstraint(
            "tolerance_profile_ver IS NULL OR tolerance_profile_ver <> 'latest'", name="ck_cross_check_tolerance"
        ),
        sa.CheckConstraint(
            "tolerance_profile_ver IS NOT NULL OR matched IS NULL", name="ck_cross_check_matched"
        ),
    )
    op.create_index("idx_cross_check_dataset", "mev_lineage_cross_check", ["dataset_id", "occurred_at"])


def _downgrade_sqlite() -> None:
    op.drop_table("mev_lineage_cross_check")
    op.drop_table("mev_lineage_proof")
    with op.batch_alter_table("mev_eval_report") as batch:
        for name in (
            "ck_report_content_consistency",
            "ck_report_evidence_sufficiency",
            "ck_report_authenticity_gate",
            "ck_report_authenticity",
            "ck_report_integrity",
            "ck_report_file_integrity",
        ):
            batch.drop_constraint(name, type_="check")
        for col in (
            "llm_report_uri",
            "feature_contribution",
            "clause_refs",
            "applicability",
            "content_consistency",
            "evidence_sufficiency",
            "authenticity_verdict",
            "integrity_verdict",
            "file_integrity",
        ):
            batch.drop_column(col)
    with op.batch_alter_table("mev_lineage_edge") as batch:
        batch.drop_constraint("ck_edge_event", type_="check")
        batch.create_check_constraint(
            "ck_edge_event",
            "event_type IN ('collect','parse','transform','annotate','evaluate','authorize','publish')",
        )
        batch.drop_column("sub_type")
    with op.batch_alter_table("mev_dataset_version") as batch:
        for name in ("ck_dsver_change_type", "ck_dsver_hash_algo"):
            batch.drop_constraint(name, type_="check")
        for col in ("proof_id", "change_type", "change_summary", "parent_version_no", "hash_algo"):
            batch.drop_column(col)
    with op.batch_alter_table("mev_dataset") as batch:
        batch.drop_constraint("ck_dataset_hash_algo", type_="check")
        batch.drop_column("hash_algo")
