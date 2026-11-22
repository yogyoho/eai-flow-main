"""bid_write ORM 模型(批十九 T2,EAI-CUSTOM 2026-11-13)——与 bid_review/models.py
同构镜像(status 状态机+progress+engine_meta JSON);表经 create_all 承接(gateway
启动序 init_db → 本模块经 routers import 注册 metadata,同 bid_review 机制)。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

# 共享 metadata(bug-4303:首版误自建私有 DeclarativeBase,gateway init_db create_all
# 建不出两表——sqlite 测试夹具显式表清单故未暴露;对齐 bid_review/models.py 机制)
from app.extensions.database import Base


def _id() -> str:
    import uuid

    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


class WriteTask(Base):
    """商务写作任务(F1 解析→响应矩阵;生成/预审查面 M1/M2 扩状态)。status:
    created|parsing|extracting|matrix_ready|failed(与 bid_review 状态机同形,
    无 awaiting_confirm——矩阵确认走行级 PATCH 卡点,非任务级门)。"""

    __tablename__ = "bid_write_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(20), default="created", index=True)
    # Delivery lifecycle is orthogonal to the parsing/execution status machine.
    lifecycle: Mapped[str] = mapped_column(String(12), default="active", server_default="active")
    progress: Mapped[dict] = mapped_column(JSON, default=dict)  # {stage, pct, msg}
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    engine_meta: Mapped[dict] = mapped_column(JSON, default=dict)  # {docs, schema_version, model…}
    biz_no: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)  # TBW-YYYYMMDD-NNNN
    project_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    lot_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tender_no: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class MatrixRow(Base):
    """响应矩阵行(F1;设计稿 §四 response_matrix[];(task_id, clause_id) 唯一)。
    strategy/status 人工经 PATCH 卡点推进;conf/verified=抽取置信快照(extract
    fields_conf 同源),blocked=低置信未确认禁入生成(F1 强制标红语义)。"""

    __tablename__ = "bid_write_matrix_rows"
    __table_args__ = (UniqueConstraint("task_id", "clause_id", name="uq_bid_write_matrix_task_clause"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("bid_write_tasks.id"), index=True)
    clause_id: Mapped[str] = mapped_column(String(120))  # 确定性键(matrix.assemble 生成)
    kind: Mapped[str] = mapped_column(String(16))  # ROW_KINDS: attachment|clause|aggregate
    source_path: Mapped[str] = mapped_column(String(80))  # tender.* 路径(contracts.COMMERCIAL_TENDER_SUBSET)
    requirement: Mapped[str] = mapped_column(Text, default="")  # 要求原文摘录(只抄不编)
    star: Mapped[bool] = mapped_column(Boolean, default=False)  # ★条款(禁负偏离直通)
    strategy: Mapped[str] = mapped_column(String(12), default="pending")  # MATRIX_STRATEGIES
    target_section: Mapped[str] = mapped_column(String(120), default="")  # 目标章节(M1 装配消费)
    evidence_refs: Mapped[list] = mapped_column(JSON, default=list)  # P0-4: [{"path","quote","page"}]
    status: Mapped[str] = mapped_column(String(12), default="draft")  # MATRIX_STATUSES
    conf: Mapped[float | None] = mapped_column(Float, nullable=True)  # 模型自报置信(null=未报)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)  # quote 服务端核验(extract.verify_quotes)
    note: Mapped[str] = mapped_column(Text, default="")  # 人工备注(PATCH 卡点 note)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class MaterialEntity(Base):
    """素材实体(F2/P1-α 批廿二;contracts.MATERIAL_ENTITY_TYPES 六类)。verifiable
    不落列=派生 bool(结构化 evidence_refs)(spec「有可佐证附件」面);fields JSON=实体
    自由面(资质有效期/业绩合同额等);owner 库跨任务复用。"""

    __tablename__ = "bid_write_material_entities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    entity_type: Mapped[str] = mapped_column(String(24))  # MATERIAL_ENTITY_TYPES
    name: Mapped[str] = mapped_column(String(255))
    fields: Mapped[dict] = mapped_column(JSON, default=dict)
    evidence_refs: Mapped[list] = mapped_column(JSON, default=list)  # P0-4: [{"path","quote","page"}]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class MaterialProfile(Base):
    """投标主体 profile(F2 单例面;BL bidder_name/legal_rep_name 唯一素材源,
    缺→诚实缺件 BL-001 面)。owner 主键单例。"""

    __tablename__ = "bid_write_material_profiles"

    owner_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class BidWritePolicy(Base):
    """project.policy.* 配置面(P1-β 批廿三;owner 单例,镜像 MaterialProfile 律):
    letter_defaults(函默认值)/tax_rate(税率)/price_adjust_mechanism(调价开关,
    PS-009 命中升 D0 面)。键词汇=schemas.PolicyBody(extra=forbid 422)。"""

    __tablename__ = "bid_write_policies"

    owner_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    policy: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class TaskDocument(Base):
    """正文 AST 存储(批廿八 M2,EAI-CUSTOM;方案 §三 唯一真值=AST)。任务 1:1,
    create_all 承接零迁移(独立新表,不动共享 database.py 迁移段);owner_id 冗余
    列=owner 过滤同矩阵行口径。前端 PUT 幂等全量(编辑锁/version 乐观锁挂后续批)。"""

    __tablename__ = "bid_write_task_documents"

    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("bid_write_tasks.id"), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    ast: Mapped[dict] = mapped_column(JSON, default=dict)
    schema_version: Mapped[str] = mapped_column(String(20), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class BidWriteFormatProfile(Base):
    """招标商务卷格式档案(P0,EAI-CUSTOM 2026-11-15)。任务 1:1,独立新表
    create_all 零迁移;profile JSON 保留目录/标题/表格/占位符/签章位/差距清单,
    profile_hash 用于审批冻结与复现。"""

    __tablename__ = "bid_write_format_profiles"

    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("bid_write_tasks.id"), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    source_doc_id: Mapped[str] = mapped_column(String(255), default="")
    source_name: Mapped[str] = mapped_column(String(255), default="")
    source_sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    schema_version: Mapped[str] = mapped_column(String(20), default="")
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    profile_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class BidWriteDocumentRevision(Base):
    """Immutable document revision frozen at approval submission (批三十二).

    The mutable editor buffer lives in ``bid_write_task_documents``; approval
    consumes only this table.  ``doc_hash`` is the SHA-256 of canonical JSON so
    a changed approved snapshot is detectable.
    """

    __tablename__ = "bid_write_document_revisions"
    __table_args__ = (UniqueConstraint("task_id", "revision_no", name="uq_bid_write_revision_no"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("bid_write_tasks.id"), index=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    revision_no: Mapped[int] = mapped_column(Integer)
    ast: Mapped[dict] = mapped_column(JSON, default=dict)
    schema_version: Mapped[str] = mapped_column(String(20), default="")
    doc_hash: Mapped[str] = mapped_column(String(64), index=True)
    assertion_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="submitted", index=True)  # submitted|approved|rejected|superseded
    approval_instance_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BidWriteRevisionFormatProfile(Base):
    """审批提交时冻结的 FormatProfile(P1,EAI-CUSTOM 2026-11-15)。

    独立表而非给既有 revision 表加列:create_all 承接零迁移。导出只读本快照,
    审批后重新提取任务档案不会改变已提交修订的版式事实。"""

    __tablename__ = "bid_write_revision_format_profiles"

    revision_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("bid_write_document_revisions.id"),
        primary_key=True,
    )
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("bid_write_tasks.id"), index=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    profile_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    schema_version: Mapped[str] = mapped_column(String(20), default="")
    source_sha256: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class BidWriteExport(Base):
    """Successful delivery-package export audit (批三十三).

    Blobs are not stored: the approved revision + fixed manifest inputs reproduce
    the package deterministically.  This row records what was exported, from
    which frozen revision, and the exact bundle hash the user received.
    """

    __tablename__ = "bid_write_exports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("bid_write_tasks.id"), index=True)
    revision_id: Mapped[str] = mapped_column(String(36), ForeignKey("bid_write_document_revisions.id"), index=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    doc_hash: Mapped[str] = mapped_column(String(64))
    bundle_sha256: Mapped[str] = mapped_column(String(64), index=True)
    file_count: Mapped[int] = mapped_column(Integer, default=0)
    total_bytes: Mapped[int] = mapped_column(Integer, default=0)
    watermark: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
