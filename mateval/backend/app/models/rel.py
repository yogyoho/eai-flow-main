"""可靠性与复现域模型（DDL 文档 §5.3 rel / repro）。

覆盖表：mev_rel_check、mev_rel_violation、mev_reference_value、mev_unit_conversion、
mev_repro_snapshot、mev_repro_task、mev_repro_deviation。

模型层不表达（仅在迁移 0001）：mev_rel_violation 的 RANGE 月分区、默认分区、序列
mev_rel_violation_seq。
"""

import sqlalchemy as sa

from app.db.base import Base


class MevRelCheck(Base):
    """可靠性校核任务（§5.3）。checks 列（原 text[]）的子集校验 ck_rel_checks 在迁移。"""

    __tablename__ = "mev_rel_check"

    check_id = sa.Column(sa.Text, primary_key=True)
    eval_task_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_task.task_id"))
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    dataset_fingerprint = sa.Column(sa.Text, nullable=False)
    rule_set_id = sa.Column(sa.Text, nullable=False)
    rule_set_version = sa.Column(sa.Text, nullable=False)
    checks = sa.Column(sa.JSON, nullable=False)
    status = sa.Column(sa.Text, nullable=False, server_default="pending")
    total_records = sa.Column(sa.BigInteger)
    checked_records = sa.Column(sa.BigInteger)
    snapshot_id = sa.Column(sa.Text)  # 二期：表格扫描所用数据快照
    violation_count_error = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    violation_count_warn = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    score = sa.Column(sa.Numeric(6, 4))
    reason = sa.Column(sa.Text)
    evidence_uri = sa.Column(sa.Text)
    error_code = sa.Column(sa.Text)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    finished_at = sa.Column(sa.DateTime(timezone=True))

    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["rule_set_id", "rule_set_version"],
            ["mev_config_profile.profile_id", "mev_config_profile.version"],
            name="fk_rel_rule_set",
        ),
        sa.CheckConstraint(
            "status IN ('pending','running','succeeded','failed','cancelled','not_evaluable')",
            name="ck_rel_status",
        ),
        sa.Index("idx_rel_dataset", "dataset_id", sa.text("created_at DESC")),
    )


class MevRelViolation(Base):
    """可靠性违规明细：RANGE 月分区与序列仅在迁移（§5.3）。"""

    __tablename__ = "mev_rel_violation"

    # 序列默认值在迁移（DEFAULT nextval）；SQLite 测试需显式提供主键值
    violation_id = sa.Column(sa.BigInteger, nullable=False)
    check_id = sa.Column(sa.Text, sa.ForeignKey("mev_rel_check.check_id"), nullable=False)
    dataset_id = sa.Column(sa.Text, nullable=False)
    rule_id = sa.Column(sa.Text, nullable=False)
    rule_set_version = sa.Column(sa.Text, nullable=False)
    severity = sa.Column(sa.Text, nullable=False)
    field_path = sa.Column(sa.Text)
    record_fingerprint = sa.Column(sa.Text)
    observed = sa.Column(sa.JSON)
    expected = sa.Column(sa.JSON)
    message = sa.Column(sa.Text)
    evidence_uri = sa.Column(sa.Text)
    occurred_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())  # 分区键

    __table_args__ = (
        sa.PrimaryKeyConstraint("violation_id", "occurred_at", name="pk_rel_violation"),
        sa.CheckConstraint("severity IN ('error','warn')", name="ck_violation_sev"),
        sa.Index("idx_violation_ds", "dataset_id", sa.text("occurred_at DESC")),
        sa.Index("idx_violation_rule", "check_id", "rule_id"),
    )


