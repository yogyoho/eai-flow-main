"""评价域模型（DDL 文档 §5.1 eval）。

覆盖表：mev_eval_task、mev_eval_task_stage、mev_indicator_result、mev_eval_report、mev_review_task。

模型层不表达（仅在迁移 0001）：mev_indicator_result 的 HASH×16 分区、序列
mev_indicator_result_seq、trg_result_immutable 触发器、trg_report_guard 受控更新触发器、
trg_task_profile_types 配置类型校验触发器。
"""

import sqlalchemy as sa

from app.db.base import Base


def _default_scope() -> list[str]:
    """scope 列的默认维度集（对应迁移中的 '["TRU",...]'::jsonb 默认值）。"""
    return ["TRU", "GEN", "REL", "REP", "AIU"]


class MevEvalTask(Base):
    """评价任务：发起时锁定数据集指纹与配置四元组（§5.1）。"""

    __tablename__ = "mev_eval_task"

    task_id = sa.Column(sa.Text, primary_key=True)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    dataset_fingerprint = sa.Column(sa.Text, nullable=False)  # 格式校验（正则）在迁移
    scope = sa.Column(sa.JSON, nullable=False, default=_default_scope)  # 原 text[]；子集校验在迁移
    targeted_indicators = sa.Column(sa.JSON)  # 定向复评时指定指标（原 text[]）
    carried_from_task_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_task.task_id"))
    trigger_type = sa.Column(sa.Text, nullable=False)
    weight_profile_id = sa.Column(sa.Text, nullable=False)
    weight_profile_version = sa.Column(sa.Text, nullable=False)
    dict_ver = sa.Column(sa.Text, sa.ForeignKey("mev_dict_release.dict_ver"), nullable=False)
    sampling_plan_id = sa.Column(sa.Text)  # P-20：任务锁定的抽样方案；历史任务 NULL
    sampling_plan_version = sa.Column(sa.Text)
    priority = sa.Column(sa.Text, nullable=False, server_default="normal")
    status = sa.Column(sa.Text, nullable=False, server_default="pending")
    stage = sa.Column(sa.Text)
    progress = sa.Column(sa.Numeric(5, 2), nullable=False, server_default=sa.text("0"))
    gate_hits = sa.Column(sa.JSON, nullable=False, default=list)
    temporal_workflow_id = sa.Column(sa.Text)
    temporal_run_id = sa.Column(sa.Text)
    callback_url = sa.Column(sa.Text)
    idempotency_key = sa.Column(sa.Text)
    requested_by = sa.Column(sa.Uuid)
    requested_by_node_id = sa.Column(sa.Text)
    error_code = sa.Column(sa.Text)
    error_message = sa.Column(sa.Text)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    started_at = sa.Column(sa.DateTime(timezone=True))
    finished_at = sa.Column(sa.DateTime(timezone=True))

    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["weight_profile_id", "weight_profile_version"],
            ["mev_config_profile.profile_id", "mev_config_profile.version"],
            name="fk_task_weight_profile",
        ),
        sa.CheckConstraint(
            "trigger_type IN ('manual','ingest','periodic','appeal','repro','recompute')", name="ck_task_trigger"
        ),
        sa.CheckConstraint("priority IN ('low','normal','high')", name="ck_task_priority"),
        sa.CheckConstraint(
            "status IN ('pending','running','waiting_review','suspended','succeeded','failed','cancelled','timeout')",
            name="ck_task_status",
        ),
        sa.Index("idx_task_dataset", "dataset_id", sa.text("created_at DESC")),
        sa.Index("idx_task_status", "status", "priority", "created_at"),
        sa.Index(
            "uk_task_idem",
            "idempotency_key",
            unique=True,
            sqlite_where=sa.text("idempotency_key IS NOT NULL"),
            postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        ),
        # 同一数据集同时至多一个进行中的任务
        sa.Index(
            "uk_task_active",
            "dataset_id",
            unique=True,
            sqlite_where=sa.text("status IN ('pending','running','waiting_review','suspended')"),
            postgresql_where=sa.text("status IN ('pending','running','waiting_review','suspended')"),
        ),
    )


