# MatEval P-23～P-26 价值链路契约（design-first）

- 依据：`mateval/design/课题1_页面UI原型设计.md` P-23～P-26、`docs/designs/mateval-hifi-v0.2/p-2[3-6]-*.html`、
  `docs/designs/2026-12-16-mateval-remaining-pages-design.md` §5。
- 原则：价值结论必须绑定对照实验；四臂缺一不得写贡献；重复 < 3 次只算“预期价值”；
  净贡献只用 `after − same_size_ctrl`；CI 跨 0 只能“增益不确定”；稳定一致率 < 80% 强制“不确定”。

## 1. P-23 价值权重与分级

- 配置仍用 `mev_config_profile(profile_type='value_weight')`，不新增表。
- 七个权重键沿用既有契约：`scarcity / demand / coverage / reuse / enablement / rights_clarity / econ_ref`，
  和必须为 1.000000。
- payload 新增可选 `thresholds`：`{A:0.85,B:0.72,C:0.60,D:0}`（0–1），不计入权重和；
  校验器仅允许该附加键，其它未知键仍拒绝。
- **缺陷修正**：计算侧 `DIMENSIONS` 用 `rights/economy`，配置侧用 `rights_clarity/econ_ref`；
  `_normalize_weights` 增加别名映射（`rights_clarity→rights`、`econ_ref→economy`），
  否则仅按 5 维归一、权益与经济权重恒为 0。
- 影响预演：`POST /api/v1/value/weights/preview`
  - 入参 `{weights, thresholds?, scenario?}`。
  - 取最近 ≤500 条 `status=succeeded` 且 `dims` 非空的评估；
  - 按 `100 × Σ(w×dim) × GRADE_Q[quality_grade]` 重算新分，按 thresholds 定级；
  - 返回 `sample_size / changed / upgrades / downgrades / change_ratio / old_counts / new_counts`。
  - 无历史评估时 `sample_size=0`，不伪造比例。
- 预演等级变化比例 > 20% 时，页面必须要求填写调整理由（写入 `change_note`）。

## 2. P-24 四臂对照实验

### 2.1 新表 `mev_value_benchmark_run`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `benchmark_id` | text PK | `br-...` |
| `dataset_id` | text | 目标数据集 |
| `scenario` | text | training/trading/regulation |
| `reference_model` | text NOT NULL | 四臂同模型 |
| `test_split_id` | text NOT NULL | 独立测试集 |
| `test_split_frozen` | boolean NOT NULL | 必须 true；P-08 未落地前由提交人声明 |
| `test_split_note` | text | 冻结证明/说明 |
| `train_pipeline` | text NOT NULL | 禁止 `latest` |
| `budget` | jsonb NOT NULL | `{gpu_h,hours,cost}` 总计 |
| `arms` | jsonb NOT NULL | 四臂配置；必须含 before/after/same_size_ctrl/quality_ctrl |
| `repeat_cnt` | integer NOT NULL | ≥3 才算已验证 |
| `random_seed` | text NOT NULL | 四臂一致 |
| `metrics` | jsonb NOT NULL | 评测指标清单 |
| `check_result` | jsonb NOT NULL | 一致性预检明细 |
| `status` | text NOT NULL | draft/checked/running/completed/rejected |
| `created_by/created_at/started_at/completed_at` | | |

### 2.2 一致性预检（服务端唯一实现）

1. 四臂齐备（缺臂 → 失败，提示缺失臂）。
2. `train_pipeline` 非空且不等于 `latest`。
3. `test_split_frozen = true`。
4. 预算四项均 > 0（gpu_h/hours/cost）。
5. `repeat_cnt ≥ 1`、`random_seed` 非空。
6. `same_size_ctrl.sample_size == after.sample_size`。
7. `quality_ctrl` 与 `after` 样本量相同。

全部通过 → `status=checked`；否则 `draft` 并返回失败项。`POST /{id}/check` 重跑。
`start` 仅允许 checked；`complete` 仅允许 running。

### 2.3 完成回传

`POST /{id}/complete` body：

