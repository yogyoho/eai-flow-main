# MatEval 溯源 P0 第 1 批草案（lineage.proof / 版本谱系 / 交叉核验 / 双层判定）

- 依据：`课题1 系统设计说明（任务一、任务二）`、`课题1_指标体系重构方案`（IND-V0.1）、
  `课题1_数据字典增量补丁P0`（PATCH-V0.1）、`课题1_需求追溯矩阵RTM台账`（RTM-V0.1），
  同基线日期 2026-12-15。
- 范围：仅“溯源 P0 纵向切片”——字段级迁移草案、接口契约草案、P-02 / P-02b 页面与组件拆分清单、
  回归测试要点。第 1 批已按本文默认口径落地，实施落点与验证结果见 §7；未拍板项仍以 §6 为准。
- 目标：把新增 `lineage.proof` 数据级 Merkle 存证与现有 `mev_proof_chain / mev_proof_anchor /
  mev_proof_bundle` 事件级存证链**分对象、分路由、分页面语义**，同时满足“只加不改”。

---

## 0. 先行口径与建议默认值

| 议题 | 文档口径 | 本草案建议 | 状态 |
| --- | --- | --- | --- |
| 逻辑表名 → 物理表名 | `lineage.proof`、`lineage.cross_check`、`lineage.dataset_version` | 统一 `mev_` 前缀：`mev_lineage_proof`、`mev_lineage_cross_check`；既有 `mev_dataset_version` 即 `lineage.dataset_version`，只增列 | 建议，待确认 |
| 新接口路径 | `/v1/lineage/proofs`、`/v1/lineage/proofs/{id}/verify`、`/v1/lineage/cross-checks`、`/v1/lineage/datasets/{id}/versions` | 新增 `/api/v1/lineage/*` 独立路由（nginx 侧仍走 `/api/mateval/lineage/*`）；**不复用 `/api/v1/trace/proofs`**（该路径已是证据包登记/核验，P-02 保留） | 建议，待确认 |
| 写入权限 | 文档未细化 | 沿用 `mateval:trace`（写）/ `mateval:read`（读），高值数据集仍叠加 `mateval:highvalue`；交叉核验写接口后续可按角色矩阵细化为 `mateval:review` | 待评审 |
| 匿名自助验签 | 设计说明要求外部用户可独立验证 | 第 1 批先做“证据包离线文件 + 登录内自助验签”可达；真正无账号入口、公开根锚点接口需单独评审（限流、脱敏、审计） | 待确认 |
| 签名/TSA | PATCH 要求 `signature`、`tsa_receipt`、`verify_status=expired` | 现有仅 Ed25519；`sm2` 返回 `None`，无 TSA/证书链。未配置或未实现时如实返回未知/待补，**不得伪造 SM2 / TSA / expired** | 能力约束 |
| 错误码 | 文档新增 `MAT-LINEAGE-42101` 等 | 现有信封为 `MEV-<MODULE>-<HTTP><SEQ>`；建议新端点返回文档码 `MAT-*` 并在 `details[].legacy_code` 给出旧格式映射（或反之），需统一后落代码 | 待确认 |
| 账本/存证链标识 | P-02b 失败原因含“非本链” | `lineage.proof` 无 `chain_id`；第 1 批先以 `dataset_id + dataset_version_no + notarized_by/signer_id` 做弱校验，待补链注册表或 `chain_id` | 待补设计 |

---

## 1. 字段级迁移草案（Alembic `0010_lineage_proof_p0.py`）

前置约定：PG 用 `timestamptz`、`jsonb`、`text[]`、分区表 + 部分索引；SQLite（本地/测试）用 JSON/DateTime 等价映射、不建分区。所有新增列默认 `NULL`、允许历史行留空；历史语义不变。

### 1.1 既有表增补列

#### `mev_dataset`
- `hash_algo TEXT NULL`，CHECK ∈ `('sha256','sha3_256','sm3')`，与 `current_fingerprint` 前缀一致。
- 注意：现有指纹校验 `_valid_fingerprint` 与迁移正则均为 `^sha256:[0-9a-f]{64}$`。第 1 批建议只放开列与校验逻辑入口，**写入仍只接受 sha256**；`sha3_256/sm3` 待存量约束重建后再开（否则旧 CHECK 会拒绝）。新数据 `hash_algo` 缺省回填为 `sha256`。

