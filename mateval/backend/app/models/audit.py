"""审计与存证域模型（DDL 文档 §6 audit 与 §7 存证链）。

覆盖表：mev_audit_log、mev_idempotency、mev_event_outbox、mev_proof_chain、mev_proof_anchor。

模型层不表达（仅在迁移 0001）：mev_audit_log 的 RANGE 月分区、默认分区、序列
mev_audit_log_seq；存证链只追加函数 mev_proof_append / mev_proof_verify。
"""

import sqlalchemy as sa

from app.db.base import Base


class MevAuditLog(Base):
    """审计日志：合规保留（§6）。RANGE 月分区与序列仅在迁移；ip 列模型层用 String(64)（原 inet）。"""

    __tablename__ = "mev_audit_log"

    # 序列默认值在迁移（DEFAULT nextval）；SQLite 测试需显式提供主键值
    log_id = sa.Column(sa.BigInteger, nullable=False)
    actor_id = sa.Column(sa.Uuid)
    actor_type = sa.Column(sa.Text, nullable=False)
    actor_name = sa.Column(sa.Text)
    node_id = sa.Column(sa.Text)
    action = sa.Column(sa.Text, nullable=False)  # eval.publish / config.approve / dispute.arbitrate …
    target_type = sa.Column(sa.Text)
    target_id = sa.Column(sa.Text)
    detail = sa.Column(sa.JSON, nullable=False, default=dict)
    trace_id = sa.Column(sa.Text)
    ip = sa.Column(sa.String(64))  # 原 inet（EAI 适配：SQLite 兼容）
    occurred_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())  # 分区键

    __table_args__ = (
        sa.PrimaryKeyConstraint("log_id", "occurred_at", name="pk_audit_log"),
        sa.CheckConstraint("actor_type IN ('user','system','node_agent','service')", name="ck_audit_actor"),
        sa.Index("idx_audit_target", "target_type", "target_id", sa.text("occurred_at DESC")),
        sa.Index("idx_audit_actor", "actor_id", sa.text("occurred_at DESC")),
        sa.Index("idx_audit_action", "action", sa.text("occurred_at DESC")),
    )


class MevIdempotency(Base):
    """幂等键缓存（§6）。"""

    __tablename__ = "mev_idempotency"

    idem_key = sa.Column(sa.Text, primary_key=True)  # <scope>:<key>
    request_hash = sa.Column(sa.Text, nullable=False)
    status_code = sa.Column(sa.Integer, nullable=False)
    response = sa.Column(sa.JSON)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    expires_at = sa.Column(sa.DateTime(timezone=True), nullable=False)


class MevEventOutbox(Base):
    """平台内事件出箱：逐任务回调、外部 webhook、死信，同一张表（§6）。"""

    __tablename__ = "mev_event_outbox"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    event_type = sa.Column(sa.Text, nullable=False)
    aggregate_type = sa.Column(sa.Text, nullable=False)
    aggregate_id = sa.Column(sa.Text, nullable=False)
    payload = sa.Column(sa.JSON, nullable=False)
    destination = sa.Column(sa.Text, nullable=False)  # URL 或 platform
    secret_ref = sa.Column(sa.Text)  # HMAC 密钥引用
    status = sa.Column(sa.Text, nullable=False, server_default="pending")
    attempts = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    next_retry_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    last_error = sa.Column(sa.Text)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    delivered_at = sa.Column(sa.DateTime(timezone=True))

    __table_args__ = (
        sa.CheckConstraint("status IN ('pending','delivering','delivered','dead')", name="ck_outbox_status"),
        sa.Index(
            "idx_outbox_due",
            "status",
            "next_retry_at",
            sqlite_where=sa.text("status IN ('pending','delivering')"),
            postgresql_where=sa.text("status IN ('pending','delivering')"),
        ),
    )


class MevProofAnchor(Base):
    """存证锚定：区间 Merkle 根与签名（§7.1）。"""

    __tablename__ = "mev_proof_anchor"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    first_seq = sa.Column(sa.BigInteger, nullable=False)
    last_seq = sa.Column(sa.BigInteger, nullable=False)
    merkle_root = sa.Column(sa.Text, nullable=False)  # [first_seq, last_seq] 区间 hash 的 Merkle 根
    head_hash = sa.Column(sa.Text, nullable=False)  # last_seq 行的 hash
    signature_alg = sa.Column(sa.Text, nullable=False)  # Ed25519 / SM2
    signature = sa.Column(sa.Text)  # 平台密钥对 merkle_root 的签名（hex）
    anchor_type = sa.Column(sa.Text, nullable=False, server_default="internal")
    external_ref = sa.Column(sa.Text)  # 外部锚定凭据（时间戳令牌、交易哈希）
    external_provider = sa.Column(sa.Text)  # 二期：外部锚定提供方（http / 人工回填）
    external_receipt = sa.Column(sa.JSON)  # 二期：完整外部回执（可离线复核）
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    verified_at = sa.Column(sa.DateTime(timezone=True))
    verify_result = sa.Column(sa.JSON)

    __table_args__ = (
        sa.UniqueConstraint("first_seq", "last_seq", name="uk_anchor_range"),
        sa.CheckConstraint("anchor_type IN ('internal','external')", name="ck_anchor_type"),
    )


class MevProofChain(Base):
    """存证哈希链：只追加，写入必须经 mev_proof_append（迁移中的 SECURITY DEFINER 函数）（§7.1）。"""

    __tablename__ = "mev_proof_chain"

    seq = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    event_type = sa.Column(sa.Text, nullable=False)
    target_type = sa.Column(sa.Text, nullable=False)
    target_id = sa.Column(sa.Text, nullable=False)
    payload_hash = sa.Column(sa.Text, nullable=False)  # 格式校验（正则）在函数内
    prev_hash = sa.Column(sa.Text)  # 链上前行；首行为 NULL
    hash = sa.Column(sa.Text, nullable=False)
    anchor_id = sa.Column(sa.BigInteger, sa.ForeignKey("mev_proof_anchor.id"))
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("hash", name="uk_proof_hash"),
        sa.Index("idx_proof_target", "target_type", "target_id", "seq"),
    )


class MevProofBundle(Base):
    """存证证据包登记（§9.3 `GET /trace/proofs/{id}`）：整包在对象存储，库内只存可追溯的定位与结论。

    只追加不更新：同一目标每次校验生成新的 proof_id，便于按时间回看当时链区间的校验结论。
    """

    __tablename__ = "mev_proof_bundle"

    proof_id = sa.Column(sa.Text, primary_key=True)
    target_type = sa.Column(sa.Text, nullable=False)
    target_id = sa.Column(sa.Text, nullable=False)
    from_seq = sa.Column(sa.BigInteger, nullable=False)
    to_seq = sa.Column(sa.BigInteger, nullable=False)
    chain_verified = sa.Column(sa.Boolean, nullable=False)
    head_hash_ok = sa.Column(sa.Boolean, nullable=False)
    verified = sa.Column(sa.Boolean, nullable=False)
    anchor_count = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    object_key = sa.Column(sa.Text, nullable=False)
    object_fingerprint = sa.Column(sa.Text)
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (sa.Index("idx_proof_bundle_target", "target_type", "target_id", "created_at"),)
