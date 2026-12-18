# MatEval P-29 考核指标看板契约（design-first）

- 依据：`mateval/design/课题1_页面UI原型设计.md` P-29、`docs/designs/mateval-hifi-v0.2/p-29-acceptance-dashboard.html`、
  `docs/designs/2026-12-16-mateval-remaining-pages-design.md` §7。
- 原则：每张卡必须能下钻到来源表与统计 SQL；目标值单独配置（`mev_metric_target`），
  未确认时显示“统计口径待与考核办法确认”；无法计算来源的指标标 `pending_source`，不伪造数值。

## 1. 数据模型

### 1.1 `mev_metric_target`

`metric_key text PK / label / direction（gte|lte）/ target numeric / unit /
definition / source_sql / confirmed boolean / note / updated_at`。

种子目标（`confirmed=false`，标注待考核办法确认）：

| key | 目标 | 方向 |
| --- | --- | --- |
| `availability_rate` | 0.90 | gte |
| `coverage_rate` | 0.85 | gte |
| `adoption_rate` | 0.60 | gte |
| `review_kappa` | 0.75 | gte |
| `avg_turnaround_hours` | 24 | lte |

### 1.2 `mev_metric_daily`（快照，只追加）

`id bigserial / metric_date date / metric_key / scope_type（global|tenant|node）/
scope_id text NOT NULL DEFAULT '' / value numeric / target numeric / numerator int /
denominator int / source_table / sql_ref / computed_at timestamptz`。

同日可多次计算，读取按 `computed_at` 取最新一条。

## 2. 指标口径（当前实现）

| 指标 | 口径 | 来源 |
| --- | --- | --- |
| `availability_rate` | 有已发布报告的在册数据集 ÷ 在册数据集 | `mev_dataset`、`mev_eval_report` |
| `coverage_rate` | 有已发布报告的在册数据集 ÷ 在册数据集（重点清单未配置，按全部在册并披露） | 同上 |
| `adoption_rate` | 有 cite/reuse/train_job 使用事件的已发布报告所涉数据集 ÷ 已发布报告所涉数据集 | `mev_eval_report`、`mev_usage_event` |
| `avg_turnaround_hours` | 任务创建至报告发布的中位时长（小时） | `mev_eval_task`、`mev_eval_report` |
| `review_kappa` | **未接入**：缺少人工复核与系统判定配对数据，返回 `pending_source` | — |

- 分母为 0 → 指标 `N/A`，不显示“达标/未达标”。
- 目标未确认（`confirmed=false`）时页面标注“目标待考核办法确认”。

## 3. 接口（前缀 `/api/v1/ops/metrics`）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/acceptance?from&to&scope_type&scope_id` | `mateval:read` | 验收指标卡：值、目标、状态、分子分母、口径与 SQL 引用 |
| POST | `/snapshot` | `mateval:ops` | 计算并写入当日快照 |
| GET | `/daily?metric_key&from&to` | `mateval:read` | 历史快照（趋势） |
| GET | `/export-package?from&to` | `mateval:read` | 验收数据包 CSV：指标、窗口、来源表、导出时间、责任人 |

## 4. 状态

- `met` / `missed`：有目标且可计算。
- `na`：分母为 0。
- `pending_source`：指标来源未接入（如 kappa）。
- `no_target`：目标缺失。

## 5. 页面 `/ops/acceptance`

- 页头：周期选择（近 6 月 / 年度）、刷新、导出验收数据包。
- 指标条：五项 KPI，达标/未达标/PENDING 色彩区分。
- 未达标警示条：列出未达标项与整改说明入口。
- 验收指标表：指标、口径摘要、目标、实际、达标、趋势（快照）、操作（口径）。
- 口径弹窗：定义、来源表、统计 SQL、分子分母、目标确认状态。
- 导出：指标值、窗口、来源表、导出时间、责任人。

## 6. 验收

1. 迁移 0018 建两表 + 索引；降级可删。
2. 空库不伪造数值：分母为 0 → `na`；`review_kappa` → `pending_source`。
3. 创建已发布报告与使用事件后，可用率/采纳率/时长随之变化。
4. 快照接口写 `mev_metric_daily`，趋势接口能读回。
5. 导出 CSV 含来源表与统计 SQL；页面在 Docker 部署环境可打开。
