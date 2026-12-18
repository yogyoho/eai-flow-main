"""溯源认证域模型（DDL 文档 §4 lineage）。

覆盖表：mev_node_registry、mev_dataset、mev_dataset_version、mev_lineage_node、
mev_lineage_edge、mev_term_dictionary、mev_credential。

模型层不表达（仅在迁移 0001）：mev_lineage_edge 的 RANGE 月分区与默认分区、序列
mev_lineage_edge_seq、守卫触发器、术语词典的 gin_trgm_ops 索引。
"""

import sqlalchemy as sa

from app.db.base import Base


class MevNodeRegistry(Base):
    """节点注册表：数据资源的提供与责任单位，也是数据范围隔离维度（§4）。"""

    __tablename__ = "mev_node_registry"

    node_id = sa.Column(sa.Text, primary_key=True)
    name = sa.Column(sa.Text, nullable=False)
    kind = sa.Column(sa.Text, nullable=False, server_default="node")
    domains = sa.Column(sa.JSON, nullable=False, default=list)  # 原 text[] DEFAULT '{}'
    status = sa.Column(sa.Text, nullable=False, server_default="active")
    owner_dept_id = sa.Column(sa.Uuid)  # EAI 部门，软引用
    contact_name = sa.Column(sa.Text)
    contact_email = sa.Column(sa.Text)
    agent_base_url = sa.Column(sa.Text)
    agent_token_hash = sa.Column(sa.Text)
    # 二期：节点代理登记的能力与在线状态（§3.3/§3.4）
    capabilities = sa.Column(sa.JSON)
    agent_version = sa.Column(sa.Text)
    last_seen_at = sa.Column(sa.DateTime(timezone=True))
    # P-30 租户 / 数据域 / 隔离规则（只增列；历史节点 NULL，不改变既有 RLS）
    tenant_id = sa.Column(sa.Text)
    data_domain_refs = sa.Column(sa.JSON)
    isolation_rules = sa.Column(sa.JSON)
    access_reviewed_at = sa.Column(sa.DateTime(timezone=True))
    access_reviewed_by = sa.Column(sa.Uuid)
    registered_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("kind IN ('center','node')", name="ck_node_kind"),
        sa.CheckConstraint("status IN ('pending','active','suspended','retired')", name="ck_node_status"),
    )


class MevDataset(Base):
    """数据集：中心实体，业务键 urn:mat:ds:<node>:<domain>:<seq>（§4）。"""

    __tablename__ = "mev_dataset"

    dataset_id = sa.Column(sa.Text, primary_key=True)
    node_id = sa.Column(sa.Text, sa.ForeignKey("mev_node_registry.node_id"), nullable=False)
    domain = sa.Column(sa.Text, nullable=False)
    title = sa.Column(sa.Text)
    template_ref = sa.Column(sa.Text)
    mapping_ref = sa.Column(sa.Text)
    data_class = sa.Column(sa.Text, nullable=False, server_default="internal")
    license = sa.Column(sa.Text)
    status = sa.Column(sa.Text, nullable=False, server_default="active")
    eval_lock = sa.Column(sa.Text, nullable=False, server_default="none")
    current_version_no = sa.Column(sa.Integer, nullable=False, server_default=sa.text("1"))
    current_fingerprint = sa.Column(sa.Text, nullable=False)  # 格式校验（正则）在迁移
    hash_algo = sa.Column(sa.Text)  # PATCH P0：指纹算法标识，历史行 NULL
    record_count = sa.Column(sa.BigInteger)
    size_bytes = sa.Column(sa.BigInteger)
    external_ref = sa.Column(sa.Text)
    source_system = sa.Column(sa.Text)
    # 六要素（P-01）：来源主体、样品/计算对象、仪器与软件、生成条件、原始记录、处理版本
    source_subject = sa.Column(sa.Text)
    sample_object = sa.Column(sa.Text)
    instrument_software = sa.Column(sa.Text)
    generation_conditions = sa.Column(sa.Text)
    raw_record_ref = sa.Column(sa.Text)
    processing_version = sa.Column(sa.Text)
    registered_by = sa.Column(sa.Uuid)
    registered_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("data_class IN ('public','internal','high_value')", name="ck_dataset_class"),
        sa.CheckConstraint("status IN ('active','frozen','retired')", name="ck_dataset_status"),
        sa.CheckConstraint("eval_lock IN ('none','evaluating','arbitrating')", name="ck_dataset_lock"),
        sa.CheckConstraint(
            "hash_algo IS NULL OR hash_algo IN ('sha256','sha3_256','sm3')",
            name="ck_dataset_hash_algo",
        ),
        sa.Index("idx_dataset_node", "node_id", "status"),
        sa.Index("idx_dataset_domain", "domain"),
    )


