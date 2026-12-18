# MatEval P0 闭环：六要素、记录级等级上限、鉴定划分门禁、价值对照实验

- 日期：2026-12-16
- 范围：按《课题1 系统设计说明（任务一、任务二）》补齐 P0 缺口的第一批。
- 迁移：`mateval/backend/alembic/versions/0022_six_elements_quality_value.py`。

## 1. 数据集六要素

`mev_dataset` 新增：

`source_subject / sample_object / instrument_software / generation_conditions / raw_record_ref / processing_version`。

- 新注册默认强制六要素；`MATEVAL_REQUIRE_SIX_ELEMENTS=0` 仅用于历史/测试兼容。
- 前端 P-01 注册向导增加“六要素”步骤，任一为空不能下一步/提交。
- 数据集 DTO 返回 `six_elements_complete`，供列表/详情提示。
- 历史数据集保持 NULL，不伪造回填。

## 2. 记录级结果进入报告聚合

- `aggregate.ScoredItem` 增加 `key_downgrade`；`evaluate_report` 输出 `key_downgrade`。
- `pipeline._aggregate` 读取 `mev_record_result`：
  - 记录集合按 `record_key` 去重；
  - `insufficient` 记录排除出分母 B；
  - A = B 中所有字段行均为 `pass` 的记录；
  - `key_missing` 存在时设置 `key_downgrade=true`。
- 有记录级结果的指标用 `A/B` 覆盖原指标分；无记录时保持原算子分。
- 等级上限：`key_downgrade=true` 时最高为 C（合格）；报告新增 `key_downgrade` 字段，详情页显示“关键项缺失 · 等级上限 C”。
- 证据不足 B=0 时该指标判不可评，不按 0 分处理。

## 3. 鉴定任务使用已冻结划分

- `mev_gen_assay` 新增 `split_id`。
- `POST /api/v1/gen/assays` 可绑定 `split_id`；服务端校验：
  - 划分存在；
  - `status=frozen`；
  - `check_result.violation_count=0`。
- 未冻结或存在跨集违规时拒绝启动鉴定。
- P-09 发起鉴定对话框提供“已冻结划分（推荐）”选择；保留历史不绑定兼容。

## 4. 价值评估绑定对照实验

- `mev_value_assessment` 新增 `benchmark_id`、`value_basis`（expected/verified）。
- `POST /api/v1/value/assessments` 接受可选 `benchmark_id`：
  - 对照实验必须属于同一数据集且 `status=completed`；
  - 必须存在贡献记录；
  - 有任一 `verified=true` 贡献时 `value_basis=verified`，否则 `expected`；
  - 无对照实验保持 `expected`，页面显示“预期价值”。
- 价值画像详情显示“预期价值/已验证价值”徽标；返回 `benchmark_contributions` 供页面核对。

## 5. 指标卡字段

`mev_indicator_card` 新增 `is_key / evaluation_level / sampling_mode / applicability`，为后续关键项配置、记录级/数据集级和全量/抽样口径提供字段；当前报告等级上限由记录级 `key_missing` 驱动。

## 6. 验证

```bash
cd mateval/backend && uv run pytest tests -q
cd mateval/frontend && pnpm typecheck && pnpm build
```

结果：后端 `319 passed`；前端 typecheck/build 通过；Docker 迁移 `0022` 已执行，后端/前端已重启。

## 7. 仍待继续

- 抽样执行已自动接入评价流水线 `collect`（已发布方案 + 最新快照抽样，报告写入方案/样本量/覆盖层），详见 `2026-12-17-mateval-pipeline-sampling-hook.md`。
- DOC 算子已接入；`metadata.document_parse` 需由 doc-engine/OCR 或外部流水线写入。
- 指标卡目录仍是 24 张（TRU 4 / AIU 6 / DOC 2），与任务书 23 张（TRU 6 / AIU 3）尚未对齐，需产品确认。
- 检测器自动产出区域坐标（P-10 当前支持接收/展示，不自动生成）。
- P-14 鲁棒性测试执行器、P-13 训练调度、P-27 模型推理与低置信复核。
- P-29 租户/节点维度、`review_kappa`、P-30 隔离执行、角色授权。
- `key_downgrade` 的上限值目前定为 C；如需改为 B/其他，需产品确认。
