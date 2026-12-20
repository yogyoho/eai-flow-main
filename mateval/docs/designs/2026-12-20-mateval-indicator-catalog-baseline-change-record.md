# IND-V0.1 / RTM-V0.1 基线变更记录：指标卡目录收敛（2026.12.3 → 2026.12.5）

- 日期：2026-12-20
- 状态：已生效（口径记录；《指标体系重构方案》《RTM 台账》两份 docx 不改写正文，
  以本记录为增量基线；RTM 台账末尾已追加对应变更记录段）
- 上游文档：`mateval/design/课题1_指标体系重构方案.docx`（IND-V0.1）、
  `mateval/design/课题1_需求追溯矩阵RTM台账.docx`（RTM-V0.1）
- 决策依据：2026-12-17 两版目录对照 → 2026-12-18 收敛落地 →
  `mateval/AGENTS.md` 指标目录决策；变更单按 RTM §八"联动改动须走变更单"纪律补录。

## 1. 为什么需要本记录

IND-V0.1 与 RTM-V0.1 编制（2026-12-15）之后，指标目录经历了一次有据收敛
（对照与决策见 [2026-12-17-mateval-indicator-card-catalog-compare.md](../../../docs-site/design/2026-12-17-mateval-indicator-card-catalog-compare.md)、
[2026-12-18-mateval-indicator-catalog-convergence.md](2026-12-18-mateval-indicator-catalog-convergence.md)），
但变更未回写两份上游 docx，导致三处口径分叉：

| 项 | IND-V0.1 原文 | 现行实现 |
| --- | --- | --- |
| DOC 指标卡 | DOC-01～04 四张 | DOC-01/02 两张（23 卡目录） |
| DOC 计量模型 | 维度权重 0.10，参与质量总分加权 | 报告级门槛（`doc_score < 0.60` 报告受限），不进总分 |
| 质量总分等级阈值 | A ≥ 0.85 / B ≥ 0.70 / C ≥ 0.55 | A ≥ 0.90 / B ≥ 0.75 / C ≥ 0.60 |

本记录把收敛后的口径登记为基线，供评审、验收与后续变更对照。

## 2. 修订一：指标卡目录以 23 张为准

任务口径为原型 P-18 的 23 张：**TRU 6 / GEN 3 / REL 6 / REP 3 / AIU 3 / DOC 2**。
字典演进（详见 [dict-versions.md](../../../docs-site/reference/dict-versions.md)）：

| 字典版本 | 卡数 | 要点 | 状态 |
| --- | --- | --- | --- |
| 2026.11.1 / 2026.12.1 / 2026.12.2 | 21/22/24 | 旧体系（AIU 6 张、24 卡版） | 只读（历史） |
| 2026.12.3 | 23 | 收敛到原型 P-18；冲突卡版本补丁位递增 | 只读（历史） |
| 2026.12.4 | 23 | TRU-01@1.2.0 连续 N/A 强制 0 分；GEN-02@1.1.0 申报占比 | 只读（历史） |
| **2026.12.5** | 23 | REP-01@1.0.2 环境声明-实际强校验 | **现行** |

旧字典与旧卡/旧算子只读保留，历史任务按 pin 复算；改指标一律发新
`card_version` 并升 `DICT_VERSION`（发布即冻结）。

## 3. 修订二：DOC 维度为报告级门槛，替代 IND-V0.1 §五加权口径

- DOC 不进 `dim_scores`、不参与总分与置信度加权（`engine/aggregate.py`，
  `docs-site/standards/q1-indicator-system.md` §7 同口径）；
- 任务恒加载 DOC 维度卡（`engine/pipeline.py`），结果写入 `mev_indicator_result`，
  聚合产出 `doc_score`；`doc_score < 0.60` → 报告 `limited`（只能 draft），
  `doc_score = NULL`（文档不可评）不触发门槛、进补齐计划；
- 卡片权重 0.50/0.50 仅在门槛维度内归一，不进总分；`audit_level = none`
  （门槛不是审计级别）；`na_rule = missing_document_parse`；
- DOC-02 算子定名 `doc-content-coverage`（原型稿 `doc-content-feature` 为笔误）；
- IND-V0.1 §五"DOC 权重缺省 0.10 参与质量总分"自本记录起废止。

## 4. 修订三：原 DOC-03 / DOC-04 检查归属

| 原卡（IND-V0.1 表 6） | 检查内容 | 现落点 |
| --- | --- | --- |
| DOC-03 建设过程可复述度 | 血缘链完整性 ×0.6 | TRU-01 血缘完整率、TRU-05 指纹连续性 |
| DOC-03（续） | 存证/过程留痕 | TRU-03 存证完整性、TRU-04 存证可验性 |
| DOC-03（续） | 算子版本可追溯率 ×0.4 | `mev_operator` 注册表 + 任务锁定算子版本（prepare 阶段入上下文包） |
| DOC-04 应用说明齐备度 | 适用任务/局限/引用要求 | `eval.report.applicability`（"grade A/B 建议非空"，实现未做发布硬校验）；文档基本项与内容特征由 DOC-01/02 解析覆盖承担 |

## 5. 修订四：质量总分等级阈值

现行 **A ≥ 0.90 / B ≥ 0.75 / C ≥ 0.60**（`engine/aggregate.py GRADE_THRESHOLDS`，
详细设计 §7.3 口径），门控命中或无可评分 → D；关键项缺失最高 C。
IND-V0.1 表 5 的 0.85/0.70/0.55 行自本记录起废止；若标准正式文本另定阈值，
走新字典/配置变更并更新本记录。