#### `mev_dataset_version`（既有版本表，只加不改）
- `hash_algo TEXT NULL`，CHECK 同上；缺省按 `sha256` 输出。
- `parent_version_no INTEGER NULL`（文档 `parent_version_id` 语义为父版本号；用 `_no` 避免与代理主键 `id` 混淆），同 `(dataset_id, parent_version_no)` 逻辑引用 `version_no`；非首版新写入必填，历史行留空。
- `change_summary TEXT NULL`（新列；历史语义由既有 `change_note` 兜底：API 返回 `COALESCE(change_summary, change_note)`；新写入要求长度 ≥ 10）。
- `change_type TEXT NULL`，CHECK ∈ `('append','correct','reprocess','retract')`；`retract` 需关联争议 ID（第 1 批以 `details` 校验，争议外键待补）。
- `proof_id TEXT NULL`（软引用 `mev_lineage_proof.proof_id`；发布版本建议非空）。
- 既有 `registered_by / registered_at / change_note` 保留；API 层映射为 `created_by / created_at / change_summary`，不重命名、不回填覆盖历史值。
- 现有唯一约束 `(dataset_id, version_no)`、`(dataset_id, fingerprint)` 保持不变；版本号连续无空洞由服务层校验（MAX+1）。

#### `mev_lineage_edge`
- `sub_type TEXT NULL`（领域可注册；`event_type=transform` 时建议非空）。
- `event_type` CHECK 从 7 值扩为 11 值：`collect, parse, transform, annotate, evaluate, authorize, publish` + `extract, clean, crop, denoise`。PG 用 `DROP CONSTRAINT ck_edge_event` → `ADD CONSTRAINT ... NOT VALID` → `VALIDATE CONSTRAINT`；SQLite 在 batch 模式重建表约束。
- 代码侧同步：`trace/schemas.py::EVENT_TYPES`、`LineageEventIn.event_type` Literal、`service.py::CHAIN` 顺序与 `_TONE_BY_EVENT`、前端 `trace-events.tsx` / `trace-lineage.tsx` 筛选器与图标/文案映射。建议 11 值顺序：`collect → extract → clean → crop → denoise → parse → transform → annotate → evaluate → authorize → publish`；`CHAIN` 权重仍按 `manual=0.5`，历史已存事件不受顺序影响。

#### `mev_eval_report`
新增 9 列（全部可空，历史报告不失效）：
- `file_integrity TEXT NULL`，∈ `('pass','fail','na')`；
- `integrity_verdict TEXT NULL`，∈ `('pass','fail','na')`；
- `authenticity_verdict TEXT NULL`，∈ `('pass','fail','na')`；CHECK/业务硬约束：`integrity_verdict <> 'pass'` 时 `authenticity_verdict = 'na'`（“完整性不通过 → 真实性不可评”）；
- `evidence_sufficiency TEXT NULL`，∈ `('full','partial','lacking','na')`；
- `content_consistency TEXT NULL`，∈ `('consistent','partial','inconsistent','na')`；
- `applicability JSON NULL`；
- `clause_refs JSON NULL`（PG 侧 `text[]`；JSON 为 SQLite 兼容形态）；
- `feature_contribution JSON NULL`；
- `llm_report_uri TEXT NULL`（非空时发布前须有 `signed_by`/人工复核人，复用报告现有字段）。
- 约束落地：枚举 CHECK 用 `NOT VALID + VALIDATE`；跨列规则在服务层 + PG CHECK 双保险；历史 `grade` 语义不变。

### 1.2 新增表

#### `mev_lineage_proof`（逻辑 `lineage.proof`）
主键 `proof_id`（格式 `pf-YYYYMMDD-序号`，服务端序号分配沿用 trace 现有 `_next_suffix_seq` 模式）。
字段：
`proof_id TEXT PK`, `dataset_id TEXT NOT NULL FK→mev_dataset.dataset_id`, `dataset_version_no INTEGER NULL`,
`merkle_root TEXT NOT NULL`, `leaf_count INTEGER NOT NULL CHECK(>0)`, `leaf_hashes JSON NULL`,
`leaf_hashes_uri TEXT NULL`, `proof_path JSON NOT NULL`, `signature TEXT NOT NULL`, `signer_id TEXT NOT NULL`,
`tsa_receipt JSON NULL`, `notarized_by TEXT NOT NULL`, `notarized_at TIMESTAMPTZ NOT NULL`,
`verify_status TEXT NOT NULL DEFAULT 'unverified' CHECK IN ('unverified','pass','fail','expired')`,
`verified_at TIMESTAMPTZ NULL`, `verify_detail JSON NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`。
约束/索引：
- 唯一 `(dataset_id, merkle_root)` 幂等（同版本同内容不重复存证）；
- CHECK `leaf_hashes IS NOT NULL OR leaf_hashes_uri IS NOT NULL`；`leaf_hashes` 为数组时元素数须等于 `leaf_count`（应用层校验，≤1000 直存，超限写 URI）；
- CHECK `verify_status = 'unverified' OR verified_at IS NOT NULL`；
- 部分索引 `WHERE verify_status <> 'pass'`（治理清单）；
- `dataset_version_no` 存在时须命中 `mev_dataset_version(dataset_id, version_no)`；
- `merkle_root` 前缀与 `hash_algo` 一致（`hash_algo` 取数据集/版本值）；
- PG 按 `notarized_at` 月 RANGE 分区（分区列须进 PK，因此 PG 物理主键为 `(proof_id, notarized_at)`；SQLite 单表 `proof_id` 主键）；
- 只增不改：仅允许更新 `verify_status / verified_at / verify_detail / tsa_receipt`（验签回写与 TSA 后补），其余列 UPDATE/DELETE 由触发器禁止。