class MevReferenceValue(Base):
    """标准参考值库（含不确定度），按领域建设（§5.3）。"""

    __tablename__ = "mev_reference_value"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    domain = sa.Column(sa.Text, nullable=False)
    material_system = sa.Column(sa.Text, nullable=False)
    property = sa.Column(sa.Text, nullable=False)  # 性能/成分指标
    value = sa.Column(sa.Numeric, nullable=False)
    uncertainty = sa.Column(sa.Numeric)
    unit = sa.Column(sa.Text, nullable=False)
    conditions = sa.Column(sa.JSON, nullable=False, default=dict)  # 温度、应变率等试验条件
    template_field = sa.Column(sa.Text)  # 对应模板字段路径
    source_type = sa.Column(sa.Text, nullable=False)
    source_ref = sa.Column(sa.Text, nullable=False)  # 标准号或 DOI
    valid_from = sa.Column(sa.Date)
    valid_to = sa.Column(sa.Date)
    created_by = sa.Column(sa.Uuid, nullable=False)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("domain", "material_system", "property", "source_ref", "conditions", name="uk_ref_value"),
        sa.CheckConstraint(
            "source_type IN ('standard','handbook','cert_ref_material','literature')",
            name="ck_ref_source",
        ),
        sa.Index("idx_ref_lookup", "domain", "material_system", "property"),
    )


class MevUnitConversion(Base):
    """单位换算：to = from * factor + offset，可种子化（§5.3）。"""

    __tablename__ = "mev_unit_conversion"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    dimension = sa.Column(sa.Text, nullable=False)  # 量纲：length / temperature / stress …
    from_unit = sa.Column(sa.Text, nullable=False)
    to_unit = sa.Column(sa.Text, nullable=False)
    factor = sa.Column(sa.Numeric, nullable=False)
    offset = sa.Column(sa.Numeric, nullable=False, server_default=sa.text("0"))

    __table_args__ = (sa.UniqueConstraint("dimension", "from_unit", "to_unit", name="uk_unit_conv"),)


class MevReproSnapshot(Base):
    """复现八要素快照（§5.3）。"""

    __tablename__ = "mev_repro_snapshot"

    snapshot_id = sa.Column(sa.Text, primary_key=True)
    dataset_id = sa.Column(sa.Text, sa.ForeignKey("mev_dataset.dataset_id"), nullable=False)
    dataset_fingerprint = sa.Column(sa.Text, nullable=False)
    template_ref = sa.Column(sa.Text)  # P-16：general@1.0 / vasp@2.1 / qe@1.4；历史行 NULL
    elements = sa.Column(sa.JSON, nullable=False)  # 每项 {present, uri, fingerprint, note, value}
    completeness = sa.Column(sa.Numeric(4, 3), nullable=False)
    missing_elements = sa.Column(sa.JSON, nullable=False, default=list)  # 原 text[]
    image_ref = sa.Column(sa.Text)  # 运行镜像 digest
    script_uri = sa.Column(sa.Text)
    random_seed = sa.Column(sa.Text)
    env_uri = sa.Column(sa.Text)  # 软件环境锁定文件
    bundle_uri = sa.Column(sa.Text)  # 八要素打包对象
    bundle_fingerprint = sa.Column(sa.Text, nullable=False)
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("dataset_id", "bundle_fingerprint", name="uk_repro_snap"),
        sa.CheckConstraint("completeness BETWEEN 0 AND 1", name="ck_repro_completeness"),
    )


