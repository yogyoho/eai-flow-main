"""配置与字典域模型（DDL 文档 §3 meta）。

覆盖表：mev_operator、mev_indicator_card、mev_config_profile、mev_dict_release。

模型层口径（全库统一）：
- ``text[]`` 列一律用 ``sa.JSON``（既定决策；PG 侧迁移 0001 用 jsonb）；
- 正则（``~`` sha256 指纹）与数组子集（``<@`` / ``cardinality``）校验属 PG 方言，仅在迁移 0001
  中实现，模型层省略（SQLite create_all 无法解析这些语法）；
- DEFERRABLE 复合外键仅在迁移中声明（SQLite create_all 不支持）。
"""

import sqlalchemy as sa

from app.db.base import Base


class MevOperator(Base):
    """算子注册表：一个指标的一个实现版本，复合主键 (operator_id, version)（§3）。"""

    __tablename__ = "mev_operator"

    operator_id = sa.Column(sa.Text, primary_key=True)
    version = sa.Column(sa.Text, primary_key=True)
    name = sa.Column(sa.Text, nullable=False)
    dim_scope = sa.Column(sa.JSON, nullable=False)  # 原 text[]；子集校验 ck_operator_dim 在迁移
    input_schema = sa.Column(sa.JSON, nullable=False)
    output_schema = sa.Column(sa.JSON, nullable=False)
    entrypoint = sa.Column(sa.Text, nullable=False)
    image_ref = sa.Column(sa.Text)
    resource_class = sa.Column(sa.Text, nullable=False, server_default="cpu")
    needs_gpu = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    timeout_seconds = sa.Column(sa.Integer, nullable=False, server_default=sa.text("900"))
    status = sa.Column(sa.Text, nullable=False, server_default="draft")
    gray_percent = sa.Column(sa.SmallInteger)
    registered_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    retired_at = sa.Column(sa.DateTime(timezone=True))
    created_by = sa.Column(sa.Uuid, nullable=False)

    __table_args__ = (
        sa.CheckConstraint("resource_class IN ('cpu','gpu','memory','io')", name="ck_operator_resource"),
        sa.CheckConstraint("status IN ('draft','active','gray','retired')", name="ck_operator_status"),
        sa.CheckConstraint("status <> 'gray' OR gray_percent BETWEEN 0 AND 100", name="ck_operator_gray"),
    )


class MevIndicatorCard(Base):
    """指标卡：版本化，发布后冻结；继承字段指向通用指标（§3）。"""

    __tablename__ = "mev_indicator_card"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    indicator_id = sa.Column(sa.Text, nullable=False)
    version = sa.Column(sa.Text, nullable=False)
    dim_l1 = sa.Column(sa.Text, nullable=False)
    dim_l2 = sa.Column(sa.Text, nullable=False)
    name = sa.Column(sa.Text, nullable=False)
    definition = sa.Column(sa.Text, nullable=False)
    formula = sa.Column(sa.Text)
    operator_id = sa.Column(sa.Text)
    operator_version = sa.Column(sa.Text)
    inputs = sa.Column(sa.JSON, nullable=False, default=list)
    value_domain = sa.Column(sa.JSON)
    thresholds = sa.Column(sa.JSON)
    na_rule = sa.Column(sa.Text)
    default_weight = sa.Column(sa.Numeric(6, 4), nullable=False, server_default=sa.text("0.1000"))
    base_indicator_id = sa.Column(sa.Text)
    base_version = sa.Column(sa.Text)
    is_key = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    evaluation_level = sa.Column(sa.Text, nullable=False, server_default="dataset")
    sampling_mode = sa.Column(sa.Text, nullable=False, server_default="full")
    applicability = sa.Column(sa.JSON)
    audit_level = sa.Column(sa.Text, nullable=False, server_default="none")
    status = sa.Column(sa.Text, nullable=False, server_default="draft")
    published_at = sa.Column(sa.DateTime(timezone=True))
    deprecated_at = sa.Column(sa.DateTime(timezone=True))
    created_by = sa.Column(sa.Uuid, nullable=False)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("indicator_id", "version", name="uk_card_indicator"),
        sa.ForeignKeyConstraint(
            ["operator_id", "operator_version"],
            ["mev_operator.operator_id", "mev_operator.version"],
            name="fk_card_operator",  # 迁移中为 DEFERRABLE INITIALLY DEFERRED
        ),
        sa.ForeignKeyConstraint(
            ["base_indicator_id", "base_version"],
            ["mev_indicator_card.indicator_id", "mev_indicator_card.version"],
            name="fk_card_base",
        ),
        sa.CheckConstraint("dim_l1 IN ('TRU','GEN','REL','REP','AIU','DOC')", name="ck_card_dim"),
        sa.CheckConstraint("default_weight > 0 AND default_weight <= 1", name="ck_card_weight"),
        sa.CheckConstraint("evaluation_level IN ('record','dataset')", name="ck_card_eval_level"),
        sa.CheckConstraint("sampling_mode IN ('full','sample')", name="ck_card_sampling"),
        sa.CheckConstraint("audit_level IN ('none','sampled','mandatory')", name="ck_card_audit"),
        sa.CheckConstraint("status IN ('draft','published','deprecated')", name="ck_card_status"),
        sa.CheckConstraint(
            "status <> 'published' OR (operator_id IS NOT NULL AND published_at IS NOT NULL)",
            name="ck_card_publish",
        ),
        sa.Index("idx_card_dim", "dim_l1", "status"),
    )


