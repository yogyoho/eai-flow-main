"""运营域模型（DDL 文档 §6 ops）。

覆盖表：mev_dispute、mev_reeval_policy、mev_batch_schedule、mev_contribution、mev_notification。
"""

import sqlalchemy as sa

from app.db.base import Base


def _default_scope() -> list[str]:
    """scope 列的默认维度集（对应迁移中的 '["TRU",...]'::jsonb 默认值）。"""
    return ["TRU", "GEN", "REL", "REP", "AIU"]


class MevDispute(Base):
    """申诉与仲裁（§6）。开启中的申诉互斥由部分唯一索引 uk_dispute_open 保证。"""

    __tablename__ = "mev_dispute"

    dispute_id = sa.Column(sa.Text, primary_key=True)
    report_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_report.report_id"), nullable=False)
    indicator_id = sa.Column(sa.Text)  # 空 = 对整体报告申诉
    scope = sa.Column(sa.Text, nullable=False, server_default="report")
    applicant_id = sa.Column(sa.Uuid, nullable=False)
    applicant_node_id = sa.Column(sa.Text)
    reason = sa.Column(sa.Text, nullable=False)
    requested_action = sa.Column(sa.Text, nullable=False)
    evidence_uris = sa.Column(sa.JSON, nullable=False, default=list)  # 原 text[]
    status = sa.Column(sa.Text, nullable=False, server_default="open")
    arbitration_result = sa.Column(sa.JSON)  # {upheld, recompute_indicators, note}
    arbitrator_id = sa.Column(sa.Uuid)
    arbitrated_at = sa.Column(sa.DateTime(timezone=True))
    recompute_task_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_task.task_id"))
    sla_hours = sa.Column(sa.Integer, nullable=False, server_default=sa.text("120"))
    sla_due_at = sa.Column(sa.DateTime(timezone=True), nullable=False)
    workflow_instance_id = sa.Column(sa.Text)  # EAI Workflow 实例
    workflow_status = sa.Column(sa.Text)  # 二期：running / completed / unreachable …
    temporal_workflow_id = sa.Column(sa.Text)
    resolved_at = sa.Column(sa.DateTime(timezone=True))
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("scope IN ('report','indicator')", name="ck_dispute_scope"),
        sa.CheckConstraint("scope = 'report' OR indicator_id IS NOT NULL", name="ck_dispute_target"),
        sa.CheckConstraint("requested_action IN ('recompute','rule_review','withdraw')", name="ck_dispute_action"),
        sa.CheckConstraint(
            "status IN ('open','evidence_review','arbitrating','resolved','rejected','withdrawn')",
            name="ck_dispute_status",
        ),
        sa.Index(
            "uk_dispute_open",
            "report_id",
            unique=True,
            sqlite_where=sa.text("status IN ('open','evidence_review','arbitrating')"),
            postgresql_where=sa.text("status IN ('open','evidence_review','arbitrating')"),
        ),
    )


class MevReevalPolicy(Base):
    """复评策略：按领域 + 等级配置复评周期（§6）。"""

    __tablename__ = "mev_reeval_policy"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    domain = sa.Column(sa.Text)  # NULL = 全部领域
    grade = sa.Column(sa.Text, nullable=False)
    interval_months = sa.Column(sa.Integer, nullable=False)
    fingerprint_change_reval = sa.Column(sa.Boolean, nullable=False, server_default=sa.true())
    reval_delay_hours = sa.Column(sa.Integer, nullable=False, server_default=sa.text("24"))
    enabled = sa.Column(sa.Boolean, nullable=False, server_default=sa.true())
    created_by = sa.Column(sa.Uuid, nullable=False)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("domain", "grade", name="uk_reeval"),
        sa.CheckConstraint("grade IN ('A','B','C','D')", name="ck_reeval_grade"),
        sa.CheckConstraint("interval_months BETWEEN 1 AND 36", name="ck_reeval_interval"),
    )


