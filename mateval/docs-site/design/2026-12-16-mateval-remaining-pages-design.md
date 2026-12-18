# MatEval 剩余页面与契约设计方案（P-16 / P-19 / P-20 / P-21 / P-23–P-29 / P-18 / P-30）

- 日期：2026-12-16
- 输入：`mateval/design/课题1_页面UI原型设计.md`、`docs/designs/mateval-hifi-v0.2/*`、现有后端模型/接口。
- 状态：P-16、P-17、P-18、P-19、P-20、P-21、P-23～P-30 已实施并部署验证；
  P-07、P-08、P-10、P-12、P-13、P-14 已按 2026-12-16 追加交付，说明见
  `2026-12-16-mateval-p07-p14-aiops-delivery.md`。
  P-16 契约见 `2026-12-16-mateval-p16-repro-elements-contract.md`，P-18 契约见
  `2026-12-16-mateval-p18-doc-dimension-contract.md`，P-19 契约见
  `2026-12-16-mateval-p19-clause-registry-contract.md`，P-20 契约见
  `2026-12-16-mateval-p20-sampling-plan-contract.md`，P-21 契约见
  `2026-12-16-mateval-p21-plugin-registry-contract.md`，P-23～P-26 契约见
  `2026-12-16-mateval-p23-p26-value-chain-contract.md`，P-27/P-28 契约见
  `2026-12-16-mateval-p27-p28-model-provenance-contract.md`，P-29 契约见
  `2026-12-16-mateval-p29-acceptance-metrics-contract.md`，P-30 契约见
  `2026-12-16-mateval-p30-node-isolation-contract.md`。
- 原则：
  - 既有表只增列；新表统一 `mev_` 前缀；历史数据允许 NULL。
  - 事实/结果表只追加；纠错走新版本/新任务/新记录。
  - 未接入能力如实显示“未接入/待补”，不伪造通过、不伪造模型分数。
  - 所有写接口带权限、审计、幂等；所有查询走数据范围与高值权限。
  - 版本号在任务/报告中锁定；配置发布即冻结。

---

## 0. 实施顺序与迁移编号

| 批次 | 页面 | 迁移 | 说明 |
| --- | --- | --- | --- |
| A | P-16 复现要素 | `0012_repro_template.py` | 只加 `mev_repro_snapshot.template_ref` |
| B | P-19 条款台账 | `0013_clause_registry.py` | 新表 2 张 |
| C | P-20 抽样方案 | `0014_sampling_plan.py` | 新表 1 张 + 任务表可选绑定列 |
| D | P-21 插件管理 | `0015_plugin_registry.py` | 新表 2 张（插件 + 回归记录） |
| E | P-23～P-26 价值链路 | `0016_value_benchmark.py` | 新表 3 张 + 复用 value 表 |
| F | P-27/P-28 模型与留痕 | `0017_model_registry.py` | 新表 2 张；P-28 复用报告字段 |
| G | P-29 考核看板 | `0018_metric_daily.py` | 新表 1 张 + 目标配置 |
| H | P-18 DOC 维度 | `0019_doc_dimension.py` | 报告加 `doc_score` 列 + 种子 DOC-01/02，高风险，最后做 |
| I | P-30 隔离规则 | `0020_node_isolation.py` | 只加节点表可空列 |

> 先做 A-D，再做 E-F，最后做 G-I。每批独立可回滚/可验证，不一次性跨太多模块。

---

## 1. P-16 复现要素填报

详细契约见 `2026-12-16-mateval-p16-repro-elements-contract.md`，要点：

- `template_ref`：`general@1.0 / vasp@2.1 / qe@1.4`。
- 通用八要素保持不变；VASP/QE 追加模板必填项。
- `elements[key]` 增加可选 `value`（参数值/命令）。
- 完备率 = 必填项 present 数 / 必填项总数；`*_command` 缺失时上限 0.59。
- 新增 `GET /repro/snapshots?dataset_id=` 快照列表；`GET /{id}/completeness` 增加模板与 required 列表。
- 页面：模板 Tab、通用八要素表、模板专属字段、实时完备率、最近快照、提交。

**验收**：通用 8/8=1.0；VASP 13/14=0.9286；VASP 缺命令=0.59；历史 NULL 模板按 general；列表按数据集隔离。

---

## 2. P-19 标准条款登记与映射

### 2.1 新表