class MevDatasetVersion(Base):
    """数据集版本：指纹变化即新版本（§4）。"""

    __tablename__ = "mev_dataset_version"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    version_no = sa.Column(sa.Integer, nullable=False)
    fingerprint = sa.Column(sa.Text, nullable=False)  # 格式校验（正则）在迁移
    record_count = sa.Column(sa.BigInteger)
    size_bytes = sa.Column(sa.BigInteger)
    snapshot_uri = sa.Column(sa.Text)
    change_note = sa.Column(sa.Text)
    registered_by = sa.Column(sa.Uuid)
    registered_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    # PATCH P0：版本谱系增补列（历史行留空，语义回退 change_note）
    hash_algo = sa.Column(sa.Text)
    parent_version_no = sa.Column(sa.Integer)
    change_summary = sa.Column(sa.Text)
    change_type = sa.Column(sa.Text)
    proof_id = sa.Column(sa.Text)

    __table_args__ = (
        sa.UniqueConstraint("dataset_id", "version_no", name="uk_dsver_no"),
        sa.UniqueConstraint("dataset_id", "fingerprint", name="uk_dsver_fp"),
        sa.CheckConstraint("hash_algo IS NULL OR hash_algo IN ('sha256','sha3_256','sm3')", name="ck_dsver_hash_algo"),
        sa.CheckConstraint(
            "change_type IS NULL OR change_type IN ('append','correct','reprocess','retract')",
            name="ck_dsver_change_type",
        ),
        sa.Index("idx_dsver_fp", "fingerprint"),
    )


class MevLineageNode(Base):
    """血缘节点：统一实体，主键 <type>:<ref_id>（§4）。"""

    __tablename__ = "mev_lineage_node"

    node_key = sa.Column(sa.Text, primary_key=True)
    type = sa.Column(sa.Text, nullable=False)
    ref_id = sa.Column(sa.Text, nullable=False)
    fingerprint = sa.Column(sa.Text)
    title = sa.Column(sa.Text)
    dataset_id = sa.Column(sa.Text)  # 冗余归属，便于取子图；无外键
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("type", "ref_id", name="uk_lnode_type_ref"),
        sa.CheckConstraint(
            "type IN ('dataset','dataset_version','record','document','model','report','credential','snapshot')",
            name="ck_lnode_type",
        ),
        sa.Index("idx_lnode_dataset", "dataset_id"),
    )


class MevLineageEdge(Base):
    """血缘边：追加型事实表（§4）。

    RANGE 月分区（occurred_at）、默认分区、序列 mev_lineage_edge_seq 与
    trg_lineage_edge_guard 触发器仅在迁移 0001；模型层 edge_seq 为普通 BIGINT。
    """

    __tablename__ = "mev_lineage_edge"

    edge_seq = sa.Column(sa.BigInteger, nullable=False)  # 迁移中 DEFAULT nextval('mev_lineage_edge_seq')
    edge_id = sa.Column(sa.Text, nullable=False)  # 上报方幂等键
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    event_type = sa.Column(sa.Text, nullable=False)
    sub_type = sa.Column(sa.Text)
    from_ref = sa.Column(sa.Text, nullable=False)
    to_ref = sa.Column(sa.Text, nullable=False)
    operator = sa.Column(sa.Text, nullable=False)
    operator_version = sa.Column(sa.Text, nullable=False)
    actor = sa.Column(sa.Text, nullable=False)
    actor_user_id = sa.Column(sa.Uuid)
    source = sa.Column(sa.Text, nullable=False, server_default="pipeline")
    input_fingerprint = sa.Column(sa.Text, nullable=False)  # 格式校验（正则）在迁移
    output_fingerprint = sa.Column(sa.Text, nullable=False)  # 格式校验（正则）在迁移
    params_uri = sa.Column(sa.Text)
    payload_hash = sa.Column(sa.Text, nullable=False)
    proof_uri = sa.Column(sa.Text)
    proof_seq = sa.Column(sa.BigInteger)  # mev_proof_chain.seq（软引用，无外键）
    voided = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    void_reason = sa.Column(sa.Text)
    continuity_broken = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    reported_by = sa.Column(sa.Uuid)
    occurred_at = sa.Column(sa.DateTime(timezone=True), nullable=False)  # 分区键
    received_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.PrimaryKeyConstraint("edge_id", "occurred_at", name="pk_lineage_edge"),
        sa.CheckConstraint(
            "event_type IN ('collect','parse','transform','annotate','evaluate','authorize','publish',"
            "'extract','clean','crop','denoise')",
            name="ck_edge_event",
        ),
        sa.CheckConstraint("source IN ('pipeline','agent','manual')", name="ck_edge_source"),
        sa.CheckConstraint("NOT voided OR void_reason IS NOT NULL", name="ck_edge_void"),
        sa.Index("idx_edge_dataset", "dataset_id", "occurred_at"),
        sa.Index("idx_edge_to", "to_ref"),
        sa.Index(
            "idx_edge_no_proof",
            "dataset_id",
            sqlite_where=sa.text("proof_seq IS NULL"),
            postgresql_where=sa.text("proof_seq IS NULL"),
        ),
        sa.Index(
            "idx_edge_broken",
            "dataset_id",
            sqlite_where=sa.text("continuity_broken"),
            postgresql_where=sa.text("continuity_broken"),
        ),
    )


