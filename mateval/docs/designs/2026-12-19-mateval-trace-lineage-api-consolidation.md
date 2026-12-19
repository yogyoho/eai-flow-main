# MatEval 溯源认证 API 面收敛设计（trace / lineage 双模块边界约定）

> 日期：2026-12-19 · 状态：已实施 · 影响：后端 OpenAPI 标注 + 前端版本登记入口统一
> 背景：溯源认证审查发现 `/api/v1/trace` 与 `/api/v1/lineage` 双模块并存，
> proofs 出现在两个前缀下，初判为冗余；深入对比后结论修正如下。

## 1 结论：不是实现冗余，是命名冲突 + 双入口

### 1.1 两类 proof 是不同的表、不同的机制

| | 证据包（trace） | 血缘存证包（lineage） |
| --- | --- | --- |
| 表 | `mev_proof_bundle` + `mev_proof_chain` + `mev_proof_anchor` | `mev_lineage_proof` |
| 机制 | 目标级哈希链（seq/event_type/…/prev_hash）+ 锚定批次 + 时间戳 + 对象存储整包下载 | 数据集版本级 Merkle 树（字段级备份，叶子为指纹） |
| 验证 | `POST /trace/proofs/verify`（链完整 + 锚定覆盖 + Merkle 复算 + 验签） | `POST /lineage/proofs/{id}/verify`（Merkle 路径 + 签名凭证） |
| 消费方 | 证据链页主列表、报告审计、评价结果五元组 | 证据链页侧栏面板、自助验签（本地 crypto.subtle 比对）、AIU |
| 前端 query | `queries/trace.ts`（useProofs/useProof/useVerifyProof） | `queries/lineage.ts`（useLineageProofs/useLineageProof/…） |

**处理**：两者都保留。收敛动作是命名澄清——
前端证据链页面板改名「血缘存证包（字段级 Merkle 备份）」并注明与证据包的区别；
OpenAPI tag 已区分（trace=「溯源」，lineage=「溯源存证」）。

### 1.2 版本登记双入口：单实现、双契约

| | `POST /trace/datasets/{id}/versions` | `POST /lineage/datasets/{id}/versions` |
| --- | --- | --- |
| 定位 | **legacy 兼容入口**（change_note 风格，change_type 可空） | **推荐新契约**（change_type/change_summary 必填） |
| 节点范围检查 | 无（直取 dataset） | 有（`_scoped_dataset`） |
| 实现 | `trace.service.create_dataset_version` | 薄包装：摘要/type 校验后委托同一实现 |
| 测试 | `test_legacy_dataset_version_endpoint_accepts_change_note` | `test_lineage_version_tree_and_validation`（含 422 三例） |

## 2 已实施改动（2026-12-19）

1. **OpenAPI 标注**：trace 版本登记 route 加 summary「legacy：change_note 风格兼容入口」；
   lineage 版本登记 route 加 summary「推荐：新契约」。Swagger 上双入口定位一目了然。
2. **前端统一走新契约**：`queries/datasets.ts useRegisterDatasetVersion` 改调
   `/lineage/datasets/{id}/versions`，body 带 change_type/change_summary；
   数据集详情页 VersionDialog 补变更类型下拉（追加/更正/重处理/撤回）+ 摘要必填 ≥10 字，
   与版本谱系页登记对话框字段一致。
3. **面板标题澄清**：证据链页侧栏「结构化数据存证」→「血缘存证包（字段级 Merkle 备份）」。

## 3 边界约定（长期有效）

- 新写路径一律走 `/lineage` 新契约；`/trace` legacy 入口为外部旧调用方保留，
  **不删除**（课题 3 平台推送可能依赖），但在文档与 OpenAPI 中标注定位。
- 两类 proof 的表与 API **不合并**；新增存证能力先判断归属：
  面向"评价审计证据"进 trace（bundle/chain/anchor），面向"字段级备份与自助验证"进 lineage。
- lineage 模块的 proofs 读写与本文件的边界约定冲突时，以本文件为准并回改代码。

## 4 遗留观察项（不阻塞）

- `queries/trace.ts` 与 `queries/lineage.ts` 双 query 家族仍并存：按上述边界
  属于合理分工（不同 API 面），但 hook 命名应带语义（useLineageProof* vs useProof*），
  已符合，后续新 hook 沿用该前缀约定即可。
- 存量数据中 `change_type IS NULL` 的版本行（legacy 入口产物）保持原样
  （append-only 不改历史）；版本谱系页 CSV 导出空值如实显示。