#### `mev_lineage_cross_check`（逻辑 `lineage.cross_check`）
字段：
`check_id TEXT NOT NULL`, `dataset_id TEXT NOT NULL FK→mev_dataset.dataset_id`, `record_key TEXT NULL`,
`evidence_kind TEXT NOT NULL CHECK IN ('exp_record','calc_log','literature')`, `evidence_ref TEXT NOT NULL`,
`compared_field TEXT NULL`, `observed JSON NOT NULL`, `expected JSON NOT NULL`, `deviation NUMERIC(8,4) NULL`,
`matched BOOLEAN NULL`, `tolerance_profile_ver TEXT NULL`（禁止 `latest`；缺失时 `matched` 必须为 NULL）,
`mismatch_detail JSON NULL`, `rag_hits JSON NULL`, `verdict TEXT NOT NULL CHECK IN ('consistent','partial','inconsistent','insufficient')`,
`evidence_uri TEXT NOT NULL`, `checked_by TEXT NOT NULL`, `occurred_at TIMESTAMPTZ NOT NULL`。
约束/索引：
- PK `(check_id, occurred_at)`（PG 按 `occurred_at` 月 RANGE 分区；SQLite `check_id` 主键）；
- 唯一 `(dataset_id, record_key, evidence_kind, compared_field, occurred_at)` 防重复写入（`record_key` 空值在 PG 可用 `NULLS NOT DISTINCT` 或服务层判重）；
- 业务校验：`matched=false` 时 `mismatch_detail` 必填；`evidence_kind=literature` 时 `rag_hits` 必填；`observed/expected` 单位一致或先换算；
- Q4 真实性要求同一对象三类 `evidence_kind` 齐全，否则结论 `insufficient`（服务层/报告侧判定）。

### 1.3 迁移顺序（与 PATCH §九 对齐，第 1 批只做第 1 步子集）
1. 建表 + 增列 + CHECK 重建（`NOT VALID` 再 `VALIDATE`）；索引与触发器。
2. 历史数据：新列保持 NULL；`lineage.proof` 不做伪造回填；仅预留后续回填任务（近 12 个月、源数据可得时）。
3. 不触碰 `mev_proof_chain / mev_proof_anchor / mev_proof_bundle` 的结构与数据。

### 1.4 SQLAlchemy 模型落点
- `app/models/lineage.py`：新增 `MevLineageProof`、`MevLineageCrossCheck`；`MevDataset` 加 `hash_algo`；`MevDatasetVersion` 加 5 列；`MevLineageEdge` 加 `sub_type` 并扩 CHECK。
- `app/models/eval.py`：`MevEvalReport` 加 9 列及约束。
- 迁移文件 `alembic/versions/0010_lineage_proof_p0.py`（当前 head 为 0009）。

---

## 2. 接口契约草案（新增 `/api/v1/lineage/*`）

统一约定：响应信封沿用 `{code,message,data,trace_id,ts}`；JSON 字段 camel/snake 与现有一致用 snake_case；写接口要求 `Idempotency-Key`（`apiPost` 已自动带）；所有写操作进 `mev_audit_log`；数据范围校验沿用 `dataset_scope` + `set_scope`，高值数据集叠加 `mateval:highvalue`。

> 路由挂载：在 trace 模块新增独立 `APIRouter(prefix="/api/v1/lineage", tags=["溯源存证"])`（或 `modules/trace/routers_lineage.py`），由 `app/main.py` 与现有 `/api/v1/trace` 一并注册；**现有 `/api/v1/trace/proofs/*` 保持不动**，服务 P-02 证据包/事件存证链。

### 2.1 版本谱系
**GET `/api/v1/lineage/datasets/{dataset_id}/versions`**（`mateval:read`）
- 200 `data`: `{ dataset_id, current_version_no, items: [{version_no, parent_version_no, fingerprint, hash_algo, change_summary, change_type, proof_id, created_by, created_at, record_count, size_bytes, snapshot_uri}], tree: [{version_no, parent_version_no, children:[...]}] }`
- 404 `MEV-TRC-40401`（沿用现有 not_found）。