```json
{"metrics": [{"metric": "MAE", "direction": "lower_better",
  "before": 0.09, "after": 0.081, "same_size_ctrl": 0.086, "quality_ctrl": 0.095,
  "ci_low": -0.012, "ci_high": -0.006}]}
```

- 每条指标四臂数值必须齐全，否则 423 `MEV-VAL-42301`（四臂缺一）。
- `delta = after − before`；`net_contribution = after − same_size_ctrl`。
- 结论：

| 条件 | 结论 |
| --- | --- |
| `repeat_cnt < 3` | `expected`（预期价值，不进入已验证口径） |
| `ci_low <= 0 <= ci_high` | `uncertain`（增益不确定） |
| `metric` 为方差/波动类且 net < 0 | `stable`（稳定性改善） |
| `metric` 为覆盖类且 net > 0 | `coverage_added`（新增覆盖） |
| 越低越好且 net < 0，或越高越好且 net > 0 | `confirmed` |
| 其它 | `uncertain` |

- `verified = conclusion ∈ {confirmed,stable,coverage_added} 且 repeat_cnt ≥ 3`。

## 3. P-25 贡献记录 `mev_value_contribution`

字段：`contribution_id / benchmark_id / dataset_id / metric / direction / before / after /
same_size_ctrl / quality_ctrl / delta / net_contribution / ci_low / ci_high / conclusion /
verified / created_at`。

- **只追加**：PG 触发器禁止 UPDATE/DELETE；更正走新实验。
- 同一 `(benchmark_id, metric)` 重复写入 → 409。
- 页面：before/after/Δ/同规模对照/净贡献/95% CI/结论；CI 跨 0 的指标不得计为已验证贡献。

## 4. P-26 结论稳定性

### 4.1 新表 `mev_value_rerun_stat`

`rerun_id text PK / assess_id text / run_no int / value_score numeric / grade text /
outlier boolean / excluded_reason text / run_at timestamptz`；唯一 `(assess_id, run_no)`。

### 4.2 汇总 `GET /api/v1/value/rerun-stats/summary?assess_id=`

- 仅未排除（`outlier=false` 或无 excluded_reason）的运行参与均值/标准差/一致率。
- `grade_consistency = 众数等级次数 / 有效运行数`。
- `stability`：≥0.90 `stable`；0.80–0.90 `moderate`；<0.80 `unstable`。
- `< 0.80` 时 `conclusion_forced_uncertain = true`，价值画像不得显示 A/B 等级。
- 少于 3 次有效运行：`stability=insufficient`，不给出稳定/不稳定结论。

### 4.3 接口

- `POST /api/v1/value/rerun-stats`（登记一次重跑；同 assess_id+run_no 409）
- `GET /api/v1/value/rerun-stats?assess_id=`
- `GET /api/v1/value/rerun-stats/summary?assess_id=`
- `GET /api/v1/value/rerun-stats/export?assess_id=`（CSV）

## 5. 错误码

| 场景 | 错误码 |
| --- | --- |
| 实验/评估不存在 | `MEV-VAL-40401` |
| 四臂缺一 / 指标四臂数值不全 | `MEV-VAL-42301` |
| 四臂一致性预检未过 | `MEV-VAL-42251` |
| 状态不允许（start/complete/check） | `MEV-VAL-42252` |
| 重复实验指标 / 重复重跑序号 | `MEV-VAL-40901` |
| 权重和不为 1 / 阈值非法 | `MEV-EVL-42206` |

## 6. 页面

- `/value/weights`（P-23）：七维滑块、和=1 校验、分级门槛、影响预演、保存草稿/提交/发布（复用配置集 API）。
- `/value/benchmarks`（P-24）：实验列表 + 新建四要素/四臂/预算/种子；预检结果与缺失臂入口。
- `/value/benchmarks/:id`（P-25）：指标对比表、四臂余量、写入贡献记录、CI/结论口径。
- `/value/stability`（P-26）：评估选择、重跑登记、均值/标准差/一致率、异常运行、强制不确定提示。

## 7. 种子与验证

- 不预置实验、贡献、重跑记录；这些是事实数据，必须来自真实回传。
- 验证使用明确 `e2e` 标记的数据并说明来源；不伪造“已验证”结论。
