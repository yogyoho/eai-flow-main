# MatEval P-20 抽样方案配置契约（design-first）

- 依据：`mateval/design/课题1_页面UI原型设计.md` P-20、`docs/designs/mateval-hifi-v0.2/p-20-sampling-plan.html`、
  `docs/designs/2026-12-16-mateval-remaining-pages-design.md` §3。
- 原则：方案未发布不得被任务引用；发布后冻结，修改必须新增版本；样本量口径由服务端唯一实现，
  前端只预览；层内样本不足必须显式记录例外，不静默合并。

## 1. 数据模型

### 1.1 `mev_sampling_plan`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `plan_id` | text | 方案编号，如 `sp-strength-2026-3` |
| `version` | text | 版本，如 `v3`；复合主键 `(plan_id, version)` |
| `name` | text NOT NULL | 方案名 |
| `domain` | text NULL | 领域；NULL = 通用 |
| `dataset_id` | text NULL | 绑定数据集；NULL = 领域通用 |
| `linked_indicator` | text NULL | 关联指标卡（如 `REL-02@1.0.0`） |
| `sampling_method` | text NOT NULL | `stratified_random / simple_random` |
| `round_no` | text NULL | 抽样轮次，如 `第 2 轮` |
| `strata_dimensions` | jsonb NOT NULL | 分层维度代码列表 |
| `strata` | jsonb NOT NULL | 分层明细（含总体、分配样本、最小要求、例外说明） |
| `key_items` | jsonb NOT NULL | 关键项清单 `{item, field, rule, weight, required}` |
| `population_size` | integer NULL | 总体规模 N |
| `confidence` | numeric(4,3) NOT NULL | 置信水平 0.900 / 0.950 / 0.990 |
| `margin` | numeric(4,3) NOT NULL | 允许误差 e（比例，如 0.022） |
| `min_per_stratum` | integer NOT NULL DEFAULT 30 | 层内最小样本 |
| `extra_samples` | integer NOT NULL DEFAULT 0 | 追加复核样本 |
| `sample_size` | integer NOT NULL | 计算样本量 n |
| `total_samples` | integer NOT NULL | 总抽样 = n + extra_samples |
| `status` | text NOT NULL | `draft / in_review / published / rejected / deprecated` |
| `note` | text NULL | 起草/例外/审核说明 |
| `created_by` / `created_at` / `updated_at` | | |
| `submitted_by` / `submitted_at` | | |
| `reviewed_by` / `reviewed_at` / `review_note` | | |

### 1.2 任务绑定（只增列）

`mev_eval_task` 新增：

- `sampling_plan_id text NULL`
- `sampling_plan_version text NULL`

任务创建时锁定方案版本，之后不随配置漂移；历史任务两列为 NULL，表示未绑定抽样方案。

## 2. 样本量计算（服务端唯一实现）

- `p = 0.5`（按比例估计、最保守方差）。
- `z`：0.90 → 1.645，0.95 → 1.960，0.99 → 2.576。
- `n0 = z² · p · (1 − p) / e²`。
- 有限总体校正：`n = ceil(n0 / (1 + (n0 − 1) / N))`（N 存在且 > 0）。
- 下限：`n = max(n, min_per_stratum × 层数, len(required 关键项), 层数)`。
- 分层分配：先每层 `min(min_per_stratum, population)`，剩余样本按总体占比用最大余数法分配；
  分配不超过该层总体。
- `total_samples = sample_size + extra_samples`；`ratio = total_samples / population_size`（N 为空则不下结论）。

### 2.1 校验与告警

| 条件 | 处理 |
| --- | --- |
| `confidence` 不在 0.90/0.95/0.99 | 422 `MEV-EVL-42231` |
| `margin <= 0` 或 `> 0.5` | 422 `MEV-EVL-42231` |
| 分层总体之和 ≠ `population_size` | 预览告警，不阻断（允许部分总体未分层） |
| 某层分配 < `min_per_stratum` | 该层标 `sufficient=false`，必须填写 `exception_note` 才能提交审核 |
| `strata` 非空但 `strata_dimensions` 为空 | 422 `MEV-EVL-42231` |
| `extra_samples < 0` | 422 `MEV-EVL-42231` |

