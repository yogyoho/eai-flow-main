"""存证证据包登记表（详细设计 §9.3 `GET /trace/proofs/{id}`）。

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01

- mev_proof_bundle：每次 `POST /trace/proofs/verify` 生成一个 evidence bundle，整包
  （链区间时间线 + 锚定 + 结论）落对象存储，`object_key` 指向内容寻址键；
- 库内登记区间、校验结论与对象指纹，支持按目标回看历次校验（`GET /trace/proofs`）；
- 只追加不更新：复核结论变化时新增一条，不改历史。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE mev_proof_bundle (
      proof_id           text PRIMARY KEY,
      target_type        text NOT NULL,
      target_id          text NOT NULL,
      from_seq           bigint NOT NULL,
      to_seq             bigint NOT NULL,
      chain_verified     boolean NOT NULL,
      head_hash_ok       boolean NOT NULL,
      verified           boolean NOT NULL,
      anchor_count       integer NOT NULL DEFAULT 0,
      object_key         text NOT NULL,
      object_fingerprint text,
      created_by         uuid,
      created_at         timestamptz NOT NULL DEFAULT now()
    )
    """)
    op.execute(
        "CREATE INDEX idx_proof_bundle_target ON mev_proof_bundle (target_type, target_id, created_at DESC)"
    )


def downgrade() -> None:
    raise NotImplementedError("存证登记不回滚（证据包一经生成即事实数据）")
