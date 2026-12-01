"""价值评估域模型（DDL 文档 §5.5 value）。

覆盖表：mev_value_assessment、mev_value_benchmark、mev_usage_event、mev_enablement_feedback。
"""

import sqlalchemy as sa

from app.db.base import Base


class MevValueAssessment(Base):
    """数据集价值评估（§5.5）。"""

    __tablename__ = "mev_value_assessment"

    assess_id = sa.Column(sa.Text, primary_key=True)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    quality_report_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_report.report_id"), nullable=False)
    quality_score = sa.Column(sa.Numeric(6, 4), nullable=False)
    quality_grade = sa.Column(sa.Text, nullable=False)
    scenario = sa.Column(sa.Text, nullable=False)
    weight_profile_id = sa.Column(sa.Text, nullable=False)
    weight_profile_version = sa.Column(sa.Text, nullable=False)
    window_months = sa.Column(sa.Integer, nullable=False, server_default=sa.text("12"))
    value_score = sa.Column(sa.Numeric(6, 4))
    confidence = sa.Column(sa.Numeric(4, 3))
    low_confidence = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    dims = sa.Column(sa.JSON, nullable=False, default=dict)
    attribution = sa.Column(sa.JSON, nullable=False, default=list)
    econ_reference = sa.Column(sa.JSON)
    peer_cohort = sa.Column(sa.Text)  # 同类 = 领域 + 模板 + 规模分箱
    peer_rank = sa.Column(sa.Integer)
    peer_total = sa.Column(sa.Integer)
    status = sa.Column(sa.Text, nullable=False, server_default="pending")
    superseded_by = sa.Column(sa.Text, sa.ForeignKey("mev_value_assessment.assess_id"))
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    finished_at = sa.Column(sa.DateTime(timezone=True))

    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["weight_profile_id", "weight_profile_version"],
            ["mev_config_profile.profile_id", "mev_config_profile.version"],
            name="fk_value_weight_profile",
        ),
        sa.CheckConstraint("scenario IN ('training','trading','regulation')", name="ck_value_scenario"),
        sa.CheckConstraint("status IN ('pending','running','succeeded','failed','cancelled')", name="ck_value_status"),
        sa.CheckConstraint("value_score IS NULL OR value_score BETWEEN 0 AND 100", name="ck_value_score"),
        sa.Index("idx_value_dataset", "dataset_id", sa.text("created_at DESC")),
        sa.Index("idx_value_report", "quality_report_id"),
    )


class MevValueBenchmark(Base):
    """对标排名快照：同类 = 领域 + 模板 + 规模分箱（§5.5）。"""

    __tablename__ = "mev_value_benchmark"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    cohort = sa.Column(sa.Text, nullable=False)
    dataset_id = sa.Column(sa.Text, nullable=False)
    scenario = sa.Column(sa.Text, nullable=False)
    rank = sa.Column(sa.Integer, nullable=False)
    total = sa.Column(sa.Integer, nullable=False)
    value_score = sa.Column(sa.Numeric(6, 4), nullable=False)
    computed_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (sa.UniqueConstraint("cohort", "dataset_id", "scenario", "computed_at", name="uk_benchmark"),)


class MevUsageEvent(Base):
    """复用/引用/下载事件：需求热度、复用度、贡献计量的数据源（§5.5）。"""

    __tablename__ = "mev_usage_event"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    event_type = sa.Column(sa.Text, nullable=False)
    event_count = sa.Column(sa.Integer, nullable=False, server_default=sa.text("1"))
    occurred_date = sa.Column(sa.Date, nullable=False)
    source_system = sa.Column(sa.Text, nullable=False)  # portal / task3-pipeline / settlement
    external_ref = sa.Column(sa.Text, nullable=False)  # 来源事件 ID，幂等键
    payload = sa.Column(sa.JSON, nullable=False, default=dict)
    received_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("source_system", "external_ref", name="uk_usage_event"),
        sa.CheckConstraint("event_type IN ('download','view','cite','reuse','train_job')", name="ck_usage_type"),
        sa.CheckConstraint("event_count >= 0", name="ck_usage_count"),
        sa.Index("idx_usage_ds_date", "dataset_id", "occurred_date"),
    )


class MevEnablementFeedback(Base):
    """赋能成效反馈（课题 3）（§5.5）。"""

    __tablename__ = "mev_enablement_feedback"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    source_system = sa.Column(sa.Text, nullable=False)
    external_ref = sa.Column(sa.Text, nullable=False)
    model_gain = sa.Column(sa.Numeric(10, 6))  # 模型指标增益
    cycle_shortening = sa.Column(sa.Numeric(6, 4))  # 研发周期缩短比例
    payload = sa.Column(sa.JSON, nullable=False, default=dict)
    evidence_uri = sa.Column(sa.Text)
    received_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (sa.UniqueConstraint("source_system", "external_ref", name="uk_enablement"),)
