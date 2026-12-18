"""AI 生成鉴定域模型（DDL 文档 §5.2 gen）。

覆盖表：mev_gen_assay、mev_gen_assay_sample、mev_gen_detector_metrics。

模型层不表达（仅在迁移 0001）：mev_gen_assay_sample 的 HASH×8 分区、序列
mev_gen_assay_sample_seq。
"""

import sqlalchemy as sa

from app.db.base import Base


class MevGenAssay(Base):
    """AI 生成内容鉴定任务（§5.2）。"""

    __tablename__ = "mev_gen_assay"

    assay_id = sa.Column(sa.Text, primary_key=True)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    dataset_fingerprint = sa.Column(sa.Text, nullable=False)
    eval_task_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_task.task_id"))  # 独立鉴定为空
    split_id = sa.Column(sa.Text)  # P-08：已冻结划分版本；历史行 NULL
    modalities = sa.Column(sa.JSON, nullable=False)  # 原 text[]；子集校验 ck_assay_modality 在迁移
    sample_size = sa.Column(sa.Integer, nullable=False)
    sampling = sa.Column(sa.Text, nullable=False, server_default="stratified")
    random_seed = sa.Column(sa.BigInteger, nullable=False)
    detector_profile_id = sa.Column(sa.Text)
    detector_profile_version = sa.Column(sa.Text)
    label_check = sa.Column(sa.JSON, nullable=False, default=dict)
    detector_scores = sa.Column(sa.JSON, nullable=False, default=dict)
    fusion_score = sa.Column(sa.Numeric(4, 3))
    confidence = sa.Column(sa.Numeric(4, 3))
    verdict = sa.Column(sa.Text)
    synthetic_ratio = sa.Column(sa.Numeric(4, 3))
    ratio_ci = sa.Column(sa.JSON)  # 原 numeric(4,3)[]；基数=2 校验在迁移
    gate_hits = sa.Column(sa.JSON, nullable=False, default=list)
    review_status = sa.Column(sa.Text, nullable=False, server_default="pending")
    review_decision = sa.Column(sa.JSON)
    reviewed_by = sa.Column(sa.Uuid)
    reviewed_at = sa.Column(sa.DateTime(timezone=True))
    status = sa.Column(sa.Text, nullable=False, server_default="pending")
    evidence_uri = sa.Column(sa.Text)
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    error_code = sa.Column(sa.Text)
    finished_at = sa.Column(sa.DateTime(timezone=True))

    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["detector_profile_id", "detector_profile_version"],
            ["mev_config_profile.profile_id", "mev_config_profile.version"],
            name="fk_assay_detector_profile",
        ),
        sa.CheckConstraint("sample_size > 0", name="ck_assay_sample_size"),
        sa.CheckConstraint("sampling IN ('stratified','random','full')", name="ck_assay_sampling"),
        sa.CheckConstraint(
            "verdict IS NULL OR verdict IN ('no_sign','suspected','likely','generated','conflict')",
            name="ck_assay_verdict",
        ),
        sa.CheckConstraint("fusion_score IS NULL OR fusion_score BETWEEN 0 AND 1", name="ck_assay_fusion"),
        sa.CheckConstraint("review_status IN ('pending','done','conflict','not_required')", name="ck_assay_review"),
        sa.CheckConstraint(
            "status IN ('pending','running','waiting_review','succeeded','failed','cancelled')",
            name="ck_assay_status",
        ),
        sa.Index("idx_assay_dataset", "dataset_id", sa.text("created_at DESC")),
        sa.Index(
            "idx_assay_review",
            "review_status",
            sqlite_where=sa.text("review_status IN ('pending','conflict')"),
            postgresql_where=sa.text("review_status IN ('pending','conflict')"),
        ),
    )


class MevGenAssaySample(Base):
    """鉴定样本明细（§5.2）。HASH×8 分区与序列仅在迁移。"""

    __tablename__ = "mev_gen_assay_sample"

    # 序列默认值在迁移（DEFAULT nextval）；SQLite 测试需显式提供主键值
    sample_id = sa.Column(sa.BigInteger, nullable=False)
    assay_id = sa.Column(sa.Text, sa.ForeignKey("mev_gen_assay.assay_id"), nullable=False)
    sample_key = sa.Column(sa.Text, nullable=False)  # 记录指纹或抽样键
    modality = sa.Column(sa.Text, nullable=False)
    record_fingerprint = sa.Column(sa.Text)
    scores = sa.Column(sa.JSON, nullable=False, default=dict)
    machine_verdict = sa.Column(sa.Text)
    human_verdict = sa.Column(sa.Text)
    in_review_set = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    evidence_uri = sa.Column(sa.Text)

    __table_args__ = (
        sa.PrimaryKeyConstraint("sample_id", "assay_id", name="pk_gen_assay_sample"),
        sa.UniqueConstraint("assay_id", "sample_key", name="uk_assay_sample_key"),
    )


class MevGenDetectorMetrics(Base):
    """鉴定误判率：按检测器配置版本公开（§5.2）。"""

    __tablename__ = "mev_gen_detector_metrics"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    detector_profile_id = sa.Column(sa.Text, nullable=False)
    detector_profile_version = sa.Column(sa.Text, nullable=False)
    modality = sa.Column(sa.Text, nullable=False)
    review_set_size = sa.Column(sa.Integer, nullable=False)
    tp = sa.Column(sa.Integer, nullable=False)
    fp = sa.Column(sa.Integer, nullable=False)
    fn = sa.Column(sa.Integer, nullable=False)
    tn = sa.Column(sa.Integer, nullable=False)
    false_positive_rate = sa.Column(sa.Numeric(6, 4), nullable=False)
    false_negative_rate = sa.Column(sa.Numeric(6, 4), nullable=False)
    computed_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("detector_profile_id", "detector_profile_version", "modality", name="uk_detector_metrics"),
        sa.ForeignKeyConstraint(
            ["detector_profile_id", "detector_profile_version"],
            ["mev_config_profile.profile_id", "mev_config_profile.version"],
            name="fk_detector_metrics_profile",
        ),
    )
