"""Database connection and session management for extensions module."""

import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import asyncpg
from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.extensions.config import get_extensions_config

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """SQLAlchemy declarative base."""

    pass


# Global engine and session factory
_engine = None
_session_factory = None
_engine_lock = asyncio.Lock()
_initialized = False


async def _create_engine_with_retry(max_retries: int = 5, delay: float = 1.0):
    """Create engine with retry logic for when database is not ready yet."""
    import asyncpg

    config = get_extensions_config()
    last_error = None

    for attempt in range(max_retries):
        try:
            engine = create_async_engine(
                config.database.url,
                echo=False,
                pool_size=20,
                max_overflow=40,
                pool_pre_ping=True,
                pool_recycle=900,
                connect_args={
                    "server_settings": {"jit": "off"},
                    "timeout": 30,
                    "command_timeout": 120,
                },
            )
            try:
                async with engine.connect() as conn:
                    await asyncio.wait_for(conn.execute(text("SELECT 1")), timeout=5)
                logger.info("Database engine created and connected successfully")
                return engine
            except (TimeoutError, Exception) as e:
                last_error = e
                logger.warning("Database engine created but connection test failed (attempt %d/%d): %s", attempt + 1, max_retries, e)
                await engine.dispose()
                if attempt < max_retries - 1:
                    await asyncio.sleep(delay * (attempt + 1))
                else:
                    raise
        except (ConnectionRefusedError, OSError, asyncpg.exceptions.PostgresConnectionError) as e:
            last_error = e
            logger.warning("Failed to create database engine (attempt %d/%d): %s", attempt + 1, max_retries, e)
            if attempt < max_retries - 1:
                await asyncio.sleep(delay * (attempt + 1))
        except Exception as e:
            last_error = e
            logger.error("Unexpected error creating database engine: %s", e)
            raise

    # If all retries failed, create engine anyway and let it handle connection errors at runtime
    logger.error("All database connection retries failed, creating engine anyway: %s", last_error)
    engine = create_async_engine(
        config.database.url,
        echo=False,
        pool_size=20,
        max_overflow=40,
        pool_pre_ping=True,
        pool_recycle=900,
        connect_args={
            "server_settings": {"jit": "off"},
            "timeout": 30,
            "command_timeout": 120,
        },
    )
    return engine


async def init_engine():
    """Initialize the database engine with retry logic. Call this at startup."""
    global _engine, _session_factory, _initialized

    async with _engine_lock:
        if _initialized:
            return

        _engine = await _create_engine_with_retry(max_retries=3, delay=1.0)
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        _initialized = True


def get_engine():
    """Get or create the async engine (synchronous)."""
    global _engine
    if _engine is None:
        raise RuntimeError("Database engine not initialized. Call init_engine() first.")
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Get or create the session factory."""
    global _session_factory
    if _session_factory is None:
        raise RuntimeError("Session factory not initialized. Call init_engine() first.")
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Get database session (dependency for FastAPI).

    Uses the shared engine pool (pool_pre_ping handles stale connections).
    No per-request SELECT 1 — pool_pre_ping already validates on checkout.
    """
    global _engine, _session_factory

    # Ensure engine is initialized
    if _engine is None or _session_factory is None:
        await init_engine()

    connection_error_types = (
        OperationalError,
        InterfaceError,
        asyncpg.PostgresConnectionError,
        OSError,
        ConnectionError,
    )

    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except HTTPException:
            await session.rollback()
            raise
        except connection_error_types as exc:
            await session.rollback()
            logger.warning("Extensions database session failed, refreshing engine: %s", exc)
            await close_db()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Extensions database is unavailable",
            ) from exc
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def get_db_context() -> AsyncGenerator[AsyncSession, None]:
    """Get database session as context manager (reuses shared engine pool)."""
    global _engine, _session_factory

    if _engine is None or _session_factory is None:
        await init_engine()

    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """Initialize database tables."""
    # Ensure engine is initialized first
    if _engine is None:
        await init_engine()
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


# EAI-CUSTOM (P5 ledger A, plan 2026-09-04-geo-p5-orepack Task 1): gsb_run_history
# parse/redact 互斥的部分唯一索引迁移。行级 has_running_run 守卫是 check-then-insert，
# 两并发批次可同时过检后各落一条 running parse（双 run 重复 OCR）——索引在 DB 层收口。
# 常量提升到模块级是为了测试可直取 DDL（sqlite 3.8+ 原生支持 partial index，语义可在
# 测试库实测；PG 实跑验证留 T8）。迁移在 PG 上执行（见 migrate_db 内 gsb_run_history 段）。
_GSB_RUN_RUNNING_DEDUP_SQL = text("""
    DELETE FROM gsb_run_history
     WHERE status = 'running'
       AND run_type IN ('parse', 'redact')
       AND document_id IS NOT NULL
       AND id NOT IN (
           SELECT keep_id FROM (
               SELECT id AS keep_id,
                      ROW_NUMBER() OVER (PARTITION BY document_id ORDER BY created_at DESC, id DESC) AS rn
                 FROM gsb_run_history
                WHERE status = 'running'
                  AND run_type IN ('parse', 'redact')
                  AND document_id IS NOT NULL
           ) ranked
          WHERE rn = 1
       )
""")
_GSB_RUN_RUNNING_UQ_DDL = "CREATE UNIQUE INDEX IF NOT EXISTS uq_gsb_run_running ON gsb_run_history(document_id) WHERE status='running' AND run_type IN ('parse','redact')"