**POST `/api/v1/lineage/datasets/{dataset_id}/versions`**（`mateval:trace`，幂等）
- 请求：`{parent_version_no: int|null, fingerprint: str, hash_algo: "sha256"|"sha3_256"|"sm3"=sha256, change_summary: str(min 10), change_type: "append"|"correct"|"reprocess"|"retract", proof_id?: str, record_count?, size_bytes?, snapshot_uri?}`
- 规则：`version_no = MAX+1`；`parent_version_no` 缺省取当前版本；首版后可空但新写入非首版必填；不得成环（递归 CTE/逐级回溯）；`retract` 需 `dispute_id`（占位校验）；`change_summary` 可回退到既有 `change_note` 兼容旧客户端，但新字段优先。
- 201 返回版本对象；409 冲突沿用（版本号/指纹并发）；422 字段校验。
- 兼容：现有 `POST /api/v1/trace/datasets/{id}/versions` 仅扩展可选字段并代理到同一 service，旧请求体保持可用。

### 2.2 结构化存证记录
**POST `/api/v1/lineage/proofs`**（`mateval:trace`，幂等键 `(dataset_id, merkle_root)`）
- 请求：
```json
{
  "dataset_id": "urn:mat:ds:steel:0042",
  "dataset_version_no": 3,
  "merkle_root": "sha256:<64hex>",
  "leaf_count": 18422,
  "leaf_hashes": ["sha256:...", "..."],
  "leaf_hashes_uri": "oss://pf/0042/leaves.bin",
  "proof_path": {"record_key": "r-88", "path": ["sha256:...", "..."]},
  "signature": "base64:...",
  "signer_id": "node-SH-03",
  "tsa_receipt": {"tsa": "cfca", "gen_time": "2026-12-15T02:10:00Z"},
  "notarized_by": "国家新材料数据存证中心",
  "notarized_at": "2026-12-15T10:10:00+08:00"
}
```
- 服务端校验：
  - 数据集/版本存在且在数据范围内；`dataset_version_no` 命中版本；
  - `leaf_hashes` 与 `leaf_hashes_uri` 至少一项；`leaf_hashes` 元素数 = `leaf_count`；服务端按既有 Merkle 算法复算根并与 `merkle_root` 比对（不一致 → `MAT-LINEAGE-42101`）；仅给 URI 时根无法复算则记录待核验，不默认通过；
  - `signer_id` 在 `mev_credential.subject_id` 存在且未吊销、未过期、`type` 适配（现枚举 `node_signature` 等），失效 → `MAT-LINEAGE-42102`；
  - `notarized_at` 不晚于当前时间；`verify_status` 初始 `unverified`，`verify_detail` 置空或四项 false；
  - 重复 `(dataset_id, merkle_root)` 幂等回放已有记录（201 首次 / 200 回放）。
- 201 `data`: 存证记录对象（字段同表 + `verify_status`、`verified_at`、`verify_detail`、`created_at`）。

**GET `/api/v1/lineage/proofs`**（`mateval:read`）
- 查询：`dataset_id?`, `dataset_version_no?`, `verify_status?`, `signer_id?`, `notarized_from?`, `notarized_to?`, `page=1`, `page_size=20`
- 返回分页列表 + 摘要字段；供 P-02 证据链页与 P-02b 选数据集版本使用。

**GET `/api/v1/lineage/proofs/{proof_id}`**（`mateval:read`）
- 返回记录详情 + 所属数据集版本 + 存证主体 + 关联 `proof_path`；不直接暴露内部对象存储地址，走带时效下载 URL（复用 objectstore presign 模式）。

**POST `/api/v1/lineage/proofs/{proof_id}/verify`**（`mateval:read` 或 `mateval:trace`，需确认；建议读权限即可触发验签，便于第三方登录后自助核验）
- 请求：`{}`（可选 `{expected_root?, dataset_version_no?}` 用于局部比对）。
- 行为：重算/校验四项，写回 `verify_status / verified_at / verify_detail`；`verify_detail` 固定键 `hash/sig/ts/ver`，每项 bool，缺项记 false；`verify_status` 仅在明确失败时 `fail`，签名/TSA 能力缺失时返回 `unverified` 并在 `verify_detail` 如实 false，不伪造通过；`expired` 仅在证书/TSA 有效期来源可用后启用。
- 200 `data`: `{proof_id, verify_status, verified_at, verify_detail: {hash, sig, ts, ver}, failures: [ {code, stage, message, evidence?} ], missing_proof_edges?: [...] }`
- 文档要求“异步验签、回调写回”：当前无异步队列依赖，建议第 1 批同步完成并保持响应形状可被异步化替换；如必须异步，返回 202 `{verify_job_id, status: "pending"}` 并复用 outbox/回调。
- 失败进入治理清单：由 `verify_status <> 'pass'` 部分索引支撑查询接口。

