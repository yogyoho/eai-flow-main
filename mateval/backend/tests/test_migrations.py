"""迁移脚本的静态校验：head 版本、PG 方言 DDL 生成与升降级成对出现。

SQLite 测试库由 ``MATEVAL_AUTO_CREATE_SCHEMA`` 建表，不跑基线迁移（0001 为
PG 专用 DDL），因此这里用 Alembic 离线模式生成 PostgreSQL SQL，锁住 0010
的分区、触发器、约束与降级语句，避免只改 ORM 而漏迁移。
"""

from __future__ import annotations

import io
from contextlib import redirect_stdout
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from alembic import command

_BACKEND_DIR = Path(__file__).resolve().parent.parent


def _config() -> Config:
    cfg = Config(str(_BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_DIR / "alembic"))
    cfg.attributes["sqlalchemy_url"] = "postgresql://mateval:mateval@localhost:5432/mateval"
    return cfg


def _offline_sql(action: str) -> str:
    cfg = _config()
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        if action == "upgrade":
            command.upgrade(cfg, "head", sql=True)
        else:
            command.downgrade(cfg, "0026:0009", sql=True)
    return buffer.getvalue()


def test_head_revision_is_0026():
    script = ScriptDirectory.from_config(_config())
    assert script.get_current_head() == "0026"


def test_pg_upgrade_sql_contains_lineage_p0_ddl():
    sql = _offline_sql("upgrade")
    expected = (
        "ALTER TABLE mev_lineage_edge ADD COLUMN IF NOT EXISTS sub_type text",
        "'extract','clean','crop','denoise'",
        "ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS integrity_verdict text",
        "ck_report_authenticity_gate",
        "CREATE TABLE mev_lineage_proof",
        "PARTITION BY RANGE (notarized_at)",
        "mev_lineage_proof_pdefault",
        "mev_trg_lineage_proof_dedup",
        "mev_trg_lineage_proof_guard",
        "CREATE TABLE mev_lineage_cross_check",
        "PARTITION BY RANGE (occurred_at)",
        "mev_lineage_cross_check_pdefault",
        "uk_cross_check_dedup UNIQUE NULLS NOT DISTINCT",
        "GRANT SELECT, INSERT, UPDATE ON mev_lineage_proof TO mev_app",
        "CREATE TABLE mev_record_result",
        "uk_record_result UNIQUE",
        "trg_record_result_guard",
        "GRANT SELECT, INSERT ON mev_record_result TO mev_app",
        "ALTER TABLE mev_repro_snapshot ADD COLUMN IF NOT EXISTS template_ref text",
        "CREATE TABLE mev_clause_registry",
        "ck_clause_verified",
        "CREATE TABLE mev_clause_indicator_map",
        "uk_clause_indicator UNIQUE",
        "GRANT SELECT, INSERT, UPDATE ON mev_clause_registry TO mev_app",
        "CREATE TABLE mev_sampling_plan",
        "ck_sampling_counts",
        "ALTER TABLE mev_eval_task ADD COLUMN IF NOT EXISTS sampling_plan_id text",
        "GRANT SELECT, INSERT, UPDATE ON mev_sampling_plan TO mev_app",
        "CREATE TABLE mev_plugin",
        "ck_plugin_publish",
        "CREATE TABLE mev_plugin_regression",
        "fk_plugin_regression",
        "GRANT SELECT, INSERT, UPDATE ON mev_plugin TO mev_app",
        "CREATE TABLE mev_value_benchmark_run",
        "CREATE TABLE mev_value_contribution",
        "trg_contribution_guard",
        "CREATE TABLE mev_value_rerun_stat",
        "uk_rerun_assess_run UNIQUE",
        "CREATE TABLE mev_model_registry",
        "uk_model_digest UNIQUE",
        "ck_model_primary",
        "CREATE TABLE mev_model_eval",
        "CREATE TABLE mev_report_feature_attr",
        "trg_feature_attr_guard",
        "CREATE TABLE mev_report_llm_section",
        "trg_llm_section_guard",
        "CREATE TABLE mev_metric_target",
        "ck_metric_target_direction",
        "CREATE TABLE mev_metric_daily",
        "idx_metric_daily_key_date",
        "ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS doc_score numeric(6,4)",
        "CHECK (dim_l1 IN ('TRU','GEN','REL','REP','AIU','DOC'))",
        "ALTER TABLE mev_node_registry ADD COLUMN IF NOT EXISTS tenant_id text",
        "ALTER TABLE mev_node_registry ADD COLUMN IF NOT EXISTS isolation_rules jsonb",
        "CREATE TABLE mev_gen_corpus_sample",
        "CREATE TABLE mev_gen_split",
        "CREATE TABLE mev_gen_split_group",
        "CREATE TABLE mev_gen_anomaly_region",
        "CREATE TABLE mev_gen_consistency_check",
        "CREATE TABLE mev_training_job",
        "CREATE TABLE mev_gen_robustness_report",
        "ALTER TABLE mev_dataset ADD COLUMN source_subject",
        "ALTER TABLE mev_eval_report ADD COLUMN key_downgrade",
        "ALTER TABLE mev_gen_assay ADD COLUMN split_id",
        "ALTER TABLE mev_value_assessment ADD COLUMN benchmark_id",
        "ALTER TABLE mev_indicator_card ADD COLUMN is_key",
        "CREATE TABLE mev_sampling_run",
        "ck_operator_dim",
        "ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS sampling_plan_id text",
        "ALTER TABLE mev_eval_report ADD COLUMN IF NOT EXISTS sampling_coverage jsonb",
        "ALTER TABLE mev_repro_task ADD COLUMN IF NOT EXISTS actual_image_ref text",
        "ALTER TABLE mev_repro_task ADD COLUMN IF NOT EXISTS actual_env_fingerprint text",
    )
    for fragment in expected:
        assert fragment in sql, fragment


