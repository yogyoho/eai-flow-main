# MatEval P-17 记录级结果契约（design-first）

- 背景：`mateval/design/课题1_页面UI原型设计.md` 的 P-17 只定义了 A/B 口径与页面组件，未给出 `eval.record_result` / `eval.exception_list` 字段。本文件补字段级契约，作为 0011 迁移与前后端实现依据。
- 原则：记录级结果只追加、不覆盖；异常清单是记录级结果的派生视图；证据不足不计入 B，也不按 0 分处理；关键字段缺失只能触发等级上限，不直接改写总分。

## 1. 逻辑模型与物理表

### 1.1 `mev_record_result`（逻辑 `eval.record_result`）

| 字段 | 类型 | 约束/语义 |
| --- | --- | --- |
| `record_result_id` | text PK | `rr-<uuid>`，服务端生成 |
| `task_id` | text NOT NULL | FK → `mev_eval_task.task_id` |
| `dataset_id` | text NOT NULL | FK → `mev_dataset.dataset_id` |
| `indicator_id` | text NOT NULL | 指标编号，如 `REL-02` |
| `indicator_version` | text NOT NULL | 指标卡/算子版本 |
| `record_key` | text NOT NULL | 记录键，如 `r-000812`；同一记录可有多个字段行 |
| `field_path` | text NOT NULL DEFAULT '' | 字段路径；整记录级为空串 |
| `observed` | jsonb NULL | 观测值/原值 |
| `expected` | jsonb NULL | 期望值/规则区间 |
| `score` | numeric(6,4) NULL | 记录级分数；N/A 必须为 NULL |
| `verdict` | text NOT NULL | `pass / abnormal / key_missing / insufficient` |
| `rule_id` | text NULL | 命中规则，如 `RULE-STL-UNIT-07` |
| `rule_version` | text NULL | 规则版本 |
| `evidence_uri` | text NULL | 证据对象 URI |
| `evidence_fingerprint` | text NULL | 证据指纹 |
| `include_in_denominator` | boolean NOT NULL | 服务端派生：`insufficient=false`，其余 true |
| `key_downgrade` | boolean NOT NULL | 服务端派生：`key_missing=true`，其余 false |
| `source` | text NOT NULL DEFAULT `pipeline` | `pipeline / manual` |
| `computed_at` | timestamptz NOT NULL | 评价/记录计算时间 |
| `created_at` | timestamptz NOT NULL DEFAULT now() | 入库时间 |

约束：

- `ck_record_verdict: verdict IN ('pass','abnormal','key_missing','insufficient')`
- `ck_record_insufficient: verdict <> 'insufficient' OR include_in_denominator = false`
- `ck_record_downgrade: key_downgrade = false OR verdict = 'key_missing'`
- `uk_record_result: (task_id, indicator_id, record_key, field_path)` 唯一，防重复写入。
- 索引：`(task_id, indicator_id, verdict)`、`(task_id, indicator_id, record_key)`。
- PG 触发器禁止 UPDATE/DELETE；纠错走新增任务/新结果。

### 1.2 `eval.exception_list`（逻辑视图）

不单独建表。查询 `mev_record_result WHERE verdict <> 'pass'`，并把 `verdict` 映射为 `exception_type`，避免“记录结果/异常清单”双写不一致。

## 2. A/B 口径

必须按**记录去重**，不是按字段行计数：

- 记录集合 = 同一 `task_id + indicator_id` 下的 distinct `record_key`。
- 证据不足集合 = 任一字段行 `verdict='insufficient'` 的记录；整条记录排除出 B。
- B（分母）= 记录集合 − 证据不足集合。
- A（分子）= B 中所有字段行均为 `pass` 的记录。
- `X = A / B`；B=0 时 `X=null`，页面显示“不可计算”，不得填 0。
- `abnormal_records` / `key_missing_records` / `insufficient_records` 均按记录去重。
- `key_downgrade=true` 当且仅当 B 中存在 `key_missing` 记录；报告等级上限由评价引擎消费。
  （2026-12-16 实现：聚合阶段读取记录级结果，key_downgrade 时等级上限为 C；记录级结果在聚合时缺失则沿用算子分，补录后需重评。）
- 证据不足不计 B、不计 0 分；关键字段缺失计入 B，但不直接改总分。

## 3. API

### 3.1 写入记录级结果

`POST /api/v1/eval/tasks/{task_id}/records`（`mateval:evaluate`，幂等键）

```json
{
  "indicator_id": "REL-02",
  "indicator_version": "1.1.0",
  "source": "pipeline",
  "records": [
    {
      "record_key": "r-000812",
      "field_path": "composition.Ni.unit",
      "observed": {"value": null},
      "expected": {"unit": "%"},
      "score": null,
      "verdict": "key_missing",
      "rule_id": "RULE-STL-UNIT-07",
      "rule_version": "2026-11",
      "evidence_uri": "oss://...",
      "evidence_fingerprint": "sha256:..."
    }
  ]
}
```

- 服务端覆盖写入 `include_in_denominator`、`key_downgrade`、`computed_at`，客户端不得传。
- 同一 `(task, indicator, record_key, field_path)` 已存在时返回 409；整批不写入。
- 写 `mev_audit_log`，不修改已有指标结果/报告。

### 3.2 列表与 A/B 汇总

`GET /api/v1/eval/tasks/{task_id}/records?indicator_id=REL-02&exception_type=abnormal&record_key=&rule_id=&page=1&page_size=50`

- `indicator_id` 必填；`exception_type` 可选，默认只返回非 pass 记录。
- `data`：`task_id/dataset_id/indicator_id/indicator_version`、`counts {total_records, denominator_records, numerator_records, pass_rate, abnormal_records, key_missing_records, insufficient_records}`、`key_downgrade`、`items/page/page_size/total`。
- 行字段：`record_result_id, record_key, field_path, exception_type, verdict, rule_id, rule_version, score, observed, expected, include_in_denominator, key_downgrade, evidence_uri, evidence_fingerprint, computed_at`。

### 3.3 单记录详情

`GET /api/v1/eval/tasks/{task_id}/records/{record_key}?indicator_id=REL-02`

- 返回该记录全部字段行 + `record_pass`（是否计入 A）+ `excluded_from_denominator`。

## 4. 页面落点

- 路由：`/eval/tasks/:id/records?indicator_id=...`（从 P-31b 任务详情/报告详情进入）。
- 页面：A/B 口径条、异常/关键字段缺失/证据不足统计、指标选择、三态/记录键/规则筛选、异常明细表、CSV 导出、N/A 原因弹窗、单记录详情。
- 未写入记录级结果的任务显示空态，不伪造 A/B；P-17 不修改报告分数。

## 5. 迁移与兼容

- `0011_record_results.py`：新增表 + 索引 + PG 不可变触发器；不修改既有表。
- SQLite 测试用普通表 + 应用层唯一；PG 部署用触发器保证只追加。
- 历史任务无记录级数据时，API 返回空集/`B=0`，页面显示“本任务未登记记录级结果”。
