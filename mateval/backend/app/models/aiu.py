"""AI 可用性依赖域模型（DDL 文档 §5.4 aiu）。

覆盖表：mev_aiu_dependency。
"""

import sqlalchemy as sa

from app.db.base import Base


class MevAiuDependency(Base):
    """AIU 依赖产物登记：模板校验 / 污染检测 / 标注审计 / 模态对齐（§5.4）。"""

    __tablename__ = "mev_aiu_dependency"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    dataset_fingerprint = sa.Column(sa.Text, nullable=False)  # 格式校验（正则）在迁移
    kind = sa.Column(sa.Text, nullable=False)
    source_system = sa.Column(sa.Text, nullable=False)  # 如 task2-template-validator
    source_version = sa.Column(sa.Text, nullable=False)
    external_ref = sa.Column(sa.Text, nullable=False)  # 来源报告 ID
    payload = sa.Column(sa.JSON, nullable=False)
    summary = sa.Column(sa.JSON, nullable=False, default=dict)  # 归一化后的通过率等摘要
    evidence_uri = sa.Column(sa.Text)
    received_by = sa.Column(sa.Uuid)
    received_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("dataset_id", "kind", "source_system", "external_ref", name="uk_aiu_dep"),
        sa.CheckConstraint(
            "kind IN ('template_validation','contamination_check','annotation_audit','modality_alignment')",
            name="ck_aiu_kind",
        ),
        sa.Index("idx_aiu_latest", "dataset_id", "kind", sa.text("received_at DESC")),
    )