class MevConfigProfile(Base):
    """配置集：权重 / 阈值 / 容差 / 规则集 / 检测器 / 价值权重 / 门控共用一张表（§3）。"""

    __tablename__ = "mev_config_profile"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    profile_type = sa.Column(sa.Text, nullable=False)
    profile_id = sa.Column(sa.Text, nullable=False)
    version = sa.Column(sa.Text, nullable=False)
    domain = sa.Column(sa.Text)
    scenario = sa.Column(sa.Text)
    payload = sa.Column(sa.JSON, nullable=False)
    payload_hash = sa.Column(sa.Text, nullable=False)  # 格式校验 ck_profile_hash（正则）在迁移
    change_note = sa.Column(sa.Text)
    status = sa.Column(sa.Text, nullable=False, server_default="draft")
    created_by = sa.Column(sa.Uuid, nullable=False)
    submitted_by = sa.Column(sa.Uuid)
    submitted_at = sa.Column(sa.DateTime(timezone=True))
    approved_by = sa.Column(sa.Uuid)
    approved_at = sa.Column(sa.DateTime(timezone=True))
    reject_reason = sa.Column(sa.Text)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("profile_type", "profile_id", "version", name="uk_profile_type_id_ver"),
        sa.UniqueConstraint("profile_id", "version", name="uk_profile_id_ver"),  # 供复合外键引用
        sa.CheckConstraint(
            "profile_type IN ('weight','threshold','tolerance','rule_set','detector','value_weight','gate')",
            name="ck_profile_type",
        ),
        sa.CheckConstraint(
            "status IN ('draft','pending','published','rejected','deprecated')",
            name="ck_profile_status",
        ),
        sa.CheckConstraint(
            "status <> 'published' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)",
            name="ck_profile_publish",
        ),
        sa.Index("idx_profile_type_status", "profile_type", "domain", "status"),
    )


class MevDictRelease(Base):
    """指标字典版本：一次发布的一组指标卡快照（§3）。"""

    __tablename__ = "mev_dict_release"

    dict_ver = sa.Column(sa.Text, primary_key=True)
    cards = sa.Column(sa.JSON, nullable=False, default=list)
    cards_hash = sa.Column(sa.Text, nullable=False)  # 格式校验（正则）在迁移
    note = sa.Column(sa.Text)
    status = sa.Column(sa.Text, nullable=False, server_default="published")
    published_by = sa.Column(sa.Uuid, nullable=False)
    published_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (sa.CheckConstraint("status IN ('published','deprecated')", name="ck_dict_status"),)


class MevClauseRegistry(Base):
    """P-19 标准条款台账：pending 整行锁定；删除只允许 deprecated，不物理删除。"""

    __tablename__ = "mev_clause_registry"

    clause_id = sa.Column(sa.Text, primary_key=True)
    standard_id = sa.Column(sa.Text, nullable=False)
    standard_version = sa.Column(sa.Text, nullable=False)
    dimension = sa.Column(sa.Text, nullable=False)  # document / data_quality / model_application
    sub_indicator = sa.Column(sa.Text, nullable=False)
    intent = sa.Column(sa.Text, nullable=False)
    source_ref = sa.Column(sa.Text)
    note = sa.Column(sa.Text)
    status = sa.Column(sa.Text, nullable=False, server_default="pending")
    verified_by = sa.Column(sa.Uuid)
    verified_at = sa.Column(sa.DateTime(timezone=True))
    created_by = sa.Column(sa.Uuid, nullable=False)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint(
            "dimension IN ('document','data_quality','model_application')",
            name="ck_clause_dimension",
        ),
        sa.CheckConstraint(
            "status IN ('pending','mapped','verified','deprecated')",
            name="ck_clause_status",
        ),
        sa.CheckConstraint(
            "status <> 'verified' OR (source_ref IS NOT NULL AND trim(source_ref) <> '')",
            name="ck_clause_verified",
        ),
        sa.Index("idx_clause_standard", "standard_id", "standard_version", "status"),
        sa.Index("idx_clause_dimension", "dimension", "status"),
    )