def test_pg_downgrade_sql_drops_new_objects():
    sql = _offline_sql("downgrade")
    expected = (
        "DROP TABLE IF EXISTS mev_lineage_cross_check CASCADE",
        "DROP TABLE IF EXISTS mev_lineage_proof CASCADE",
        "ALTER TABLE mev_lineage_edge DROP COLUMN IF EXISTS sub_type",
        "ALTER TABLE mev_eval_report DROP COLUMN IF EXISTS integrity_verdict",
        "ALTER TABLE mev_dataset_version DROP COLUMN IF EXISTS change_summary",
        "DROP TABLE mev_record_result",
        "ALTER TABLE mev_repro_snapshot DROP COLUMN IF EXISTS template_ref",
        "DROP TABLE mev_clause_indicator_map",
        "DROP TABLE mev_clause_registry",
        "DROP TABLE mev_sampling_plan",
        "DROP TABLE mev_plugin_regression",
        "DROP TABLE mev_plugin",
        "DROP TABLE mev_value_rerun_stat",
        "DROP TABLE mev_gen_robustness_report",
        "DROP TABLE mev_training_job",
        "DROP TABLE mev_gen_consistency_check",
        "DROP TABLE mev_gen_anomaly_region",
        "DROP TABLE mev_gen_split_group",
        "DROP TABLE mev_gen_split",
        "DROP TABLE mev_gen_corpus_sample",
        "ALTER TABLE mev_dataset DROP COLUMN source_subject",
        "ALTER TABLE mev_eval_report DROP COLUMN key_downgrade",
        "ALTER TABLE mev_gen_assay DROP COLUMN split_id",
        "ALTER TABLE mev_value_assessment DROP COLUMN benchmark_id",
        "ALTER TABLE mev_indicator_card DROP COLUMN is_key",
        "DROP TABLE mev_sampling_run",
        "ck_operator_dim",
        "ALTER TABLE mev_eval_report DROP COLUMN sampling_plan_id",
        "ALTER TABLE mev_eval_report DROP COLUMN sampling_coverage",
        "ALTER TABLE mev_repro_task DROP COLUMN actual_image_ref",
        "ALTER TABLE mev_repro_task DROP COLUMN actual_env_fingerprint",
        "DROP TABLE mev_value_contribution",
        "DROP TABLE mev_value_benchmark_run",
        "DROP TABLE mev_report_llm_section",
        "DROP TABLE mev_report_feature_attr",
        "DROP TABLE mev_model_eval",
        "DROP TABLE mev_model_registry",
        "DROP TABLE mev_metric_daily",
        "DROP TABLE mev_metric_target",
        "ALTER TABLE mev_eval_report DROP COLUMN doc_score",
        "CHECK (dim_l1 IN ('TRU','GEN','REL','REP','AIU'))",
        "ALTER TABLE mev_node_registry DROP COLUMN access_reviewed_by",
        "ALTER TABLE mev_node_registry DROP COLUMN tenant_id",
        "ALTER TABLE mev_eval_task DROP COLUMN sampling_plan_version",
    )
    for fragment in expected:
        assert fragment in sql, fragment