## 3. 状态机

```
draft --submit--> in_review --approve--> published --deprecate--> deprecated
                      \--reject--> rejected --update/submit--> in_review
```

- 只有 `draft / rejected` 可 `update`；`published` 修改必须新建版本。
- `submit` 前必须：至少一个 required 关键项、每个样本不足层有 `exception_note`。
- `review(approve=false)` 必须给 `note`。
- 只有 `published` 方案可被任务创建引用；未发布方案在任务发起页不可选。

## 4. 接口

前缀 `/api/v1/meta/sampling-plans`。

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `` | `mateval:read` | 列表：`status`、`domain`、`keyword`、分页 |
| GET | `/stats` | `mateval:read` | 按状态/方法计数 |
| POST | `/preview` | `mateval:config` | 试算，不落库；返回样本量、分层分配、告警 |
| GET | `/{plan_id}/{version}` | `mateval:read` | 详情 + 上一版本对比 |
| POST | `` | `mateval:config` | 新建，强制 `draft` |
| POST | `/{plan_id}/{version}/update` | `mateval:config` | 仅 draft/rejected |
| POST | `/{plan_id}/{version}/submit` | `mateval:config` | draft/rejected → in_review |
| POST | `/{plan_id}/{version}/review` | `mateval:approve` | `{approve, note}`；approve → published |
| POST | `/{plan_id}/{version}/deprecate` | `mateval:approve` | 弃用，需理由 |

写接口支持 `Idempotency-Key`。

## 5. 错误码

| 场景 | 错误码 |
| --- | --- |
| 方案不存在 | `MEV-EVL-40401` |
| `(plan_id, version)` 重复 | `MEV-EVL-40901` |
| 参数非法 / 分层不一致 / 缺必填关键项 | `MEV-EVL-42231` |
| 未发布方案绑定任务 | `MEV-EVL-42232` |
| 状态不允许该动作 | `MEV-EVL-42233` |

## 6. 种子数据

`sp-strength-2026-3@v3` 以 **draft** 落库，参数取自 P-20 设计稿（N=18422、95%、2.2%、
n=1792、追加 50、总抽样 1842、6 层）。`note` 标注“设计稿示例，按真实数据集重建后提交审核”，
不预置审核人，不预置 published。

## 7. 页面（`/config/sampling-plans`）

- 页头：试算预览、保存草稿、提交审核；未发布时警示“任务发起页不可选”。
- 指标条：总体规模 N、计算样本量 n、总抽样、总量占比、层数与样本不足层数。
- 分层维度：候选字段多选、抽样方式、轮次、关联指标卡。
- 样本量计算器：N、置信水平、允许误差、计算样本量（服务端返回）、追加复核样本、总抽样。
- 关键项清单：关键项、字段/规则、权重、必检；可增删行。
- 分层试算预览：分层、总体、分配样本、最小要求、状态；样本不足层可填例外说明。
- 右侧：方案状态时间线、方案编号/版本/关联条款/占比、上一版本对比。
- 已发布方案只读；修改提示“新增版本”。

## 8. 验收

1. 迁移 0014 建表并给 `mev_eval_task` 增两列；降级可删。
2. 预览公式与手算一致：N=18422、95%、2.2% → n0=1984、校正后 n=1792（±1）。
3. 分层分配满足最小要求；不足层 `sufficient=false` 且无例外时提交审核返回 42231。
4. 未发布方案绑定任务返回 42232；发布后可绑定并在任务详情显示版本。
5. 发布后 `update` 返回 42233；`rejected` 可改后重新提交。
6. 页面在 Docker 部署环境可打开，试算与接口一致，未发布方案在任务发起弹窗不可选。