class MevClauseIndicatorMap(Base):
    """条款 → 指标卡映射：primary 至少一条，supporting 可选；版本空串表示指标卡尚未登记。"""

    __tablename__ = "mev_clause_indicator_map"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    clause_id = sa.Column(sa.Text, sa.ForeignKey("mev_clause_registry.clause_id"), nullable=False)
    indicator_id = sa.Column(sa.Text, nullable=False)
    indicator_version = sa.Column(sa.Text, nullable=False, server_default="")
    relation = sa.Column(sa.Text, nullable=False)  # primary / supporting
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.UniqueConstraint("clause_id", "indicator_id", "indicator_version", "relation", name="uk_clause_indicator"),
        sa.CheckConstraint("relation IN ('primary','supporting')", name="ck_clause_map_relation"),
    )


class MevSamplingPlan(Base):
    """P-20 抽样方案：版本化，发布后冻结；只有 published 可被评价任务引用。"""

    __tablename__ = "mev_sampling_plan"

    plan_id = sa.Column(sa.Text, primary_key=True)
    version = sa.Column(sa.Text, primary_key=True)
    name = sa.Column(sa.Text, nullable=False)
    domain = sa.Column(sa.Text)
    dataset_id = sa.Column(sa.Text)
    linked_indicator = sa.Column(sa.Text)
    sampling_method = sa.Column(sa.Text, nullable=False, server_default="stratified_random")
    round_no = sa.Column(sa.Text)
    strata_dimensions = sa.Column(sa.JSON, nullable=False, default=list)
    strata = sa.Column(sa.JSON, nullable=False, default=list)
    key_items = sa.Column(sa.JSON, nullable=False, default=list)
    population_size = sa.Column(sa.Integer)
    confidence = sa.Column(sa.Numeric(4, 3), nullable=False)
    margin = sa.Column(sa.Numeric(4, 3), nullable=False)
    min_per_stratum = sa.Column(sa.Integer, nullable=False, server_default=sa.text("30"))
    extra_samples = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    sample_size = sa.Column(sa.Integer, nullable=False)
    total_samples = sa.Column(sa.Integer, nullable=False)
    status = sa.Column(sa.Text, nullable=False, server_default="draft")
    note = sa.Column(sa.Text)
    created_by = sa.Column(sa.Uuid, nullable=False)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    submitted_by = sa.Column(sa.Uuid)
    submitted_at = sa.Column(sa.DateTime(timezone=True))
    reviewed_by = sa.Column(sa.Uuid)
    reviewed_at = sa.Column(sa.DateTime(timezone=True))
    review_note = sa.Column(sa.Text)

    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('draft','in_review','published','rejected','deprecated')",
            name="ck_sampling_status",
        ),
        sa.CheckConstraint(
            "sampling_method IN ('stratified_random','simple_random')",
            name="ck_sampling_method",
        ),
        sa.CheckConstraint("confidence IN (0.900, 0.950, 0.990)", name="ck_sampling_confidence"),
        sa.CheckConstraint("margin > 0 AND margin <= 0.5", name="ck_sampling_margin"),
        sa.CheckConstraint(
            "sample_size >= 0 AND extra_samples >= 0 AND total_samples = sample_size + extra_samples",
            name="ck_sampling_counts",
        ),
        sa.CheckConstraint(
            "status <> 'published' OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="ck_sampling_published",
        ),
        sa.Index("idx_sampling_status", "status", "domain"),
    )


