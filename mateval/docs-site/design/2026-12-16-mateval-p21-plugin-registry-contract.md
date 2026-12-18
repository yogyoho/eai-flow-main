# MatEval P-21 插件管理与审核契约（design-first）

- 依据：`mateval/design/课题1_页面UI原型设计.md` P-21、`docs/designs/mateval-hifi-v0.2/p-21-plugin-management.html`、
  `docs/designs/2026-12-16-mateval-remaining-pages-design.md` §4。
- 原则：平台**不执行**插件代码，只登记 manifest、代码包地址与回归结果；回归通过率 < 100% 禁止发布；
  LLM 生成的插件必须人工审核后才能进入回归/发布；版本不可覆盖。

## 1. 数据模型

### 1.1 `mev_plugin`（复合主键 `(plugin_id, version)`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `plugin_id` / `version` | text | 插件标识与语义版本 |
| `name` | text NOT NULL | 插件名 |
| `kind` | text NOT NULL | `parser / validator / detector / adapter` |
| `status` | text NOT NULL | 见 §3 |
| `generated_by` | text NOT NULL | `human / llm` |
| `author` | text | 作者/生成者标识 |
| `description` | text | 用途与输入输出说明 |
| `manifest` | jsonb NOT NULL | 能力、输入输出、权限声明；注册时做结构校验 |
| `code_uri` | text NULL | 代码包对象地址；不存源码 |
| `code_digest` | text NULL | 代码包指纹（sha256） |
| `signature` | text NULL | 作者签名；未接入签名体系时保持 NULL，页面显示“未签名” |
| `sandbox` | jsonb NOT NULL | 网络、文件系统、CPU、内存、超时声明 |
| `reviewed_by` / `reviewed_at` / `review_note` | | 人工审核 |
| `published_at` / `retired_at` / `retire_reason` | | 发布与退役 |
| `created_by` / `created_at` / `updated_at` | | |

### 1.2 `mev_plugin_regression`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | bigserial PK | |
| `plugin_id` / `version` | text | 复合外键 → `mev_plugin` |
| `suite_id` | text NOT NULL | 回归用例集 |
| `total` / `passed` / `failed` | integer NOT NULL | `passed + failed = total` |
| `passed_rate` | numeric(5,4) NOT NULL | 服务端计算 `passed / total` |
| `duration_seconds` | numeric(8,2) NULL | |
| `detail` | jsonb NOT NULL | 失败/执行明细 `[{case, input, expected, actual, result}]` |
| `run_by` / `run_at` | uuid / timestamptz | 回传人/时间 |

回归结果由回归执行方回传，允许对同一版本多次回传；**最新一次**决定发布门禁。

## 2. manifest 结构校验

注册时 `manifest` 必须是非空对象，且：

- `entrypoint` 非空字符串（如 `plugin_xrd.parser:parse`）。
- `permissions` 若存在，必须是对象；`network` 缺省视为 `false`。
- `kind` 若存在，必须与请求 `kind` 一致。

不满足返回 422 `MEV-EVL-42241`。平台不下载、不导入、不执行代码包。

## 3. 状态机

```
parsed --submit--> in_review --approve--> reviewed --regression(100%)--> regression_passed --publish--> published --retire--> retired
   \--reject--> rejected          \--regression(<100%)--> regression_failed --regression(100%)--> regression_passed
```

- `parsed`：manifest 结构校验通过；未审核。
- `in_review`：已提交人工审核。
- `reviewed`：审核通过，等待回归。
- `regression_failed` / `regression_passed`：最新回归结果。
- `published`：可被下游引用；版本不可覆盖。
- `retired`：退役，保留历史记录。
- `rejected`：审核驳回；修复后必须升版重新登记（不允许原地改代码包）。

## 4. 门禁

| 动作 | 条件 | 失败错误码 |
| --- | --- | --- |
| `submit` | status = parsed | `MEV-EVL-42244` |
| `review` | status = in_review；驳回必须填原因 | `MEV-EVL-42244` / `42241` |
| `regression` | status ∈ reviewed/regression_failed/regression_passed；LLM 插件必须已人工审核 | `42244` / `42242` |
| `publish` | status = regression_passed 且最新 `passed_rate = 1.0`；LLM 必须已审核；必须有 `code_uri` | `42243` / `42242` / `42245` |
| `retire` | status ≠ retired | `42244` |

同 `(plugin_id, version)` 重复注册返回 `MEV-EVL-40901`。

## 5. 接口

前缀 `/api/v1/meta/plugins`。

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `` | `mateval:read` | 列表：kind/status/generated_by/keyword/分页；含最新回归通过率 |
| GET | `/stats` | `mateval:read` | 按状态/类型/来源计数 + LLM 待审核数 |
| GET | `/export` | `mateval:read` | 清单 CSV |
| GET | `/{plugin_id}/{version}` | `mateval:read` | 详情 + 最近回归记录 |
| POST | `` | `mateval:config` | 注册插件（status=parsed） |
| POST | `/{plugin_id}/{version}/submit` | `mateval:config` | parsed → in_review |
| POST | `/{plugin_id}/{version}/review` | `mateval:approve` | `{approve, note}` |
| POST | `/{plugin_id}/{version}/regression` | `mateval:config` | 回传回归结果（details 可选） |
| POST | `/{plugin_id}/{version}/publish` | `mateval:approve` | 门禁通过后发布 |
| POST | `/{plugin_id}/{version}/retire` | `mateval:approve` | 退役 |

写接口支持 `Idempotency-Key`。

## 6. 种子数据

不预置插件。插件登记必须来自真实上传/回传；部署验证使用明确标记 `e2e` 的测试插件，
验证完成后 `retire`，保留可追溯记录。

## 7. 页面（`/config/plugins`）

- 页头：刷新、上传插件（注册 manifest/代码包地址）。
- 指标条：已发布、审核中、回归失败、LLM 生成待人工审核。
- 筛选：类型、状态、来源、关键字、导出清单。
- 插件清单：插件名/标识、类型、版本、来源（人工/LLM）、状态、回归通过率、更新时间、操作。
- 选中插件右栏：发布状态机（解析 → 审核 → 回归 → 发布）、审核要求、沙箱权限声明。
- 回归结果卡：最近一次回归的通过/失败/耗时/用例集，失败用例表（用例/输入/期望/实际）。
- 弹窗：上传、审核（LLM 强制人工）、回传回归、发布确认、退役。
- 通过率 < 100% 时发布按钮禁用并提示；页面明确“平台不执行插件代码”。

## 8. 验收

1. 迁移 0015 建两表、复合外键与 CHECK；降级可删。
2. manifest 缺 `entrypoint` → 42241；重复版本 → 40901。
3. LLM 插件未审核直接回传回归 → 42242。
4. 回归 48/50 → `regression_failed`，发布 → 42243；补跑 50/50 → `regression_passed` 后可发布。
5. 发布后重复注册同版本 40901；退役后不可再操作。
6. 页面在 Docker 部署环境可打开；回归失败卡与列表通过率一致；发布按钮门禁正确。