class MevEvalTaskStage(Base):
    """评价任务阶段流转记录（§5.1）。"""

    __tablename__ = "mev_eval_task_stage"

    task_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_task.task_id"), nullable=False)
    stage = sa.Column(sa.Text, nullable=False)
    status = sa.Column(sa.Text, nullable=False)
    started_at = sa.Column(sa.DateTime(timezone=True))
    finished_at = sa.Column(sa.DateTime(timezone=True))
    error_code = sa.Column(sa.Text)
    detail = sa.Column(sa.JSON, nullable=False, default=dict)

    __table_args__ = (
        sa.PrimaryKeyConstraint("task_id", "stage", name="pk_eval_task_stage"),
        sa.CheckConstraint("status IN ('pending','running','succeeded','failed','skipped')", name="ck_stage_status"),
    )


class MevIndicatorResult(Base):
    """指标结果：追加不可变（§5.1）。

    HASH×16 分区（dataset_id）、序列 mev_indicator_result_seq 与 append-only 触发器仅在迁移；
    模型层 result_id 为普通 BIGINT（取值由迁移中的序列默认值提供）。
    """

    __tablename__ = "mev_indicator_result"

    # 序列默认值在迁移（DEFAULT nextval）；SQLite 测试需显式提供主键值
    result_id = sa.Column(sa.BigInteger, nullable=False)
    task_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_task.task_id"), nullable=False)
    dataset_id = sa.Column(sa.Text, nullable=False)  # 冗余，分区键；无外键（与自引用复合键配套）
    indicator_id = sa.Column(sa.Text, nullable=False)
    indicator_version = sa.Column(sa.Text, nullable=False)
    operator_id = sa.Column(sa.Text, nullable=False)
    operator_version = sa.Column(sa.Text, nullable=False)
    score = sa.Column(sa.Numeric(6, 4))  # N/A 为 NULL
    verdict = sa.Column(sa.Text, nullable=False)
    na_flag = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    na_reason = sa.Column(sa.Text)
    raw_value = sa.Column(sa.JSON, nullable=False, default=dict)
    inputs = sa.Column(sa.JSON, nullable=False, default=dict)
    input_fingerprint = sa.Column(sa.Text)
    rule_hits = sa.Column(sa.JSON, nullable=False, default=list)  # 原 text[]
    evidence_uri = sa.Column(sa.Text, nullable=False)
    evidence_fingerprint = sa.Column(sa.Text)
    chain_complete = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    carried_from_result_id = sa.Column(sa.BigInteger)
    audit_required = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    duration_ms = sa.Column(sa.Integer)
    computed_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.PrimaryKeyConstraint("result_id", "dataset_id", name="pk_indicator_result"),
        sa.UniqueConstraint("task_id", "indicator_id", "indicator_version", "dataset_id", name="uk_result_task_ind"),
        sa.ForeignKeyConstraint(
            ["indicator_id", "indicator_version"],
            ["mev_indicator_card.indicator_id", "mev_indicator_card.version"],
            name="fk_result_indicator_card",
        ),
        sa.ForeignKeyConstraint(
            ["operator_id", "operator_version"],
            ["mev_operator.operator_id", "mev_operator.version"],
            name="fk_result_operator",
        ),
        sa.ForeignKeyConstraint(
            ["carried_from_result_id", "dataset_id"],
            ["mev_indicator_result.result_id", "mev_indicator_result.dataset_id"],
            name="fk_result_carried_from",
        ),
        sa.CheckConstraint("verdict IN ('excellent','good','pass','fail','not_evaluable')", name="ck_result_verdict"),
        sa.CheckConstraint("score IS NULL OR score BETWEEN 0 AND 1", name="ck_result_score"),
        # score=NULL、na_flag=true、verdict=not_evaluable 三者必须同时成立
        sa.CheckConstraint(
            "(na_flag AND score IS NULL AND verdict = 'not_evaluable') "
            "OR (NOT na_flag AND score IS NOT NULL AND verdict <> 'not_evaluable')",
            name="ck_result_na",
        ),
        # 证据链强约束：非 N/A 结果五元组缺一即写入失败
        sa.CheckConstraint(
            "na_flag OR (chain_complete AND input_fingerprint IS NOT NULL AND operator_version IS NOT NULL)",
            name="ck_result_chain",
        ),
        sa.Index("idx_result_ind", "indicator_id", sa.text("computed_at DESC")),
        sa.Index(
            "idx_result_na",
            "indicator_id",
            sqlite_where=sa.text("na_flag"),
            postgresql_where=sa.text("na_flag"),
        ),
    )