class MevSamplingRun(Base):
    """P-20 抽样执行记录：按已发布方案从最新数据快照选样并核查关键项。"""

    __tablename__ = "mev_sampling_run"

    run_id = sa.Column(sa.Text, primary_key=True)
    plan_id = sa.Column(sa.Text, nullable=False)
    plan_version = sa.Column(sa.Text, nullable=False)
    dataset_id = sa.Column(sa.Text, nullable=False)
    task_id = sa.Column(sa.Text)
    snapshot_id = sa.Column(sa.Text)
    sample_size = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    selected_keys = sa.Column(sa.JSON, nullable=False, default=list)
    strata_summary = sa.Column(sa.JSON, nullable=False, default=list)
    key_item_results = sa.Column(sa.JSON, nullable=False, default=list)
    status = sa.Column(sa.Text, nullable=False, server_default="completed")
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("status IN ('completed','failed')", name="ck_sampling_run_status"),
        sa.Index("idx_sampling_run_task", "task_id", "created_at"),
        sa.Index("idx_sampling_run_dataset", "dataset_id", "created_at"),
    )


class MevPlugin(Base):
    """P-21 插件登记：只存 manifest/代码包地址/回归结果，不执行代码；版本不可覆盖。"""

    __tablename__ = "mev_plugin"

    plugin_id = sa.Column(sa.Text, primary_key=True)
    version = sa.Column(sa.Text, primary_key=True)
    name = sa.Column(sa.Text, nullable=False)
    kind = sa.Column(sa.Text, nullable=False)
    status = sa.Column(sa.Text, nullable=False, server_default="parsed")
    generated_by = sa.Column(sa.Text, nullable=False, server_default="human")
    author = sa.Column(sa.Text)
    description = sa.Column(sa.Text)
    manifest = sa.Column(sa.JSON, nullable=False, default=dict)
    code_uri = sa.Column(sa.Text)
    code_digest = sa.Column(sa.Text)
    signature = sa.Column(sa.Text)
    sandbox = sa.Column(sa.JSON, nullable=False, default=dict)
    reviewed_by = sa.Column(sa.Uuid)
    reviewed_at = sa.Column(sa.DateTime(timezone=True))
    review_note = sa.Column(sa.Text)
    published_at = sa.Column(sa.DateTime(timezone=True))
    retired_at = sa.Column(sa.DateTime(timezone=True))
    retire_reason = sa.Column(sa.Text)
    created_by = sa.Column(sa.Uuid, nullable=False)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.CheckConstraint("kind IN ('parser','validator','detector','adapter')", name="ck_plugin_kind"),
        sa.CheckConstraint(
            "status IN ('parsed','in_review','reviewed','regression_failed',"
            "'regression_passed','published','retired','rejected')",
            name="ck_plugin_status",
        ),
        sa.CheckConstraint("generated_by IN ('human','llm')", name="ck_plugin_generated_by"),
        sa.CheckConstraint(
            "status NOT IN ('published','regression_passed') OR reviewed_at IS NOT NULL",
            name="ck_plugin_publish",
        ),
        sa.Index("idx_plugin_kind_status", "kind", "status"),
        sa.Index("idx_plugin_generated", "generated_by", "status"),
    )


class MevPluginRegression(Base):
    """插件回归回传记录：最新一次决定发布门禁。"""

    __tablename__ = "mev_plugin_regression"

    id = sa.Column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    plugin_id = sa.Column(sa.Text, nullable=False)
    version = sa.Column(sa.Text, nullable=False)
    suite_id = sa.Column(sa.Text, nullable=False)
    total = sa.Column(sa.Integer, nullable=False)
    passed = sa.Column(sa.Integer, nullable=False)
    failed = sa.Column(sa.Integer, nullable=False)
    passed_rate = sa.Column(sa.Numeric(5, 4), nullable=False)
    duration_seconds = sa.Column(sa.Numeric(8, 2))
    detail = sa.Column(sa.JSON, nullable=False, default=list)
    run_by = sa.Column(sa.Uuid)
    run_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["plugin_id", "version"],
            ["mev_plugin.plugin_id", "mev_plugin.version"],
            name="fk_plugin_regression",
        ),
        sa.CheckConstraint(
            "total >= 0 AND passed >= 0 AND failed >= 0 AND passed + failed = total", name="ck_plugin_regression_counts"
        ),
        sa.CheckConstraint("passed_rate >= 0 AND passed_rate <= 1", name="ck_plugin_regression_rate"),
        sa.Index("idx_plugin_regression", "plugin_id", "version", "run_at"),
    )


