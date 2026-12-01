"""MatEval 基线迁移：DDL 文档《课题1 -MatEval-数据库物理设计-EAI适配版》§3–§8 全量转写。

单文件基线（revision 0001）。相对 DDL 文档的三点适配：
a) ``text[]`` 列一律改 ``jsonb``（与 ORM 模型的 sa.JSON 单一口径一致），
   数组子集 CHECK 改写为 jsonb 语义（``<@ jsonb`` + ``jsonb_array_length``）；
b) 分区父表不用 GENERATED IDENTITY（PG 15/16 不支持分区表标识列），沿用独立序列
   ``mev_*_seq`` + 列默认值 ``nextval``；
c) GRANT / RLS 段落原样执行，角色（mev_app / mev_worker / mev_ingest / mev_auditor）
   由部署侧 mateval-db-init 创建，本迁移不建角色。

模型层不表达的分区、触发器、函数、物化视图、行级安全、序列、GRANT 全部落在本迁移。
事实表只追加：downgrade 不提供回滚。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ─────────────────────────────────────────────────────────────
    # 0. 扩展与权限分层角色（GRANT 段依赖；NOLOGIN 组角色，实际连接走部署用户）
    # ─────────────────────────────────────────────────────────────
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;   -- digest() / gen_random_uuid()")
    op.execute(
        r"""
    DO $$
    BEGIN
      IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mev_app') THEN
        CREATE ROLE mev_app NOLOGIN;
      END IF;
      IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mev_worker') THEN
        CREATE ROLE mev_worker NOLOGIN;
      END IF;
      IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mev_ingest') THEN
        CREATE ROLE mev_ingest NOLOGIN;
      END IF;
      IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mev_auditor') THEN
        CREATE ROLE mev_auditor NOLOGIN;
      END IF;
    END
    $$;
    """
    )
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;    -- 名称模糊检索")

    # ─────────────────────────────────────────────────────────────
    # §3 配置与字典（meta）
    # ─────────────────────────────────────────────────────────────
    # 算子注册表：一个指标的一个实现版本
    op.execute("""
    CREATE TABLE mev_operator (
      operator_id      text   NOT NULL,                 -- 如 tru-lineage-completeness
      version          text   NOT NULL,                 -- 语义化版本
      name             text   NOT NULL,
      dim_scope        jsonb  NOT NULL,                 -- 适用维度（原 text[]，EAI 适配 jsonb）
      input_schema     jsonb  NOT NULL,                 -- 输入契约（JSON Schema）
      output_schema    jsonb  NOT NULL,
      entrypoint       text   NOT NULL,                 -- module:callable；镜像内执行时为命令
      image_ref        text,                            -- 容器镜像 digest（复算、沙箱、离线包）
      resource_class   text   NOT NULL DEFAULT 'cpu',   -- cpu / gpu / memory / io
      needs_gpu        boolean NOT NULL DEFAULT false,
      timeout_seconds  integer NOT NULL DEFAULT 900,
      status           text   NOT NULL DEFAULT 'draft', -- draft / active / gray / retired
      gray_percent     smallint,                        -- 灰度流量百分比，status=gray 时必填
      registered_at    timestamptz NOT NULL DEFAULT now(),
      retired_at       timestamptz,
      created_by       uuid   NOT NULL,
      PRIMARY KEY (operator_id, version),
      CONSTRAINT ck_operator_dim CHECK (
        dim_scope <@ '["TRU","GEN","REL","REP","AIU"]'::jsonb AND jsonb_array_length(dim_scope) > 0),
      CONSTRAINT ck_operator_resource CHECK (resource_class IN ('cpu','gpu','memory','io')),
      CONSTRAINT ck_operator_status CHECK (status IN ('draft','active','gray','retired')),
      CONSTRAINT ck_operator_gray CHECK (status <> 'gray' OR gray_percent BETWEEN 0 AND 100)
    )
    """)

    # 指标卡：版本化，发布后冻结
    op.execute("""
    CREATE TABLE mev_indicator_card (
      id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      indicator_id      text   NOT NULL,                -- TRU-01 / AIU-05 …
      version           text   NOT NULL,
      dim_l1            text   NOT NULL,                -- TRU / GEN / REL / REP / AIU
      dim_l2            text   NOT NULL,                -- 二级归类
      name              text   NOT NULL,
      definition        text   NOT NULL,                -- 口径描述
      formula           text,                           -- 计算口径表达式（文档性质，算子负责实现）
      operator_id       text,
      operator_version  text,
      inputs            jsonb  NOT NULL DEFAULT '[]'::jsonb,   -- 输入依赖清单
      value_domain      jsonb,                          -- {type: range|enum, …}
      thresholds        jsonb,                          -- 优/良/合格阈值
      na_rule           text,                           -- 不可评判定规则
      default_weight    numeric(6,4) NOT NULL DEFAULT 0.1000,
      base_indicator_id text,                           -- 领域覆写继承的通用指标（Q-17）
      base_version      text,
      audit_level       text   NOT NULL DEFAULT 'none',       -- none / sampled / mandatory
      status            text   NOT NULL DEFAULT 'draft',      -- draft / published / deprecated
      published_at      timestamptz,
      deprecated_at     timestamptz,
      created_by        uuid   NOT NULL,
      created_at        timestamptz NOT NULL DEFAULT now(),
      updated_at        timestamptz NOT NULL DEFAULT now(),
      UNIQUE (indicator_id, version),
      FOREIGN KEY (operator_id, operator_version)
        REFERENCES mev_operator (operator_id, version) DEFERRABLE INITIALLY DEFERRED,
      FOREIGN KEY (base_indicator_id, base_version)
        REFERENCES mev_indicator_card (indicator_id, version),
      CONSTRAINT ck_card_dim CHECK (dim_l1 IN ('TRU','GEN','REL','REP','AIU')),
      CONSTRAINT ck_card_weight CHECK (default_weight > 0 AND default_weight <= 1),
      CONSTRAINT ck_card_audit CHECK (audit_level IN ('none','sampled','mandatory')),
      CONSTRAINT ck_card_status CHECK (status IN ('draft','published','deprecated')),
      CONSTRAINT ck_card_publish CHECK (
        status <> 'published' OR (operator_id IS NOT NULL AND published_at IS NOT NULL))
    )
    """)
    op.execute("CREATE INDEX idx_card_dim ON mev_indicator_card (dim_l1, status)")

    # 配置集：权重、阈值、容差、规则集、检测器、价值权重、门控共用一张表
    op.execute("""
    CREATE TABLE mev_config_profile (
      id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      profile_type  text   NOT NULL,                    -- weight / threshold / tolerance / rule_set / detector / value_weight / gate
      profile_id    text   NOT NULL,                    -- mev.weight.steel.training
      version       text   NOT NULL,
      domain        text,                               -- 适用领域，NULL = 通用
      scenario      text,                               -- training / trading / regulation（价值权重用）
      payload       jsonb  NOT NULL,
      payload_hash  text   NOT NULL,                    -- 规范化载荷 sha256，报告锁定用
      change_note   text,
      status        text   NOT NULL DEFAULT 'draft',    -- draft / pending / published / rejected / deprecated
      created_by    uuid   NOT NULL,
      submitted_by  uuid,
      submitted_at  timestamptz,
      approved_by   uuid,
      approved_at   timestamptz,
      reject_reason text,
      created_at    timestamptz NOT NULL DEFAULT now(),
      updated_at    timestamptz NOT NULL DEFAULT now(),
      UNIQUE (profile_type, profile_id, version),
      UNIQUE (profile_id, version),                     -- 供复合外键引用
      CONSTRAINT ck_profile_type CHECK (profile_type IN
        ('weight','threshold','tolerance','rule_set','detector','value_weight','gate')),
      CONSTRAINT ck_profile_status CHECK (status IN ('draft','pending','published','rejected','deprecated')),
      CONSTRAINT ck_profile_hash CHECK (payload_hash ~ '^sha256:[0-9a-f]{64}$'),
      CONSTRAINT ck_profile_publish CHECK (
        status <> 'published' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL))
    )
    """)
    op.execute("CREATE INDEX idx_profile_type_status ON mev_config_profile (profile_type, domain, status)")

    # 指标字典版本：一次发布的一组指标卡快照
    op.execute("""
    CREATE TABLE mev_dict_release (
      dict_ver     text PRIMARY KEY,                    -- 如 2026.11.1
      cards        jsonb  NOT NULL,                     -- [{"indicator_id":"TRU-01","version":"1.0.0"}, …]
      cards_hash   text   NOT NULL CHECK (cards_hash ~ '^sha256:[0-9a-f]{64}$'),
      note         text,
      status       text   NOT NULL DEFAULT 'published',
      published_by uuid   NOT NULL,
      published_at timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT ck_dict_status CHECK (status IN ('published','deprecated'))
    )
    """)

    # ─────────────────────────────────────────────────────────────
    # §4 溯源认证（lineage）
    # ─────────────────────────────────────────────────────────────
    # 节点注册表：数据资源的提供与责任单位，也是数据范围的隔离维度
    op.execute("""
    CREATE TABLE mev_node_registry (
      node_id        text PRIMARY KEY,                  -- 标识中的 <节点> 段，如 node01
      name           text   NOT NULL,
      kind           text   NOT NULL DEFAULT 'node',    -- center / node
      domains        jsonb  NOT NULL DEFAULT '[]'::jsonb,   -- 原 text[] DEFAULT '{}'，EAI 适配 jsonb
      status         text   NOT NULL DEFAULT 'active',  -- pending / active / suspended / retired
      owner_dept_id  uuid,                              -- EAI 部门，软引用，用于数据范围
      contact_name   text,
      contact_email  text,
      agent_base_url text,                              -- 节点代理地址（二期）
      agent_token_hash text,                            -- 节点令牌的 sha256；重签即吊销旧令牌
      registered_at  timestamptz NOT NULL DEFAULT now(),
      updated_at     timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT ck_node_kind CHECK (kind IN ('center','node')),
      CONSTRAINT ck_node_status CHECK (status IN ('pending','active','suspended','retired'))
    )
    """)

    # 数据集：中心实体
    op.execute("""
    CREATE TABLE mev_dataset (
      dataset_id          text PRIMARY KEY,             -- urn:mat:ds:<node>:<domain>:<seq>
      node_id             text NOT NULL REFERENCES mev_node_registry (node_id),
      domain              text NOT NULL,                -- steel / nonferrous / inorganic / petrochemical / fiber_composite / frontier
      title               text,
      template_ref        text,                         -- 课题 2 模板标识；未绑定时 AIU-01 判不可评
      mapping_ref         text,
      data_class          text NOT NULL DEFAULT 'internal',   -- public / internal / high_value
      license             text,
      status              text NOT NULL DEFAULT 'active',      -- active / frozen / retired
      eval_lock           text NOT NULL DEFAULT 'none',        -- none / evaluating / arbitrating
      current_version_no  integer NOT NULL DEFAULT 1,
      current_fingerprint text NOT NULL,
      record_count        bigint,
      size_bytes          bigint,
      external_ref        text,                         -- 主平台 / 治理流水线中的标识
      source_system       text,                         -- 注册来源系统
      registered_by       uuid,
      registered_at       timestamptz NOT NULL DEFAULT now(),
      updated_at          timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT ck_dataset_class CHECK (data_class IN ('public','internal','high_value')),
      CONSTRAINT ck_dataset_status CHECK (status IN ('active','frozen','retired')),
      CONSTRAINT ck_dataset_lock CHECK (eval_lock IN ('none','evaluating','arbitrating')),
      CONSTRAINT ck_dataset_fp CHECK (current_fingerprint ~ '^sha256:[0-9a-f]{64}$')
    )
    """)
    op.execute("CREATE INDEX idx_dataset_node ON mev_dataset (node_id, status)")
    op.execute("CREATE INDEX idx_dataset_domain ON mev_dataset (domain)")

    # 数据集版本：指纹变化即新版本
    op.execute("""
    CREATE TABLE mev_dataset_version (
      id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      dataset_id    text   NOT NULL REFERENCES mev_dataset (dataset_id),
      version_no    integer NOT NULL,
      fingerprint   text   NOT NULL,
      record_count  bigint,
      size_bytes    bigint,
      snapshot_uri  text,                               -- 高值数据只留指纹，不留快照
      change_note   text,
      registered_by uuid,
      registered_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (dataset_id, version_no),
      UNIQUE (dataset_id, fingerprint),
      CONSTRAINT ck_dsver_fp CHECK (fingerprint ~ '^sha256:[0-9a-f]{64}$')
    )
    """)
    op.execute("CREATE INDEX idx_dsver_fp ON mev_dataset_version (fingerprint)")

    # 血缘节点：统一实体
    op.execute("""
    CREATE TABLE mev_lineage_node (
      node_key    text PRIMARY KEY,                     -- <type>:<ref_id>
      type        text NOT NULL,
      ref_id      text NOT NULL,
      fingerprint text,
      title       text,
      dataset_id  text,                                 -- 归属数据集（冗余，便于取子图）
      created_at  timestamptz NOT NULL DEFAULT now(),
      UNIQUE (type, ref_id),
      CONSTRAINT ck_lnode_type CHECK (type IN
        ('dataset','dataset_version','record','document','model','report','credential','snapshot'))
    )
    """)
    op.execute("CREATE INDEX idx_lnode_dataset ON mev_lineage_node (dataset_id)")

    # 血缘边：追加型，按月 RANGE 分区（分区父表不用 IDENTITY，见文档 §1.1 第 1 条）
    op.execute("CREATE SEQUENCE mev_lineage_edge_seq")
    op.execute("""
    CREATE TABLE mev_lineage_edge (
      edge_seq           bigint NOT NULL DEFAULT nextval('mev_lineage_edge_seq'),
      edge_id            text   NOT NULL,               -- 上报方幂等键
      dataset_id         text   NOT NULL REFERENCES mev_dataset (dataset_id),
      event_type         text   NOT NULL,               -- collect / parse / transform / annotate / evaluate / authorize / publish
      from_ref           text   NOT NULL,
      to_ref             text   NOT NULL,
      operator           text   NOT NULL,
      operator_version   text   NOT NULL,
      actor              text   NOT NULL,               -- 操作者或系统身份
      actor_user_id      uuid,                          -- 人工操作时的 EAI 用户
      source             text   NOT NULL DEFAULT 'pipeline',   -- pipeline / agent / manual
      input_fingerprint  text   NOT NULL,
      output_fingerprint text   NOT NULL,
      params_uri         text,                          -- 参数快照对象
      payload_hash       text   NOT NULL,               -- 事件规范化载荷哈希（进存证链）
      proof_uri          text,                          -- 证据对象；为空计入"存证缺失"
      proof_seq          bigint,                        -- mev_proof_chain.seq
      voided             boolean NOT NULL DEFAULT false,  -- 补偿：写作废标记，不物理删除
      void_reason        text,
      continuity_broken  boolean NOT NULL DEFAULT false,  -- 输入指纹与上游输出指纹不衔接；只打标不拒绝
      reported_by        uuid,
      occurred_at        timestamptz NOT NULL,          -- 分区键
      received_at        timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (edge_id, occurred_at),
      CONSTRAINT ck_edge_event CHECK (event_type IN
        ('collect','parse','transform','annotate','evaluate','authorize','publish')),
      CONSTRAINT ck_edge_source CHECK (source IN ('pipeline','agent','manual')),
      CONSTRAINT ck_edge_in_fp CHECK (input_fingerprint ~ '^sha256:[0-9a-f]{64}$'),
      CONSTRAINT ck_edge_out_fp CHECK (output_fingerprint ~ '^sha256:[0-9a-f]{64}$'),
      CONSTRAINT ck_edge_void CHECK (NOT voided OR void_reason IS NOT NULL)
    ) PARTITION BY RANGE (occurred_at)
    """)
    op.execute("CREATE INDEX idx_edge_dataset ON mev_lineage_edge (dataset_id, occurred_at)")
    op.execute("CREATE INDEX idx_edge_to ON mev_lineage_edge (to_ref)")
    op.execute("CREATE INDEX idx_edge_no_proof ON mev_lineage_edge (dataset_id) WHERE proof_seq IS NULL")
    op.execute("CREATE INDEX idx_edge_broken ON mev_lineage_edge (dataset_id) WHERE continuity_broken")

    # 术语词典：一期自建（本体子系统尚无材料域，见详细设计 §10.4），二期迁入本体
    op.execute("""
    CREATE TABLE mev_term_dictionary (
      id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      domain         text NOT NULL,
      term           text NOT NULL,                      -- 原词（归一化前）
      norm_term      text NOT NULL,                      -- 规范化后的原词：NFKC、小写、空白折叠
      canonical_term text NOT NULL,                      -- 规范词
      term_type      text NOT NULL,                      -- material_system / property / test_standard / instrument / process / unit
      lang           text NOT NULL DEFAULT 'zh',
      source         text,                               -- 词典或标准的出处
      status         text NOT NULL DEFAULT 'confirmed',  -- confirmed / pending（高相似度待人工确认）
      created_by     uuid,
      created_at     timestamptz NOT NULL DEFAULT now(),
      UNIQUE (domain, norm_term, lang),
      CONSTRAINT ck_term_type CHECK (term_type IN
        ('material_system','property','test_standard','instrument','process','unit')),
      CONSTRAINT ck_term_status CHECK (status IN ('confirmed','pending'))
    )
    """)
    op.execute("CREATE INDEX idx_term_trgm ON mev_term_dictionary USING gin (norm_term gin_trgm_ops)")

    op.execute("CREATE TABLE mev_lineage_edge_pdefault PARTITION OF mev_lineage_edge DEFAULT")
    # 月度分区由维护活动提前 3 个月创建，命名 mev_lineage_edge_p<yyyymm>

    # 来源凭证
    op.execute("""
    CREATE TABLE mev_credential (
      cred_id            text PRIMARY KEY,              -- urn:mat:cred:<主体>:<序号>
      subject_type       text   NOT NULL,               -- dataset / node / org / instrument / literature
      subject_id         text   NOT NULL,
      type               text   NOT NULL,               -- org_qualification / instrument_calibration / literature_doi / node_signature
      payload_uri        text   NOT NULL,
      payload_fingerprint text  NOT NULL,
      issuer_signature   text,                          -- 签发方签名（hex），验签用
      issued_by          text   NOT NULL,
      issued_at          timestamptz NOT NULL,
      expires_at         timestamptz,
      revoked            boolean NOT NULL DEFAULT false,
      revoked_at         timestamptz,
      revoked_by         uuid,
      revocation_reason  text,
      last_verify        jsonb,                         -- 最近一次验签结果缓存
      last_verify_at     timestamptz,
      proof_seq          bigint,                        -- 签发事件在存证链上的序号
      created_by         uuid,
      created_at         timestamptz NOT NULL DEFAULT now(),
      UNIQUE (subject_id, type, payload_fingerprint),
      CONSTRAINT ck_cred_subject CHECK (subject_type IN ('dataset','node','org','instrument','literature')),
      CONSTRAINT ck_cred_type CHECK (type IN
        ('org_qualification','instrument_calibration','literature_doi','node_signature')),
      CONSTRAINT ck_cred_fp CHECK (payload_fingerprint ~ '^sha256:[0-9a-f]{64}$'),
      CONSTRAINT ck_cred_revoke CHECK (NOT revoked OR revoked_at IS NOT NULL)
    )
    """)
    op.execute("CREATE INDEX idx_cred_expiry ON mev_credential (expires_at) WHERE NOT revoked")
    op.execute("CREATE INDEX idx_cred_subject ON mev_credential (subject_id)")

    # ─────────────────────────────────────────────────────────────
    # §5.1 评价（eval）
    # ─────────────────────────────────────────────────────────────
    op.execute("""
    CREATE TABLE mev_eval_task (
      task_id                 text PRIMARY KEY,         -- mev.evaltask.<uuid>
      dataset_id              text NOT NULL REFERENCES mev_dataset (dataset_id),
      dataset_fingerprint     text NOT NULL,            -- 发起时锁定
      scope                   jsonb NOT NULL DEFAULT '["TRU","GEN","REL","REP","AIU"]'::jsonb,  -- 原 text[]，EAI 适配
      targeted_indicators     jsonb,                    -- 定向复评时指定指标（原 text[]）
      carried_from_task_id    text REFERENCES mev_eval_task (task_id),   -- 未受影响结果的携带来源
      trigger_type            text NOT NULL,            -- manual / ingest / periodic / appeal / repro / recompute
      weight_profile_id       text NOT NULL,
      weight_profile_version  text NOT NULL,
      dict_ver                text NOT NULL REFERENCES mev_dict_release (dict_ver),
      priority                text NOT NULL DEFAULT 'normal',   -- low / normal / high
      status                  text NOT NULL DEFAULT 'pending',
      stage                   text,                     -- prepare / collect / compute / gate / aggregate / explain / review / publish
      progress                numeric(5,2) NOT NULL DEFAULT 0,
      gate_hits               jsonb NOT NULL DEFAULT '[]'::jsonb,   -- 原 text[]
      temporal_workflow_id    text,
      temporal_run_id         text,
      callback_url            text,
      idempotency_key         text,
      requested_by            uuid,
      requested_by_node_id    text,
      error_code              text,
      error_message           text,
      created_at              timestamptz NOT NULL DEFAULT now(),
      started_at              timestamptz,
      finished_at             timestamptz,
      FOREIGN KEY (weight_profile_id, weight_profile_version)
        REFERENCES mev_config_profile (profile_id, version),
      CONSTRAINT ck_task_scope CHECK (
        scope <@ '["TRU","GEN","REL","REP","AIU"]'::jsonb AND jsonb_array_length(scope) > 0),
      CONSTRAINT ck_task_trigger CHECK (trigger_type IN
        ('manual','ingest','periodic','appeal','repro','recompute')),
      CONSTRAINT ck_task_priority CHECK (priority IN ('low','normal','high')),
      CONSTRAINT ck_task_status CHECK (status IN
        ('pending','running','waiting_review','suspended','succeeded','failed','cancelled','timeout')),
      CONSTRAINT ck_task_fp CHECK (dataset_fingerprint ~ '^sha256:[0-9a-f]{64}$')
    )
    """)
    op.execute("CREATE INDEX idx_task_dataset ON mev_eval_task (dataset_id, created_at DESC)")
    op.execute("CREATE INDEX idx_task_status ON mev_eval_task (status, priority, created_at)")
    op.execute(
        "CREATE UNIQUE INDEX uk_task_idem ON mev_eval_task (idempotency_key) "
        "WHERE idempotency_key IS NOT NULL"
    )
    # 同一数据集同时至多一个进行中的任务
    op.execute(
        "CREATE UNIQUE INDEX uk_task_active ON mev_eval_task (dataset_id) "
        "WHERE status IN ('pending','running','waiting_review','suspended')"
    )

    op.execute("""
    CREATE TABLE mev_eval_task_stage (
      task_id      text NOT NULL REFERENCES mev_eval_task (task_id),
      stage        text NOT NULL,
      status       text NOT NULL,
      started_at   timestamptz,
      finished_at  timestamptz,
      error_code   text,          -- 检测器未接入等失败原因（MEV-GEN-50301）
      detail       jsonb NOT NULL DEFAULT '{}'::jsonb,
      PRIMARY KEY (task_id, stage),
      CONSTRAINT ck_stage_status CHECK (status IN ('pending','running','succeeded','failed','skipped'))
    )
    """)

    # 指标结果：追加不可变，按数据集 HASH 分区（16；父表用独立序列，见 §1.1 第 1 条）
    op.execute("CREATE SEQUENCE mev_indicator_result_seq")
    op.execute("""
    CREATE TABLE mev_indicator_result (
      result_id            bigint NOT NULL DEFAULT nextval('mev_indicator_result_seq'),
      task_id              text   NOT NULL REFERENCES mev_eval_task (task_id),
      dataset_id           text   NOT NULL,             -- 冗余，分区键
      indicator_id         text   NOT NULL,
      indicator_version    text   NOT NULL,
      operator_id          text   NOT NULL,
      operator_version     text   NOT NULL,
      score                numeric(6,4),                 -- N/A 为 NULL
      verdict              text   NOT NULL,              -- excellent / good / pass / fail / not_evaluable
      na_flag              boolean NOT NULL DEFAULT false,
      na_reason            text,
      raw_value            jsonb  NOT NULL DEFAULT '{}'::jsonb,   -- 原始统计量（分子/分母）
      inputs               jsonb  NOT NULL DEFAULT '{}'::jsonb,   -- 关键输入值快照
      input_fingerprint    text,                        -- 输入数据指纹
      rule_hits            jsonb  NOT NULL DEFAULT '[]'::jsonb,   -- 原 text[]
      evidence_uri         text   NOT NULL,             -- 证据对象
      evidence_fingerprint text,
      chain_complete       boolean NOT NULL DEFAULT false,       -- 证据链五元组齐备
      carried_from_result_id bigint,                     -- 定向复评携带的来源结果
      audit_required       boolean NOT NULL DEFAULT false,
      duration_ms          integer,
      computed_at          timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (result_id, dataset_id),
      UNIQUE (task_id, indicator_id, indicator_version, dataset_id),
      FOREIGN KEY (indicator_id, indicator_version)
        REFERENCES mev_indicator_card (indicator_id, version),
      FOREIGN KEY (operator_id, operator_version)
        REFERENCES mev_operator (operator_id, version),
      FOREIGN KEY (carried_from_result_id, dataset_id)
        REFERENCES mev_indicator_result (result_id, dataset_id),
      CONSTRAINT ck_result_verdict CHECK (verdict IN ('excellent','good','pass','fail','not_evaluable')),
      CONSTRAINT ck_result_score CHECK (score IS NULL OR score BETWEEN 0 AND 1),
      -- score=NULL、na_flag=true、verdict=not_evaluable 三者必须同时成立
      CONSTRAINT ck_result_na CHECK (
        (na_flag AND score IS NULL AND verdict = 'not_evaluable')
        OR (NOT na_flag AND score IS NOT NULL AND verdict <> 'not_evaluable')),
      -- 证据链强约束：非 N/A 结果五元组缺一即写入失败
      CONSTRAINT ck_result_chain CHECK (
        na_flag OR (chain_complete AND input_fingerprint IS NOT NULL AND operator_version IS NOT NULL))
    ) PARTITION BY HASH (dataset_id)
    """)
    op.execute("CREATE INDEX idx_result_ind ON mev_indicator_result (indicator_id, computed_at DESC)")
    op.execute("CREATE INDEX idx_result_na ON mev_indicator_result (indicator_id) WHERE na_flag")
    op.execute("""
    DO $$ BEGIN
      FOR i IN 0..15 LOOP
        EXECUTE format(
          'CREATE TABLE mev_indicator_result_h%s PARTITION OF mev_indicator_result
             FOR VALUES WITH (MODULUS 16, REMAINDER %s)', lpad(i::text, 2, '0'), i);
      END LOOP;
    END $$;
    """)

    # 评价报告：不可变 + 替代链（列级受控更新见 §7.3 触发器）
    op.execute("""
    CREATE TABLE mev_eval_report (
      report_id                text PRIMARY KEY,        -- mev.evalreport.<uuid>@v<n>
      task_id                  text NOT NULL UNIQUE REFERENCES mev_eval_task (task_id),
      dataset_id               text NOT NULL REFERENCES mev_dataset (dataset_id),
      dataset_fingerprint      text NOT NULL,
      dict_ver                 text NOT NULL REFERENCES mev_dict_release (dict_ver),
      weight_profile_id        text NOT NULL,
      weight_profile_version   text NOT NULL,
      operator_set_hash        text NOT NULL,           -- 本报告用到的算子版本集合哈希（锁定四元组之一）
      total_score              numeric(6,4) NOT NULL CHECK (total_score BETWEEN 0 AND 1),
      confidence               numeric(4,3) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
      coverage                 numeric(4,3) NOT NULL,   -- 权重覆盖率
      grade                    text NOT NULL,           -- A / B / C / D
      limited                  boolean NOT NULL DEFAULT false,   -- 评价受限
      dim_scores               jsonb  NOT NULL,         -- {"TRU":{"score":…,"coverage":…,"verdict":…}, …}
      gate_hits                jsonb NOT NULL DEFAULT '[]'::jsonb,   -- 原 text[]
      blocked                  boolean NOT NULL DEFAULT false,
      evidence_complete        boolean NOT NULL DEFAULT false,
      improvement_plan         jsonb  NOT NULL DEFAULT '[]'::jsonb,
      explanation              jsonb,                   -- Agent 生成的解释与引用（仅文本）
      explanation_confirmed_by uuid,                    -- 人工确认解释的复核人
      review_override_note     text,                    -- 人工改分理由；改分必填
      evidence_bundle_uri      text,
      report_file_uri          text,                    -- PDF
      report_hash              text,
      status                   text NOT NULL DEFAULT 'draft',
      signed_by                uuid,
      signed_by_name           text,
      published_at             timestamptz,
      superseded_by            text UNIQUE REFERENCES mev_eval_report (report_id),
      proof_seq                bigint,
      created_at               timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY (weight_profile_id, weight_profile_version)
        REFERENCES mev_config_profile (profile_id, version),
      CONSTRAINT ck_report_grade CHECK (grade IN ('A','B','C','D')),
      CONSTRAINT ck_report_status CHECK (status IN
        ('draft','in_review','rejected','publishable','published','superseded')),
      CONSTRAINT ck_report_publish CHECK (status <> 'published' OR
        (signed_by IS NOT NULL AND published_at IS NOT NULL AND evidence_complete)),
      CONSTRAINT ck_report_superseded CHECK (status <> 'superseded' OR superseded_by IS NOT NULL),
      CONSTRAINT ck_report_no_self CHECK (superseded_by IS NULL OR superseded_by <> report_id)
    )
    """)
    op.execute("CREATE INDEX idx_report_dataset ON mev_eval_report (dataset_id, published_at DESC)")
    op.execute(
        "CREATE INDEX idx_report_grade ON mev_eval_report (grade) WHERE status = 'published'"
    )
    # 每个数据集至多一份生效报告
    op.execute(
        "CREATE UNIQUE INDEX uk_report_active ON mev_eval_report (dataset_id) "
        "WHERE superseded_by IS NULL AND status = 'published'"
    )

    # 人工复核任务
    op.execute("""
    CREATE TABLE mev_review_task (
      review_id            text PRIMARY KEY,
      kind                 text NOT NULL,               -- eval_sample / gate_hit / low_confidence / gen_assay / publish_approval / recompute_check
      target_type          text NOT NULL,               -- report / assay / task
      target_id            text NOT NULL,
      task_id              text REFERENCES mev_eval_task (task_id),
      title                text NOT NULL,
      assignee_id          uuid,
      assignee_role        text,                        -- 期望的 EAI 角色 code
      status               text NOT NULL DEFAULT 'pending',   -- pending / assigned / decided / rejected / cancelled / timeout
      decision             jsonb,                       -- {action, note, overrides:{indicator_id:score}}
      decided_by           uuid,
      decided_at           timestamptz,
      sla_due_at           timestamptz,
      workflow_instance_id text,                        -- EAI Workflow 实例（走工作流平台时）
      created_at           timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT ck_review_kind CHECK (kind IN
        ('eval_sample','gate_hit','low_confidence','gen_assay','publish_approval','recompute_check')),
      CONSTRAINT ck_review_status CHECK (status IN
        ('pending','assigned','decided','rejected','cancelled','timeout'))
    )
    """)
    op.execute(
        "CREATE INDEX idx_review_open ON mev_review_task (status, kind, sla_due_at) "
        "WHERE status IN ('pending','assigned')"
    )

    # ─────────────────────────────────────────────────────────────
    # §5.2 AI 生成鉴定（gen）
    # ─────────────────────────────────────────────────────────────
    op.execute("""
    CREATE TABLE mev_gen_assay (
      assay_id                   text PRIMARY KEY,      -- mev.genassay.<uuid>
      dataset_id                 text NOT NULL REFERENCES mev_dataset (dataset_id),
      dataset_fingerprint        text NOT NULL,
      eval_task_id               text REFERENCES mev_eval_task (task_id),   -- 隶属的评价任务；独立鉴定为空
      modalities                 jsonb NOT NULL,        -- 原 text[]，EAI 适配 jsonb
      sample_size                integer NOT NULL CHECK (sample_size > 0),
      sampling                   text NOT NULL DEFAULT 'stratified',   -- stratified / random / full
      random_seed                bigint NOT NULL,
      detector_profile_id        text,
      detector_profile_version   text,
      label_check                jsonb  NOT NULL DEFAULT '{}'::jsonb,
      detector_scores            jsonb  NOT NULL DEFAULT '{}'::jsonb,
      fusion_score               numeric(4,3) CHECK (fusion_score IS NULL OR fusion_score BETWEEN 0 AND 1),
      confidence                 numeric(4,3),
      verdict                    text,                  -- no_sign / suspected / likely / generated / conflict
      synthetic_ratio            numeric(4,3),
      ratio_ci                   jsonb CHECK (ratio_ci IS NULL OR jsonb_array_length(ratio_ci) = 2),  -- 原 numeric(4,3)[]
      gate_hits                  jsonb NOT NULL DEFAULT '[]'::jsonb,   -- 原 text[]
      review_status              text NOT NULL DEFAULT 'pending',   -- pending / done / conflict / not_required
      review_decision            jsonb,
      reviewed_by                uuid,
      reviewed_at                timestamptz,
      status                     text NOT NULL DEFAULT 'pending',
      evidence_uri               text,
      error_code                 text,               -- 检测器不可用等失败原因（MEV-GEN-50301）
      created_by                 uuid,
      created_at                 timestamptz NOT NULL DEFAULT now(),
      finished_at                timestamptz,
      FOREIGN KEY (detector_profile_id, detector_profile_version)
        REFERENCES mev_config_profile (profile_id, version),
      CONSTRAINT ck_assay_modality CHECK (modalities <@ '["text","image","numeric","mixed"]'::jsonb
        AND jsonb_array_length(modalities) > 0),
      CONSTRAINT ck_assay_sampling CHECK (sampling IN ('stratified','random','full')),
      CONSTRAINT ck_assay_verdict CHECK (verdict IS NULL OR verdict IN
        ('no_sign','suspected','likely','generated','conflict')),
      CONSTRAINT ck_assay_review CHECK (review_status IN ('pending','done','conflict','not_required')),
      CONSTRAINT ck_assay_status CHECK (status IN
        ('pending','running','waiting_review','succeeded','failed','cancelled'))
    )
    """)
    op.execute("CREATE INDEX idx_assay_dataset ON mev_gen_assay (dataset_id, created_at DESC)")
    op.execute(
        "CREATE INDEX idx_assay_review ON mev_gen_assay (review_status) "
        "WHERE review_status IN ('pending','conflict')"
    )

    # 鉴定样本明细：按任务 HASH 分区（8；父表用独立序列）
    op.execute("CREATE SEQUENCE mev_gen_assay_sample_seq")
    op.execute("""
    CREATE TABLE mev_gen_assay_sample (
      sample_id         bigint NOT NULL DEFAULT nextval('mev_gen_assay_sample_seq'),
      assay_id          text NOT NULL REFERENCES mev_gen_assay (assay_id),
      sample_key        text NOT NULL,                  -- 记录指纹或抽样键
      modality          text NOT NULL,
      record_fingerprint text,
      scores            jsonb  NOT NULL DEFAULT '{}'::jsonb,
      machine_verdict   text,                          -- no_sign / suspected / likely / generated
      human_verdict     text,                          -- 人工复核结论（含 generated / no_sign / uncertain）
      in_review_set     boolean NOT NULL DEFAULT false, -- 是否进入人工复核集
      evidence_uri      text,
      PRIMARY KEY (sample_id, assay_id),
      UNIQUE (assay_id, sample_key)
    ) PARTITION BY HASH (assay_id)
    """)
    op.execute("""
    DO $$ BEGIN
      FOR i IN 0..7 LOOP
        EXECUTE format(
          'CREATE TABLE mev_gen_assay_sample_h%s PARTITION OF mev_gen_assay_sample
             FOR VALUES WITH (MODULUS 8, REMAINDER %s)', i, i);
      END LOOP;
    END $$;
    """)

    # 鉴定误判率：按检测器配置版本公开
    op.execute("""
    CREATE TABLE mev_gen_detector_metrics (
      id                         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      detector_profile_id        text NOT NULL,
      detector_profile_version   text NOT NULL,
      modality                   text NOT NULL,
      review_set_size            integer NOT NULL,
      tp integer NOT NULL, fp integer NOT NULL, fn integer NOT NULL, tn integer NOT NULL,
      false_positive_rate         numeric(6,4) NOT NULL,
      false_negative_rate         numeric(6,4) NOT NULL,
      computed_at                timestamptz NOT NULL DEFAULT now(),
      UNIQUE (detector_profile_id, detector_profile_version, modality),
      FOREIGN KEY (detector_profile_id, detector_profile_version)
        REFERENCES mev_config_profile (profile_id, version)
    )
    """)

    # ─────────────────────────────────────────────────────────────
    # §5.3 可靠性与复现（rel / repro）
    # ─────────────────────────────────────────────────────────────
    op.execute("""
    CREATE TABLE mev_rel_check (
      check_id                  text PRIMARY KEY,       -- mev.relcheck.<uuid>
      eval_task_id              text REFERENCES mev_eval_task (task_id),
      dataset_id                text NOT NULL REFERENCES mev_dataset (dataset_id),
      dataset_fingerprint       text NOT NULL,
      rule_set_id               text NOT NULL,
      rule_set_version          text NOT NULL,
      checks                    jsonb NOT NULL,         -- 原 text[]，EAI 适配 jsonb
      status                    text NOT NULL DEFAULT 'pending',
      total_records             bigint,
      checked_records           bigint,
      violation_count_error     integer NOT NULL DEFAULT 0,
      violation_count_warn      integer NOT NULL DEFAULT 0,
      score                    numeric(6,4),
      reason                   text,
      evidence_uri              text,
      error_code                text,
      created_at                timestamptz NOT NULL DEFAULT now(),
      finished_at               timestamptz,
      FOREIGN KEY (rule_set_id, rule_set_version)
        REFERENCES mev_config_profile (profile_id, version),
      CONSTRAINT ck_rel_checks CHECK (checks <@ '["constraint","reference_dev","internal_consistency","replicate_agreement","outlier","unit_norm"]'::jsonb),
      CONSTRAINT ck_rel_status CHECK (status IN
        ('pending','running','succeeded','failed','cancelled','not_evaluable'))
    )
    """)
    op.execute("CREATE INDEX idx_rel_dataset ON mev_rel_check (dataset_id, created_at DESC)")

    # 可靠性违规明细：按月 RANGE 分区（父表用独立序列）
    op.execute("CREATE SEQUENCE mev_rel_violation_seq")
    op.execute("""
    CREATE TABLE mev_rel_violation (
      violation_id     bigint NOT NULL DEFAULT nextval('mev_rel_violation_seq'),
      check_id         text NOT NULL REFERENCES mev_rel_check (check_id),
      dataset_id       text NOT NULL,
      rule_id          text NOT NULL,
      rule_set_version text NOT NULL,
      severity         text NOT NULL,                  -- error / warn
      field_path       text,
      record_fingerprint text,
      observed         jsonb,
      expected         jsonb,
      message          text,
      evidence_uri     text,
      occurred_at      timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (violation_id, occurred_at),
      CONSTRAINT ck_violation_sev CHECK (severity IN ('error','warn'))
    ) PARTITION BY RANGE (occurred_at)
    """)
    op.execute("CREATE INDEX idx_violation_ds ON mev_rel_violation (dataset_id, occurred_at DESC)")
    op.execute("CREATE INDEX idx_violation_rule ON mev_rel_violation (check_id, rule_id)")
    op.execute("CREATE TABLE mev_rel_violation_pdefault PARTITION OF mev_rel_violation DEFAULT")

    # 标准参考值库（含不确定度），按领域建设
    op.execute("""
    CREATE TABLE mev_reference_value (
      id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      domain           text NOT NULL,
      material_system  text NOT NULL,                   -- 材料体系
      property         text NOT NULL,                   -- 性能/成分指标
      value            numeric NOT NULL,
      uncertainty      numeric,
      unit             text NOT NULL,
      conditions       jsonb NOT NULL DEFAULT '{}'::jsonb,   -- 温度、应变率等试验条件
      template_field   text,                            -- 对应模板字段路径
      source_type      text NOT NULL,                   -- standard / handbook / cert_ref_material / literature
      source_ref       text NOT NULL,                   -- 标准号或 DOI
      valid_from       date,
      valid_to         date,
      created_by       uuid NOT NULL,
      created_at       timestamptz NOT NULL DEFAULT now(),
      UNIQUE (domain, material_system, property, source_ref, conditions),
      CONSTRAINT ck_ref_source CHECK (source_type IN ('standard','handbook','cert_ref_material','literature'))
    )
    """)
    op.execute("CREATE INDEX idx_ref_lookup ON mev_reference_value (domain, material_system, property)")

    # 单位换算（可种子化；术语与量纲语义由本体子系统提供）
    op.execute("""
    CREATE TABLE mev_unit_conversion (
      id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      dimension    text NOT NULL,                       -- 量纲：length / temperature / stress …
      from_unit    text NOT NULL,
      to_unit      text NOT NULL,
      factor       numeric NOT NULL,
      "offset"     numeric NOT NULL DEFAULT 0,          -- to = from * factor + offset
      UNIQUE (dimension, from_unit, to_unit)
    )
    """)

    op.execute("""
    CREATE TABLE mev_repro_snapshot (
      snapshot_id        text PRIMARY KEY,              -- mev.reprosnap.<uuid>
      dataset_id         text NOT NULL REFERENCES mev_dataset (dataset_id),
      dataset_fingerprint text NOT NULL,
      elements           jsonb  NOT NULL,               -- 八要素，每项 {present, uri, fingerprint, note}
      completeness       numeric(4,3) NOT NULL CHECK (completeness BETWEEN 0 AND 1),
      missing_elements   jsonb NOT NULL DEFAULT '[]'::jsonb,   -- 原 text[]，EAI 适配
      image_ref          text,                          -- 运行镜像 digest
      script_uri         text,
      random_seed        text,
      env_uri            text,                          -- 软件环境锁定文件
      bundle_uri         text,                          -- 八要素打包对象
      bundle_fingerprint text NOT NULL,
      created_by         uuid,
      created_at         timestamptz NOT NULL DEFAULT now(),
      UNIQUE (dataset_id, bundle_fingerprint)
    )
    """)

    op.execute("""
    CREATE TABLE mev_repro_task (
      task_id                   text PRIMARY KEY,        -- mev.reprotask.<uuid>
      snapshot_id               text NOT NULL REFERENCES mev_repro_snapshot (snapshot_id),
      dataset_id                text NOT NULL,
      eval_task_id              text REFERENCES mev_eval_task (task_id),
      tolerance_profile_id      text NOT NULL,
      tolerance_profile_version text NOT NULL,
      executor                  text NOT NULL,           -- sandbox / node / offline
      node_id                   text,                    -- executor=node 时必填
      sample_ratio              numeric(5,4) NOT NULL DEFAULT 0.2000 CHECK (sample_ratio BETWEEN 0.05 AND 1),
      timeout_minutes           integer NOT NULL DEFAULT 120,
      status                    text NOT NULL DEFAULT 'pending',
      executor_ref              text,                    -- 沙箱句柄 / 节点执行号 / 离线包号
      progress                  numeric(5,2) NOT NULL DEFAULT 0,
      heartbeat_at              timestamptz,
      success_rate              numeric(4,3),
      deviation_mean            numeric(10,6),
      deviations                jsonb  NOT NULL DEFAULT '[]'::jsonb,   -- 汇总；逐条见 mev_repro_deviation
      failure_taxonomy          jsonb NOT NULL DEFAULT '[]'::jsonb,    -- 原 text[]
      verdict                   text,
      result_uri                text,
      result_fingerprint        text,
      failure_reason            text,
      temporal_workflow_id      text,
      created_by                uuid,
      created_at                timestamptz NOT NULL DEFAULT now(),
      started_at                timestamptz,
      finished_at               timestamptz,
      FOREIGN KEY (tolerance_profile_id, tolerance_profile_version)
        REFERENCES mev_config_profile (profile_id, version),
      CONSTRAINT ck_repro_executor CHECK (executor IN ('sandbox','node','offline')),
      CONSTRAINT ck_repro_node CHECK (executor <> 'node' OR node_id IS NOT NULL),
      CONSTRAINT ck_repro_status CHECK (status IN
        ('pending','dispatched','running','succeeded','failed','timeout','not_evaluable','cancelled')),
      CONSTRAINT ck_repro_taxonomy CHECK (failure_taxonomy <@ '["missing_element","env_not_restorable","out_of_tolerance","timeout"]'::jsonb),
      CONSTRAINT ck_repro_verdict CHECK (verdict IS NULL OR verdict IN
        ('excellent','good','pass','fail','not_evaluable'))
    )
    """)
    op.execute("CREATE INDEX idx_repro_dataset ON mev_repro_task (dataset_id, created_at DESC)")
    op.execute("CREATE INDEX idx_repro_status ON mev_repro_task (status, created_at)")
    op.execute(
        "CREATE UNIQUE INDEX uk_repro_active ON mev_repro_task (snapshot_id) "
        "WHERE status IN ('pending','dispatched','running')"
    )

    op.execute("""
    CREATE TABLE mev_repro_deviation (
      task_id            text NOT NULL REFERENCES mev_repro_task (task_id),
      record_fingerprint text NOT NULL,
      metric             text NOT NULL,
      original_value     numeric,
      reproduced_value   numeric,
      tolerance          numeric,
      within_tolerance   boolean,
      PRIMARY KEY (task_id, record_fingerprint, metric)
    )
    """)

    # ─────────────────────────────────────────────────────────────
    # §5.4 AI 可用性依赖（aiu）
    # ─────────────────────────────────────────────────────────────
    op.execute("""
    CREATE TABLE mev_aiu_dependency (
      id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      dataset_id      text NOT NULL REFERENCES mev_dataset (dataset_id),
      dataset_fingerprint text NOT NULL,                -- 产物对应的数据指纹，不匹配即拒绝
      kind            text NOT NULL,                    -- template_validation / contamination_check / annotation_audit / modality_alignment
      source_system   text NOT NULL,                    -- 如 task2-template-validator
      source_version   text NOT NULL,
      external_ref    text NOT NULL,                    -- 来源报告 ID
      payload         jsonb NOT NULL,
      summary         jsonb NOT NULL DEFAULT '{}'::jsonb,   -- 归一化后的通过率等摘要
      evidence_uri    text,
      received_by     uuid,
      received_at     timestamptz NOT NULL DEFAULT now(),
      UNIQUE (dataset_id, kind, source_system, external_ref),
      CONSTRAINT ck_aiu_kind CHECK (kind IN
        ('template_validation','contamination_check','annotation_audit','modality_alignment')),
      CONSTRAINT ck_aiu_fp CHECK (dataset_fingerprint ~ '^sha256:[0-9a-f]{64}$')
    )
    """)
    op.execute("CREATE INDEX idx_aiu_latest ON mev_aiu_dependency (dataset_id, kind, received_at DESC)")

    # ─────────────────────────────────────────────────────────────
    # §5.5 价值评估（value）
    # ─────────────────────────────────────────────────────────────
    op.execute("""
    CREATE TABLE mev_value_assessment (
      assess_id                 text PRIMARY KEY,        -- mev.valueassess.<uuid>
      dataset_id                text NOT NULL REFERENCES mev_dataset (dataset_id),
      quality_report_id         text NOT NULL REFERENCES mev_eval_report (report_id),
      quality_score             numeric(6,4) NOT NULL,
      quality_grade             text NOT NULL,
      scenario                  text NOT NULL,           -- training / trading / regulation
      weight_profile_id         text NOT NULL,
      weight_profile_version    text NOT NULL,
      window_months             integer NOT NULL DEFAULT 12,
      value_score               numeric(6,4) CHECK (value_score IS NULL OR value_score BETWEEN 0 AND 100),
      confidence                numeric(4,3),
      low_confidence            boolean NOT NULL DEFAULT false,
      dims                      jsonb  NOT NULL DEFAULT '{}'::jsonb,
      attribution               jsonb  NOT NULL DEFAULT '[]'::jsonb,
      econ_reference            jsonb,
      peer_cohort               text,                    -- 同类 = 领域 + 模板 + 规模分箱
      peer_rank                 integer,
      peer_total                integer,
      status                    text NOT NULL DEFAULT 'pending',
      superseded_by             text REFERENCES mev_value_assessment (assess_id),
      created_by                uuid,
      created_at                timestamptz NOT NULL DEFAULT now(),
      finished_at               timestamptz,
      FOREIGN KEY (weight_profile_id, weight_profile_version)
        REFERENCES mev_config_profile (profile_id, version),
      CONSTRAINT ck_value_scenario CHECK (scenario IN ('training','trading','regulation')),
      CONSTRAINT ck_value_status CHECK (status IN ('pending','running','succeeded','failed','cancelled'))
    )
    """)
    op.execute("CREATE INDEX idx_value_dataset ON mev_value_assessment (dataset_id, created_at DESC)")
    op.execute("CREATE INDEX idx_value_report ON mev_value_assessment (quality_report_id)")

    # 对标排名快照：同类 = 领域 + 模板 + 规模分箱
    op.execute("""
    CREATE TABLE mev_value_benchmark (
      id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      cohort       text NOT NULL,
      dataset_id   text NOT NULL,
      scenario     text NOT NULL,
      rank         integer NOT NULL,
      total        integer NOT NULL,
      value_score  numeric(6,4) NOT NULL,
      computed_at  timestamptz NOT NULL DEFAULT now(),
      UNIQUE (cohort, dataset_id, scenario, computed_at)
    )
    """)

    # 复用/引用/下载事件：需求热度、复用度、贡献计量的数据源
    op.execute("""
    CREATE TABLE mev_usage_event (
      id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      dataset_id     text NOT NULL REFERENCES mev_dataset (dataset_id),
      event_type     text NOT NULL,                     -- download / view / cite / reuse / train_job
      event_count    integer NOT NULL DEFAULT 1 CHECK (event_count >= 0),
      occurred_date  date NOT NULL,
      source_system  text NOT NULL,                     -- portal / task3-pipeline / settlement
      external_ref   text NOT NULL,                     -- 来源事件 ID，幂等键
      payload        jsonb NOT NULL DEFAULT '{}'::jsonb,
      received_at    timestamptz NOT NULL DEFAULT now(),
      UNIQUE (source_system, external_ref),
      CONSTRAINT ck_usage_type CHECK (event_type IN ('download','view','cite','reuse','train_job'))
    )
    """)
    op.execute("CREATE INDEX idx_usage_ds_date ON mev_usage_event (dataset_id, occurred_date)")

    # 赋能成效反馈（课题 3）
    op.execute("""
    CREATE TABLE mev_enablement_feedback (
      id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      dataset_id         text NOT NULL REFERENCES mev_dataset (dataset_id),
      source_system      text NOT NULL,
      external_ref       text NOT NULL,
      model_gain         numeric(10,6),                 -- 模型指标增益
      cycle_shortening   numeric(6,4),                  -- 研发周期缩短比例
      payload            jsonb NOT NULL DEFAULT '{}'::jsonb,
      evidence_uri       text,
      received_at        timestamptz NOT NULL DEFAULT now(),
      UNIQUE (source_system, external_ref)
    )
    """)

    # ─────────────────────────────────────────────────────────────
    # §6 运营与审计（ops / audit）
    # ─────────────────────────────────────────────────────────────
    op.execute("""
    CREATE TABLE mev_dispute (
      dispute_id            text PRIMARY KEY,           -- mev.dispute.<uuid>
      report_id             text NOT NULL REFERENCES mev_eval_report (report_id),
      indicator_id          text,                       -- 空 = 对整体报告申诉
      scope                 text NOT NULL DEFAULT 'report',   -- report / indicator
      applicant_id          uuid NOT NULL,
      applicant_node_id     text,
      reason                text NOT NULL,
      requested_action      text NOT NULL,              -- recompute / rule_review / withdraw
      evidence_uris         jsonb NOT NULL DEFAULT '[]'::jsonb,   -- 原 text[]，EAI 适配
      status                text NOT NULL DEFAULT 'open',      -- open / evidence_review / arbitrating / resolved / rejected / withdrawn
      arbitration_result    jsonb,                      -- {upheld, recompute_indicators, note}
      arbitrator_id         uuid,
      arbitrated_at         timestamptz,
      recompute_task_id     text REFERENCES mev_eval_task (task_id),
      sla_hours             integer NOT NULL DEFAULT 120,
      sla_due_at            timestamptz NOT NULL,
      workflow_instance_id  text,                       -- EAI Workflow 实例
      temporal_workflow_id  text,
      resolved_at           timestamptz,
      created_at            timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT ck_dispute_scope CHECK (scope IN ('report','indicator')),
      CONSTRAINT ck_dispute_target CHECK (scope = 'report' OR indicator_id IS NOT NULL),
      CONSTRAINT ck_dispute_action CHECK (requested_action IN ('recompute','rule_review','withdraw')),
      CONSTRAINT ck_dispute_status CHECK (status IN
        ('open','evidence_review','arbitrating','resolved','rejected','withdrawn'))
    )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uk_dispute_open ON mev_dispute (report_id) "
        "WHERE status IN ('open','evidence_review','arbitrating')"
    )

    op.execute("""
    CREATE TABLE mev_reeval_policy (
      id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      domain                text,                       -- NULL = 全部领域
      grade                 text NOT NULL,              -- A / B / C / D
      interval_months       integer NOT NULL CHECK (interval_months BETWEEN 1 AND 36),
      fingerprint_change_reval boolean NOT NULL DEFAULT true,
      reval_delay_hours     integer NOT NULL DEFAULT 24,
      enabled               boolean NOT NULL DEFAULT true,
      created_by            uuid NOT NULL,
      created_at            timestamptz NOT NULL DEFAULT now(),
      UNIQUE (domain, grade),
      CONSTRAINT ck_reeval_grade CHECK (grade IN ('A','B','C','D'))
    )
    """)

    op.execute("""
    CREATE TABLE mev_batch_schedule (
      id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      name         text NOT NULL,
      node_id      text REFERENCES mev_node_registry (node_id),
      "filter"     jsonb NOT NULL DEFAULT '{}'::jsonb,  -- 数据集过滤条件
      cron         text NOT NULL,                       -- 平台时区，五段式
      scope        jsonb NOT NULL DEFAULT '["TRU","GEN","REL","REP","AIU"]'::jsonb,  -- 原 text[]
      enabled      boolean NOT NULL DEFAULT true,
      last_run_at  timestamptz,
      created_by   uuid NOT NULL,
      created_at   timestamptz NOT NULL DEFAULT now()
    )
    """)

    # 贡献计量：周期聚合，可重算覆盖
    op.execute("""
    CREATE TABLE mev_contribution (
      node_id        text NOT NULL,
      dataset_id     text NOT NULL REFERENCES mev_dataset (dataset_id),
      period         date  NOT NULL,                    -- 月首
      reuse_cnt      integer NOT NULL DEFAULT 0,
      cite_cnt       integer NOT NULL DEFAULT 0,
      download_cnt   integer NOT NULL DEFAULT 0,
      model_gain     numeric(10,6),
      quality_grade  text,
      quality_factor numeric(6,4),
      score          numeric(10,4) NOT NULL,
      computed_at    timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (node_id, dataset_id, period)
    )
    """)

    # 站内通知与待办收件箱
    op.execute("""
    CREATE TABLE mev_notification (
      id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      recipient_id  uuid,                               -- 空 = 按角色广播
      role_code     text,
      kind          text NOT NULL,                      -- review / arbitration / gate_hit / eval_done / sla / system
      title         text NOT NULL,
      body          text,
      link          text,                               -- 前端 hash 路由
      target_type   text,
      target_id     text,
      severity      text NOT NULL DEFAULT 'info',       -- info / warning / critical
      read_at       timestamptz,
      created_at    timestamptz NOT NULL DEFAULT now(),
      CONSTRAINT ck_notif_sev CHECK (severity IN ('info','warning','critical')),
      CONSTRAINT ck_notif_target CHECK (recipient_id IS NOT NULL OR role_code IS NOT NULL)
    )
    """)
    op.execute("CREATE INDEX idx_notif_inbox ON mev_notification (recipient_id, read_at, created_at DESC)")
    op.execute(
        "CREATE INDEX idx_notif_role ON mev_notification (role_code, created_at DESC) "
        "WHERE role_code IS NOT NULL"
    )

    # 审计日志：按月 RANGE 分区（父表用独立序列）
    op.execute("CREATE SEQUENCE mev_audit_log_seq")
    op.execute("""
    CREATE TABLE mev_audit_log (
      log_id       bigint NOT NULL DEFAULT nextval('mev_audit_log_seq'),
      actor_id     uuid,
      actor_type   text NOT NULL,                       -- user / system / node_agent / service
      actor_name   text,
      node_id      text,
      action       text NOT NULL,                       -- eval.publish / config.approve / dispute.arbitrate …
      target_type  text,
      target_id    text,
      detail       jsonb  NOT NULL DEFAULT '{}'::jsonb,
      trace_id     text,
      ip           text,
      occurred_at  timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (log_id, occurred_at),
      CONSTRAINT ck_audit_actor CHECK (actor_type IN ('user','system','node_agent','service'))
    ) PARTITION BY RANGE (occurred_at)
    """)
    op.execute("CREATE INDEX idx_audit_target ON mev_audit_log (target_type, target_id, occurred_at DESC)")
    op.execute("CREATE INDEX idx_audit_actor ON mev_audit_log (actor_id, occurred_at DESC)")
    op.execute("CREATE INDEX idx_audit_action ON mev_audit_log (action, occurred_at DESC)")
    op.execute("CREATE TABLE mev_audit_log_pdefault PARTITION OF mev_audit_log DEFAULT")

    op.execute("""
    CREATE TABLE mev_idempotency (
      idem_key       text PRIMARY KEY,                  -- <scope>:<key>
      request_hash   text NOT NULL,
      status_code    integer NOT NULL,
      response       jsonb,
      created_at     timestamptz NOT NULL DEFAULT now(),
      expires_at     timestamptz NOT NULL
    )
    """)

    # 平台内事件出箱：逐任务回调、外部 webhook、死信，同一张表
    op.execute("""
    CREATE TABLE mev_event_outbox (
      id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      event_type    text NOT NULL,                      -- eval.report.published / eval.gate.hit / gen.conflict.detected / repro.completed …
      aggregate_type text NOT NULL,
      aggregate_id  text NOT NULL,
      payload       jsonb  NOT NULL,
      destination   text NOT NULL,                      -- URL 或 platform
      secret_ref    text,                               -- HMAC 密钥引用
      status        text NOT NULL DEFAULT 'pending',    -- pending / delivering / delivered / dead
      attempts      integer NOT NULL DEFAULT 0,
      next_retry_at timestamptz NOT NULL DEFAULT now(),
      last_error    text,
      created_at    timestamptz NOT NULL DEFAULT now(),
      delivered_at  timestamptz,
      CONSTRAINT ck_outbox_status CHECK (status IN ('pending','delivering','delivered','dead'))
    )
    """)
    op.execute(
        "CREATE INDEX idx_outbox_due ON mev_event_outbox (status, next_retry_at) "
        "WHERE status IN ('pending','delivering')"
    )

    # ─────────────────────────────────────────────────────────────
    # §7.1 存证链与锚定
    # ─────────────────────────────────────────────────────────────
    op.execute("CREATE SEQUENCE mev_proof_chain_seq")
    op.execute("""
    CREATE TABLE mev_proof_chain (
      seq          bigint NOT NULL DEFAULT nextval('mev_proof_chain_seq') PRIMARY KEY,
      event_type   text NOT NULL,                       -- lineage.event / credential.issue / report.publish / config.publish / dispute.resolve
      target_type  text NOT NULL,
      target_id    text NOT NULL,
      payload_hash text NOT NULL,                       -- sha256:<hex>
      prev_hash    text,                                -- 链上前行；首行为 NULL
      hash         text NOT NULL,                       -- sha256(seq|event_type|target_type|target_id|payload_hash|prev_hash)
      anchor_id    bigint,
      created_at   timestamptz NOT NULL DEFAULT now()
    )
    """)
    op.execute("CREATE UNIQUE INDEX uk_proof_hash ON mev_proof_chain (hash)")
    op.execute("CREATE INDEX idx_proof_target ON mev_proof_chain (target_type, target_id, seq)")

    op.execute("""
    CREATE TABLE mev_proof_anchor (
      id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      first_seq      bigint NOT NULL,
      last_seq       bigint NOT NULL,
      merkle_root    text NOT NULL,                     -- [first_seq, last_seq] 区间 hash 的 Merkle 根
      head_hash      text NOT NULL,                     -- last_seq 行的 hash
      signature_alg  text NOT NULL,                     -- Ed25519 / SM2
      signature      text,                              -- 平台密钥对 merkle_root 的签名（hex）
      anchor_type    text NOT NULL DEFAULT 'internal',  -- internal / external
      external_ref   text,                              -- 外部锚定凭据（时间戳令牌、交易哈希）
      created_at     timestamptz NOT NULL DEFAULT now(),
      verified_at    timestamptz,
      verify_result  jsonb,
      CONSTRAINT ck_anchor_type CHECK (anchor_type IN ('internal','external')),
      UNIQUE (first_seq, last_seq)
    )
    """)
    op.execute(
        "ALTER TABLE mev_proof_chain "
        "ADD CONSTRAINT fk_proof_anchor FOREIGN KEY (anchor_id) REFERENCES mev_proof_anchor (id)"
    )

    # ─────────────────────────────────────────────────────────────
    # §7.1 存证链函数：链只能通过函数追加（事务级咨询锁保证行间串行化）
    # ─────────────────────────────────────────────────────────────
    op.execute(r"""
    CREATE FUNCTION mev_proof_append(
      p_event_type text, p_target_type text, p_target_id text, p_payload_hash text)
    RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
    DECLARE
      v_seq  bigint;
      v_prev text;
      v_hash text;
    BEGIN
      IF p_payload_hash !~ '^sha256:[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'bad payload hash' USING ERRCODE = 'invalid_parameter_value';
      END IF;
      PERFORM pg_advisory_xact_lock(hashtext('mev_proof_chain'));
      SELECT hash INTO v_prev FROM mev_proof_chain ORDER BY seq DESC LIMIT 1;
      v_seq := nextval('mev_proof_chain_seq');
      v_hash := 'sha256:' || encode(digest(
        v_seq || '|' || p_event_type || '|' || p_target_type || '|' || p_target_id
        || '|' || p_payload_hash || '|' || coalesce(v_prev, ''), 'sha256'), 'hex');
      INSERT INTO mev_proof_chain (seq, event_type, target_type, target_id, payload_hash, prev_hash, hash)
      VALUES (v_seq, p_event_type, p_target_type, p_target_id, p_payload_hash, v_prev, v_hash);
      RETURN v_seq;
    END $$;
    """)

    # 核验一段区间：逐行重算 hash 并校验 prev_hash 衔接
    op.execute(r"""
    CREATE FUNCTION mev_proof_verify(p_from_seq bigint, p_to_seq bigint)
    RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
    DECLARE
      r     record;
      v_prev text;
    BEGIN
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

    # ─────────────────────────────────────────────────────────────
    # §7.2 追加型事实表触发器
    # ─────────────────────────────────────────────────────────────
    op.execute(r"""    CREATE FUNCTION mev_trg_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      RAISE EXCEPTION '% is append-only (op=%)', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'restrict_violation';
    END $$;""")
    op.execute(r"""    CREATE TRIGGER trg_result_immutable BEFORE UPDATE OR DELETE ON mev_indicator_result
      FOR EACH ROW EXECUTE FUNCTION mev_trg_append_only();""")

    # 血缘边只允许"作废"这一种更新（补偿动作，不物理删除）
    op.execute(r"""    CREATE FUNCTION mev_trg_lineage_edge_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'mev_lineage_edge is append-only' USING ERRCODE = 'restrict_violation';
      END IF;
      IF NEW.voided AND NOT OLD.voided
         AND NEW.void_reason IS NOT NULL AND NEW.void_reason <> ''
         AND (to_jsonb(NEW) - 'voided' - 'void_reason') = (to_jsonb(OLD) - 'voided' - 'void_reason') THEN
        RETURN NEW;                                    -- 首次作废，其余列不变
      END IF;
      RAISE EXCEPTION 'mev_lineage_edge: only voided/void_reason may change once'
        USING ERRCODE = 'restrict_violation';
    END $$;""")
    op.execute(r"""    CREATE TRIGGER trg_lineage_edge_guard BEFORE UPDATE OR DELETE ON mev_lineage_edge
      FOR EACH ROW EXECUTE FUNCTION mev_trg_lineage_edge_guard();""")

    # ─────────────────────────────────────────────────────────────
    # §7.3 配置冻结与报告受控更新
    # ─────────────────────────────────────────────────────────────
    # 求两行之间发生变化的列名
    op.execute(r"""
    CREATE FUNCTION mev_changed_cols(p_old anyelement, p_new anyelement) RETURNS text[]
    LANGUAGE sql STABLE AS $$
      SELECT coalesce(array_agg(key), '{}'::text[])
        FROM jsonb_each(to_jsonb(p_new)) n
        JOIN jsonb_each(to_jsonb(p_old)) o USING (key)
       WHERE n.value IS DISTINCT FROM o.value
    $$;
    """)

    op.execute(r"""    CREATE FUNCTION mev_trg_config_profile_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE changed text[];
    BEGIN
      IF TG_OP = 'DELETE' THEN
        IF OLD.status IN ('pending','published','deprecated') THEN
          RAISE EXCEPTION 'config profile %@% is frozen (status=%)', OLD.profile_id, OLD.version, OLD.status
            USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
      END IF;
      changed := mev_changed_cols(OLD, NEW);
      IF OLD.status IN ('pending','published','deprecated')
         AND changed && ARRAY['profile_type','profile_id','version','domain','scenario','payload','payload_hash'] THEN
        RAISE EXCEPTION 'config profile %@% is frozen (status=%)', OLD.profile_id, OLD.version, OLD.status
          USING ERRCODE = 'restrict_violation';
      END IF;
      RETURN NEW;
    END $$;""")
    op.execute(r"""    CREATE TRIGGER trg_config_profile_guard BEFORE UPDATE OR DELETE ON mev_config_profile
      FOR EACH ROW EXECUTE FUNCTION mev_trg_config_profile_guard();""")

    op.execute(r"""    CREATE FUNCTION mev_trg_indicator_card_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE changed text[];
    BEGIN
      IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
          RAISE EXCEPTION 'indicator card %@% cannot be deleted', OLD.indicator_id, OLD.version
            USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
      END IF;
      changed := mev_changed_cols(OLD, NEW);
      IF OLD.status = 'published' AND NOT (changed <@ ARRAY['status','deprecated_at'])
         AND NEW.status = 'deprecated' THEN
        RAISE EXCEPTION 'indicator card %@% is published: only deprecation is allowed', OLD.indicator_id, OLD.version
          USING ERRCODE = 'restrict_violation';
      END IF;
      IF OLD.status = 'deprecated' THEN
        RAISE EXCEPTION 'indicator card %@% is deprecated and immutable', OLD.indicator_id, OLD.version
          USING ERRCODE = 'restrict_violation';
      END IF;
      RETURN NEW;
    END $$;""")
    op.execute(r"""    CREATE TRIGGER trg_indicator_card_guard BEFORE UPDATE OR DELETE ON mev_indicator_card
      FOR EACH ROW EXECUTE FUNCTION mev_trg_indicator_card_guard();""")

    # 报告在发布前可更新草稿内容；分数一旦写入，改动必须同时改写改分理由；发布后只能被替代
    op.execute(r"""    CREATE FUNCTION mev_trg_report_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE
      changed     text[];
      score_cols  text[] := ARRAY['total_score','confidence','coverage','grade','dim_scores','gate_hits','blocked','limited'];
    BEGIN
      IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'mev_eval_report is append-only' USING ERRCODE = 'restrict_violation';
      END IF;
      changed := mev_changed_cols(OLD, NEW);

      IF OLD.status = 'superseded' THEN
        RAISE EXCEPTION 'report % is superseded and immutable', OLD.report_id USING ERRCODE = 'restrict_violation';
      END IF;

      IF OLD.status = 'published' THEN
        -- 发布后唯一允许的动作：被新版本替代
        IF NEW.status = 'superseded' AND NEW.superseded_by IS NOT NULL
           AND changed <@ ARRAY['status','superseded_by'] THEN
          RETURN NEW;
        END IF;
        RAISE EXCEPTION 'published report % can only be superseded', OLD.report_id
          USING ERRCODE = 'restrict_violation';
      END IF;

      -- 发布前：分数类列变化必须伴随改分理由变化（人工改分留痕）
      IF changed && score_cols THEN
        IF NOT ('review_override_note' = ANY(changed))
           OR NEW.review_override_note IS NULL OR NEW.review_override_note = '' THEN
          RAISE EXCEPTION 'score change on report % requires review_override_note', OLD.report_id
            USING ERRCODE = 'check_violation';
        END IF;
      END IF;

      -- 发布动作：一次性写入签署信息
      IF NEW.status = 'published' AND OLD.status <> 'published' THEN
        IF OLD.published_at IS NOT NULL THEN
          RAISE EXCEPTION 'report % already has published_at', OLD.report_id USING ERRCODE = 'restrict_violation';
        END IF;
        IF NEW.signed_by IS NULL OR NEW.published_at IS NULL OR NOT NEW.evidence_complete THEN
          RAISE EXCEPTION 'report % cannot be published: signature, timestamp and complete evidence required', OLD.report_id
          USING ERRCODE = 'check_violation';
        END IF;
      END IF;
      RETURN NEW;
    END $$;""")
    op.execute(r"""    CREATE TRIGGER trg_report_guard BEFORE UPDATE OR DELETE ON mev_eval_report
      FOR EACH ROW EXECUTE FUNCTION mev_trg_report_guard();""")

    # ─────────────────────────────────────────────────────────────
    # §7.4 配置类型校验：复合外键只保证"版本存在"，逐表用 BEFORE INSERT 触发器补上类型约束
    # ─────────────────────────────────────────────────────────────
    op.execute(r"""    CREATE FUNCTION mev_trg_task_profile_types() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE n integer;
    BEGIN
      SELECT count(*) INTO n FROM mev_config_profile
       WHERE profile_id = NEW.weight_profile_id AND version = NEW.weight_profile_version
         AND profile_type = 'weight' AND status = 'published';
      IF n <> 1 THEN
        RAISE EXCEPTION 'weight profile %@% is not a published weight profile',
          NEW.weight_profile_id, NEW.weight_profile_version USING ERRCODE = 'foreign_key_violation';
      END IF;
      RETURN NEW;
    END $$;""")
    op.execute(r"""    CREATE TRIGGER trg_task_profile_types BEFORE INSERT ON mev_eval_task
      FOR EACH ROW EXECUTE FUNCTION mev_trg_task_profile_types();""")

    op.execute(r"""    CREATE FUNCTION mev_trg_assay_profile_types() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE n integer;
    BEGIN
      IF NEW.detector_profile_id IS NULL THEN RETURN NEW; END IF;  -- 独立鉴定可无检测器配置
      SELECT count(*) INTO n FROM mev_config_profile
       WHERE profile_id = NEW.detector_profile_id AND version = NEW.detector_profile_version
         AND profile_type = 'detector' AND status = 'published';
      IF n <> 1 THEN
        RAISE EXCEPTION 'detector profile %@% is not a published detector profile',
          NEW.detector_profile_id, NEW.detector_profile_version USING ERRCODE = 'foreign_key_violation';
      END IF;
      RETURN NEW;
    END $$;""")
    op.execute(r"""    CREATE TRIGGER trg_assay_profile_types BEFORE INSERT ON mev_gen_assay
      FOR EACH ROW EXECUTE FUNCTION mev_trg_assay_profile_types();""")

    op.execute(r"""    CREATE FUNCTION mev_trg_repro_profile_types() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE n integer;
    BEGIN
      SELECT count(*) INTO n FROM mev_config_profile
       WHERE profile_id = NEW.tolerance_profile_id AND version = NEW.tolerance_profile_version
         AND profile_type = 'tolerance' AND status = 'published';
      IF n <> 1 THEN
        RAISE EXCEPTION 'tolerance profile %@% is not a published tolerance profile',
          NEW.tolerance_profile_id, NEW.tolerance_profile_version USING ERRCODE = 'foreign_key_violation';
      END IF;
      RETURN NEW;
    END $$;""")
    op.execute(r"""    CREATE TRIGGER trg_repro_profile_types BEFORE INSERT ON mev_repro_task
      FOR EACH ROW EXECUTE FUNCTION mev_trg_repro_profile_types();""")

    op.execute(r"""    CREATE FUNCTION mev_trg_rel_profile_types() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE n integer;
    BEGIN
      SELECT count(*) INTO n FROM mev_config_profile
       WHERE profile_id = NEW.rule_set_id AND version = NEW.rule_set_version
         AND profile_type = 'rule_set' AND status = 'published';
      IF n <> 1 THEN
        RAISE EXCEPTION 'rule set profile %@% is not a published rule_set profile',
          NEW.rule_set_id, NEW.rule_set_version USING ERRCODE = 'foreign_key_violation';
      END IF;
      RETURN NEW;
    END $$;""")
    op.execute(r"""    CREATE TRIGGER trg_rel_profile_types BEFORE INSERT ON mev_rel_check
      FOR EACH ROW EXECUTE FUNCTION mev_trg_rel_profile_types();""")

    op.execute(r"""    CREATE FUNCTION mev_trg_value_profile_types() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE n integer;
    BEGIN
      SELECT count(*) INTO n FROM mev_config_profile
       WHERE profile_id = NEW.weight_profile_id AND version = NEW.weight_profile_version
         AND profile_type = 'value_weight' AND status = 'published';
      IF n <> 1 THEN
        RAISE EXCEPTION 'value weight profile %@% is not a published value_weight profile',
          NEW.weight_profile_id, NEW.weight_profile_version USING ERRCODE = 'foreign_key_violation';
      END IF;
      RETURN NEW;
    END $$;""")
    op.execute(r"""    CREATE TRIGGER trg_value_profile_types BEFORE INSERT ON mev_value_assessment
      FOR EACH ROW EXECUTE FUNCTION mev_trg_value_profile_types();""")

    # ─────────────────────────────────────────────────────────────
    # §8 每个数据集的生效报告（物化视图；提前到授权之前创建，
    #    使 §7.6 的 GRANT ... ON ALL TABLES 覆盖到它）
    # ─────────────────────────────────────────────────────────────
    op.execute(r"""    CREATE MATERIALIZED VIEW mev_mv_dataset_latest AS
    SELECT DISTINCT ON (r.dataset_id)
           r.dataset_id, r.report_id, r.grade, r.total_score, r.confidence,
           r.limited, r.gate_hits, r.published_at
      FROM mev_eval_report r
     WHERE r.status = 'published' AND r.superseded_by IS NULL
     ORDER BY r.dataset_id, r.published_at DESC;""")
    op.execute(r"""    CREATE UNIQUE INDEX uk_mv_dataset_latest ON mev_mv_dataset_latest (dataset_id);""")
    # 由 Temporal 定时活动每 5 分钟 REFRESH CONCURRENTLY

    # ─────────────────────────────────────────────────────────────
    # §7.5 行级安全（纵深防御；应用层已按 EAI 数据范围过滤，RLS 为第二道防线）
    # ─────────────────────────────────────────────────────────────
    op.execute("""    ALTER TABLE mev_dataset ENABLE ROW LEVEL SECURITY;""")
    op.execute("""    ALTER TABLE mev_eval_report ENABLE ROW LEVEL SECURITY;""")
    op.execute("""    ALTER TABLE mev_indicator_result ENABLE ROW LEVEL SECURITY;""")
    op.execute(r"""
    CREATE POLICY p_dataset_scope ON mev_dataset
      USING (
        current_setting('app.is_admin', true) = 'true'
        OR node_id = ANY (string_to_array(coalesce(current_setting('app.node_ids', true), ''), ','))
      )
      WITH CHECK (
        current_setting('app.is_admin', true) = 'true'
        OR node_id = ANY (string_to_array(coalesce(current_setting('app.node_ids', true), ''), ','))
      );
    """)
    op.execute(r"""
    CREATE POLICY p_report_scope ON mev_eval_report
      USING (
        current_setting('app.is_admin', true) = 'true'
        OR EXISTS (
          SELECT 1 FROM mev_dataset d
           WHERE d.dataset_id = dataset_id
             AND (d.data_class <> 'high_value' OR current_setting('app.can_high_value', true) = 'true'))
      );
    """)

    # ─────────────────────────────────────────────────────────────
    # §7.6 授权（角色 mev_app / mev_worker / mev_ingest / mev_auditor 由部署侧 db-init 创建）
    # ─────────────────────────────────────────────────────────────
    op.execute(r"""    REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;""")
    op.execute(r"""    GRANT ALL ON ALL TABLES IN SCHEMA public TO mev_worker;""")
    op.execute(r"""             -- 迁移外的维护（分区、归档、物化视图刷新）
    GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO mev_worker;""")
    op.execute(r"""    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO mev_app;""")
    op.execute(r"""    GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO mev_app;""")
    op.execute(r"""    -- API 账号对追加型事实表没有更新、删除权限（触发器是第二道防线）
    REVOKE UPDATE, DELETE ON mev_indicator_result, mev_lineage_edge, mev_rel_violation,
      mev_audit_log, mev_proof_chain, mev_gen_assay_sample, mev_usage_event FROM mev_app;""")
    op.execute(r"""    -- 链表只读，追加只能经 mev_proof_append
    REVOKE INSERT, UPDATE, DELETE ON mev_proof_chain, mev_proof_anchor FROM mev_app;""")
    op.execute(r"""    GRANT EXECUTE ON FUNCTION mev_proof_append(text, text, text, text) TO mev_app, mev_worker, mev_ingest;""")
    op.execute(r"""    GRANT EXECUTE ON FUNCTION mev_proof_verify(bigint, bigint) TO mev_app, mev_worker, mev_auditor;""")
    op.execute(r"""    -- 节点代理 / 数据集成 / 外部上报：只能写血缘边、凭证登记与外部事件
    GRANT INSERT ON mev_lineage_edge TO mev_ingest;""")
    op.execute(r"""    GRANT SELECT ON mev_dataset, mev_node_registry TO mev_ingest;""")
    op.execute(r"""    GRANT INSERT, SELECT ON mev_aiu_dependency, mev_usage_event, mev_enablement_feedback TO mev_ingest;""")
    op.execute(r"""    GRANT SELECT ON ALL TABLES IN SCHEMA public TO mev_auditor;""")


def downgrade() -> None:
    # 事实表只追加，基线不提供回滚。
    pass