### 2.3 三类证据交叉核验
**POST `/api/v1/lineage/cross-checks`**（`mateval:trace`，幂等）
- 请求：`{dataset_id, record_key?, evidence_kind, evidence_ref, compared_field?, observed:{value,unit}, expected:{value,unit}, tolerance_profile_ver, mismatch_detail?, rag_hits?, verdict, evidence_uri, checked_by, occurred_at?}`
- 规则：
  - `tolerance_profile_ver` 必填且禁 `latest`（缺失/`latest` → 422）；
  - `matched` 由服务端按容差配置判定，**禁止客户端传入/人工覆写**；`matched=false` 时 `mismatch_detail` 必填；`literature` 必填 `rag_hits`；
  - `deviation` 由服务端计算（相对偏差，保留 4 位小数）；`checked_by` 为算子时须含版本号（如 `op-cross-check@2.0.1`）；
  - 唯一键冲突返回 409 或幂等回放；
  - 当日志/证据 URI 写入对象存储。
- 201 `data`: 交叉核验记录。

**GET `/api/v1/lineage/cross-checks`**（`mateval:read`）
- 过滤：`dataset_id`, `record_key?`, `evidence_kind?`, `verdict?`, `page/page_size`；返回分页。

### 2.4 关联能力（同批但要复用现有路由/契约）
- 血缘事件扩容：`POST /api/v1/trace/lineage/events` 接受 `extract/clean/crop/denoise` 及 `sub_type`；事件列表/导出/汇总同步；`LineageEventIn` 与前端类型补 `sub_type`。
- 报告双层判定：`eval/report` 读写接口补 9 个字段；发布前置校验（`integrity_verdict≠pass` ⇒ `authenticity_verdict=na`、`evidence_sufficiency`/`content_consistency` 枚举、`clause_refs` 须存在于已 `verified` 条款、发布前 `exception_count` 与 `eval.exception_list` 一致——异常清单表为第 2 批，第 1 批先落字段与规则骨架）。
- 数据集注册：`DatasetRegisterIn` / 详情返回 `hash_algo`（缺省 `sha256`）。

### 2.5 错误码映射建议
新增常量集中定义在 `app/common/errors.py`（或新 `app/modules/trace/error_codes.py`）：
- `MAT-LINEAGE-42101` Merkle 验证失败（422）
- `MAT-LINEAGE-42102` 验签主体凭证失效（422）
- 其余 `MAT-GEN-42201/42202`、`MAT-EVAL-42202/42203`、`MAT-VAL-42301/42302` 在对应批次接入。
- 兼容策略需确认：方案 A（推荐）新 `/api/v1/lineage/*` 返回 `code="MAT-..."`，同时在 `details` 中附 `legacy_code="MEV-TRC-..."`；方案 B 全部沿用 `MEV-*` 并在 `details.doc_code` 标注文档码。

---

## 3. 后端实现拆分与测试要点

### 3.1 模块落点
- `app/modules/trace/schemas.py`：新增 `ProofCreateIn`、`ProofVerifyOut`（或返回 dict）、`CrossCheckIn`、`VersionCreateIn` 扩展字段、`EVENT_TYPES` 扩 11 值。
- `app/modules/trace/service.py`（或拆 `service_lineage.py` 避免 80k 单文件继续膨胀）：`create_proof / list_proofs / get_proof / verify_lineage_proof / create_cross_check / list_cross_checks / version_tree`。
- `app/common/proof.py`：新增对数据集叶子 Merkle 根/路径的复算函数（与现有事件链行哈希 Merkle 分离命名，避免混用）；`common/signing.py` 扩展算法注册表（`ed25519` 现有，`sm2` 显式返回 `None` 并记录“未支持”）；TSA 校验接口预留 `verify_tsa_receipt()` 返回 `None` 未知。
- 权限沿用 `auth/deps.py` 的 `require("mateval:trace")` / `require_read`；高值校验复用现有 helper。
- 对象存储：`leaf_hashes_uri`、`evidence_uri` 复用 `common/objectstore.py`；下载走 presign。

### 3.2 测试（并入归属模块既有套件，不新开一文件一修复）
- 现有 `tests/test_*trace*` / `tests/test_*proof*` / `tests/test_*migration*` 套件中增加：
  1. alembic upgrade head → downgrade -1 → upgrade（含 SQLite 与 PG 方言若已有双跑；至少确认 PG 分区/约束 SQL 生成正确）。
  2. `event_type` 11 值写入/过滤/统计；旧 7 值记录读取不变；`sub_type` 可选。
  3. 版本树：父版本必填、连续无空洞、成环拒绝、`change_summary` 长度校验、`retract` 校验；旧接口兼容。
  4. proof 创建：幂等回放、叶子数不一致、根复算不一致（42101）、凭证吊销/过期（42102）、高值数据集权限、数据范围隔离；verify 明细 `hash/sig/ts/ver` 固定四键；未配置密钥不判 pass；`unverified` 写 `verified_at` 失败。
  5. cross-check：`tolerance_profile_ver` 缺失/`latest` 拒绝、`matched` 服务端计算、literature 必填 `rag_hits`、唯一键重复、分区/时间过滤。
  6. report 新列：`integrity_verdict=fail` 且 `authenticity_verdict≠na` 被拒；历史报告新列 NULL 读取正常。
  7. 审计/outbox/幂等：新写接口均写 `mev_audit_log`；带 datetime 的响应先经 `json.dumps(default=str)` 幂等落库（AGENTS 已知坑）。
