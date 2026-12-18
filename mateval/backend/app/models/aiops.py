"""P-07/P-08/P-10/P-12/P-13/P-14 交付页数据模型（EAI-CUSTOM）。

这些表服务于原型 V0.2 中尚未落地的六个视图：
样本库、划分配置、异常区域、一致性核验、训练看板、鲁棒性报告。

口径：
- 事实性记录只追加；划分版本、鲁棒性报告均按新版本追加，不原地改写历史；
- 许可 ``restricted`` 的样本不进入训练/校准/测试集；
- 指纹只登记、不伪造；异常区域坐标按原图像素记录。
"""

import sqlalchemy as sa

from app.db.base import Base


class MevGenCorpusSample(Base):
    """P-07 对照样本库：四类构成互斥，许可状态与对照属性作为筛选叠加。"""

    __tablename__ = "mev_gen_corpus_sample"

    sample_id = sa.Column(sa.Text, primary_key=True)
    corpus_id = sa.Column(sa.Text, nullable=False, server_default="corpus-default")
    modality = sa.Column(sa.Text, nullable=False)
    category = sa.Column(sa.Text, nullable=False)
    attribute = sa.Column(sa.Text)
    source = sa.Column(sa.Text)
    batch = sa.Column(sa.Text)
    license = sa.Column(sa.Text, nullable=False, server_default="open")
    fingerprint = sa.Column(sa.Text)
    group_key = sa.Column(sa.Text)
    in_training = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    status = sa.Column(sa.Text, nullable=False, server_default="active")
    meta = sa.Column(sa.JSON, nullable=False, default=dict)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("modality IN ('image','tabular','text')", name="ck_corpus_modality"),
        sa.CheckConstraint(
            "category IN ('real','ai_generated','partially_synthetic','processed')", name="ck_corpus_category"
        ),
        sa.CheckConstraint("license IN ('open','internal_only','restricted')", name="ck_corpus_license"),
        sa.CheckConstraint("status IN ('active','blocked','merged')", name="ck_corpus_status"),
        sa.Index("idx_corpus_id", "corpus_id", "created_at"),
        sa.Index("idx_corpus_license", "corpus_id", "license"),
        sa.Index("idx_corpus_fingerprint", "corpus_id", "fingerprint"),
    )


class MevGenSplit(Base):
    """P-08 划分版本：冻结后下游只读；新迁移/重生成追加新版本。"""

    __tablename__ = "mev_gen_split"

    split_id = sa.Column(sa.Text, primary_key=True)
    corpus_id = sa.Column(sa.Text, nullable=False)
    version = sa.Column(sa.Integer, nullable=False)
    parent_split_id = sa.Column(sa.Text)
    status = sa.Column(sa.Text, nullable=False, server_default="draft")
    group_keys = sa.Column(sa.JSON, nullable=False, default=list)
    ratios = sa.Column(sa.JSON, nullable=False, default=dict)
    seed = sa.Column(sa.Text)
    min_per_stratum = sa.Column(sa.Integer, nullable=False, server_default=sa.text("30"))
    sample_count = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    excluded_restricted = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    merged_duplicates = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    check_result = sa.Column(sa.JSON, nullable=False, default=dict)
    proof_no = sa.Column(sa.Text)
    frozen_at = sa.Column(sa.DateTime(timezone=True))
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("corpus_id", "version", name="uk_split_corpus_version"),
        sa.CheckConstraint("status IN ('draft','checked','frozen','rejected')", name="ck_split_status"),
        sa.CheckConstraint("version >= 1", name="ck_split_version"),
        sa.Index("idx_split_corpus", "corpus_id", sa.text("created_at DESC")),
    )


class MevGenSplitGroup(Base):
    """P-08 group_key × split_type 矩阵；整组迁移只改 split_type。"""

    __tablename__ = "mev_gen_split_group"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    split_id = sa.Column(sa.Text, sa.ForeignKey("mev_gen_split.split_id"), nullable=False)
    group_key = sa.Column(sa.Text, nullable=False)
    split_type = sa.Column(sa.Text, nullable=False)
    sample_count = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    sample_ids = sa.Column(sa.JSON, nullable=False, default=list)

    __table_args__ = (
        sa.UniqueConstraint("split_id", "group_key", "split_type", name="uk_split_group_type"),
        sa.CheckConstraint("split_type IN ('train','calib','test')", name="ck_split_group_type"),
        sa.Index("idx_split_group", "split_id", "group_key"),
    )