class MevEvalReport(Base):
    """评价报告：不可变 + 替代链；受控更新触发器仅在迁移（§5.1）。"""

    __tablename__ = "mev_eval_report"

    report_id = sa.Column(sa.Text, primary_key=True)
    task_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_task.task_id"), nullable=False)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    dataset_fingerprint = sa.Column(sa.Text, nullable=False)
    dict_ver = sa.Column(sa.Text, sa.ForeignKey("mev_dict_release.dict_ver"), nullable=False)
    weight_profile_id = sa.Column(sa.Text, nullable=False)
    weight_profile_version = sa.Column(sa.Text, nullable=False)
    operator_set_hash = sa.Column(sa.Text, nullable=False)  # 锁定四元组之一
    total_score = sa.Column(sa.Numeric(6, 4), nullable=False)
    confidence = sa.Column(sa.Numeric(4, 3), nullable=False)
    coverage = sa.Column(sa.Numeric(4, 3), nullable=False)  # 权重覆盖率
    grade = sa.Column(sa.Text, nullable=False)
    limited = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    key_downgrade = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    doc_score = sa.Column(sa.Numeric(6, 4))  # P-18：DOC 报告级门槛维度；NULL=不可判定
    sampling_plan_id = sa.Column(sa.Text)  # P-20：任务锁定并执行的抽样方案；历史报告/NULL
    sampling_plan_version = sa.Column(sa.Text)
    sampling_run_id = sa.Column(sa.Text)
    sample_size = sa.Column(sa.Integer)
    sampling_coverage = sa.Column(sa.JSON)  # {snapshot_id, strata_summary, key_item_results}
    dim_scores = sa.Column(sa.JSON, nullable=False)
    gate_hits = sa.Column(sa.JSON, nullable=False, default=list)
    blocked = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    evidence_complete = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    improvement_plan = sa.Column(sa.JSON, nullable=False, default=list)
    explanation = sa.Column(sa.JSON)  # Agent 生成的解释与引用（仅文本）
    explanation_confirmed_by = sa.Column(sa.Uuid)
    review_override_note = sa.Column(sa.Text)  # 人工改分理由；改分必填
    evidence_bundle_uri = sa.Column(sa.Text)
    report_file_uri = sa.Column(sa.Text)
    report_hash = sa.Column(sa.Text)
    status = sa.Column(sa.Text, nullable=False, server_default="draft")
    signed_by = sa.Column(sa.Uuid)
    signed_by_name = sa.Column(sa.Text)
    published_at = sa.Column(sa.DateTime(timezone=True))
    superseded_by = sa.Column(sa.Text, sa.ForeignKey("mev_eval_report.report_id"))
    proof_seq = sa.Column(sa.BigInteger)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    # PATCH P0：双层判定与标准条款/特征贡献（历史报告留空）
    file_integrity = sa.Column(sa.Text)
    integrity_verdict = sa.Column(sa.Text)
    authenticity_verdict = sa.Column(sa.Text)
    evidence_sufficiency = sa.Column(sa.Text)
    content_consistency = sa.Column(sa.Text)
    applicability = sa.Column(sa.JSON)
    clause_refs = sa.Column(sa.JSON)
    feature_contribution = sa.Column(sa.JSON)
    llm_report_uri = sa.Column(sa.Text)

    __table_args__ = (
        sa.UniqueConstraint("task_id", name="uk_report_task"),
        sa.UniqueConstraint("superseded_by", name="uk_report_superseded"),
        sa.ForeignKeyConstraint(
            ["weight_profile_id", "weight_profile_version"],
            ["mev_config_profile.profile_id", "mev_config_profile.version"],
            name="fk_report_weight_profile",
        ),
        sa.CheckConstraint("grade IN ('A','B','C','D')", name="ck_report_grade"),
        sa.CheckConstraint("total_score BETWEEN 0 AND 1", name="ck_report_total_score"),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name="ck_report_confidence"),
        sa.CheckConstraint(
            "status IN ('draft','in_review','rejected','publishable','published','superseded')",
            name="ck_report_status",
        ),
        sa.CheckConstraint(
            "status <> 'published' OR (signed_by IS NOT NULL AND published_at IS NOT NULL AND evidence_complete)",
            name="ck_report_publish",
        ),
        sa.CheckConstraint("status <> 'superseded' OR superseded_by IS NOT NULL", name="ck_report_superseded"),
        sa.CheckConstraint("superseded_by IS NULL OR superseded_by <> report_id", name="ck_report_no_self"),
        sa.CheckConstraint(
            "file_integrity IS NULL OR file_integrity IN ('pass','fail','na')",
            name="ck_report_file_integrity",
        ),
        sa.CheckConstraint(
            "integrity_verdict IS NULL OR integrity_verdict IN ('pass','fail','na')",
            name="ck_report_integrity",
        ),
        sa.CheckConstraint(
            "authenticity_verdict IS NULL OR authenticity_verdict IN ('pass','fail','na')",
            name="ck_report_authenticity",
        ),
        sa.CheckConstraint(
            "integrity_verdict IS NULL OR integrity_verdict = 'pass' OR authenticity_verdict IS NULL "
            "OR authenticity_verdict = 'na'",
            name="ck_report_authenticity_gate",
        ),
        sa.CheckConstraint(
            "evidence_sufficiency IS NULL OR evidence_sufficiency IN ('full','partial','lacking','na')",
            name="ck_report_evidence_sufficiency",
        ),
        sa.CheckConstraint(
            "content_consistency IS NULL OR content_consistency IN ('consistent','partial','inconsistent','na')",
            name="ck_report_content_consistency",
        ),
        sa.Index("idx_report_dataset", "dataset_id", sa.text("published_at DESC")),
        sa.Index(
            "idx_report_grade",
            "grade",
            sqlite_where=sa.text("status = 'published'"),
            postgresql_where=sa.text("status = 'published'"),
        ),
        # 每个数据集至多一份生效报告
        sa.Index(
            "uk_report_active",
            "dataset_id",
            unique=True,
            sqlite_where=sa.text("superseded_by IS NULL AND status = 'published'"),
            postgresql_where=sa.text("superseded_by IS NULL AND status = 'published'"),
        ),
    )