- 前端：`pnpm typecheck && pnpm build`；新增组件单测/页面行为用例按现有测试框架补。

---

## 4. P-02 / P-02b 页面与组件拆分清单

### 4.1 路由与导航
- **保留 `/trace/proofs` → P-02「溯源证据链」**（现有 `trace-proofs.tsx` 重构）：
  - 继续承载：事件存证链核验、锚定批次/覆盖度、外部锚定、历史核验记录、CSV 导出、篡改演示；
  - 新增/重构：顶部指标条按 `p-02-proof-chain.html`（Merkle 根、叶子数含缺失边、锚定批次、最近验签状态、缺失边数）；结构化存证记录区块（读 `/api/v1/lineage/proofs`：数据集版本、根指纹、存证主体/时间、签名/TSA 状态、`verify_detail`）；Merkle 路径查看/下载；缺失 `proof_uri` 边列表与“补录/登记存证”；验签历史时间线；三个弹窗 `dlg-verify`、`dlg-backfill`、`dlg-edge`。
  - 标题/子标题：按原型“溯源证据链 / 数据集存证、Merkle 根与验签记录”。
- **新增 `/trace/self-verify` → P-02b「自助验签」**（新页 `self-verify.tsx`）：
  - 与 P-02 分路由，避免把运维锚定/链管理混入只读自助核验；P-02 头部“自助验签”按钮跳转此页；
  - 导航：先作为“溯源认证”下二级项（`mateval:read`）或仅从 P-02 入口进入；是否匿名见 §0 待确认；
  - 页面区块按 `p-02b-self-verify.html`：
    1. 指标条（本地根指纹、链上 Merkle 根、比对结果、Local 叶子数、缺 `proof_uri` 边数）
    2. 验签表单（选数据集版本 / 选本地文件 / 拖拽证据包 / 重新计算并比对 / 复制验签记录）
    3. 比对结果表（本地根 vs 链上根、叶子数、签名、时间戳、结论）
    4. 失败原因区（4 类：哈希不一致、签名过期或被吊销、缺 `proof_uri`、非本链）
    5. 离线验签说明与 CLI 命令块
    6. 右侧概要卡、证据包内容清单（manifest.json / leaves.csv / merkle_proofs/ / signature / tsa.receipt / root_anchor.json / README.md）、只读提示
    7. 弹窗：`dlg-bundle`（生成并下载证据包，展示文件清单与大小）、`dlg-offline`（离线验签说明）、`dlg-fail`（失败态示例，展示错误版本 v2 对 v1 的本地根不一致对比）
- `nav.ts` 更新：溯源认证组增加 `{ label: "自助验签", path: "/trace/self-verify", icon: ShieldCheck, permission: "mateval:read" }`（若确认匿名，则权限与 `RequirePermission` 需特殊放行，另行设计）；`App.tsx` 注册路由；`parentNav/matchNav` 自动继承。

### 4.2 组件拆分（复用 `components/eui/*`：PageHeader、DataTable、Stat、Pill、Toolbar、Select、EmptyState）
| 组件 | 归属 | 说明 |
| --- | --- | --- |
| `TraceProofs`（重构） | `pages/trace-proofs.tsx` | P-02 容器：状态与查询编排 |
| `ProofSummaryStrip` | `components/trace/ProofSummaryStrip.tsx` | 指标条（P-02/P-02b 可复用一个带 props 的版本） |
| `StructuredProofPanel` | `components/trace/StructuredProofPanel.tsx` | `lineage.proof` 列表/详情、`verify_detail` 四分项、Merkle 路径复制/下载 |
| `MissingProofEdgesPanel` | `components/trace/MissingProofEdgesPanel.tsx` | `proof_uri` 缺失边治理清单与补录入口 |
| `ProofVerifyDialog` (`dlg-verify`) | `components/trace/ProofVerifyDialog.tsx` | 选择数据集版本触发结构化验签/生成证据包 |
| `ProofBackfillDialog` (`dlg-backfill`) | `components/trace/ProofBackfillDialog.tsx` | 历史存证补录（说明只回补可得历史，不伪造） |
| `ProofEdgeFailDialog` (`dlg-edge`) | `components/trace/ProofEdgeFailDialog.tsx` | 处理验签失败边 |
| `SelfVerify` | `pages/self-verify.tsx` | P-02b 容器：本地文件哈希/证据包解析（浏览器端 `crypto.subtle` 分块计算，不上传） |
| `LocalVerifyForm` | `components/trace/LocalVerifyForm.tsx` | 数据集版本选择/文件拖拽/重新比对/复制记录 |
| `CompareResultTable` | `components/trace/CompareResultTable.tsx` | 本地根 vs 链上根、签名/时间戳分项结论 |
| `FailureReasonsPanel` | `components/trace/FailureReasonsPanel.tsx` | 4 类失败原因映射与展示 |
| `OfflineVerifyGuide` | `components/trace/OfflineVerifyGuide.tsx` | 离线 CLI 说明（命令块可复制） |
| `BundleContentsCard` | `components/trace/BundleContentsCard.tsx` | 右侧证据包内容清单与只读提示 |
| `BundleDialog` (`dlg-bundle`) | `components/trace/BundleDialog.tsx` | 证据包下载弹窗 |
| `OfflineDialog` (`dlg-offline`) | `components/trace/OfflineDialog.tsx` | 离线说明弹窗 |
| `FailureDemoDialog` (`dlg-fail`) | `components/trace/FailureDemoDialog.tsx` | 失败态示例弹窗 |

