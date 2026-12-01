"""存证核验函数改为支持任意区间（详细设计 §7.1）。

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-01

0001 的 `mev_proof_verify` 从 `v_prev = NULL` 起校，只对「创世行开始的区间」成立；
证据包常按目标（数据集/报告）取子区间，首行 `prev_hash` 非空会被判为链断裂。
改为把区间首行的 `prev_hash` 作为边界信任（边界由覆盖该区间的锚定批次保证），
区间内部仍逐行重算行哈希并校验衔接。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(r"""
    CREATE OR REPLACE FUNCTION mev_proof_verify(p_from_seq bigint, p_to_seq bigint)
    RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
    DECLARE
      r      record;
      v_prev text;
    BEGIN
      -- 区间边界：首行的 prev_hash 作为信任起点（其覆盖锚定另行校验 Merkle 根/头哈希）
      SELECT prev_hash INTO v_prev FROM mev_proof_chain WHERE seq = p_from_seq;
      FOR r IN SELECT * FROM mev_proof_chain
                WHERE seq BETWEEN p_from_seq AND p_to_seq ORDER BY seq LOOP
        IF r.prev_hash IS DISTINCT FROM v_prev THEN RETURN false; END IF;
        IF r.hash <> 'sha256:' || encode(digest(
             r.seq || '|' || r.event_type || '|' || r.target_type || '|' || r.target_id
             || '|' || r.payload_hash || '|' || coalesce(r.prev_hash, ''), 'sha256'), 'hex') THEN
          RETURN false;
        END IF;
        v_prev := r.hash;
      END LOOP;
      RETURN true;
    END $$;
    """)


def downgrade() -> None:
    raise NotImplementedError("存证核验函数不回滚（区间语义修正不可逆）")