`mev_clause_registry`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `clause_id` | text PK | `TC609-5-2025-04#D1` |
| `standard_id` | text | `TC609-5-2025-04` |
| `standard_version` | text | `2025-04` |
| `dimension` | text | `document / data_quality / model_application` |
| `sub_indicator` | text | `基本信息 / 完整性 / 性能指标…` |
| `intent` | text | 检查意图 |
| `status` | text | `pending / mapped / verified / deprecated` |
| `source_ref` | text | 正式文本页码/条款定位 |
| `note` | text | 待核对说明 |
| `created_at/updated_at` | timestamptz | |

`mev_clause_indicator_map`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | bigserial PK | |
| `clause_id` | text FK | |
| `indicator_id` | text | 指标编号 |
| `indicator_version` | text | 指标卡版本 |
| `relation` | text | `primary / supporting` |
| `created_at` | timestamptz | |
| 唯一 | `(clause_id, indicator_id, indicator_version, relation)` | |

### 2.2 规则

- `status=pending` 行整行灰显、锁定编辑，不能作为报告条款依据。
- 每条条款至少一个 `primary` 才能置 `mapped`。
- `verified` 必须 `source_ref` 非空。
- 覆盖率：按 `standard_id + version` 输出总条款、mapped、verified、pending、未映射指标。
- 删除条款只允许 `deprecated`，不物理删除。

### 2.3 API/页面

- `GET /api/v1/meta/clauses?standard_id&dimension&status`
- `POST /api/v1/meta/clauses`、`POST /{id}/map`、`POST /{id}/verify`、`POST /{id}/deprecate`
- `GET /api/v1/meta/clauses/coverage?standard_id&version`
- 页面：标准/版本筛选、维度 Tab、条款表、主辅映射、覆盖率检查、CSV 导入/导出。

**验收**：pending 禁止映射/进入报告；无 primary 不能 mapped；覆盖率数字与明细一致。

---

## 3. P-20 抽样方案

### 3.1 新表 `mev_sampling_plan`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `plan_id` | text PK | `sp-<domain>-<yyyy>-<seq>` |
| `dataset_id` | text NULL | 空=领域通用方案 |
| `domain` | text NULL | 领域 |
| `name` | text | 方案名 |
| `strata` | jsonb | 分层维度与比例 |
| `confidence` | numeric(4,3) | 置信水平 |
| `margin` | numeric(4,3) | 误差 |
| `sample_size` | integer | 计算样本量 |
| `key_items` | jsonb | 关键项清单 |
| `status` | text | `draft / in_review / published / rejected / deprecated` |
| `version` | text | 方案版本 |
| `reviewed_by/reviewed_at` | uuid/timestamptz | 审核 |
| `created_by/created_at` | | |

### 3.2 任务绑定

- `mev_eval_task.sampling_plan_id text NULL`（只增列），任务发起时锁定方案 ID + version。
- 只有 `published` 方案可选；未审核方案在任务发起页灰显并跳转审核。
- 样本量计算由服务端统一公式，前端只预览；每层样本不足时提示并允许注明例外。

### 3.3 API/页面

- `POST /api/v1/meta/sampling-plans`、`GET`、`POST /{id}/submit`、`POST /{id}/review`、`POST /{id}/publish`
- `POST /api/v1/meta/sampling-plans/preview`（样本量试算，不落库）
- 页面：分层维度、置信/误差计算器、关键项、试算预览、状态机、审核。
- P-31a 任务发起接入已发布方案选择。

**验收**：未发布方案不能任务绑定；样本量公式一致；锁定版本后不再随配置漂移。

---

## 4. P-21 插件管理

### 4.1 新表

`mev_plugin`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `plugin_id` | text PK | |
| `name` | text | |
| `kind` | text | `parser / operator / detector / adapter` |
| `version` | text | 语义版本 |
| `status` | text | `draft / parsed / reviewed / regression / published / retired / rejected` |
| `manifest` | jsonb | 能力、输入输出、权限 |
| `code_uri` | text NULL | 代码包对象地址；不存源码 |
| `generated_by` | text | `human / llm` |
| `reviewed_by/reviewed_at` | | 人工审核 |
| `published_at` | | |
| `created_at/updated_at` | | |
| 唯一 | `(plugin_id, version)` | |