### 4.3 前端查询层与类型
- 扩展 `src/queries/trace.ts`（或新增 `src/queries/lineage.ts`）：
  - `useDatasetVersions(datasetId)` → `GET /api/mateval/lineage/datasets/{id}/versions`
  - `useCreateDatasetVersion()` → `POST .../versions`
  - `useLineageProofs(params)` / `useLineageProof(id)` / `useCreateLineageProof()` / `useVerifyLineageProof()`
  - `useCrossChecks(params)` / `useCreateCrossCheck()`
  - 现有 `useTraceProofs/useProofDetail/useProofVerify/useAnchor*` 留在 `trace.ts` 供 P-02 事件链/锚定继续使用，不混改。
- 类型：按 §2 响应形状补 `LineageProofItem/Detail`、`ProofVerifyResult`、`CrossCheckItem`、`DatasetVersionNode`、`VerifyDetail{hash,sig,ts,ver}`。
- 本地验签算法：与后端 `proof.py` 保持一致（叶子 sha256 摘要 → 相邻两两拼接再 sha256 → 右子缺失复制左子；按 `record_key` 排序后聚合），前端实现一份纯函数并加单测，**不得把本地根或文件内容上传**；证据包解析在浏览器完成。

---

## 5. 第 1 批验收自检清单

- [x] 迁移可升降级，历史表/历史报告数据读取不报错；`mev_proof_chain/anchor/bundle` 结构与数据未变。
- [x] `event_type` 11 值、`sub_type` 前后端联动；旧记录、旧筛选可用。
- [x] 新 `/api/v1/lineage/*` 契约通过 OpenAPI/接口测试；`/api/v1/trace/proofs/*` 原行为回归通过。
- [x] P-02 保留既有链核验/锚定/导出能力，并新增结构化存证与缺失边视角。
- [ ] P-02b 页面区块、4 类失败原因、3 个弹窗、证据包清单与原型一致；本地哈希不上传；未接入的 SM2/TSA 如实显示待补，不伪造。
- [x] 双层判定硬约束、幂等、审计、数据范围/高值权限用例通过。
- [x] `uv run pytest tests -q`、`uv run ruff check app tests`、`pnpm typecheck && pnpm build` 通过。

---

## 6. 仍需拍板的决策（阻塞编码前）

1. 新表物理名前缀（建议 `mev_lineage_proof` / `mev_lineage_cross_check`）与路由前缀（建议新增 `/api/v1/lineage/*`，不与 `/api/v1/trace/proofs` 合并）。
2. 错误码采用 `MAT-*` 还是 `MEV-*` 映射策略。
3. P-02b 是否允许匿名访问；若允许，公开根锚点/证据包接口的脱敏、限流与审计方案。
4. TSA 权威源与签名算法（SM2 证书 / Ed25519）；在此之前 `expired` 状态与 `sig/ts` 的展示口径。
5. “非本链”校验依据：是否补 `chain_id` 或存证链登记表。
6. 版本表 `change_summary` 与既有 `change_note` 的兼容策略（建议 API 兼容、新列只写不覆盖历史）。

---

## 7. 第 1 批实施落点与验证（2026-12-15）

### 7.1 后端

