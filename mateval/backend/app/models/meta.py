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
        sa.CheckConstraint("dim_l1 IN ('TRU','GEN','REL','REP','AIU')", name="ck_card_dim"),
        sa.CheckConstraint("default_weight > 0 AND default_weight <= 1", name="ck_card_weight"),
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