IND 表 5 中"N/A 占比 > 30% 时最高评 B"未实现（原 IND 待确认清单第 4 项，
需标准编制组确认）；现行以"覆盖率 < 0.60 报告受限"表达证据不足风险，
本记录不代为拍板。

## 6. 条款映射现状（说明文档四项与 M5）

条款台账 17 条（15 mapped + Q7/Q8 pending）按 23 卡口径落映射
（`evalconfig/seed_data.py CLAUSES`）；映射允许指向未建卡（版本空串），
`GET /api/v1/meta/clauses/coverage` 以 `unregistered_indicators` 如实披露：

| 条款 | 子指标（条款种子） | primary | 状态 |
| --- | --- | --- | --- |
| TC609-D1 | 基本信息 | DOC-01 | 已映射 |
| TC609-D2 | 内容特征 | DOC-02 | 已映射 |
| TC609-D3 | 格式规范 | DOC-04（未建卡） | **unregistered 披露，映射悬空** |
| TC609-D4 | 更新记录 | TRU-05 | 已映射 |
| TC609-M5 | 价值支撑 | VAL-01 / VAL-04 | unregistered 披露（按 IND-V0.1 §三规则 3，任务适配由价值侧对照实验产出，质量侧只引用，不建质量卡——有意设计） |

TC609-D3 处理原则：**在标准编制组确认前不擅自建卡**。备选路径（建
DOC 新卡 / 改指 REL-06 关键字段完整性 / 改指 TRU-05）待确认后走字典升版
或映射 `map` 接口调整。注意子指标命名分歧：IND-V0.1 称 D3/D4 为"建设过程/
应用说明"，条款种子按原型口径称"格式规范/更新记录"，待正式文本核对后统一。

## 7. 待确认清单（承 IND-V0.1 §九，本记录不拍板）

1. TC609-D3"格式规范"是否要求独立可算分卡；若建卡，其公式与权重。
2. 说明文档四项子指标命名（建设过程/应用说明 vs 格式规范/更新记录）以标准
   正式文本为准统一。
3. 质量总分等级阈值与"N/A 占比上限"是否按标准定稿修订。
4. RTM 台账 65 行状态列的整体刷新（`meta.requirement_trace` 导出机制落地后
   一次性推进，不在本记录范围）。

## 8. 验证途径

- 指标目录：`backend/tests/test_indicator_catalog.py`、`test_dict_release.py`
  （断言 23 卡与字典版本）；
- 条款台账：`backend/tests/test_clause_registry.py::test_stats_and_coverage`
  （固化 `DOC-04`/`VAL-01` 的 unregistered 披露）；
- 运行态：起服务后 `GET /api/v1/meta/clauses/coverage`；
- 文档门槛：`docs-site/standards/q1-indicator-system.md` §7 与
  `engine/aggregate.py` 聚合实现一致。

## 9. 修订五：接口命名对照（实现与 PATCH-V0.1 §七 / RTM）

功能等价、路径命名存在差异的端点如实登记；实现以 OpenAPI 为准，
设计 docx 不改写正文。命名差异源于实现收敛时的资源建模选择（动作端点改
资源端点、版本入路径），行为契约（幂等、审计、错误码语义）不变：

| 设计路径（PATCH-V0.1 §七 / RTM） | 实现路径 | 差异说明 |
| --- | --- | --- |
| POST /v1/value/benchmark-runs | POST /v1/value/benchmarks（＋ `/{id}/check`、`/{id}/start`、`/{id}/complete`） | benchmark-runs → benchmarks 资源名 |
| GET /v1/value/benchmark-runs/{run_id}/compare | GET /v1/value/benchmarks/{id}（明细含 contributions）＋ GET /v1/value/peer-comparison | 对比数据随明细返回 |
| POST /v1/value/contributions；GET /v1/value/assessments/{id}/contributions | 贡献由 POST /v1/value/benchmarks/{id}/complete 落库；读取走 GET /v1/ops/contributions（＋summary/export/recompute） | 写入并入实验完成接口，读取在 ops 面 |
| POST /v1/value/assessments/{id}:rerun | POST /v1/value/rerun（body 带 assess_id）＋ GET /v1/value/rerun/summary | 动作端点改资源端点 |
| POST /v1/ml/models；POST /v1/ml/models/{id}:evaluate | POST /v1/models；POST /v1/models/{model_id}/{version}/evaluate | ml 前缀 → models，版本入路径 |
| GET /v1/ops/review-queue | GET /v1/ops/review-tasks（＋bulk-claim/{id}/decision/context/assign） | review-queue → review-tasks |
| POST /v1/meta/plugins/{id}:submit-review | POST /v1/meta/plugins/{plugin_id}/{version}/submit ＋ `/{plugin_id}/{version}/review` | 送审与审核拆两端点，版本入路径 |
| /v1/meta/clauses；/v1/meta/sampling-plans | 同名实现（clause、sampling routers） | 一致 |

## 10. 相关文件

- 本记录：`mateval/docs/designs/2026-12-20-mateval-indicator-catalog-baseline-change-record.md`
  （快照副本同步于 `mateval/docs-site/design/`）
- 收敛决策：`mateval/docs/designs/2026-12-18-mateval-indicator-catalog-convergence.md`
- RTM 台账：`mateval/design/课题1_需求追溯矩阵RTM台账.docx`（R21-05 落点已按
  本记录修订，末尾追加变更记录段）
- 实现：`backend/app/modules/evalconfig/seed_data.py`、`engine/aggregate.py`、
  `engine/pipeline.py`、`bootstrap.py`