class MevRecordResult(Base):
    """P-17 记录级结果（只追加；异常清单由 verdict != pass 派生）。"""

    __tablename__ = "mev_record_result"

    record_result_id = sa.Column(sa.Text, primary_key=True)
    task_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_task.task_id"), nullable=False)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    indicator_id = sa.Column(sa.Text, nullable=False)
    indicator_version = sa.Column(sa.Text, nullable=False)
    record_key = sa.Column(sa.Text, nullable=False)
    field_path = sa.Column(sa.Text, nullable=False, server_default="")
    observed = sa.Column(sa.JSON)
    expected = sa.Column(sa.JSON)
    score = sa.Column(sa.Numeric(6, 4))
    verdict = sa.Column(sa.Text, nullable=False)
    rule_id = sa.Column(sa.Text)
    rule_version = sa.Column(sa.Text)
    evidence_uri = sa.Column(sa.Text)
    evidence_fingerprint = sa.Column(sa.Text)
    include_in_denominator = sa.Column(sa.Boolean, nullable=False, server_default=sa.true())
    key_downgrade = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    source = sa.Column(sa.Text, nullable=False, server_default="pipeline")
    computed_at = sa.Column(sa.DateTime(timezone=True), nullable=False)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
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
        sa.Index("idx_record_task_indicator", "task_id", "indicator_id", "verdict"),
        sa.Index("idx_record_task_key", "task_id", "indicator_id", "record_key"),
    )