class MevModelRegistry(Base):
    """P-27 模型注册：版本不可覆盖；同一产物指纹不可重复注册。"""

    __tablename__ = "mev_model_registry"

    model_id = sa.Column(sa.Text, primary_key=True)
    version = sa.Column(sa.Text, primary_key=True)
    name = sa.Column(sa.Text, nullable=False)
    kind = sa.Column(sa.Text)
    training_job_ref = sa.Column(sa.Text)
    training_data_ref = sa.Column(sa.Text)
    test_split_id = sa.Column(sa.Text)
    artifact_uri = sa.Column(sa.Text)
    artifact_digest = sa.Column(sa.Text, nullable=False)
    metrics = sa.Column(sa.JSON, nullable=False, default=dict)
    ece = sa.Column(sa.Numeric(6, 4))
    brier = sa.Column(sa.Numeric(6, 4))
    rule_consistency = sa.Column(sa.Numeric(6, 4))
    usage_mode = sa.Column(sa.Text, nullable=False, server_default="assistant")
    status = sa.Column(sa.Text, nullable=False, server_default="draft")
    created_by = sa.Column(sa.Uuid)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    published_at = sa.Column(sa.DateTime(timezone=True))
    retired_at = sa.Column(sa.DateTime(timezone=True))

    __table_args__ = (
        sa.UniqueConstraint("artifact_digest", name="uk_model_digest"),
        sa.CheckConstraint("usage_mode IN ('primary','assistant')", name="ck_model_usage_mode"),
        sa.CheckConstraint("status IN ('draft','evaluated','published','retired')", name="ck_model_status"),
        sa.CheckConstraint(
            "status <> 'published' OR (ece IS NOT NULL AND published_at IS NOT NULL)", name="ck_model_publish"
        ),
        sa.CheckConstraint("usage_mode <> 'primary' OR (ece IS NOT NULL AND ece <= 0.08)", name="ck_model_primary"),
        sa.Index("idx_model_usage", "usage_mode", "status"),
    )


class MevModelEval(Base):
    """P-27 模型评估记录（append-only）：ECE / Brier / 规则一致率。"""

    __tablename__ = "mev_model_eval"

    eval_id = sa.Column(sa.Text, primary_key=True)
    model_id = sa.Column(sa.Text, nullable=False)
    version = sa.Column(sa.Text, nullable=False)
    test_split_id = sa.Column(sa.Text)
    metrics = sa.Column(sa.JSON, nullable=False, default=dict)
    calibration_curve = sa.Column(sa.JSON, nullable=False, default=list)
    ece = sa.Column(sa.Numeric(6, 4), nullable=False)
    brier = sa.Column(sa.Numeric(6, 4))
    rule_consistency = sa.Column(sa.Numeric(6, 4))
    passed = sa.Column(sa.Boolean, nullable=False, server_default=sa.false())
    evaluated_by = sa.Column(sa.Uuid)
    evaluated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["model_id", "version"],
            ["mev_model_registry.model_id", "mev_model_registry.version"],
            name="fk_model_eval",
        ),
        sa.CheckConstraint("ece >= 0 AND ece <= 1", name="ck_model_eval_ece"),
        sa.Index("idx_model_eval", "model_id", "version", "evaluated_at"),
    )


class MevDictItem(Base):
    """通用分类数据字典（单表多类目）：领域/分级/等级/凭证类型等枚举的中文目录。

    - 业务表存 `item_code`（ASCII 码，与既有枚举值兼容），展示层取 `item_label`（中文）；
    - 新增字典分类 = 在 `dictitems.DICT_TYPES` 常量登记 + 本表补行，无需加表。
    """

    __tablename__ = "mev_dict_item"

    dict_type = sa.Column(sa.Text, nullable=False)  # 字典分类代码（domain / data_class / grade ...）
    item_code = sa.Column(sa.Text, nullable=False)  # 项代码（业务存储值，如 frontier / high_value / A）
    item_label = sa.Column(sa.Text, nullable=False)  # 中文显示名
    parent_code = sa.Column(sa.Text)  # 可选父级代码（级联字典预留）
    sort_no = sa.Column(sa.Integer, nullable=False, server_default=sa.text("0"))
    enabled = sa.Column(sa.Boolean, nullable=False, server_default=sa.true())
    remark = sa.Column(sa.Text)
    created_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    updated_at = sa.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())

    __table_args__ = (
        sa.PrimaryKeyConstraint("dict_type", "item_code", name="pk_dict_item"),
        sa.Index("idx_dict_type_enabled", "dict_type", "enabled"),
    )
