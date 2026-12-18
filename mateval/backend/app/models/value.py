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
    benchmark_id = sa.Column(sa.Text)  # P-24～P-26：已验证价值引用的对照实验
    value_basis = sa.Column(sa.Text, nullable=False, server_default="expected")  # expected / verified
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
        sa.CheckConstraint("value_basis IN ('expected','verified')", name="ck_value_basis"),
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


class MevValueBenchmarkRun(Base):
    """P-24 四臂对照实验：四要素强制约束；一致性预检由服务端计算。"""

    __tablename__ = "mev_value_benchmark_run"

    benchmark_id = sa.Column(sa.Text, primary_key=True)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    scenario = sa.Column(sa.Text, nullable=False)
    reference_model = sa.Column(sa.Text, nullable=False)
    test_split_id = sa.Column(sa.Text, nullable=False)
    test_split_frozen = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    test_split_note = sa.Column(sa.Text)
    train_pipeline = sa.Column(sa.Text, nullable=False)
    budget = sa.Column(sa.JSON, nullable=False, default=dict)
    arms = sa.Column(sa.JSON, nullable=False, default=dict)
    repeat_cnt = sa.Column(sa.Integer, nullable=False, server_default=sa.text("1"))
    random_seed = sa.Column(sa.Text, nullable=False)
    metrics = sa.Column(sa.JSON, nullable=False, default=list)
    check_result = sa.Column(sa.JSON, nullable=False, default=dict)
    status = sa.Column(sa.Text, nullable=False, server_default="draft")
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    started_at = sa.Column(sa.DateTime(timezone=True))
    completed_at = sa.Column(sa.DateTime(timezone=True))

    __table_args__ = (
        sa.CheckConstraint("scenario IN ('training','trading','regulation')", name="ck_bench_run_scenario"),
        sa.CheckConstraint(
            "status IN ('draft','checked','running','completed','rejected')", name="ck_bench_run_status"
        ),
        sa.CheckConstraint("repeat_cnt >= 1", name="ck_bench_run_repeat"),
        sa.Index("idx_bench_run_dataset", "dataset_id", sa.text("created_at DESC")),
        sa.Index("idx_bench_run_status", "status"),
    )


class MevValueContribution(Base):
    """P-25 贡献记录：只追加；净贡献 = after − same_size_ctrl。"""

    __tablename__ = "mev_value_contribution"

    contribution_id = sa.Column(sa.Text, primary_key=True)
    benchmark_id = sa.Column(sa.Text, sa.ForeignKey("mev_value_benchmark_run.benchmark_id"), nullable=False)
    dataset_id = sa.Column(sa.Text, nullable=False)
    metric = sa.Column(sa.Text, nullable=False)
    direction = sa.Column(sa.Text, nullable=False)
    before = sa.Column(sa.Numeric(12, 6))
    after = sa.Column(sa.Numeric(12, 6))
    same_size_ctrl = sa.Column(sa.Numeric(12, 6))
    quality_ctrl = sa.Column(sa.Numeric(12, 6))
    delta = sa.Column(sa.Numeric(12, 6))
    net_contribution = sa.Column(sa.Numeric(12, 6))
    ci_low = sa.Column(sa.Numeric(12, 6))
    ci_high = sa.Column(sa.Numeric(12, 6))
    conclusion = sa.Column(sa.Text, nullable=False)
    verified = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("benchmark_id", "metric", name="uk_contribution_metric"),
        sa.CheckConstraint("direction IN ('lower_better','higher_better')", name="ck_contribution_direction"),
        sa.CheckConstraint(
            "conclusion IN ('confirmed','uncertain','expected','stable','coverage_added')",
            name="ck_contribution_conclusion",
        ),
        sa.Index("idx_contribution_dataset", "dataset_id", sa.text("created_at DESC")),
    )


class MevValueRerunStat(Base):
    """P-26 价值评估重跑统计：异常运行保留但排除出均值与一致率。"""

    __tablename__ = "mev_value_rerun_stat"

    rerun_id = sa.Column(sa.Text, primary_key=True)
    assess_id = sa.Column(sa.Text, sa.ForeignKey("mev_value_assessment.assess_id"), nullable=False)
    run_no = sa.Column(sa.Integer, nullable=False)
    value_score = sa.Column(sa.Numeric(6, 4), nullable=False)
    grade = sa.Column(sa.Text, nullable=False)
    outlier = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    excluded_reason = sa.Column(sa.Text)
    run_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("assess_id", "run_no", name="uk_rerun_assess_run"),
        sa.CheckConstraint("grade IN ('A','B','C','D')", name="ck_rerun_grade"),
        sa.CheckConstraint("run_no >= 1", name="ck_rerun_run_no"),
        sa.Index("idx_rerun_assess", "assess_id", sa.text("run_at DESC")),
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