class MevBatchSchedule(Base):
    """批量评价调度（§6）。"""

    __tablename__ = "mev_batch_schedule"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    name = sa.Column(sa.Text, nullable=False)
    node_id = sa.Column(sa.Text, sa.ForeignKey("mev_node_registry.node_id"))
    filter = sa.Column(sa.JSON, nullable=False, default=dict)  # 数据集过滤条件
    cron = sa.Column(sa.Text, nullable=False)  # 平台时区，五段式
    scope = sa.Column(sa.JSON, nullable=False, default=_default_scope)  # 原 text[]
    enabled = sa.Column(sa.Boolean, nullable=False, server_default=sa.true())
    last_run_at = sa.Column(sa.DateTime(timezone=True))
    created_by = sa.Column(sa.Uuid, nullable=False)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


class MevContribution(Base):
    """贡献计量：周期聚合，可重算覆盖（§6）。"""

    __tablename__ = "mev_contribution"

    node_id = sa.Column(sa.Text, nullable=False)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    period = sa.Column(sa.Date, nullable=False)  # 月首
    reuse_cnt = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    cite_cnt = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    download_cnt = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    model_gain = sa.Column(sa.Numeric(10, 6))
    quality_grade = sa.Column(sa.Text)
    quality_factor = sa.Column(sa.Numeric(6, 4))
    score = sa.Column(sa.Numeric(10, 4), nullable=False)
    computed_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (sa.PrimaryKeyConstraint("node_id", "dataset_id", "period", name="pk_contribution"),)


class MevNotification(Base):
    """站内通知与待办收件箱（§6）。"""

    __tablename__ = "mev_notification"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    recipient_id = sa.Column(sa.Uuid)  # 空 = 按角色广播
    role_code = sa.Column(sa.Text)
    kind = sa.Column(sa.Text, nullable=False)
    title = sa.Column(sa.Text, nullable=False)
    body = sa.Column(sa.Text)
    link = sa.Column(sa.Text)  # 前端 hash 路由
    target_type = sa.Column(sa.Text)
    target_id = sa.Column(sa.Text)
    severity = sa.Column(sa.Text, nullable=False, server_default="info")
    read_at = sa.Column(sa.DateTime(timezone=True))
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("severity IN ('info','warning','critical')", name="ck_notif_sev"),
        sa.CheckConstraint("recipient_id IS NOT NULL OR role_code IS NOT NULL", name="ck_notif_target"),
        sa.Index("idx_notif_inbox", "recipient_id", "read_at", sa.text("created_at DESC")),
        sa.Index(
            "idx_notif_role",
            "role_code",
            sa.text("created_at DESC"),
            sqlite_where=sa.text("role_code IS NOT NULL"),
            postgresql_where=sa.text("role_code IS NOT NULL"),
        ),
    )


class MevMetricTarget(Base):
    """P-29 考核指标目标：目标值单独配置；未确认时页面必须标注。"""

    __tablename__ = "mev_metric_target"

    metric_key = sa.Column(sa.Text, primary_key=True)
    label = sa.Column(sa.Text, nullable=False)
    direction = sa.Column(sa.Text, nullable=False, server_default="gte")
    target = sa.Column(sa.Numeric(12, 4), nullable=False)
    unit = sa.Column(sa.Text, nullable=False, server_default="")
    definition = sa.Column(sa.Text, nullable=False)
    source_sql = sa.Column(sa.Text)
    confirmed = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    note = sa.Column(sa.Text)
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (sa.CheckConstraint("direction IN ('gte','lte')", name="ck_metric_target_direction"),)


class MevMetricDaily(Base):
    """P-29 指标日快照（只追加）：按 computed_at 取最新。"""

    __tablename__ = "mev_metric_daily"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    metric_date = sa.Column(sa.Date, nullable=False)
    metric_key = sa.Column(sa.Text, nullable=False)
    scope_type = sa.Column(sa.Text, nullable=False, server_default="global")
    scope_id = sa.Column(sa.Text, nullable=False, server_default="")
    value = sa.Column(sa.Numeric(12, 4))
    target = sa.Column(sa.Numeric(12, 4))
    numerator = sa.Column(sa.Integer)
    denominator = sa.Column(sa.Integer)
    source_table = sa.Column(sa.Text)
    sql_ref = sa.Column(sa.Text)
    computed_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("scope_type IN ('global','tenant','node')", name="ck_metric_daily_scope"),
        sa.Index("idx_metric_daily_key_date", "metric_key", "metric_date"),
        sa.Index("idx_metric_daily_scope", "scope_type", "scope_id", "metric_date"),
    )