class MevTermDictionary(Base):
    """术语词典：一期自建，二期迁入本体（§4）。gin 模糊检索索引仅在迁移。"""

    __tablename__ = "mev_term_dictionary"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    domain = sa.Column(sa.Text, nullable=False)
    term = sa.Column(sa.Text, nullable=False)  # 原词（归一化前）
    norm_term = sa.Column(sa.Text, nullable=False)  # NFKC、小写、空白折叠
    canonical_term = sa.Column(sa.Text, nullable=False)
    term_type = sa.Column(sa.Text, nullable=False)
    lang = sa.Column(sa.Text, nullable=False, server_default="zh")
    source = sa.Column(sa.Text)
    status = sa.Column(sa.Text, nullable=False, server_default="confirmed")
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("domain", "norm_term", "lang", name="uk_term_norm"),
        sa.CheckConstraint(
            "term_type IN ('material_system','property','test_standard','instrument','process','unit')",
            name="ck_term_type",
        ),
        sa.CheckConstraint("status IN ('confirmed','pending')", name="ck_term_status"),
    )


class MevCredential(Base):
    """来源凭证：主体资质 / 仪器检定 / 文献 DOI / 节点签名（§4）。"""

    __tablename__ = "mev_credential"

    cred_id = sa.Column(sa.Text, primary_key=True)
    subject_type = sa.Column(sa.Text, nullable=False)
    subject_id = sa.Column(sa.Text, nullable=False)
    type = sa.Column(sa.Text, nullable=False)
    payload_uri = sa.Column(sa.Text, nullable=False)
    payload_fingerprint = sa.Column(sa.Text, nullable=False)  # 格式校验（正则）在迁移
    issuer_signature = sa.Column(sa.Text)  # 签发方签名（hex）
    issued_by = sa.Column(sa.Text, nullable=False)
    issued_at = sa.Column(sa.DateTime(timezone=True), nullable=False)
    expires_at = sa.Column(sa.DateTime(timezone=True))
    revoked = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    revoked_at = sa.Column(sa.DateTime(timezone=True))
    revoked_by = sa.Column(sa.Uuid)
    revocation_reason = sa.Column(sa.Text)
    last_verify = sa.Column(sa.JSON)  # 最近一次验签结果缓存
    last_verify_at = sa.Column(sa.DateTime(timezone=True))
    proof_seq = sa.Column(sa.BigInteger)  # 签发事件在存证链上的序号（软引用）
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("subject_id", "type", "payload_fingerprint", name="uk_cred_subject_fp"),
        sa.CheckConstraint(
            "subject_type IN ('dataset','node','org','instrument','literature')", name="ck_cred_subject"
        ),
        sa.CheckConstraint(
            "type IN ('org_qualification','instrument_calibration','literature_doi','node_signature')",
            name="ck_cred_type",
        ),
        sa.CheckConstraint("NOT revoked OR revoked_at IS NOT NULL", name="ck_cred_revoke"),
        sa.Index(
            "idx_cred_expiry",
            "expires_at",
            sqlite_where=sa.text("NOT revoked"),
            postgresql_where=sa.text("NOT revoked"),
        ),
        sa.Index("idx_cred_subject", "subject_id"),
    )


