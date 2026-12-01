"""数据快照面与 REL 扫描列（二期设计 §4）。

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-02

- 新建 `mev_data_snapshot`：样本整包存对象存储，库内只存 key/指纹/列定义；
- `mev_rel_check` 增补 `snapshot_id`（扫描所用快照）与 `checked_records` 已有，
  这里只补快照引用，违规明细仍写 `mev_rel_violation`。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE IF NOT EXISTS mev_data_snapshot (
      snapshot_id          TEXT PRIMARY KEY,
      dataset_id           TEXT NOT NULL REFERENCES mev_dataset(dataset_id),
      dataset_fingerprint  TEXT NOT NULL,
      modality             TEXT NOT NULL,
      sample_count         INTEGER NOT NULL,
      storage_key          TEXT NOT NULL,
      storage_fingerprint  TEXT NOT NULL,
      schema_json          JSONB,
      metadata             JSONB NOT NULL DEFAULT '{}'::jsonb,
      created_by           UUID,
      created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
      CONSTRAINT ck_data_snapshot_modality CHECK (modality IN ('text','image','tabular','mixed')),
      CONSTRAINT ck_data_snapshot_count CHECK (sample_count > 0)
    )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_ds_snapshot ON mev_data_snapshot(dataset_id, created_at DESC)"
    )
    op.execute("ALTER TABLE mev_rel_check ADD COLUMN IF NOT EXISTS snapshot_id TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE mev_rel_check DROP COLUMN IF EXISTS snapshot_id")
    op.execute("DROP INDEX IF EXISTS idx_ds_snapshot")
    op.execute("DROP TABLE IF EXISTS mev_data_snapshot")
