# MatEval 抽样执行自动接入评价流水线

- 日期：2026-12-17
- 迁移：`0025_report_sampling.py`
- 关联：`2026-12-16-mateval-p20-sampling-plan-contract.md`、`2026-12-17-mateval-sampling-doc-dimension.md`

## 1. 接入点

评价任务创建时已锁定 `sampling_plan_id / sampling_plan_version`（仅 `published` 方案；
新增校验：方案若绑定了 `dataset_id`，必须与任务数据集一致，否则 422）。

流水线 `collect` 阶段读取任务绑定：

- 调 `sampling.service.execute_for_task(session, task_id)`；
- 任务绑定方案 → 用最新数据快照按方案分层抽取、核查 `key_items`；
- 同一任务已有 `mev_sampling_run` → 直接复用，不重复抽样；
- 未绑定方案的历史/普通任务 → `collect.sampling = null`，行为不变；
- 方案已弃用、缺少数据快照等 → `collect` 失败并把任务置 `failed`，错误码透传
  （如 `MEV-EVL-42261` 未发布/已弃用、`MEV-EVL-42263` 无快照），不静默跳过。

## 2. 报告字段

`mev_eval_report` 新增（历史报告 NULL）：

- `sampling_plan_id`
- `sampling_plan_version`
- `sampling_run_id`
- `sample_size`
- `sampling_coverage`：`{snapshot_id, strata_summary, key_item_results}`

证据包 `bundle` 同步写入 `sampling`；报告 DTO 原样透出这 5 个字段。
前端报告详情右侧新增「抽样覆盖」卡（方案@版本、样本量、各层 selected/population、
关键项 passed/checked 与通过率）。

## 3. 验证

- 新增用例（`tests/test_sampling_plans.py`）：
  - `collect` 自动执行绑定方案，重复 `collect` 复用同一 `run_id`；
  - 报告写入方案、样本量、覆盖层与关键项结果；
  - 已弃用方案使 `collect` 抛出 `MEV-EVL-42261`。
- 后端：`322 passed`；ruff check / format 通过；
- 前端：`pnpm typecheck`、`pnpm build` 通过；
- Docker：迁移 `0024 -> 0025` 已执行，backend/worker/frontend 已重建重启；
- 部署实测：新建数据集+快照+已发布方案并创建绑定任务，任务经 `collect` 自动生成
  1 条 `mev_sampling_run`（`sample_size=3`、`selected_keys=[r1,r2,r3]`、关键项 2/3）；
  报告详情返回 `sampling_plan_id/version`、`sampling_run_id`、`sample_size=3` 与
  `sampling_coverage`（A 2/2、B 1/1，单位 2/3 = 66.67%）。任务进入 `waiting_review`
  属预期复核流程。

## 4. 边界

- 抽样方案关键项结果作为抽样/覆盖证据记录在运行与报告中，不自动写成
  `mev_record_result`（关键项未绑定指标与版本，不能伪造指标归属）。
- 指标卡目录对齐、DOC 解析产物生产端、P-10/P-13/P-14/P-27/P-29/P-30 仍待继续。