async def migrate_db() -> None:
    """Run lightweight column migrations for existing tables."""
    # Ensure engine is initialized first
    if _engine is None:
        await init_engine()
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.execute(text("ALTER TABLE departments ADD COLUMN IF NOT EXISTS description VARCHAR(1000)"))

        # === RBAC Enhancement Migration ===
        # 1. Add columns to roles table
        await conn.execute(text("ALTER TABLE roles ADD COLUMN IF NOT EXISTS level INTEGER DEFAULT 10"))
        await conn.execute(text("ALTER TABLE roles ADD COLUMN IF NOT EXISTS parent_role_id UUID REFERENCES roles(id)"))
        await conn.execute(text("ALTER TABLE roles ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP NOT NULL DEFAULT NOW()"))
        # EAI-CUSTOM (标签池 A): 用户显式标签列
        await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS tags VARCHAR[]"))
        # 收口早前 TEXT[] 版建的列（幂等:VARCHAR[]→VARCHAR[] 为 no-op）
        await conn.execute(text("ALTER TABLE users ALTER COLUMN tags TYPE VARCHAR[] USING tags::varchar[]"))
        # EAI-CUSTOM: module nav visibility
        await conn.execute(text("ALTER TABLE roles ADD COLUMN IF NOT EXISTS nav VARCHAR(200)[] DEFAULT '{}'"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_roles_parent_role_id ON roles(parent_role_id)"))

        # 2. Add columns to users table
        await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone VARCHAR(20)"))
        await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS emp_no VARCHAR(50)"))
        await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS hire_date DATE"))
        await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN DEFAULT FALSE"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_users_is_deleted ON users(is_deleted)"))

        # 3. Add columns to departments table
        await conn.execute(text("ALTER TABLE departments ADD COLUMN IF NOT EXISTS code VARCHAR(50)"))
        await conn.execute(text("ALTER TABLE departments ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'active'"))

        # C-08 verdict 值域迁(P1-β批三 2026-11-07,幂等 UPDATE,先例同上块):
        # 历史三值→引擎五值;false_positive 复核域行不动(A8);need_human 布尔列不动。
        await conn.execute(text("UPDATE bid_review_issues SET verdict='FAIL' WHERE verdict='violation'"))
        await conn.execute(text("UPDATE bid_review_issues SET verdict='UNKNOWN' WHERE verdict IN ('need_human','unclear')"))

        # 4. Create user_departments association table
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS user_departments (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                dept_id UUID NOT NULL REFERENCES departments(id) ON DELETE CASCADE,
                is_primary BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT NOW(),
                UNIQUE(user_id, dept_id)
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_user_departments_user_id ON user_departments(user_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_user_departments_dept_id ON user_departments(dept_id)"))

        # 5. Migrate existing data: copy dept_id to user_departments as primary
        await conn.execute(
            text("""
            INSERT INTO user_departments (id, user_id, dept_id, is_primary, created_at)
            SELECT gen_random_uuid(), id, dept_id, TRUE, NOW()
            FROM users WHERE dept_id IS NOT NULL
            ON CONFLICT (user_id, dept_id) DO NOTHING
        """)
        )

        # 6. Initialize built-in role levels
        await conn.execute(text("UPDATE roles SET level = 100 WHERE code IN ('superadmin', 'super_admin')"))
        await conn.execute(text("UPDATE roles SET level = 50 WHERE code IN ('admin', 'administrator')"))
        await conn.execute(text("UPDATE roles SET level = 30 WHERE code = 'dept_manager'"))
        await conn.execute(text("UPDATE roles SET level = 20 WHERE code = 'team_leader'"))
        await conn.execute(text("UPDATE roles SET level = 10 WHERE code IN ('user', 'normal_user')"))
        await conn.execute(text("UPDATE roles SET level = 1 WHERE code = 'guest'"))
        # Default level for any roles not matching above
        await conn.execute(text("UPDATE roles SET level = 10 WHERE level IS NULL OR level = 0"))
        # === End RBAC Enhancement Migration ===

        # === Collab Version snapshot_text Migration ===
        await conn.execute(text("ALTER TABLE collab_versions ADD COLUMN IF NOT EXISTS snapshot_text TEXT"))

        # === Phase-scoped Chapter Access Migration ===
        await conn.execute(text("ALTER TABLE project_chapters ADD COLUMN IF NOT EXISTS phase_node VARCHAR(100)"))

        # === Activity Log Migration ===
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS activity_logs (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES report_projects(id) ON DELETE CASCADE,
                user_id UUID REFERENCES users(id) ON DELETE SET NULL,
                action VARCHAR(100) NOT NULL,
                target_type VARCHAR(50),
                target_id VARCHAR(100),
                detail TEXT,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_activity_logs_project ON activity_logs(project_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_activity_logs_created ON activity_logs(created_at DESC)"))

        # Create ai_documents table if not exists (for existing deployments)
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS ai_documents (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id UUID NOT NULL REFERENCES users(id),
                source_thread_id VARCHAR(100),
                title VARCHAR(255) NOT NULL,
                content TEXT,
                folder VARCHAR(255) NOT NULL DEFAULT '默认文件夹',
                is_starred BOOLEAN NOT NULL DEFAULT FALSE,
                is_shared BOOLEAN NOT NULL DEFAULT FALSE,
                status VARCHAR(20) NOT NULL DEFAULT 'active',
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_ai_documents_user_id ON ai_documents(user_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_ai_documents_source_thread_id ON ai_documents(source_thread_id)"))

        # Create user_memories table for per-user memory isolation
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS user_memories (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                memory_data JSONB NOT NULL DEFAULT '{}',
                version VARCHAR(10) NOT NULL DEFAULT '1.0',
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
                UNIQUE(user_id)
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_user_memories_user_id ON user_memories(user_id)"))
        await conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN IF NOT EXISTS kb_type VARCHAR(50) NOT NULL DEFAULT 'ragflow'"))
        await conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN IF NOT EXISTS parser_config JSON DEFAULT NULL"))
        await conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN IF NOT EXISTS language VARCHAR(20) DEFAULT 'Chinese'"))

        # Create scrap_drafts table for web scraper
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS scrap_drafts (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id UUID NOT NULL REFERENCES users(id),
                source_url VARCHAR(2048) NOT NULL,
                source_title VARCHAR(500),
                schema_name VARCHAR(100) NOT NULL,
                schema_display_name VARCHAR(200),
                raw_content TEXT,
                structured_data TEXT,
                title VARCHAR(500) NOT NULL,
                tags TEXT[] DEFAULT '{}',
                category VARCHAR(100),
                source_provider VARCHAR(50) DEFAULT 'firecrawl',
                scrape_date TIMESTAMP DEFAULT NOW(),
                status VARCHAR(20) NOT NULL DEFAULT 'draft',
                knowledge_base_id UUID REFERENCES knowledge_bases(id),
                document_id VARCHAR(100),
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_scrap_drafts_user_id ON scrap_drafts(user_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_scrap_drafts_status ON scrap_drafts(status)"))

        # Create scrap_tasks table for task history persistence
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS scrap_tasks (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id UUID NOT NULL REFERENCES users(id),
                task_id VARCHAR(32) NOT NULL,
                url VARCHAR(2048) NOT NULL,
                prompt TEXT,
                provider VARCHAR(50) DEFAULT 'firecrawl',
                schema_name VARCHAR(100),
                llm_model VARCHAR(255),
                proxy_enabled BOOLEAN DEFAULT FALSE,
                auth_enabled BOOLEAN DEFAULT FALSE,
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                result TEXT,
                structured_data JSONB,
                error TEXT,
                provider_used VARCHAR(50),
                logs JSONB DEFAULT '[]',
                draft_id UUID REFERENCES scrap_drafts(id),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                started_at TIMESTAMPTZ,
                completed_at TIMESTAMPTZ
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_scrap_tasks_user_id ON scrap_tasks(user_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_scrap_tasks_task_id ON scrap_tasks(task_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_scrap_tasks_status ON scrap_tasks(status)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_scrap_tasks_created_at ON scrap_tasks(created_at)"))

        # Create scrap_sources table for data source management
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS scrap_sources (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id UUID NOT NULL REFERENCES users(id),
                name VARCHAR(255) NOT NULL,
                description TEXT,
                url_pattern VARCHAR(2048) NOT NULL,
                category VARCHAR(100),
                default_schema VARCHAR(100),
                default_provider VARCHAR(50),
                auth_config JSONB,
                proxy_config JSONB,
                cron_expression VARCHAR(100),
                is_enabled BOOLEAN DEFAULT TRUE,
                last_scraped_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_scrap_sources_user_id ON scrap_sources(user_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_scrap_sources_category ON scrap_sources(category)"))

        # --- Knowledge Factory: business dictionaries ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS business_dictionaries (
                id VARCHAR(100) PRIMARY KEY,
                category VARCHAR(50) NOT NULL,
                label VARCHAR(200) NOT NULL,
                sort_order INT NOT NULL DEFAULT 0,
                enabled BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bd_category ON business_dictionaries(category)"))

        # --- Knowledge Factory: extraction domains ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS extraction_domains (
                id VARCHAR(100) PRIMARY KEY,
                name VARCHAR(200) NOT NULL,
                description TEXT,
                parent_domain VARCHAR(100),
                standard_chapters JSONB,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )

        await conn.execute(text("ALTER TABLE extraction_domains ADD COLUMN IF NOT EXISTS industry VARCHAR(100)"))
        await conn.execute(text("ALTER TABLE extraction_domains ADD COLUMN IF NOT EXISTS report_type VARCHAR(100)"))

        # --- Knowledge Factory: extraction templates ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS extraction_templates (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                domain VARCHAR(100) NOT NULL,
                name VARCHAR(200) NOT NULL,
                version VARCHAR(50) NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'draft',
                root_sections_json JSONB NOT NULL DEFAULT '[]',
                cross_section_rules JSONB,
                completeness_score INT DEFAULT 0,
                source_report_ids UUID[],
                parent_template_id UUID REFERENCES extraction_templates(id),
                created_by UUID REFERENCES users(id),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE(domain, name, version)
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_extraction_templates_domain ON extraction_templates(domain)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_extraction_templates_status ON extraction_templates(status)"))

        # --- Knowledge Factory: template versions ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS extraction_template_versions (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                template_id UUID REFERENCES extraction_templates(id) ON DELETE CASCADE,
                version VARCHAR(50) NOT NULL,
                changelog TEXT,
                snapshot_json JSONB NOT NULL,
                published_by UUID REFERENCES users(id),
                published_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )

        # --- Knowledge Factory: extraction tasks ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS extraction_tasks (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                domain VARCHAR(100),
                name VARCHAR(200),
                source_report_ids UUID[] NOT NULL DEFAULT '{}',
                target_template_id UUID REFERENCES extraction_templates(id),
                config JSONB NOT NULL DEFAULT '{}',
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                progress INT NOT NULL DEFAULT 0,
                steps JSONB DEFAULT '[]',
                result_template_json JSONB,
                error_message TEXT,
                created_by UUID REFERENCES users(id),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                started_at TIMESTAMPTZ,
                completed_at TIMESTAMPTZ
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_extraction_tasks_status ON extraction_tasks(status)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_extraction_tasks_created_by ON extraction_tasks(created_by)"))
        await conn.execute(text("ALTER TABLE extraction_tasks ADD COLUMN IF NOT EXISTS industry VARCHAR(100)"))
        await conn.execute(text("ALTER TABLE extraction_tasks ADD COLUMN IF NOT EXISTS report_type VARCHAR(100)"))

        # --- Knowledge Factory: template sections ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS template_sections (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                template_id UUID REFERENCES extraction_templates(id) ON DELETE CASCADE,
                section_id VARCHAR(100) NOT NULL,
                title VARCHAR(200),
                level INT DEFAULT 1,
                required BOOLEAN NOT NULL DEFAULT TRUE,
                purpose TEXT,
                content_contract JSONB,
                compliance_rules TEXT[],
                rag_sources VARCHAR(200)[],
                generation_hint TEXT,
                example_snippet TEXT,
                full_section_example TEXT,
                completeness_score INT,
                UNIQUE(template_id, section_id)
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_template_sections_template ON template_sections(template_id)"))
        await conn.execute(text("ALTER TABLE template_sections ADD COLUMN IF NOT EXISTS full_section_example TEXT"))

        # --- Laws: regulations and standards ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS laws (
                id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::varchar,
                title VARCHAR(500) NOT NULL,
                law_number VARCHAR(100),
                law_type VARCHAR(20) NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'active',
                department VARCHAR(200),
                effective_date TIMESTAMPTZ,
                update_date TIMESTAMPTZ,
                ref_count INT NOT NULL DEFAULT 0,
                view_count INT NOT NULL DEFAULT 0,
                content TEXT,
                summary TEXT,
                ragflow_dataset_id VARCHAR(100),
                ragflow_document_id VARCHAR(100),
                is_synced VARCHAR(10) NOT NULL DEFAULT 'pending',
                last_sync_at TIMESTAMPTZ,
                metadata_json JSONB,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_laws_title ON laws(title)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_laws_law_number ON laws(law_number)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_laws_law_type ON laws(law_type)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_laws_status ON laws(status)"))

        # --- Knowledge Factory: compliance rules ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS compliance_rules (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                rule_id VARCHAR(50) NOT NULL UNIQUE,
                name VARCHAR(200) NOT NULL,
                type VARCHAR(50) NOT NULL,
                type_name VARCHAR(100) NOT NULL DEFAULT '',
                severity VARCHAR(20) NOT NULL,
                severity_name VARCHAR(50) NOT NULL DEFAULT '',
                enabled BOOLEAN NOT NULL DEFAULT TRUE,
                description TEXT,
                industry VARCHAR(50) NOT NULL,
                industry_name VARCHAR(100) NOT NULL DEFAULT '',
                report_types VARCHAR(50)[] NOT NULL DEFAULT '{}',
                applicable_regions VARCHAR(50)[] NOT NULL DEFAULT '{}',
                national_level BOOLEAN NOT NULL DEFAULT TRUE,
                source_sections VARCHAR(200)[] NOT NULL DEFAULT '{}',
                target_sections VARCHAR(200)[] NOT NULL DEFAULT '{}',
                validation_config JSONB NOT NULL DEFAULT '{}',
                error_message TEXT,
                auto_fix_suggestion TEXT,
                seed_version VARCHAR(50),
                created_by UUID REFERENCES users(id),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_compliance_rules_rule_id ON compliance_rules(rule_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_compliance_rules_type ON compliance_rules(type)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_compliance_rules_severity ON compliance_rules(severity)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_compliance_rules_industry ON compliance_rules(industry)"))

        # --- Knowledge Factory: compliance rule logs ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS compliance_rule_logs (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                rule_id UUID NOT NULL REFERENCES compliance_rules(id) ON DELETE CASCADE,
                thread_id UUID,
                document_id VARCHAR(200),
                check_result VARCHAR(20) NOT NULL,
                check_details JSONB,
                error_info TEXT,
                executed_by UUID REFERENCES users(id),
                executed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_compliance_rule_logs_rule ON compliance_rule_logs(rule_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_compliance_rule_logs_thread ON compliance_rule_logs(thread_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_compliance_rule_logs_document ON compliance_rule_logs(document_id)"))

        # --- Laws: template relations ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS law_template_relations (
                id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::varchar,
                law_id VARCHAR(36) NOT NULL REFERENCES laws(id) ON DELETE CASCADE,
                template_id VARCHAR(36) NOT NULL,
                section_title VARCHAR(200),
                notes TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_law_template_relations_law ON law_template_relations(law_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_law_template_relations_template ON law_template_relations(template_id)"))

        # EAI-CUSTOM (2026-09 样例库迁出): kf_samples 建表块已移除——表归新扩展模块
        # app.extensions.eia_samples（煤矿环评报告样例库），建表由该模块模型经
        # init_db create_all 承接（gateway 启动序 init_db → migrate_db 保证模型已注册；
        # 历史库表已存在，create_all 跳过，零数据迁移）。
        # EAI-CUSTOM (2026-09 二期 BS3 ③提取流水线): kf_samples 提取产物列——
        # outline/v1 JSON（chapters+candidates+元数据），由 eia_samples 模块提取端点写入。
        await conn.execute(text("ALTER TABLE kf_samples ADD COLUMN IF NOT EXISTS outline_json JSONB"))

        # --- AIDocument: doc_type and file reference fields ---
        await conn.execute(text("ALTER TABLE ai_documents ADD COLUMN IF NOT EXISTS doc_type VARCHAR(20) DEFAULT 'document' NOT NULL"))
        await conn.execute(text("ALTER TABLE ai_documents ADD COLUMN IF NOT EXISTS file_ref_path VARCHAR(500)"))
        await conn.execute(text("ALTER TABLE ai_documents ADD COLUMN IF NOT EXISTS file_size BIGINT"))
        await conn.execute(text("ALTER TABLE ai_documents ADD COLUMN IF NOT EXISTS file_mime VARCHAR(100)"))

        # --- AIDocument: project_id for project-level document visibility ---
        await conn.execute(text("ALTER TABLE ai_documents ADD COLUMN IF NOT EXISTS project_id UUID REFERENCES report_projects(id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_ai_documents_project_id ON ai_documents(project_id)"))

        # --- System configuration table ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS system_config (
                key VARCHAR(100) PRIMARY KEY,
                value TEXT NOT NULL DEFAULT '',
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )

        # --- Document shares table ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS document_shares (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                document_id UUID NOT NULL REFERENCES ai_documents(id) ON DELETE CASCADE,
                share_type VARCHAR(20) NOT NULL,
                share_target_id VARCHAR(100),
                share_token VARCHAR(64) UNIQUE,
                permission VARCHAR(10) NOT NULL DEFAULT 'read',
                created_by UUID NOT NULL REFERENCES users(id),
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_document_shares_document_id ON document_shares(document_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_document_shares_share_token ON document_shares(share_token)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_document_shares_created_by ON document_shares(created_by)"))

        # --- Report Project Management ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS report_projects (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                name VARCHAR(255) NOT NULL,
                report_type VARCHAR(100) NOT NULL,
                template_id UUID REFERENCES extraction_templates(id),
                status VARCHAR(20) NOT NULL DEFAULT 'draft',  -- EAI-CUSTOM: canonical (ADR 2026-08-02)
                archived_at TIMESTAMP,  -- EAI-CUSTOM: orthogonal archive bucket (ADR 2026-08-02 P5)
                thread_id VARCHAR(100),
                created_by UUID REFERENCES users(id),
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT ck_report_projects_status CHECK (status IN ('draft','in_review','approved'))
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_report_projects_status ON report_projects(status)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_report_projects_created_by ON report_projects(created_by)"))

        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS project_chapters (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES report_projects(id) ON DELETE CASCADE,
                parent_id UUID REFERENCES project_chapters(id) ON DELETE CASCADE,
                title VARCHAR(500) NOT NULL,
                level INT NOT NULL DEFAULT 1,
                sort_order INT NOT NULL DEFAULT 0,
                status VARCHAR(20) NOT NULL DEFAULT 'pending',  -- EAI-CUSTOM: canonical (ADR 2026-08-02)
                content TEXT,
                assigned_to UUID REFERENCES users(id),
                word_count_target INT NOT NULL DEFAULT 3000,
                word_count_current INT NOT NULL DEFAULT 0,
                purpose TEXT,
                generation_hint TEXT,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT ck_project_chapters_status CHECK (status IN ('pending','draft','reviewing','approved'))
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_project_chapters_project ON project_chapters(project_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_project_chapters_parent ON project_chapters(parent_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_project_chapters_status ON project_chapters(status)"))

        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS project_members (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES report_projects(id) ON DELETE CASCADE,
                user_id UUID NOT NULL REFERENCES users(id),
                role VARCHAR(50) NOT NULL DEFAULT 'writer',  -- EAI-CUSTOM: canonical ProjectRole (ADR 2026-08-02 P5)
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                UNIQUE(project_id, user_id)
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_project_members_project ON project_members(project_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_project_members_user ON project_members(user_id)"))

        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS approval_workflows (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES report_projects(id) ON DELETE CASCADE,
                step_order INT NOT NULL,
                step_name VARCHAR(200) NOT NULL,
                role_required VARCHAR(50) NOT NULL,
                reviewer_id UUID REFERENCES users(id),
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_approval_workflows_project ON approval_workflows(project_id)"))
        # Add reviewer_id column if missing (migration for existing DBs)
        await conn.execute(text("ALTER TABLE approval_workflows ADD COLUMN IF NOT EXISTS reviewer_id UUID REFERENCES users(id)"))

        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS approval_records (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                workflow_id UUID NOT NULL REFERENCES approval_workflows(id) ON DELETE CASCADE,
                chapter_id UUID REFERENCES project_chapters(id),
                action VARCHAR(20) NOT NULL,
                reviewer_id UUID NOT NULL REFERENCES users(id),
                comment TEXT,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_approval_records_workflow ON approval_records(workflow_id)"))

        # --- Folders table for document organization ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS folders (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                name VARCHAR(255) NOT NULL,
                parent_id UUID REFERENCES folders(id) ON DELETE CASCADE,
                project_id UUID REFERENCES report_projects(id) ON DELETE CASCADE,
                owner_id UUID NOT NULL REFERENCES users(id),
                sort_order INT NOT NULL DEFAULT 0,
                is_system BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_folders_project_id ON folders(project_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_folders_parent_id ON folders(parent_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_folders_owner_id ON folders(owner_id)"))

        # --- AIDocument: folder_id FK to folders table ---
        await conn.execute(text("ALTER TABLE ai_documents ADD COLUMN IF NOT EXISTS folder_id UUID REFERENCES folders(id) ON DELETE SET NULL"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_ai_documents_folder_id ON ai_documents(folder_id)"))

        # --- AIDocument: chapter_id FK to project_chapters table ---
        await conn.execute(
            text("""
            ALTER TABLE ai_documents
            ADD COLUMN IF NOT EXISTS chapter_id UUID
            REFERENCES project_chapters(id) ON DELETE SET NULL
        """)
        )
        await conn.execute(
            text("""
            CREATE INDEX IF NOT EXISTS idx_ai_documents_chapter_id
            ON ai_documents(chapter_id)
        """)
        )

        # --- Collaborative editing tables ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_documents (
                doc_id UUID PRIMARY KEY REFERENCES ai_documents(id) ON DELETE CASCADE,
                yjs_doc BYTEA NOT NULL,
                version INTEGER NOT NULL DEFAULT 1,
                last_editor_id UUID REFERENCES users(id),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )

        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_updates (
                id BIGSERIAL PRIMARY KEY,
                doc_id UUID NOT NULL REFERENCES collab_documents(doc_id) ON DELETE CASCADE,
                update_data BYTEA NOT NULL,
                user_id UUID NOT NULL REFERENCES users(id),
                version INTEGER NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_updates_doc_version ON collab_updates(doc_id, version)"))

        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_versions (
                id BIGSERIAL PRIMARY KEY,
                doc_id UUID NOT NULL REFERENCES ai_documents(id) ON DELETE CASCADE,
                version INTEGER NOT NULL,
                snapshot BYTEA NOT NULL,
                summary TEXT,
                created_by UUID REFERENCES users(id),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE(doc_id, version)
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_versions_doc ON collab_versions(doc_id, version DESC)"))

        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_comments (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                doc_id UUID NOT NULL REFERENCES ai_documents(id) ON DELETE CASCADE,
                block_id VARCHAR(100) NOT NULL,
                content TEXT NOT NULL,
                parent_id UUID REFERENCES collab_comments(id) ON DELETE CASCADE,
                user_id UUID NOT NULL REFERENCES users(id),
                resolved BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_comments_doc_block ON collab_comments(doc_id, block_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_comments_parent ON collab_comments(parent_id)"))

        # --- Workflow engine tables ---
        await conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS workflow_definitions ("
                "  id UUID PRIMARY KEY,"
                "  name VARCHAR(200) NOT NULL,"
                "  report_type VARCHAR(50),"
                "  graph_json JSONB NOT NULL,"
                "  is_template BOOLEAN NOT NULL DEFAULT FALSE,"
                "  created_by UUID REFERENCES users(id),"
                "  created_at TIMESTAMP NOT NULL DEFAULT NOW(),"
                "  updated_at TIMESTAMP NOT NULL DEFAULT NOW()"
                ")"
            )
        )
        await conn.execute(text("ALTER TABLE report_projects ADD COLUMN IF NOT EXISTS workflow_id UUID REFERENCES workflow_definitions(id)"))
        # Fix FK constraint — change to ON DELETE SET NULL so deleting a workflow
        # definition doesn't fail when projects reference it.
        await conn.execute(text("ALTER TABLE report_projects DROP CONSTRAINT IF EXISTS report_projects_workflow_id_fkey"))
        await conn.execute(text("ALTER TABLE report_projects ADD CONSTRAINT report_projects_workflow_id_fkey FOREIGN KEY (workflow_id) REFERENCES workflow_definitions(id) ON DELETE SET NULL"))
        await conn.execute(text("ALTER TABLE report_projects ADD COLUMN IF NOT EXISTS temporal_workflow_id VARCHAR(100)"))
        await conn.execute(text("ALTER TABLE report_projects ADD COLUMN IF NOT EXISTS current_phase_node VARCHAR(50)"))
        # EAI-CUSTOM: 项目自由文本说明/要求字段(create_all 不 ALTER 已有表,须在此幂等加列)
        await conn.execute(text("ALTER TABLE report_projects ADD COLUMN IF NOT EXISTS description TEXT"))
        # EAI-CUSTOM: 每-KB 检索配置 (top_k/similarity_threshold/vector_similarity_weight)
        # create_all 不 ALTER 已有表，须在此幂等加列（与 report_projects.description 同机制）
        await conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN IF NOT EXISTS retrieval_config JSON"))
        # EAI-CUSTOM (translation 一期): KB 级翻译开关——模型列已声明,既有库幂等补列(D17: 默认 false 老库零行为变化)
        await conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN IF NOT EXISTS translation_enabled BOOLEAN NOT NULL DEFAULT false"))
        # EAI-CUSTOM (translation T6): 交付物物证列(create_all 不 ALTER 已有表,幂等补列)
        await conn.execute(text("ALTER TABLE tlt_translation_tasks ADD COLUMN IF NOT EXISTS deliverable_uri VARCHAR(512)"))
        await conn.execute(text("ALTER TABLE tlt_translation_tasks ADD COLUMN IF NOT EXISTS ragflow_zh_doc_id VARCHAR(100)"))
        # EAI-CUSTOM (tlt): 原文入库 doc id（create_all 不改已存在表，必须显式 ALTER）
        await conn.execute(text("ALTER TABLE tlt_translation_tasks ADD COLUMN IF NOT EXISTS ragflow_source_doc_id VARCHAR(100)"))
        # EAI-CUSTOM (translation 资产库): 文件夹归属列(幂等补列;tlt_folders 表由 create_all 承接)
        await conn.execute(text("ALTER TABLE tlt_translation_tasks ADD COLUMN IF NOT EXISTS folder_id UUID REFERENCES tlt_folders(id)"))
        # EAI-CUSTOM (P0 复核闭环): exceeded 草稿块，复核通过后用于索引/交付
        await conn.execute(text("ALTER TABLE tlt_translation_tasks ADD COLUMN IF NOT EXISTS draft_blocks JSONB"))
        # EAI-CUSTOM (P1 复核对照): 源文块快照（id 与 draft_blocks 对齐）
        await conn.execute(text("ALTER TABLE tlt_translation_tasks ADD COLUMN IF NOT EXISTS draft_source_blocks JSONB"))
        # EAI-CUSTOM (P2 MTPE): 机器草稿原件 + 人工编辑审计
        await conn.execute(text("ALTER TABLE tlt_translation_tasks ADD COLUMN IF NOT EXISTS draft_blocks_original JSONB"))
        await conn.execute(text("ALTER TABLE tlt_translation_tasks ADD COLUMN IF NOT EXISTS draft_edited_at TIMESTAMP"))
        await conn.execute(text("ALTER TABLE tlt_translation_tasks ADD COLUMN IF NOT EXISTS draft_edited_by UUID"))
        # EAI-CUSTOM (bid-review L2 P2): 问题实体键列(create_all 不 ALTER 已有表,幂等加列;DEFAULT '[]' 兜底使存量行免 NULL)
        await conn.execute(text("ALTER TABLE bid_review_issues ADD COLUMN IF NOT EXISTS entity_keys JSONB DEFAULT '[]'::jsonb"))
        # EAI-CUSTOM (bid-review Minor-4,spec 2026-11-04): 中间提交 bfde4add6 曾裸 ALTER(无 DEFAULT)——
        # 该环境存量行 entity_keys=NULL 且上方 IF NOT EXISTS 永久 no-op,DEFAULT 补不上,
        # 读路径 500(读侧兜底见 bid_review/schemas.py validator)。幂等自愈归一数据。
        await conn.execute(text("UPDATE bid_review_issues SET entity_keys='[]'::jsonb WHERE entity_keys IS NULL"))
        # EAI-CUSTOM (bid-review 对齐审计⑨,2026-11-05): 规则级启用开关列(create_all 不 ALTER
        # 已有表,幂等加列;DEFAULT '{}' 回填存量行,NULL 自愈同 entity_keys 先例)
        await conn.execute(text("ALTER TABLE bid_review_rulepacks ADD COLUMN IF NOT EXISTS rule_overrides JSONB DEFAULT '{}'::jsonb"))
        await conn.execute(text("UPDATE bid_review_rulepacks SET rule_overrides='{}'::jsonb WHERE rule_overrides IS NULL"))
        # EAI-CUSTOM (bid-review C-08 枚举三拆,2026-11-06): 语义四值/分层业务态两列
        # (create_all 不 ALTER 已有表,幂等补列;先例=同文件 L2 P2 entity_keys 块)
        for _stmt in (
            "ALTER TABLE bid_review_issues ADD COLUMN IF NOT EXISTS semantic_verdict VARCHAR(16)",
            "ALTER TABLE bid_review_issues ADD COLUMN IF NOT EXISTS state VARCHAR(24)",
        ):
            await conn.execute(text(_stmt))
        # EAI-CUSTOM (bug-1791807358242): KB 子表 FK 改 ON DELETE CASCADE——delete_kb 只清 documents,
        # 缺省 NO ACTION 的扩展子表(tlt_translation_tasks/scrap_drafts)会让删 KB 撞 FK IntegrityError 500。
        # 幂等重建约束(同 report_projects_workflow_id_fkey 先例)。约束名按建表来源:
        # tlt 由 create_all 建(列 kb_id → *_kb_id_fkey),scrap_drafts 由本文件裸 SQL 建(列 knowledge_base_id → *_knowledge_base_id_fkey)
        await conn.execute(text("ALTER TABLE tlt_translation_tasks DROP CONSTRAINT IF EXISTS tlt_translation_tasks_kb_id_fkey"))
        await conn.execute(text("ALTER TABLE tlt_translation_tasks DROP CONSTRAINT IF EXISTS tlt_translation_tasks_knowledge_base_id_fkey"))
        await conn.execute(text("ALTER TABLE tlt_translation_tasks ADD CONSTRAINT tlt_translation_tasks_kb_id_fkey FOREIGN KEY (kb_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE"))
        await conn.execute(text("ALTER TABLE scrap_drafts DROP CONSTRAINT IF EXISTS scrap_drafts_knowledge_base_id_fkey"))
        await conn.execute(text("ALTER TABLE scrap_drafts ADD CONSTRAINT scrap_drafts_knowledge_base_id_fkey FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE"))
        # EAI-CUSTOM: 分工策略(ADR 2026-08-10) — 章节进度区块在「人工修改确认」态按此渲染分工叠加层
        await conn.execute(text("ALTER TABLE report_projects ADD COLUMN IF NOT EXISTS assignment_strategy VARCHAR(20) NOT NULL DEFAULT 'by_chapter'"))

        await conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS content_sources ("
                "  id UUID PRIMARY KEY,"
                "  chapter_id UUID NOT NULL REFERENCES project_chapters(id),"
                "  block_index INTEGER NOT NULL,"
                "  source_type VARCHAR(30) NOT NULL,"
                "  source_ref VARCHAR(500),"
                "  snippet TEXT,"
                "  confidence FLOAT,"
                "  metadata JSONB,"
                "  created_at TIMESTAMP NOT NULL DEFAULT NOW()"
                ")"
            )
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_content_sources_chapter ON content_sources (chapter_id, block_index)"))

        # phase_reviews
        await conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS phase_reviews ("
                "  id UUID PRIMARY KEY,"
                "  project_id UUID NOT NULL REFERENCES report_projects(id) ON DELETE CASCADE,"
                "  phase_node VARCHAR(50) NOT NULL,"
                "  chapter_id UUID REFERENCES project_chapters(id),"
                "  reviewer_id UUID NOT NULL REFERENCES users(id),"
                "  review_type VARCHAR(20) NOT NULL,"
                "  dimension VARCHAR(50),"
                "  status VARCHAR(20) NOT NULL DEFAULT 'pending',"
                "  comment TEXT,"
                "  created_at TIMESTAMP NOT NULL DEFAULT NOW(),"
                "  updated_at TIMESTAMP NOT NULL DEFAULT NOW()"
                ")"
            )
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_phase_reviews_project_phase ON phase_reviews (project_id, phase_node)"))

        # === Review Context: ReviewAssignment (unified review model) ===
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS review_assignments (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES report_projects(id) ON DELETE CASCADE,
                phase_node VARCHAR(100) NOT NULL,
                reviewer_id UUID NOT NULL REFERENCES users(id),
                reviewer_role VARCHAR(50) NOT NULL DEFAULT 'reviewer',
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                comment TEXT,
                dimensions VARCHAR(50)[] DEFAULT '{}',
                deadline_at TIMESTAMP,
                previous_judgments JSONB DEFAULT '[]'::jsonb,
                created_at TIMESTAMP NOT NULL DEFAULT now(),
                updated_at TIMESTAMP NOT NULL DEFAULT now()
            )
        """)
        )
        await conn.execute(
            text("""
            CREATE INDEX IF NOT EXISTS idx_review_assignments_project_phase
            ON review_assignments(project_id, phase_node)
        """)
        )
        await conn.execute(
            text("""
            CREATE INDEX IF NOT EXISTS idx_review_assignments_reviewer
            ON review_assignments(reviewer_id, status)
        """)
        )

        # --- Extend Department with unit_type and metadata ---
        await conn.execute(text("ALTER TABLE departments ADD COLUMN IF NOT EXISTS unit_type VARCHAR(20) NOT NULL DEFAULT 'internal'"))
        await conn.execute(text("ALTER TABLE departments ADD COLUMN IF NOT EXISTS metadata JSONB"))

        # --- Extend project_members with phase_duties and source_org_unit_id ---
        await conn.execute(text("ALTER TABLE project_members ADD COLUMN IF NOT EXISTS source_org_unit_id UUID REFERENCES departments(id)"))
        await conn.execute(text("ALTER TABLE project_members ADD COLUMN IF NOT EXISTS phase_duties JSONB"))

        # --- Add composite indexes for existing tables ---
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_content_sources_chapter_block ON content_sources (chapter_id, block_index)"))

        # --- Notifications table ---

        # --- Project timeline table ---
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS project_timeline (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES report_projects(id),
                phase_node VARCHAR(50) NOT NULL,
                planned_start DATE,
                planned_end DATE,
                actual_start DATE,
                actual_end DATE,
                depends_on JSONB,
                milestones JSONB,
                progress_pct INTEGER NOT NULL DEFAULT 0,
                owner_id UUID REFERENCES users(id)
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_project_timeline_project ON project_timeline(project_id, phase_node)"))

        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS notifications (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id UUID NOT NULL REFERENCES users(id),
                type VARCHAR(50) NOT NULL,
                title VARCHAR(200) NOT NULL,
                body TEXT,
                project_id UUID,
                link VARCHAR(500),
                is_read BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notifications_user ON notifications(user_id, is_read, created_at DESC)"))

        # ── Notification Preferences ──
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS notification_preferences (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id UUID NOT NULL REFERENCES users(id) UNIQUE,
                channel_in_app BOOLEAN NOT NULL DEFAULT TRUE,
                channel_email BOOLEAN NOT NULL DEFAULT FALSE,
                type_settings JSONB NOT NULL DEFAULT '{}',
                digest_mode VARCHAR(20) NOT NULL DEFAULT 'instant',
                quiet_hours_start VARCHAR(5),
                quiet_hours_end VARCHAR(5),
                deadline_remind_days INTEGER NOT NULL DEFAULT 3,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notification_prefs_user ON notification_preferences(user_id)"))

        # ── Index for deadline-based reminder queries ──
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_project_timeline_planned_end ON project_timeline(planned_end)"))

        # ── Org bindings for workflow definitions ──
        await conn.execute(text("ALTER TABLE workflow_definitions ADD COLUMN IF NOT EXISTS org_bindings JSONB"))

        # ── Layout templates for report output ──
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS layout_templates (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                name VARCHAR(200) NOT NULL,
                report_type VARCHAR(100) NOT NULL,
                is_builtin BOOLEAN NOT NULL DEFAULT FALSE,
                page_settings JSONB NOT NULL,
                cover_template JSONB,
                toc_settings JSONB,
                body_styles JSONB NOT NULL,
                heading_styles JSONB NOT NULL DEFAULT '[]',
                table_styles JSONB,
                figure_styles JSONB,
                header_footer JSONB,
                reference_style VARCHAR(50) NOT NULL DEFAULT 'gb7714',
                appendix_rules JSONB,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )

        # ── Role Permissions (unified RBAC) ──
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS role_permissions (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                role VARCHAR(50) NOT NULL,
                permission VARCHAR(100) NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT now(),
                UNIQUE(role, permission)
            )
        """)
        )
        await conn.execute(
            text("""
            CREATE INDEX IF NOT EXISTS idx_role_permissions_role
            ON role_permissions(role)
        """)
        )
        # Bring existing (pre-current-schema) tables up to date: CREATE TABLE
        # IF NOT EXISTS won't alter them. Set the id default and ensure the
        # unique (role, permission) index exists.
        await conn.execute(text("ALTER TABLE role_permissions ALTER COLUMN id SET DEFAULT gen_random_uuid()"))
        await conn.execute(text("ALTER TABLE role_permissions ALTER COLUMN created_at SET DEFAULT now()"))
        await conn.execute(
            text("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_role_permissions_role_permission
            ON role_permissions(role, permission)
        """)
        )

        # EAI-CUSTOM: 启动时校准 DB roles 作为 yaml registry 的物化镜像
        from app.extensions.auth.registry import get_permission_registry

        await _calibrate_roles_from_registry(conn, get_permission_registry())

        # data_sources.description column (Tier 1 agent awareness); idempotent —
        # create_all won't add columns to the pre-existing data_sources table.
        await conn.execute(text("ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS description TEXT"))

        # output: cover_master JSONB — create_all won't add columns to the pre-existing layout_templates table.
        await conn.execute(text("ALTER TABLE layout_templates ADD COLUMN IF NOT EXISTS cover_master JSONB"))
        # output: cover_elements JSONB — Task 4 cover-elements persistence (same rationale as cover_master).
        await conn.execute(text("ALTER TABLE layout_templates ADD COLUMN IF NOT EXISTS cover_elements JSONB"))

        # contract-price (cpa): project-level fields extracted from front-page
        # OCR text. Idempotent — create_all won't add columns to the pre-existing
        # cpa_documents table (populated by earlier pipeline runs).
        await conn.execute(text("ALTER TABLE cpa_documents ADD COLUMN IF NOT EXISTS project_name VARCHAR(300)"))
        await conn.execute(text("ALTER TABLE cpa_documents ADD COLUMN IF NOT EXISTS project_location VARCHAR(300)"))
        # 项目编号(2026-09-21 元数据修复): create_all 不会给已存在的表补列,幂等 ALTER。
        await conn.execute(text("ALTER TABLE cpa_documents ADD COLUMN IF NOT EXISTS project_no VARCHAR(120)"))
        # T5 two-phase confirm gate: pending→confirmed|skipped→clustered.
        await conn.execute(text("ALTER TABLE cpa_documents ADD COLUMN IF NOT EXISTS confirm_status VARCHAR(20) DEFAULT 'pending'"))
        # T8 observable progress: {total,done,failed,phase} updated per-doc by the cli.
        await conn.execute(text("ALTER TABLE cpa_run_history ADD COLUMN IF NOT EXISTS progress JSONB"))
        # T10: human-readable task label (auto-derived from trigger_type + phase)
        await conn.execute(text("ALTER TABLE cpa_run_history ADD COLUMN IF NOT EXISTS label VARCHAR(100)"))
        # T9 task grouping: link items to the parse run that created them.
        await conn.execute(text("ALTER TABLE cpa_items ADD COLUMN IF NOT EXISTS run_id UUID REFERENCES cpa_run_history(id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_cpa_items_run_id ON cpa_items(run_id)"))
        # backfill: docs already through the legacy single-phase pipeline
        # (have clustered items) are 'clustered'; others stay 'pending'.
        await conn.execute(text("UPDATE cpa_documents SET confirm_status='clustered' WHERE confirm_status='pending' AND id IN (SELECT DISTINCT document_id FROM cpa_items WHERE cluster_id IS NOT NULL)"))

        # === App-Center: domain labels & app definitions ===
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS app_domains (
                key VARCHAR(50) PRIMARY KEY,
                label VARCHAR(100) NOT NULL,
                accent_color VARCHAR(20) NOT NULL DEFAULT 'blue',
                sort_order INTEGER NOT NULL DEFAULT 0,
                is_universal BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS app_definitions (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                app_id VARCHAR(100) UNIQUE NOT NULL,
                name VARCHAR(200) NOT NULL,
                description TEXT,
                icon_name VARCHAR(100) NOT NULL,
                business_domain VARCHAR(100) NOT NULL REFERENCES app_domains(key),
                stage_tag VARCHAR(50),
                path VARCHAR(500) NOT NULL,
                license_module VARCHAR(100),
                admin_only BOOLEAN NOT NULL DEFAULT FALSE,
                sort_order INTEGER NOT NULL DEFAULT 0,
                sort_key VARCHAR(200) NOT NULL,
                is_builtin BOOLEAN NOT NULL DEFAULT TRUE,
                is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )

        # App-center: 把历史中文 domain key 统一为英文 key。
        # 外键约束（app_definitions.business_domain → app_domains.key）在 Postgres 默认
        # immediate check，故必须三步走：①插入英文 key 新行 ②迁移 apps 引用 ③删除旧中文行。
        # 幂等：每步都用 WHERE/ON CONFLICT 守卫，跑多次无副作用。
        for old_key, new_key in [
            ("报告编撰", "report"),
            ("知识管理", "knowledge"),
            ("采购管理", "procurement"),
        ]:
            await conn.execute(
                text(
                    "INSERT INTO app_domains (key, label, accent_color, sort_order, is_universal, created_at, updated_at) "
                    "SELECT :new, label, accent_color, sort_order, is_universal, created_at, updated_at "
                    "FROM app_domains WHERE key = :old "
                    "ON CONFLICT (key) DO NOTHING"
                ),
                {"new": new_key, "old": old_key},
            )
            await conn.execute(text("UPDATE app_definitions SET business_domain = :new WHERE business_domain = :old"), {"new": new_key, "old": old_key})
            await conn.execute(text("DELETE FROM app_domains WHERE key = :old"), {"old": old_key})

        # 修正内置管理类应用的 admin_only 标记（历史 seed 绑定问题导致全为 false，
        # 且 ON CONFLICT DO NOTHING 不会修正已存在行）。幂等。
        await conn.execute(text("UPDATE app_definitions SET admin_only = TRUE WHERE app_id IN ('admin', 'workflow-admin')"))

        # ── ABAC policies table ──
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS policies (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                name VARCHAR(200) NOT NULL,
                enabled BOOLEAN NOT NULL DEFAULT TRUE,
                priority INT NOT NULL DEFAULT 0,
                conditions JSONB NOT NULL DEFAULT '{}',
                grants JSONB NOT NULL DEFAULT '{}',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        )

        # ── EAI-CUSTOM: single-state consolidation (ADR 2026-08-02) ──
        # Backfill legacy statuses to the canonical set, PRESERVING canonical values
        # (P5 fix: the old ELSE 'draft' clobbered in_review/approved/reviewing on
        # every restart). Add archived_at as the orthogonal archive bucket and
        # enforce DB CHECK constraints as the backstop. Idempotent.
        await conn.execute(text("ALTER TABLE report_projects ADD COLUMN IF NOT EXISTS archived_at TIMESTAMP"))
        # Legacy archived rows: the pre-archive status is unrecoverable ('archived'
        # overwrote it), so assign 'approved' + archived_at from the row timestamp.
        await conn.execute(
            text("""
            UPDATE report_projects SET status = 'approved',
                archived_at = COALESCE(updated_at, created_at)
            WHERE status = 'archived'
        """)
        )
        await conn.execute(
            text("""
            UPDATE report_projects SET status = CASE status
                WHEN 'draft'      THEN 'draft'
                WHEN 'in_review'  THEN 'in_review'
                WHEN 'approved'   THEN 'approved'
                WHEN 'completed'  THEN 'approved'
                WHEN 'approval'   THEN 'in_review'
                ELSE 'draft'
            END
        """)
        )
        await conn.execute(
            text("""
            UPDATE project_chapters SET status = CASE status
                WHEN 'pending'     THEN 'pending'
                WHEN 'draft'       THEN 'draft'
                WHEN 'reviewing'   THEN 'reviewing'
                WHEN 'approved'    THEN 'approved'
                WHEN 'writing'     THEN 'draft'
                WHEN 'rejected'    THEN 'draft'
                WHEN 'editing'     THEN 'draft'
                WHEN 'in_progress' THEN 'draft'
                WHEN 'error'       THEN 'draft'
                WHEN 'review'      THEN 'reviewing'
                WHEN 'in_review'   THEN 'reviewing'
                WHEN 'completed'   THEN 'reviewing'
                WHEN 'reviewed'    THEN 'approved'
                WHEN 'signed'      THEN 'approved'
                ELSE 'draft'
            END
        """)
        )
        # EAI-CUSTOM: converge ProjectMember.role to the canonical ProjectRole 5-value
        # taxonomy (ADR 2026-08-02 P5): manager/leader→phase_lead, editor/member→writer.
        await conn.execute(
            text("""
            UPDATE project_members SET role = CASE role
                WHEN 'manager' THEN 'phase_lead'
                WHEN 'leader'  THEN 'phase_lead'
                WHEN 'editor'  THEN 'writer'
                WHEN 'member'  THEN 'writer'
                ELSE role
            END
        """)
        )
        await conn.execute(
            text("""
            DO $$
            BEGIN
                -- Project status spine is now {draft,in_review,approved}; drop the
                -- old 4-value constraint (allowed 'archived') and re-add 3-value.
                IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_report_projects_status') THEN
                    ALTER TABLE report_projects DROP CONSTRAINT ck_report_projects_status;
                END IF;
                ALTER TABLE report_projects ADD CONSTRAINT ck_report_projects_status
                    CHECK (status IN ('draft','in_review','approved'));
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_project_chapters_status') THEN
                    ALTER TABLE project_chapters ADD CONSTRAINT ck_project_chapters_status
                        CHECK (status IN ('pending','draft','reviewing','approved'));
                END IF;
            END $$;
        """)
        )
        # EAI-CUSTOM: drop dead current_stage column (ADR 2026-08-02 P2). Stage is
        # derived, never stored; the column was never written by any backend code.
        # Idempotent (IF EXISTS) — no-op on fresh DBs created without the column.
        await conn.execute(text("ALTER TABLE report_projects DROP COLUMN IF EXISTS current_stage"))

        # EAI-CUSTOM (P5 ledger A): gsb_run_history parse/redact DB 层互斥——先清历史重复
        # running 行（同文档保留 created_at 最新一条；NULL document_id 的 compile 型悬空行
        # 不参与），再建部分唯一索引 uq_gsb_run_running（与行级 has_running_run 守卫构成
        # 双保险）。IF NOT EXISTS 幂等。表由 geo_samples 模型经 init_db create_all 建表
        # （gateway 启动序 init_db → migrate_db 保证在场）；to_regclass 守卫防裸库直跑本函数时表缺失。
        if (await conn.execute(text("SELECT to_regclass('gsb_run_history')"))).scalar() is not None:
            await conn.execute(_GSB_RUN_RUNNING_DEDUP_SQL)
            await conn.execute(text(_GSB_RUN_RUNNING_UQ_DDL))

        # === bid_review B1 扩展(EAI-CUSTOM 2026-10-31,spec §5 B1/裁定12)===
        # 表由 init_db create_all 建在场;新装库 create_all 自带 ORM 列,ALTER 幂等 no-op。
        await conn.execute(text("ALTER TABLE bid_review_tasks ADD COLUMN IF NOT EXISTS biz_no VARCHAR(20)"))
        await conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_bid_review_tasks_biz_no ON bid_review_tasks(biz_no)"))
        await conn.execute(text("ALTER TABLE bid_review_tasks ADD COLUMN IF NOT EXISTS project_name VARCHAR(255)"))
        await conn.execute(text("ALTER TABLE bid_review_tasks ADD COLUMN IF NOT EXISTS lot_name VARCHAR(255)"))
        await conn.execute(text("ALTER TABLE bid_review_tasks ADD COLUMN IF NOT EXISTS tender_no VARCHAR(255)"))
        await conn.execute(text("ALTER TABLE bid_review_tasks ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW()"))
        await conn.execute(text("ALTER TABLE bid_review_tasks ADD COLUMN IF NOT EXISTS done_at TIMESTAMPTZ"))
        await conn.execute(text("ALTER TABLE bid_write_tasks ADD COLUMN IF NOT EXISTS lifecycle VARCHAR(12) NOT NULL DEFAULT 'active'"))
        # biz_no 存量回填:按创建日分区,日内按 created_at,id 决胜,序号 0001 起。
        await conn.execute(
            text("""
            UPDATE bid_review_tasks t SET biz_no = sub.b FROM (
                SELECT id,
                       'TBR-' || TO_CHAR(created_at, 'YYYYMMDD') || '-' ||
                       LPAD((ROW_NUMBER() OVER (
                           PARTITION BY TO_CHAR(created_at, 'YYYYMMDD')
                           ORDER BY created_at, id
                       ))::text, 4, '0') AS b
                FROM bid_review_tasks WHERE biz_no IS NULL
            ) sub WHERE t.id = sub.id
        """)
        )


# EAI-CUSTOM: 启动时校准 DB roles 作为 yaml registry 的物化镜像
async def _calibrate_roles_from_registry(conn, registry) -> None:
    """Calibrate DB roles table as a mirror of permissions.yaml + roles_custom.yaml.

    - yaml role missing in DB -> INSERT (with FK-usable id)
    - existing role -> UPDATE name/permissions/is_system/level/nav to match registry
    - disabled role with no user references -> DELETE
    """
    for code in registry.list_role_codes():
        resolved = sorted(registry.resolve_role_permissions(code))
        defaults = registry.get_role_defaults(code) or {}
        existing = await conn.execute(text("SELECT id FROM roles WHERE code = :code LIMIT 1"), {"code": code})
        row = existing.fetchone()
        if row is None:
            await conn.execute(
                text("INSERT INTO roles (id, name, code, permissions, is_system, level, nav, created_at) VALUES (:id, :name, :code, :perms, :is_system, :level, :nav, NOW())"),
                {
                    "id": str(uuid.uuid4()),
                    "name": defaults.get("display_name", code),
                    "code": code,
                    "perms": resolved,
                    "is_system": defaults.get("is_system", False),
                    "level": defaults.get("level", 10),
                    "nav": defaults.get("nav") or [],
                },
            )
        else:
            await conn.execute(
                text("UPDATE roles SET name = :name, permissions = :perms, is_system = :is_system, level = :level, nav = :nav WHERE code = :code"),
                {
                    "name": defaults.get("display_name", code),
                    "code": code,
                    "perms": resolved,
                    "is_system": defaults.get("is_system", False),
                    "level": defaults.get("level", 10),
                    "nav": defaults.get("nav") or [],
                },
            )

    # Handle disabled: DB rows whose code is disabled in registry with no user refs -> DELETE
    rows = (await conn.execute(text("SELECT id, code FROM roles"))).fetchall()
    for r in rows:
        if registry.is_role_disabled(r[1]):
            cnt = (await conn.execute(text("SELECT COUNT(*) FROM users WHERE role_id = :id"), {"id": r[0]})).scalar()
            if cnt == 0:
                await conn.execute(text("DELETE FROM roles WHERE id = :id"), {"id": r[0]})


async def close_db() -> None:
    """Close database connections."""
    global _engine, _session_factory, _initialized
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
    _initialized = False


async def seed_db() -> None:
    """Seed initial data: create admin user and role if they don't exist."""
    # Create a fresh engine for seed_db
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.extensions.config import get_extensions_config

    from .auth.jwt import hash_password

    config = get_extensions_config()
    engine = create_async_engine(
        config.database.url,
        echo=False,
        pool_size=5,
        max_overflow=10,
        pool_pre_ping=True,
        connect_args={"server_settings": {"jit": "off"}},
    )
    factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    try:
        async with factory() as session:
            # Roles are calibrated from yaml registry (permissions.yaml + roles_custom.yaml)
            from app.extensions.auth.registry import get_permission_registry

            await _calibrate_roles_from_registry(session, get_permission_registry())

            # Ensure admin user exists, bound to the superadmin role
            admin_row = (await session.execute(text("SELECT id FROM users WHERE username = 'admin' AND is_deleted = false LIMIT 1"))).fetchone()
            if admin_row is None:
                super_row = (await session.execute(text("SELECT id FROM roles WHERE code = 'superadmin' LIMIT 1"))).fetchone()
                if super_row is None:
                    raise RuntimeError("superadmin role missing after calibration; check permissions.yaml")
                user_id = str(uuid.uuid4())
                await session.execute(
                    text(
                        "INSERT INTO users "
                        "(id, username, email, password_hash, full_name, role_id, status, is_deleted, created_at, updated_at) "
                        "VALUES (:id, 'admin', 'admin@eai-flow.com', :pw_hash, 'Administrator', :role_id, 'active', false, NOW(), NOW())"
                    ),
                    {"id": user_id, "pw_hash": hash_password("admin123"), "role_id": super_row[0]},
                )
                logger.info("Created admin user (username: admin, password: admin123)")

            # Commit calibration + any admin-user creation
            await session.commit()

            # Seed business dictionaries from JSON if table is empty
            # bug-3068: 两个种子步骤拆开——此前 init_seed_data 抛错会连带跳过 init_default_domains
            # （模板域↔字典对齐静默不执行，warning 被日志驱动吞掉难察觉）
            from app.extensions.knowledge_factory.service import DictionaryService, DomainService

            try:
                await DictionaryService.init_seed_data(session)
            except Exception as e:
                logger.warning(f"Failed to seed dictionary data: {e}")
            try:
                await DomainService.init_default_domains(session)
            except Exception as e:
                logger.warning(f"Failed to init template domains (dict alignment): {e}")

            # EAI-CUSTOM: built-in layout template seeding removed (2026-08) — 预置模板无用，用户只保留自建模板

            # Seed app-center domains + apps
            try:
                # Domains
                domains = [
                    {"key": "universal", "label": "通用工具", "accent": "blue", "sort": 0, "universal": True},
                    {"key": "admin", "label": "系统管理", "accent": "slate", "sort": 1, "universal": True},
                    {"key": "report", "label": "报告编撰", "accent": "violet", "sort": 2, "universal": False},
                    {"key": "knowledge", "label": "知识管理", "accent": "cyan", "sort": 3, "universal": False},
                    {"key": "procurement", "label": "采购管理", "accent": "amber", "sort": 4, "universal": False},
                    {"key": "marketing", "label": "市场营销", "accent": "emerald", "sort": 5, "universal": False},
                    # EAI-CUSTOM (geo-sample-bank T9): 地质管理域（地质样例库）accent=teal 在前端 ACCENT_STYLES 已有
                    {"key": "geology", "label": "地质管理", "accent": "teal", "sort": 6, "universal": False},
                    # EAI-CUSTOM (2026-09 样例库迁出): 煤矿设计域（煤矿环评报告样例库，自 knowledge_factory 独立成应用）
                    {"key": "mining", "label": "煤矿设计", "accent": "orange", "sort": 7, "universal": False},
                    # EAI-CUSTOM (2026-11-14 materials): 材料学计算域（第一性原理计算平台）
                    {"key": "materials", "label": "材料计算", "accent": "indigo", "sort": 8, "universal": False},
                    # EAI-CUSTOM (2026-11-27 mateval): 数据可信域（MatEval 数据可信评价子系统）
                    {"key": "trust", "label": "数据可信", "accent": "teal", "sort": 9, "universal": False},
                ]
                for domain in domains:
                    await session.execute(
                        text("INSERT INTO app_domains (key, label, accent_color, sort_order, is_universal) VALUES (:key, :label, :accent, :sort, :universal) ON CONFLICT DO NOTHING"),
                        domain,
                    )

                # Apps (built-in 计数以 len(apps) 为准，勿在此写死——apps 增员日志自动跟齐)
                apps = [
                    {
                        "app_id": "dashboard",
                        "name": "工作台",
                        "desc": "待办聚合与项目进度概览，开启高效的一天",
                        "icon": "layout-dashboard",
                        "domain": "universal",
                        "stage": "overview",
                        "path": "/dashboard",
                        "license": "dashboard",
                        "admin": False,
                        "sort": 1,
                        "sort_key": "gongzuotai",
                    },
                    {
                        "app_id": "smart-writing",
                        "name": "智能写作",
                        "desc": "AI 辅助写作，从提纲到终稿全流程智能生成",
                        "icon": "bot",
                        "domain": "universal",
                        "stage": "process",
                        "path": "/writing",
                        "license": "platform",
                        "admin": False,
                        "sort": 2,
                        "sort_key": "zhinengxiezuo",
                    },
                    {
                        "app_id": "projects",
                        "name": "报告项目",
                        "desc": "管理报告项目全生命周期，章节分配与审批跟踪",
                        "icon": "clipboard-list",
                        "domain": "report",
                        "stage": "collaborate",
                        "path": "/projects",
                        "license": "project",
                        "admin": False,
                        "sort": 3,
                        "sort_key": "baogaoxiangmu",
                    },
                    {
                        "app_id": "docmgr",
                        "name": "文档空间",
                        "desc": "团队文档协作中心，多人实时编辑与版本管理",
                        "icon": "folder-check",
                        "domain": "universal",
                        "stage": "collaborate",
                        "path": "/docmgr",
                        "license": "platform",
                        "admin": False,
                        "sort": 4,
                        "sort_key": "wendangkongjian",
                    },
                    {
                        "app_id": "knowledge-factory",
                        "name": "知识工厂",
                        "desc": "结构化知识生产流水线，从原始资料到可用知识库",
                        "icon": "factory",
                        "domain": "knowledge",
                        "stage": "process",
                        "path": "/knowledge-factory",
                        "license": "platform",
                        "admin": False,
                        "sort": 5,
                        "sort_key": "zhishigongchang",
                    },
                    {
                        "app_id": "knowledge",
                        "name": "知识库",
                        "desc": "检索企业知识资产，RAG 增强问答与智能引用",
                        "icon": "book-open",
                        "domain": "knowledge",
                        "stage": "retrieve",
                        "path": "/knowledge",
                        "license": "platform",
                        "admin": False,
                        "sort": 6,
                        "sort_key": "zhishiku",
                    },
                    {
                        "app_id": "output",
                        "name": "报告输出",
                        "desc": "一键生成多格式报告成果，模板化排版与导出",
                        "icon": "file-output",
                        "domain": "report",
                        "stage": "output",
                        "path": "/output",
                        "license": "typography",
                        "admin": False,
                        "sort": 7,
                        "sort_key": "baogaochushu",
                    },
                    {
                        "app_id": "procurement",
                        "name": "采购管理",
                        "desc": "合同价格分析与采购分项管理，聚类归并与统计",
                        "icon": "package-search",
                        "domain": "procurement",
                        "stage": "process",
                        "path": "/contract-price",
                        "license": "contract_price",
                        "admin": False,
                        "sort": 8,
                        "sort_key": "caigouguanli",
                    },
                    {
                        "app_id": "spare-parts",
                        "name": "备品备件价格分析",
                        "desc": "跨客户备品备件价格聚类与统计，OCR 解析与认领归并",
                        "icon": "package-search",
                        "domain": "procurement",
                        "stage": "process",
                        "path": "/spare-parts",
                        "license": "spare_parts",
                        "admin": False,
                        "sort": 11,
                        "sort_key": "beipinbeijian",
                    },
                    {
                        "app_id": "bid-quote",
                        "name": "投标报价分析",
                        "desc": "投标中标率/报价对比/自产外购构成分析",
                        "icon": "gavel",
                        "domain": "marketing",
                        "stage": "analysis",
                        "path": "/bid-quote",
                        "license": "bid_quote",
                        "admin": False,
                        "sort": 12,
                        "sort_key": "toubiaobaojiafenxi",
                    },
                    {
                        "app_id": "biz-pipeline",
                        "name": "市场经营分析",
                        "desc": "投标→中标→合同→开票经营漏斗与对账",
                        "icon": "workflow",
                        "domain": "marketing",
                        "stage": "analysis",
                        "path": "/biz-pipeline",
                        "license": "biz_pipeline",
                        "admin": False,
                        "sort": 13,
                        "sort_key": "shichangjingyingfenxi",
                    },
                    {
                        "app_id": "sales-personnel",
                        "name": "销售人员",
                        "desc": "团队人员/考勤/差旅与报销状态分析",
                        "icon": "users",
                        "domain": "marketing",
                        "stage": "analysis",
                        "path": "/sales-personnel",
                        "license": "sales_personnel",
                        "admin": False,
                        "sort": 14,
                        "sort_key": "xiaoshourenyuan",
                    },
                    # EAI-CUSTOM (geo-sample-bank T9): 地质样例库（应用中心 → 地质管理；克隆自 spare-parts 条目）
                    {
                        "app_id": "geo-samples",
                        "name": "地质样例库",
                        "desc": "地质勘查报告样例库，解析入库、脱敏审核与任务管理",
                        "icon": "map",
                        "domain": "geology",
                        "stage": "process",
                        "path": "/geo-samples",
                        "license": "geo_samples",
                        "admin": False,
                        "sort": 15,
                        "sort_key": "dizhiyangliku",
                    },
                    # EAI-CUSTOM (2026-09 样例库迁出): 煤矿环评报告样例库（应用中心 → 煤矿设计；
                    # 自 knowledge_factory kf:page:samples tab 独立成应用，端点迁 /api/extensions/eia-samples）
                    {
                        "app_id": "coal-eia-samples",
                        "name": "煤矿环评报告样例库",
                        "desc": "煤矿环评报告样例台账，场景×状态双轴归类与批量导入",
                        "icon": "library-big",
                        "domain": "mining",
                        "stage": "process",
                        "path": "/coal-eia-samples",
                        "license": "platform",
                        "admin": False,
                        "sort": 16,
                        "sort_key": "meikuanghuanpingyangliku",
                    },
                    # EAI-CUSTOM (2026-10-29 bid-review): 投标方案审查（应用中心 → 市场营销；
                    # 子系统端点 /api/extensions/bid-review/*，permissions 块 bid_review / nav:bid-review，
                    # 前端 /bid-review 四页。应用中心 seed 缺此行则左侧导航无入口（应用列表 = app_definitions 表驱动））
                    {
                        "app_id": "bid-review",
                        "name": "投标方案审查",
                        "desc": "投标方案合规红线与一致性审查，引擎出具带证据的问题清单与报告导出",
                        "icon": "clipboard-check",
                        "domain": "marketing",
                        "stage": "process",
                        "path": "/bid-review",
                        "license": "platform",
                        "admin": False,
                        "sort": 18,
                        "sort_key": "toubiaofangancha",
                    },
                    # EAI-CUSTOM (2026-11-13 bid-write): 投标方案（商务）写作。独立子系统
                    # /api/extensions/bid-write/* + 前端 /bid-write 八页;复用 bid-review 的
                    # .brx 视觉语言,入口与应用中心其它业务应用同款新 tab 打开。
                    {
                        "app_id": "bid-write",
                        "name": "投标方案写作",
                        "desc": "商务标响应矩阵、素材缺口、写作工作台与导出适配，正文可追溯到招标条款",
                        "icon": "file-text",
                        "domain": "marketing",
                        "stage": "process",
                        "path": "/bid-write",
                        "license": "platform",
                        "admin": False,
                        "sort": 19,
                        "sort_key": "toubiaofanganxiezuo",
                    },
                    # EAI-CUSTOM (2026-11-14 materials): 材料学计算独立子系统。前端 /materials
                    # 独立端口 3030/8030，nginx 以 /materials/api 反代；应用中心新 tab 打开。
                    {
                        "app_id": "materials",
                        "name": "材料学计算",
                        "desc": "第一性原理材料计算：结构构建、工作流编排、Slurm 执行、运行诊断与结果归档",
                        "icon": "atom",
                        "domain": "materials",
                        "stage": "process",
                        "path": "/materials",
                        "license": "platform",
                        "admin": False,
                        "sort": 20,
                        "sort_key": "cailiaojisuan",
                    },
                    # EAI-CUSTOM (2026-11-27 mateval): 数据可信评价独立子系统。前端 /mateval
                    # 静态 SPA（容器 :3040），nginx 以 /api/mateval 反代 /api/v1；应用中心新 tab 打开。
                    {
                        "app_id": "mateval",
                        "name": "可信评价",
                        "desc": "数据集溯源认证、可信度评价、AI 生成鉴定、复现性评测与价值评估",
                        "icon": "shield-check",
                        "domain": "trust",
                        "stage": "process",
                        "path": "/mateval",
                        "license": "platform",
                        "admin": False,
                        "sort": 21,
                        "sort_key": "kexinpingjia",
                    },
                    {
                        "app_id": "admin",
                        "name": "系统管理",
                        "desc": "用户、角色、部门与权限的统一管理后台",
                        "icon": "settings-2",
                        "domain": "admin",
                        "stage": "manage",
                        "path": "/admin",
                        "license": "platform",
                        "admin": True,
                        "sort": 9,
                        "sort_key": "xitongguanli",
                    },
                    {
                        "app_id": "workflow-admin",
                        "name": "流程管理",
                        "desc": "审批流程模板的设计、编辑与版本管理",
                        "icon": "file-text",
                        "domain": "universal",
                        "stage": "manage",
                        "path": "/workflow-admin",
                        "license": "project",
                        "admin": True,
                        "sort": 10,
                        "sort_key": "liuchengguanli",
                    },
                ]
                for app in apps:
                    await session.execute(
                        text(
                            "INSERT INTO app_definitions "
                            "(id, app_id, name, description, icon_name, business_domain, stage_tag, "
                            "path, license_module, admin_only, sort_order, sort_key, is_builtin, is_enabled) "
                            # EAI-CUSTOM: id 列只有 Python ORM default(uuid4)，raw SQL INSERT 拿不到
                            # → 必须显式给 id，否则 NULL 违反 PK → 整个 app-center seed 回滚（domains+apps 全空）
                            # EAI-CUSTOM (2026-09-06): is_enabled 同理——只有 ORM default，无 server default；
                            # 全新建库（PG16）上裸 INSERT 缺该列 → NotNullViolation → 应用中心空页面（服务器首装实测）
                            "VALUES (gen_random_uuid(), :app_id, :name, :desc, :icon, :domain, :stage, "
                            ":path, :license, :admin, :sort, :sort_key, TRUE, TRUE) "
                            "ON CONFLICT (app_id) DO NOTHING"
                        ),
                        app,
                    )
                await session.commit()
                logger.info(f"Seeded app-center: {len(domains)} domains + {len(apps)} apps")
            except Exception as e:
                logger.warning(f"Failed to seed app-center data: {e}")

    finally:
        await engine.dispose()

    # ── Collab Workspace tables (EAI-CUSTOM: 完全独立模块，7 张 collab_* 表) ──
    async with engine.begin() as conn:
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_projects (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                name VARCHAR(255) NOT NULL,
                kind VARCHAR(20) NOT NULL DEFAULT 'quickdoc',
                doc_id UUID REFERENCES ai_documents(id) ON DELETE SET NULL,
                owner_id UUID REFERENCES users(id),
                tier_state VARCHAR(20) NOT NULL DEFAULT 'tier1',
                tier_signals JSONB NOT NULL DEFAULT '[]',
                escalated_at TIMESTAMP,
                status VARCHAR(30) NOT NULL DEFAULT 'active',
                compliance_pin BOOLEAN NOT NULL DEFAULT FALSE,
                org_id UUID,
                created_by UUID,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT ck_collab_projects_kind_doc CHECK (
                    (kind = 'quickdoc' AND doc_id IS NOT NULL) OR (kind = 'report')
                )
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_projects_owner ON collab_projects(owner_id)"))
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_sections (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES collab_projects(id) ON DELETE CASCADE,
                parent_id UUID,
                title VARCHAR(500) NOT NULL,
                level INT NOT NULL DEFAULT 1,
                sort_order INT NOT NULL DEFAULT 0,
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                doc_id UUID REFERENCES ai_documents(id) ON DELETE SET NULL,
                content TEXT,
                revision INT NOT NULL DEFAULT 0,
                word_count_target INT NOT NULL DEFAULT 3000,
                word_count_current INT NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_sections_project ON collab_sections(project_id)"))
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_members (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES collab_projects(id) ON DELETE CASCADE,
                member_type VARCHAR(10) NOT NULL,
                user_id UUID,
                agent_name VARCHAR(128),
                role VARCHAR(20) NOT NULL DEFAULT 'editor',
                joined_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT ck_collab_members_type CHECK (
                    (member_type = 'human' AND user_id IS NOT NULL AND agent_name IS NULL)
                    OR (member_type = 'agent' AND agent_name IS NOT NULL AND user_id IS NULL)
                ),
                CONSTRAINT uq_collab_members_proj_type_id UNIQUE (project_id, member_type, user_id, agent_name)
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_members_project ON collab_members(project_id)"))
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_tasks (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES collab_projects(id) ON DELETE CASCADE,
                title VARCHAR(255) NOT NULL,
                kind VARCHAR(30) NOT NULL DEFAULT 'section_write',
                assignee_type VARCHAR(10),
                assignee_user_id UUID,
                assignee_agent_name VARCHAR(128),
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                section_ref UUID REFERENCES collab_sections(id) ON DELETE SET NULL,
                doc_id UUID REFERENCES ai_documents(id) ON DELETE SET NULL,
                context JSONB,
                handoff_state VARCHAR(20),
                handoff_payload JSONB,
                thread_id VARCHAR(100),
                run_id VARCHAR(100),
                attempt_count INT NOT NULL DEFAULT 0,
                last_error TEXT,
                revision INT NOT NULL DEFAULT 0,
                due_at TIMESTAMP,
                created_by UUID,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT ck_collab_tasks_assignee CHECK (
                    assignee_type IS NULL
                    OR (assignee_type = 'human' AND assignee_user_id IS NOT NULL AND assignee_agent_name IS NULL)
                    OR (assignee_type = 'agent' AND assignee_agent_name IS NOT NULL AND assignee_user_id IS NULL)
                )
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_tasks_project ON collab_tasks(project_id)"))
        # EAI-CUSTOM: 放宽 ck_collab_tasks_assignee —— 允许未指派任务（assignee_type NULL）
        await conn.execute(text("ALTER TABLE collab_tasks ALTER COLUMN assignee_type DROP NOT NULL"))
        await conn.execute(text("ALTER TABLE collab_tasks DROP CONSTRAINT IF EXISTS ck_collab_tasks_assignee"))
        await conn.execute(
            text("""
            ALTER TABLE collab_tasks ADD CONSTRAINT ck_collab_tasks_assignee CHECK (
                assignee_type IS NULL
                OR (assignee_type = 'human' AND assignee_user_id IS NOT NULL AND assignee_agent_name IS NULL)
                OR (assignee_type = 'agent' AND assignee_agent_name IS NOT NULL AND assignee_user_id IS NULL)
            )
        """)
        )
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_gates (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES collab_projects(id) ON DELETE CASCADE,
                task_id UUID REFERENCES collab_tasks(id) ON DELETE SET NULL,
                scope VARCHAR(30) NOT NULL DEFAULT 'task',
                state VARCHAR(20) NOT NULL DEFAULT 'pending',
                mode VARCHAR(30) NOT NULL DEFAULT 'all_must_approve',
                participants JSONB NOT NULL DEFAULT '[]',
                deadline_at TIMESTAMP,
                escalation_rule JSONB,
                resolved_by UUID,
                resolved_at TIMESTAMP,
                audit JSONB NOT NULL DEFAULT '[]',
                revision INT NOT NULL DEFAULT 0,
                propagated_to JSONB,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_gates_project ON collab_gates(project_id)"))
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_agent_runs (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                task_id UUID REFERENCES collab_tasks(id) ON DELETE CASCADE,
                project_id UUID NOT NULL REFERENCES collab_projects(id) ON DELETE CASCADE,
                thread_id VARCHAR(100),
                run_id VARCHAR(100),
                agent_name VARCHAR(128) NOT NULL,
                prompt_snapshot TEXT,
                status VARCHAR(20) NOT NULL DEFAULT 'spawned',
                result JSONB,
                max_duration INT NOT NULL DEFAULT 1800,
                started_at TIMESTAMP,
                finished_at TIMESTAMP
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_agent_runs_project ON collab_agent_runs(project_id)"))
        await conn.execute(
            text("""
            CREATE TABLE IF NOT EXISTS collab_activity (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES collab_projects(id) ON DELETE CASCADE,
                actor_type VARCHAR(10) NOT NULL DEFAULT 'human',
                actor_id VARCHAR(128),
                action VARCHAR(40) NOT NULL,
                target VARCHAR(128),
                detail JSONB,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_collab_activity_project ON collab_activity(project_id)"))
        logger.info("Collab workspace tables ensured")