class MevReviewTask(Base):
    """人工复核任务（§5.1）。"""

    __tablename__ = "mev_review_task"

    review_id = sa.Column(sa.Text, primary_key=True)
    kind = sa.Column(sa.Text, nullable=False)
    target_type = sa.Column(sa.Text, nullable=False)
    target_id = sa.Column(sa.Text, nullable=False)
    task_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_task.task_id"))
    title = sa.Column(sa.Text, nullable=False)
    assignee_id = sa.Column(sa.Uuid)
    assignee_role = sa.Column(sa.Text)  # 期望的 EAI 角色 code
    status = sa.Column(sa.Text, nullable=False, server_default="pending")
    decision = sa.Column(sa.JSON)  # {action, note, overrides:{indicator_id:score}}
    decided_by = sa.Column(sa.Uuid)
    decided_at = sa.Column(sa.DateTime(timezone=True))
    sla_due_at = sa.Column(sa.DateTime(timezone=True))
    workflow_instance_id = sa.Column(sa.Text)  # EAI Workflow 实例
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint(
            "kind IN ('eval_sample','gate_hit','low_confidence','gen_assay','publish_approval','recompute_check')",
            name="ck_review_kind",
        ),
        sa.CheckConstraint(
            "status IN ('pending','assigned','decided','rejected','cancelled','timeout')",
            name="ck_review_status",
        ),
        sa.Index(
            "idx_review_open",
            "status",
            "kind",
            "sla_due_at",
            sqlite_where=sa.text("status IN ('pending','assigned')"),
            postgresql_where=sa.text("status IN ('pending','assigned')"),
        ),
    )


class MevReportFeatureAttr(Base):
    """P-28 报告特征贡献（append-only）：SHAP / 置换重要性。"""

    __tablename__ = "mev_report_feature_attr"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    report_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_report.report_id"), nullable=False)
    feature = sa.Column(sa.Text, nullable=False)
    indicator_id = sa.Column(sa.Text)
    contribution = sa.Column(sa.Numeric(10, 6))
    direction = sa.Column(sa.Text, nullable=False, server_default="na")
    method = sa.Column(sa.Text, nullable=False, server_default="shap")
    rank = sa.Column(sa.Integer)
    note = sa.Column(sa.Text)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("report_id", "feature", "method", name="uk_feature_attr"),
        sa.CheckConstraint("direction IN ('positive','negative','na')", name="ck_feature_attr_direction"),
        sa.CheckConstraint("method IN ('shap','permutation')", name="ck_feature_attr_method"),
        sa.Index("idx_feature_attr_report", "report_id", "rank"),
    )


class MevReportLlmSection(Base):
    """P-28 LLM 报告段落（append-only 版本）：每条结论必须挂锚点。"""

    __tablename__ = "mev_report_llm_section"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    report_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_report.report_id"), nullable=False)
    section_no = sa.Column(sa.Integer, nullable=False)
    version_no = sa.Column(sa.Integer, nullable=False, server_default=sa.text("1"))
    title = sa.Column(sa.Text)
    text = sa.Column(sa.Text, nullable=False)
    anchors = sa.Column(sa.JSON, nullable=False, default=list)
    has_anchor = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    edited_by = sa.Column(sa.Uuid)
    edit_note = sa.Column(sa.Text)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("report_id", "section_no", "version_no", name="uk_llm_section_version"),
        sa.CheckConstraint("section_no >= 1", name="ck_llm_section_no"),
        sa.CheckConstraint("version_no >= 1", name="ck_llm_section_version"),
        sa.Index("idx_llm_section_report", "report_id", "section_no", sa.text("version_no DESC")),
    )
