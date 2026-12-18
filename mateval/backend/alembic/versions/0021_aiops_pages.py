"""P-07/P-08/P-10/P-12/P-13/P-14 交付页数据表。

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mev_gen_corpus_sample",
        sa.Column("sample_id", sa.Text, primary_key=True),
        sa.Column("corpus_id", sa.Text, nullable=False, server_default="corpus-default"),
        sa.Column("modality", sa.Text, nullable=False),
        sa.Column("category", sa.Text, nullable=False),
        sa.Column("attribute", sa.Text),
        sa.Column("source", sa.Text),
        sa.Column("batch", sa.Text),
        sa.Column("license", sa.Text, nullable=False, server_default="open"),
        sa.Column("fingerprint", sa.Text),
        sa.Column("group_key", sa.Text),
        sa.Column("in_training", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        sa.Column("meta", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("modality IN ('image','tabular','text')", name="ck_corpus_modality"),
        sa.CheckConstraint(
            "category IN ('real','ai_generated','partially_synthetic','processed')", name="ck_corpus_category"
        ),
        sa.CheckConstraint("license IN ('open','internal_only','restricted')", name="ck_corpus_license"),
        sa.CheckConstraint("status IN ('active','blocked','merged')", name="ck_corpus_status"),
    )
    op.create_index("idx_corpus_id", "mev_gen_corpus_sample", ["corpus_id", "created_at"])
    op.create_index("idx_corpus_license", "mev_gen_corpus_sample", ["corpus_id", "license"])
    op.create_index("idx_corpus_fingerprint", "mev_gen_corpus_sample", ["corpus_id", "fingerprint"])

    op.create_table(
        "mev_gen_split",
        sa.Column("split_id", sa.Text, primary_key=True),
        sa.Column("corpus_id", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("parent_split_id", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("group_keys", sa.JSON, nullable=False),
        sa.Column("ratios", sa.JSON, nullable=False),
        sa.Column("seed", sa.Text),
        sa.Column("min_per_stratum", sa.Integer, nullable=False, server_default=sa.text("30")),
        sa.Column("sample_count", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("excluded_restricted", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("merged_duplicates", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("check_result", sa.JSON, nullable=False),
        sa.Column("proof_no", sa.Text),
        sa.Column("frozen_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Uuid),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("corpus_id", "version", name="uk_split_corpus_version"),
        sa.CheckConstraint("status IN ('draft','checked','frozen','rejected')", name="ck_split_status"),
        sa.CheckConstraint("version >= 1", name="ck_split_version"),
    )
    op.create_index("idx_split_corpus", "mev_gen_split", ["corpus_id", "created_at"])

    op.create_table(
        "mev_gen_split_group",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer, "sqlite"),
            primary_key=True,
            autoincrement=True,
        ),
        sa.Column("split_id", sa.Text, sa.ForeignKey("mev_gen_split.split_id"), nullable=False),
        sa.Column("group_key", sa.Text, nullable=False),
        sa.Column("split_type", sa.Text, nullable=False),
        sa.Column("sample_count", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("sample_ids", sa.JSON, nullable=False),
        sa.UniqueConstraint("split_id", "group_key", "split_type", name="uk_split_group_type"),
        sa.CheckConstraint("split_type IN ('train','calib','test')", name="ck_split_group_type"),
    )
    op.create_index("idx_split_group", "mev_gen_split_group", ["split_id", "group_key"])

    op.create_table(
        "mev_gen_anomaly_region",
        sa.Column("region_id", sa.Text, primary_key=True),
        sa.Column("assay_id", sa.Text),
        sa.Column("sample_key", sa.Text, nullable=False),
        sa.Column("region_type", sa.Text, nullable=False),
        sa.Column("score", sa.Numeric(6, 4), nullable=False),
        sa.Column("area_ratio", sa.Numeric(6, 4)),
        sa.Column("x", sa.Integer),
        sa.Column("y", sa.Integer),
        sa.Column("w", sa.Integer),
        sa.Column("h", sa.Integer),
        sa.Column("description", sa.Text),
        sa.Column("confidence_level", sa.Text),
        sa.Column("mask_uri", sa.Text),
        sa.Column("coords", sa.JSON),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("region_type IN ('patch','bbox','mask')", name="ck_anomaly_region_type"),
        sa.CheckConstraint("score BETWEEN 0 AND 1", name="ck_anomaly_score"),
        sa.CheckConstraint(
            "confidence_level IS NULL OR confidence_level IN ('high','medium','low')", name="ck_anomaly_conf"
        ),
    )
    op.create_index("idx_anomaly_sample", "mev_gen_anomaly_region", ["sample_key", "created_at"])
    op.create_index("idx_anomaly_assay", "mev_gen_anomaly_region", ["assay_id", "sample_key"])

    op.create_table(
        "mev_gen_consistency_check",
        sa.Column("check_id", sa.Text, primary_key=True),
        sa.Column("dataset_id", sa.Text),
        sa.Column("generation_ref", sa.Text),
        sa.Column("declaration", sa.JSON, nullable=False),
        sa.Column("run_log", sa.JSON, nullable=False),
        sa.Column("evidence", sa.JSON, nullable=False),
        sa.Column("items", sa.JSON, nullable=False),
        sa.Column("verdict", sa.Text, nullable=False, server_default="insufficient"),
        sa.Column("note", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("checked_by", sa.Uuid),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "verdict IN ('consistent','partial','inconsistent','insufficient')", name="ck_consistency_verdict"
        ),
        sa.CheckConstraint("status IN ('draft','confirmed')", name="ck_consistency_status"),
    )
    op.create_index("idx_consistency_dataset", "mev_gen_consistency_check", ["dataset_id", "created_at"])

    op.create_table(
        "mev_training_job",
        sa.Column("job_id", sa.Text, primary_key=True),
        sa.Column("job_type", sa.Text, nullable=False, server_default="train"),
        sa.Column("model_ref", sa.Text, nullable=False),
        sa.Column("dataset_id", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default="queued"),
        sa.Column("progress", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("gpu_count", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("duration_minutes", sa.Integer),
        sa.Column("artifact_uri", sa.Text),
        sa.Column("artifact_fingerprint", sa.Text),
        sa.Column("metrics", sa.JSON, nullable=False),
        sa.Column("failure_reason", sa.Text),
        sa.Column("retry_count", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Uuid),
        sa.CheckConstraint("job_type IN ('train','inference')", name="ck_training_job_type"),
        sa.CheckConstraint(
            "status IN ('queued','running','failed','completed','cancelled')", name="ck_training_job_status"
        ),
        sa.CheckConstraint("progress BETWEEN 0 AND 100", name="ck_training_job_progress"),
    )
    op.create_index("idx_training_job_status", "mev_training_job", ["status", "submitted_at"])

    op.create_table(
        "mev_gen_robustness_report",
        sa.Column("report_id", sa.Text, primary_key=True),
        sa.Column("model_ref", sa.Text, nullable=False),
        sa.Column("test_split_id", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("baseline_auc", sa.Numeric(6, 4)),
        sa.Column("worst_auc", sa.Numeric(6, 4)),
        sa.Column("max_degradation", sa.Numeric(6, 4)),
        sa.Column("coverage", sa.JSON, nullable=False),
        sa.Column("rows", sa.JSON, nullable=False),
        sa.Column("conclusion", sa.Text),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("confirmed_by", sa.Uuid),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('draft','confirmed','coverage_incomplete')", name="ck_robustness_status"),
    )
    op.create_index("idx_robustness_model", "mev_gen_robustness_report", ["model_ref", "generated_at"])


def downgrade() -> None:
    op.drop_table("mev_gen_robustness_report")
    op.drop_table("mev_training_job")
    op.drop_table("mev_gen_consistency_check")
    op.drop_table("mev_gen_anomaly_region")
    op.drop_table("mev_gen_split_group")
    op.drop_table("mev_gen_split")
    op.drop_table("mev_gen_corpus_sample")