class MevLineageProof(Base):
    """数据级存证记录（PATCH P0 lineage.proof）。

    与事件级存证链 mev_proof_chain 分对象；PG 按 notarized_at 月 RANGE 分区，
    主键为 (proof_id, notarized_at)，SQLite 同模型。只增不改：仅验签回写列可更新。
    """

    __tablename__ = "mev_lineage_proof"

    proof_id = sa.Column(sa.Text, nullable=False)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    dataset_version_no = sa.Column(sa.Integer)
    merkle_root = sa.Column(sa.Text, nullable=False)
    leaf_count = sa.Column(sa.Integer, nullable=False)
    leaf_hashes = sa.Column(sa.JSON)
    leaf_hashes_uri = sa.Column(sa.Text)
    proof_path = sa.Column(sa.JSON, nullable=False)
    signature = sa.Column(sa.Text, nullable=False)
    signer_id = sa.Column(sa.Text, nullable=False)
    tsa_receipt = sa.Column(sa.JSON)
    notarized_by = sa.Column(sa.Text, nullable=False)
    notarized_at = sa.Column(sa.DateTime(timezone=True), nullable=False)
    verify_status = sa.Column(sa.Text, nullable=False, server_default="unverified")
    verified_at = sa.Column(sa.DateTime(timezone=True))
    verify_detail = sa.Column(sa.JSON)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.PrimaryKeyConstraint("proof_id", "notarized_at", name="pk_lineage_proof"),
        sa.UniqueConstraint("dataset_id", "merkle_root", name="uk_lineage_proof_root"),
        sa.CheckConstraint("leaf_count > 0", name="ck_lineage_proof_leaf_count"),
        sa.CheckConstraint("leaf_hashes IS NOT NULL OR leaf_hashes_uri IS NOT NULL", name="ck_lineage_proof_leaves"),
        sa.CheckConstraint("verify_status IN ('unverified','pass','fail','expired')", name="ck_lineage_proof_status"),
        sa.CheckConstraint("verify_status = 'unverified' OR verified_at IS NOT NULL", name="ck_lineage_proof_verified"),
        sa.Index(
            "idx_lineage_proof_not_pass",
            "dataset_id",
            "verify_status",
            sqlite_where=sa.text("verify_status <> 'pass'"),
            postgresql_where=sa.text("verify_status <> 'pass'"),
        ),
        sa.Index("idx_lineage_proof_dataset", "dataset_id", "dataset_version_no"),
    )


class MevLineageCrossCheck(Base):
    """三类证据交叉核验（PATCH P0 lineage.cross_check）。PG 按 occurred_at 月 RANGE 分区。"""

    __tablename__ = "mev_lineage_cross_check"

    check_id = sa.Column(sa.Text, nullable=False)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    record_key = sa.Column(sa.Text)
    evidence_kind = sa.Column(sa.Text, nullable=False)
    evidence_ref = sa.Column(sa.Text, nullable=False)
    compared_field = sa.Column(sa.Text)
    observed = sa.Column(sa.JSON, nullable=False)
    expected = sa.Column(sa.JSON, nullable=False)
    deviation = sa.Column(sa.Numeric(8, 4))
    matched = sa.Column(sa.Boolean)
    tolerance_profile_ver = sa.Column(sa.Text)
    mismatch_detail = sa.Column(sa.JSON)
    rag_hits = sa.Column(sa.JSON)
    verdict = sa.Column(sa.Text, nullable=False)
    evidence_uri = sa.Column(sa.Text, nullable=False)
    checked_by = sa.Column(sa.Text, nullable=False)
    occurred_at = sa.Column(sa.DateTime(timezone=True), nullable=False)

    __table_args__ = (
        sa.PrimaryKeyConstraint("check_id", "occurred_at", name="pk_lineage_cross_check"),
        sa.UniqueConstraint(
            "dataset_id",
            "record_key",
            "evidence_kind",
            "compared_field",
            "occurred_at",
            name="uk_cross_check_dedup",
        ),
        sa.CheckConstraint("evidence_kind IN ('exp_record','calc_log','literature')", name="ck_cross_check_kind"),
        sa.CheckConstraint(
            "verdict IN ('consistent','partial','inconsistent','insufficient')", name="ck_cross_check_verdict"
        ),
        sa.CheckConstraint(
            "tolerance_profile_ver IS NULL OR tolerance_profile_ver <> 'latest'", name="ck_cross_check_tolerance"
        ),
        sa.CheckConstraint("tolerance_profile_ver IS NOT NULL OR matched IS NULL", name="ck_cross_check_matched"),
    )