class MevReproTask(Base):
    """复现任务（§5.3）。"""

    __tablename__ = "mev_repro_task"

    task_id = sa.Column(sa.Text, primary_key=True)
    snapshot_id = sa.Column(sa.Text, sa.ForeignKey("mev_repro_snapshot.snapshot_id"), nullable=False)
    dataset_id = sa.Column(sa.Text, nullable=False)  # 冗余；无外键（DDL 原样）
    eval_task_id = sa.Column(sa.Text, sa.ForeignKey("mev_eval_task.task_id"))
    tolerance_profile_id = sa.Column(sa.Text, nullable=False)
    tolerance_profile_version = sa.Column(sa.Text, nullable=False)
    executor = sa.Column(sa.Text, nullable=False)
    node_id = sa.Column(sa.Text)  # executor=node 时必填
    sample_ratio = sa.Column(sa.Numeric(5, 4), nullable=False, server_default=sa.text("0.2000"))
    timeout_minutes = sa.Column(sa.Integer, nullable=False, server_default=sa.text("120"))
    status = sa.Column(sa.Text, nullable=False, server_default="pending")
    executor_ref = sa.Column(sa.Text)  # 沙箱句柄 / 节点执行号 / 离线包号
    progress = sa.Column(sa.Numeric(5, 2), nullable=False, server_default=sa.text("0"))
    heartbeat_at = sa.Column(sa.DateTime(timezone=True))
    # 二期：节点执行租约（§3.3）。lease_owner 记录领取方，过期可被回收重派。
    lease_owner = sa.Column(sa.Text)
    lease_expires_at = sa.Column(sa.DateTime(timezone=True))
    lease_renewals = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    success_rate = sa.Column(sa.Numeric(4, 3))
    deviation_mean = sa.Column(sa.Numeric(10, 6))
    deviations = sa.Column(sa.JSON, nullable=False, default=list)  # 汇总；逐条见 MevReproDeviation
    failure_taxonomy = sa.Column(sa.JSON, nullable=False, default=list)  # 原 text[]；子集校验在迁移
    verdict = sa.Column(sa.Text)
    result_uri = sa.Column(sa.Text)
    result_fingerprint = sa.Column(sa.Text)
    # REP-01 声明-实际强校验：执行器回传的实际环境画像（迁移 0026）。
    # 未回传（旧任务 / 供给器路径）为 NULL，算子如实判"不可比"，不伪造一致性。
    actual_image_ref = sa.Column(sa.Text)
    actual_env_fingerprint = sa.Column(sa.Text)
    failure_reason = sa.Column(sa.Text)
    temporal_workflow_id = sa.Column(sa.Text)
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    started_at = sa.Column(sa.DateTime(timezone=True))
    finished_at = sa.Column(sa.DateTime(timezone=True))

    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["tolerance_profile_id", "tolerance_profile_version"],
            ["mev_config_profile.profile_id", "mev_config_profile.version"],
            name="fk_repro_tolerance_profile",
        ),
        sa.CheckConstraint("executor IN ('sandbox','node','offline')", name="ck_repro_executor"),
        sa.CheckConstraint("executor <> 'node' OR node_id IS NOT NULL", name="ck_repro_node"),
        sa.CheckConstraint("sample_ratio BETWEEN 0.05 AND 1", name="ck_repro_ratio"),
        sa.CheckConstraint(
            "status IN ('pending','dispatched','running','succeeded','failed','timeout','not_evaluable','cancelled')",
            name="ck_repro_status",
        ),
        sa.CheckConstraint(
            "verdict IS NULL OR verdict IN ('excellent','good','pass','fail','not_evaluable')",
            name="ck_repro_verdict",
        ),
        sa.Index("idx_repro_dataset", "dataset_id", sa.text("created_at DESC")),
        sa.Index("idx_repro_status", "status", "created_at"),
        sa.Index(
            "uk_repro_active",
            "snapshot_id",
            unique=True,
            sqlite_where=sa.text("status IN ('pending','dispatched','running')"),
            postgresql_where=sa.text("status IN ('pending','dispatched','running')"),
        ),
    )


class MevReproDeviation(Base):
    """复现逐条偏差（§5.3）。"""

    __tablename__ = "mev_repro_deviation"

    task_id = sa.Column(sa.Text, sa.ForeignKey("mev_repro_task.task_id"), nullable=False)
    record_fingerprint = sa.Column(sa.Text, nullable=False)
    metric = sa.Column(sa.Text, nullable=False)
    original_value = sa.Column(sa.Numeric)
    reproduced_value = sa.Column(sa.Numeric)
    tolerance = sa.Column(sa.Numeric)
    within_tolerance = sa.Column(sa.Boolean)

    __table_args__ = (sa.PrimaryKeyConstraint("task_id", "record_fingerprint", "metric", name="pk_repro_deviation"),)