- 迁移：`0010_lineage_proof_p0.py`（溯源 P0）与 `0011_record_results.py`（P-17 记录级结果，契约见 `2026-12-16-mateval-p17-record-results-contract.md`）。
- 模型：`app/models/lineage.py` 新增 `MevLineageProof` / `MevLineageCrossCheck`，`MevDatasetVersion` 增 5 列，`MevLineageEdge` 增 `sub_type` 并扩 11 值；`app/models/eval.py` 报告增 9 列与双层门控 CHECK。
- 接口：`app/modules/lineage/{schemas,routers,service}.py` 独立挂载 `/api/v1/lineage/*`；`/api/v1/trace/proofs/*` 未改语义。版本创建复用 `trace.service.create_dataset_version`，新增 `POST /api/v1/eval/reports/{report_id}/verdicts` 写报告双层判定（未发布报告，`mateval:review`）；新增 `GET /lineage/proofs/{proof_id}/merkle-path` 按 `leaf_index` 现算或返回登记 `proof_path`。
- 校验口径：`MAT-LINEAGE-42101/42102` 主码 + `details.doc_code/legacy_code`；proof 幂等 `(dataset_id, merkle_root)`；verify 四项固定 `hash/sig/ts/ver`，TSA 未接入时 `ts=false`，不伪造 pass；cross-check `deviation = |obs-exp|/|exp|`（4 位小数）、`matched` 服务端计算、`latest` 拒绝、literature 必须带 `rag_hits`；新增 `GET /lineage/datasets/{id}/cross-check-summary` 汇总 Q4 三类证据齐备度，缺证据只判 `insufficient`。
- 契约补强：`change_summary` 回退 `change_note`；`retract` 需 `dispute_id`；`proof_id` 软引用校验；`hash_algo` 仅放行 `sha256` 写入；数据集注册补 `mapping_ref` 字段并随详情返回。

### 7.2 前端

- P-02：`pages/trace-proofs.tsx` 保留事件链核验/锚定/导出/篡改演示，新增指标条、结构化存证面板、缺失 `proof_uri` 边清单与“自助验签”入口；拆出 `components/trace/{ProofSummaryStrip,StructuredProofPanel,MissingProofEdgesPanel,ProofVerifyDialog,ProofCreateDialog,ProofBackfillDialog,ProofEdgeFailDialog,ProofMerklePathPanel}.tsx`。缺失边支持“查看异常/补录说明”，补录入口只为新增事件或数据级存证准备信息，不原地改写事实表；存证详情可按叶子下标查看 Merkle 路径。
- P-02b：新增 `pages/self-verify.tsx` 与 `components/trace/{LocalVerifyForm,CompareResultTable,FailureReasonsPanel,OfflineVerifyGuide,BundleContentsCard,BundleDialog,OfflineDialog,FailureDemoDialog}.tsx`；本地文件/叶哈希清单在浏览器 `crypto.subtle` 复算，不上传；证据包清单下载只含元数据与本地根。
- 报告：`eval-report-detail.tsx` 新增“双层判定”只读面板与“维护判定”弹窗（`mateval:review`、未发布报告）；报告明细增加“判定依据 / 整改计划”页签，展示 P0 双层判定、条款引用、特征贡献、整改项与 N/A 替代说明；`queries/eval.ts` 增加 `useUpdateReportVerdicts`。
- P-04 版本谱系：新增 `pages/trace-versions.tsx`，含版本树、版本对比、全量版本表与“登记新版本”弹窗；读 `/lineage/datasets/{id}/versions`，写 `POST .../versions`。
- P-06 交叉核验：新增 `pages/trace-cross-checks.tsx`，含证据类型/结论筛选、偏差/容差展示、详情与“新建交叉核验”弹窗；文献类强制 RAG 命中，证据不足单列；新增 Q4 证据齐备度卡（缺证据只显示 `insufficient`）。
- P-17 记录级明细：新增 `pages/eval-record-results.tsx` 与 `mev_record_result`（0011 迁移），按记录去重计算 A/B，证据不足不计 B，关键字段缺失触发等级上限；含三态/记录键/规则筛选、CSV 导出与单记录详情。
- P-01 数据集注册：`components/dataset/DatasetRegisterWizard.tsx` 改为三步表单（归属与模板 / 数据与指纹 / 权属与变更），补 `mapping_ref`、`snapshot_uri`、`source_system`、`size_bytes`、`external_ref`，注册后跳转数据集详情。
- 导航：`lib/nav.ts`、`App.tsx` 增加 `/trace/versions`、`/trace/cross-checks`（溯源认证组）。
- 查询层：新增 `src/queries/lineage.ts`；`src/lib/merkle.ts` 与后端 `dataset_merkle_root` 同口径；`nav.ts`、`App.tsx` 注册 `/trace/self-verify`；血缘事件 11 值筛选/文案同步。
- 未闭环：匿名访问、公开根锚点、SM2/TSA 权威源、`chain_id`/“非本链”、错误码最终映射、容差配置版本来源仍按 §6 待评审；P-02b 像素级视觉走查未完成。

### 7.3 验证

- `cd mateval/backend && uv run pytest tests -q` → 246 passed。
- `cd mateval/backend && uv run ruff check app tests` → All checks passed。
- `cd mateval/frontend && pnpm typecheck && pnpm build` → 通过（仅有 Vite chunk 体积提示）。
- 新增回归：`tests/test_trace_trust_p2.py`（11 值事件、版本树/兼容、proof 幂等/42101/42102/URI-only、cross-check 规则/分页/三类证据齐备度、高值权限/数据范围隔离）、`tests/test_integration_p2.py`（报告双层判定读写/历史 NULL/发布后不可改）、`tests/test_migrations.py`（head=0010、PG 升降级 SQL 静态校验）。