class MevGenAnomalyRegion(Base):
    """P-10 异常区域：样本级融合分与区域得分分离，区域不改变样本级结论。"""

    __tablename__ = "mev_gen_anomaly_region"

    region_id = sa.Column(sa.Text, primary_key=True)
    assay_id = sa.Column(sa.Text)
    sample_key = sa.Column(sa.Text, nullable=False)
    region_type = sa.Column(sa.Text, nullable=False)
    score = sa.Column(sa.Numeric(6, 4), nullable=False)
    area_ratio = sa.Column(sa.Numeric(6, 4))
    x = sa.Column(sa.Integer)
    y = sa.Column(sa.Integer)
    w = sa.Column(sa.Integer)
    h = sa.Column(sa.Integer)
    description = sa.Column(sa.Text)
    confidence_level = sa.Column(sa.Text)
    mask_uri = sa.Column(sa.Text)
    coords = sa.Column(sa.JSON)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("region_type IN ('patch','bbox','mask')", name="ck_anomaly_region_type"),
        sa.CheckConstraint("score BETWEEN 0 AND 1", name="ck_anomaly_score"),
        sa.CheckConstraint(
            "confidence_level IS NULL OR confidence_level IN ('high','medium','low')", name="ck_anomaly_conf"
        ),
        sa.Index("idx_anomaly_sample", "sample_key", "created_at"),
        sa.Index("idx_anomaly_assay", "assay_id", "sample_key"),
    )


class MevGenConsistencyCheck(Base):
    """P-12 声明/日志/证据三栏一致性核验；证据不齐时只能判“证据不足”。"""

    __tablename__ = "mev_gen_consistency_check"

    check_id = sa.Column(sa.Text, primary_key=True)
    dataset_id = sa.Column(sa.Text)
    generation_ref = sa.Column(sa.Text)
    declaration = sa.Column(sa.JSON, nullable=False, default=dict)
    run_log = sa.Column(sa.JSON, nullable=False, default=dict)
    evidence = sa.Column(sa.JSON, nullable=False, default=dict)
    items = sa.Column(sa.JSON, nullable=False, default=list)
    verdict = sa.Column(sa.Text, nullable=False, server_default="insufficient")
    note = sa.Column(sa.Text)
    status = sa.Column(sa.Text, nullable=False, server_default="draft")
    checked_by = sa.Column(sa.Uuid)
    checked_at = sa.Column(sa.DateTime(timezone=True))
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint(
            "verdict IN ('consistent','partial','inconsistent','insufficient')", name="ck_consistency_verdict"
        ),
        sa.CheckConstraint("status IN ('draft','confirmed')", name="ck_consistency_status"),
        sa.Index("idx_consistency_dataset", "dataset_id", sa.text("created_at DESC")),
    )


class MevTrainingJob(Base):
    """P-13 训练/推理任务看板：产物指纹登记是下游模型注册的准入条件。"""

    __tablename__ = "mev_training_job"

    job_id = sa.Column(sa.Text, primary_key=True)
    job_type = sa.Column(sa.Text, nullable=False, server_default="train")
    model_ref = sa.Column(sa.Text, nullable=False)
    dataset_id = sa.Column(sa.Text)
    status = sa.Column(sa.Text, nullable=False, server_default="queued")
    progress = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    gpu_count = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    duration_minutes = sa.Column(sa.Integer)
    artifact_uri = sa.Column(sa.Text)
    artifact_fingerprint = sa.Column(sa.Text)
    metrics = sa.Column(sa.JSON, nullable=False, default=dict)
    failure_reason = sa.Column(sa.Text)
    retry_count = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    submitted_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    finished_at = sa.Column(sa.DateTime(timezone=True))
    created_by = sa.Column(sa.Uuid)

    __table_args__ = (
        sa.CheckConstraint("job_type IN ('train','inference')", name="ck_training_job_type"),
        sa.CheckConstraint(
            "status IN ('queued','running','failed','completed','cancelled')", name="ck_training_job_status"
        ),
        sa.CheckConstraint("progress BETWEEN 0 AND 100", name="ck_training_job_progress"),
        sa.Index("idx_training_job_status", "status", sa.text("submitted_at DESC")),
    )


class MevGenRobustnessReport(Base):
    """P-14 泛化与鲁棒性报告：每次重跑追加新版本，确认后才可对外引用。"""

    __tablename__ = "mev_gen_robustness_report"

    report_id = sa.Column(sa.Text, primary_key=True)
    model_ref = sa.Column(sa.Text, nullable=False)
    test_split_id = sa.Column(sa.Text, nullable=False)
    status = sa.Column(sa.Text, nullable=False, server_default="draft")
    baseline_auc = sa.Column(sa.Numeric(6, 4))
    worst_auc = sa.Column(sa.Numeric(6, 4))
    max_degradation = sa.Column(sa.Numeric(6, 4))
    coverage = sa.Column(sa.JSON, nullable=False, default=dict)
    rows = sa.Column(sa.JSON, nullable=False, default=list)
    conclusion = sa.Column(sa.Text)
    generated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    confirmed_by = sa.Column(sa.Uuid)
    confirmed_at = sa.Column(sa.DateTime(timezone=True))
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("status IN ('draft','confirmed','coverage_incomplete')", name="ck_robustness_status"),
        sa.Index("idx_robustness_model", "model_ref", sa.text("generated_at DESC")),
    )