`mev_plugin_regression`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` bigserial | | |
| `plugin_id/version` | | |
| `suite_id` | text | 回归用例集 |
| `total/passed/failed` | integer | |
| `passed_rate` | numeric(5,4) | |
| `detail` | jsonb | 失败用例 |
| `run_at` | timestamptz | |

### 4.2 规则

- `passed_rate < 1.0` 时“发布”禁用。
- `generated_by=llm` 必须有 `reviewed_by` 才能进入 regression/published。
- 状态机只允许向前；retired 需理由；版本不可覆盖。
- 不在 MateVal 内执行任意插件代码；只登记 manifest/代码包地址/回归结果。

### 4.3 API/页面

- `GET/POST /api/v1/meta/plugins`、`POST /{id}/review`、`POST /{id}/regression`、`POST /{id}/publish`、`POST /{id}/retire`
- 页面：插件列表、状态进度、回归结果、代码包下载、审核动作。

**验收**：回归<100%不能发布；LLM 插件绕过人工审核返回 422；版本重复 409。

---

## 5. P-23～P-26 价值链路

### 5.1 P-23 价值权重

- 复用 `mev_config_profile(profile_type='value_weight')`，不新增表。
- 页面：七维滑块、和=1 校验、分级门槛、影响预演。
- 预演差异 >20% 必须填写调整理由。
- 发布后冻结；任务引用 `profile_id + version`。

### 5.2 新表 `mev_value_benchmark_run`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `benchmark_id` | text PK | `br-...` |
| `dataset_id` | text | |
| `scenario` | text | |
| `reference_model` | text | 四臂同模型 |
| `test_split_id` | text | 必须已冻结 test |
| `train_pipeline` | text | 禁 latest |
| `budget` | jsonb | gpu_h/hours/cost |
| `arms` | jsonb | before/after/same_size_ctrl/quality_ctrl |
| `repeat_cnt` | integer | <3 只能预期价值 |
| `random_seed` | text | 四臂一致 |
| `status` | text | `draft / checked / running / completed / rejected` |
| `check_result` | jsonb | 一致性预检结果 |
| `created_by/created_at` | | |

### 5.3 新表 `mev_value_contribution`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `contribution_id` | text PK | |
| `benchmark_id` | text | |
| `dataset_id` | text | |
| `metric` | text | MAE/accuracy/variance/coverage |
| `before/after/control` | numeric | |
| `delta/net_contribution` | numeric | net = after − same_size_ctrl |
| `ci_low/ci_high` | numeric | 跨 0 只能“增益不确定” |
| `conclusion` | text | `confirmed / uncertain / stable / coverage_added` |
| `verified` | boolean | |
| `created_at` | | |

### 5.4 新表 `mev_value_rerun_stat`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `rerun_id` | text PK | |
| `assess_id` | text | value assessment |
| `run_no` | integer | |
| `value_score/grade` | | |
| `outlier` | boolean | |
| `excluded_reason` | text | |
| `run_at` | timestamptz | |
| 唯一 | `(assess_id, run_no)` | |

### 5.5 API/页面

- `POST /api/v1/value/benchmark-runs`（创建 + 一致性预检）
- `POST /{id}/start`、`POST /{id}/complete`（回传四臂指标）
- `GET /{id}`、`GET /value/benchmark-runs`
- `POST /api/v1/value/contributions`（四臂不齐备 → 42301）
- `GET/POST /api/v1/value/rerun-stat`（P-26）
- 页面：
  - P-24 四要素表单 + 四臂 + 预检。
  - P-25 before/after/Δ/净贡献/95%CI 表。
  - P-26 箱线/一致率/异常运行；一致率 <80% 结论强制“不确定”。
  - P-22 价值画像读 contribution/rerun 结果。

**验收**：四臂缺一禁止写入贡献；重复<3 只能预期价值；CI 跨 0 不得“增益确认”；净贡献不使用 before 差值。

---

## 6. P-27 模型注册与 P-28 报告留痕

### 6.1 P-27 新表

`mev_model_registry`：

`model_id, version, name, kind, training_data_ref, test_split_id, metrics jsonb (ece/brier/accuracy), threshold, usage_mode (primary/assistant), status (draft/evaluated/published/retired), model_uri, created_at`；唯一 `(model_id, version)`。

`mev_model_eval`：`eval_id, model_id, version, test_split_id, metrics jsonb, calibration_curve jsonb, rule_consistency, ece, brier, passed, created_at`。

规则：

- ECE >0.08 只能 `usage_mode=assistant`，阈值与模式联动。
- 未登记产物指纹的模型不出现在下游选择器。
- 发布后冻结；新版本另登记。

### 6.2 P-28 报告留痕

- 复用 `mev_eval_report.feature_contribution`、`llm_report_uri`、`clause_refs`、`explanation`。
- 如需 SHAP 明细，新增 `mev_report_feature_attr`（可选）：`report_id, feature, contribution, method, rank, created_at`。
- 规则：LLM 每条结论必须挂条款/指标锚点；无锚点段落高亮；人工修改写审计，不覆盖原文；原文与修改都保留。
- 页面：SHAP 条形图、LLM 原文/锚点、无锚点警告、人工修改记录。

**验收**：无锚点段落可定位；ECE 阈值联动；模型选择器过滤未登记产物。

---

## 7. P-29 考核指标看板

### 7.1 新表 `mev_metric_daily`

`metric_date, metric_key, scope_type (global/tenant/node), scope_id, value, target, source_table, sql_ref, updated_at`；唯一 `(metric_date, metric_key, scope_type, scope_id)`。

### 7.2 规则

- 每张卡必须可下钻到明细与统计 SQL；无来源不展示。
- 目标线未确认时标注“统计口径待与考核办法确认”。
- 验收数据包导出：指标值、窗口、来源表、导出时间、责任人。
- 统计范围：技术指标/系统功能/标准/节点/服务场景/调用次数。

### 7.3 API/页面

- `GET /api/v1/ops/metrics/acceptance?from&to&scope_type&scope_id`
- `GET /api/v1/ops/metrics/daily?metric_key...`
- `POST /api/v1/ops/metrics/export-package`
- 页面：三栏指标卡、目标线、月度趋势、下钻 SQL、导出数据包。

**验收**：卡片值可追溯到 `source_table/sql_ref`；未确认目标不显示“达标”；导出包字段完整。

---

## 8. P-18 DOC 维度

### 8.1 目标

- 23 张指标卡：TRU 6 / GEN 3 / REL 6 / REP 3 / AIU 3 / DOC 2。
- DOC 为报告级门槛维度，不参与总分加权；DOC < 0.60 报告受限。

### 8.2 设计

- 新增 `DOC` 维度标识，但评价加权仍只用 `TRU/GEN/REL/REP/AIU` 五维。
- 指标卡 `dim_l1=DOC` 允许存在；权重配置不包含 DOC。
- 聚合层：DOC 卡片单独计算 `doc_score`，写入报告新增列 `doc_score`（只增列）或 `dim_scores.DOC`；建议新增 `doc_score numeric(6,4) NULL`。
- 报告发布/等级逻辑读取 DOC；DOC 缺失视为“不可判定”，不默认 0。
- 指标卡发布时 DOC 卡仍要求 `clause_ref`。
- 迁移 `0019_doc_dimension.py`：只加列；种子新增 DOC-01/02 卡与新字典版本。

**风险**：影响权重校验、字典发布、报告等级；必须单独评审后最后实施。

---

## 9. P-30 节点隔离规则

### 9.1 只增列

`mev_node_registry` 增加：

- `tenant_id text NULL`
- `isolation_rules jsonb NULL`（数据域、允许用途、跨节点共享策略）
- `data_domain_refs jsonb NULL`
- `access_reviewed_at timestamptz NULL`
- `access_reviewed_by uuid NULL`

不改变现有 `owner_dept_id` 行级安全逻辑；新列只用于展示与后续策略执行。

### 9.2 页面

- 节点列表增加租户/数据域/隔离规则列。
- 节点详情增加“隔离规则”卡：允许域、共享策略、复核人/时间。
- 规则未复核时显示“待复核”，不宣称已生效。
- 写入权限 `mateval:ops`，审计。

**验收**：历史节点 NULL 正常显示；规则只读/可编辑边界明确；不改变现有数据范围结果。

---

## 10. 跨页面验收与交付

每批必须：

1. 迁移可升降级；历史数据读取不报错。
2. 后端单测覆盖规则、权限、幂等、审计、A/B/版本锁定。
3. 前端 `pnpm typecheck && pnpm build`。
4. Docker 环境重建镜像、跑迁移、健康检查、页面实测。
5. 不提交 git；部署验证数据需明确标注测试来源。

## 11. 待确认决策（阻塞执行）

1. P-19 标准范围：只做 `TC609` 还是支持多标准？
2. P-20 是否允许任务绑定 `sampling_plan_id`（建议是）。
3. P-21 代码包是否只登记 URI（建议是，平台不执行任意插件代码）。
4. P-24 四臂是否固定 `before/after/same_size_ctrl/quality_ctrl`（建议是）。
5. P-26 一致率阈值 `<80%` 是否直接强制“不确定”（建议是）。
6. P-27 模型指标是否先接 ECE/Brier/准确率三项（建议是）。
7. P-29 指标目标值来源：配置文件还是 `ops.metric_daily` 目标列（建议单独 `mev_metric_target`）。
8. P-18 DOC 是否新增 `doc_score` 列，还是只放 `dim_scores.DOC`（建议新增列，便于门槛查询）。
9. P-30 新隔离字段是否只做展示，不改变现有 RLS（建议是，先展示后评审执行）。
