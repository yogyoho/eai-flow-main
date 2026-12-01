"""数据快照面模型（二期设计 §4.1）。

样本整包存对象存储（kind=data-snapshot），库内只存存储 key 与指纹；库表记录
数据集、模态、条数与表格列定义。每个数据集每个模态保留最新一份为「当前样本面」。
"""

import sqlalchemy as sa

from app.db.base import Base


class MevDataSnapshot(Base):
    """数据集样本快照（text / image / tabular / mixed）。"""

    __tablename__ = "mev_data_snapshot"

    snapshot_id = sa.Column(sa.Text, primary_key=True)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    dataset_fingerprint = sa.Column(sa.Text, nullable=False)
    modality = sa.Column(sa.Text, nullable=False)
    sample_count = sa.Column(sa.Integer, nullable=False)
    storage_key = sa.Column(sa.Text, nullable=False)
    storage_fingerprint = sa.Column(sa.Text, nullable=False)
    schema_json = sa.Column(sa.JSON)
    metadata_json = sa.Column("metadata", sa.JSON, nullable=False, default=dict)
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("modality IN ('text','image','tabular','mixed')", name="ck_data_snapshot_modality"),
        sa.CheckConstraint("sample_count > 0", name="ck_data_snapshot_count"),
        sa.Index("idx_ds_snapshot", "dataset_id", sa.text("created_at DESC")),
    )
