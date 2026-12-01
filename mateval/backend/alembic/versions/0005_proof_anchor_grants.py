"""存证锚定写入授权（详细设计 §7.1、§7.6）。

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-01

0001 为防篡改把 `mev_proof_chain` / `mev_proof_anchor` 对 `mev_app` 全部收回，
但 §7.1 的锚定在应用层完成（Merkle 根、签名、回填行 anchor_id）。这里只放开必要
的最小权限：锚定表插入，链表仅 `anchor_id` 列可更新；其余列与删除仍不可改。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("GRANT INSERT ON mev_proof_anchor TO mev_app")
    op.execute("GRANT UPDATE (anchor_id) ON mev_proof_chain TO mev_app")


def downgrade() -> None:
    raise NotImplementedError("授权不回滚（部署侧角色权限由 db-init 统一管理）")
