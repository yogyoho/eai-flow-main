# MatEval 抽样执行与 DOC 维度落地

- 日期：2026-12-17
- 迁移：`0023_sampling_run.py`、`0024_operator_doc_dimension.py`。

## 1. 抽样方案执行（P-20）

流水线 `collect` 自动执行（2026-12-17 接入，见 `2026-12-17-mateval-pipeline-sampling-hook.md`）；
也可显式调用接口重放。

新增 `mev_sampling_run`：

`run_id / plan_id / plan_version / dataset_id / task_id / snapshot_id / sample_size /
selected_keys / strata_summary / key_item_results / status / created_by / created_at`。

接口：

- `POST /api/v1/meta/sampling-plans/{plan_id}/{version}/execute`
  - body：`{dataset_id, task_id?}`；
  - 仅 `published` 方案可执行；
  - 读取该数据集最新数据快照；
  - 按 `strata_dimensions` 分层、按方案 `sample_size` 比例分配，使用确定性随机种子；
  - 对 `key_items` 做字段存在性核查，返回 `checked / passed / passed_rate`；
  - 写审计与 `mev_sampling_run`。
- `GET /api/v1/meta/sampling-plans/runs?dataset_id=&task_id=`

已验证：3 条快照记录、2 条 `composition.unit` 存在、1 条缺失，返回 `passed_rate=0.6667`，并保留抽样分层与 selected_keys。

## 2. DOC 维度（P-18）

新增算子：

- `doc-basic-info@1.0.0`：读最新数据快照 `metadata.document_parse.basic` 的 6 项：
  `title / material_system / process / test_standard / version / owner`。
- `doc-content-coverage@1.0.0`：读 `metadata.document_parse.content` 的 4 项：
  `composition / process / performance / conclusion`。

口径：

- 未提供 `document_parse` 时返回 N/A（`missing_document_parse`），不伪造 0 分；
- 有解析产物时按齐备项比例计分；
- DOC 卡已从草稿推进为 published，纳入指标字典 `2026.12.2`（24 张）；
- DOC 仍不参与总分加权，只作为报告级门槛：`doc_score < 0.60` 报告受限；NULL 表示不可判定。

验证：部署库写入 `document_parse` 快照后，DOC-01=1.0、DOC-02=0.75；指标字典 2026.12.2 含 24 张卡。

## 3. 验证

- 后端：`320 passed`，ruff check/format 通过；
- 前端：`pnpm typecheck`、`pnpm build` 通过；
- Docker 迁移 `0023 -> 0024` 已执行；bootstrap 已补齐 DOC 算子、发布 DOC 卡并生成字典 2026.12.2；
- 部署接口实测：抽样执行 201、DOC 算子可计算。

## 4. 仍需继续

- DOC 解析产物需由 doc-engine/OCR 或外部流水线写入 `metadata.document_parse`。
- 指标卡目录仍是 24 张（TRU 4 / AIU 6 / DOC 2），与任务书 23 张（TRU 6 / AIU 3）尚未对齐，需产品确认。
- P-10 区域自动产出、P-14 执行器、P-13 调度、P-27 模型推理、P-29/P-30 仍待继续。
