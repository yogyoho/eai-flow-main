# 06 抽样与六要素

## 六要素（P-01）

新注册数据集强制登记：来源主体、样品/计算对象、仪器与软件、生成条件、原始记录、
处理版本。缺一即 422；记录级 `key_missing` 会把报告等级上限压到 C（key_downgrade）。

## 抽样方案（P-20）

抽样方案版本化（draft → in_review → published → deprecated），只有 **published**
可被评价任务引用。方案字段：分层维度、分层样本量、关键项（key_items，带规则与权重）、
置信度（0.90/0.95/0.99）与边际误差；样本量按分层公式计算（`sampling.service.compute_sampling`）。

## 任务绑定与自动执行

任务创建可绑定 `sampling_plan_id/version`（锁定版本）；流水线 **collect 阶段自动执行**：

- 从**最新数据快照**按分层选样并核查 key_items；
- 同一任务重复采集复用已有 `mev_sampling_run`；
- 结果写入报告 `sampling_plan_id / sampling_plan_version / sampling_run_id /
  sample_size / sampling_coverage`（分层汇总 + 关键项结果）；
- 方案弃用 / 缺快照会让 collect 失败（错误码透传），**不静默跳过**；
- 关键项不写成 `mev_record_result`（无指标归属）。

## 记录级结果（P-17）

`POST /api/v1/eval/tasks/{id}/records` 上报记录级判定（`mev_record_result`，append-only）。
聚合口径：按 `record_key` 去重；`insufficient` 剔除分母；任一关键项
`key_missing` → 该指标 `key_downgrade=true` → 报告等级上限 C。记录级结果必须在聚合前
写入才被报告消费；任务完成后补录需重评/新任务。
