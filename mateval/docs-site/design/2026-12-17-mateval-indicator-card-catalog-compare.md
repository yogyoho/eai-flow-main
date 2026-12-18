# MatEval 指标卡目录两版对照与对齐建议

- 日期：2026-12-17
- 对照对象：
  - **版本 A（原型 / 设计稿，23 张）**：`docs/designs/mateval-hifi-v0.2/p-18-indicator-cards.html`、`docs/designs/2026-12-16-mateval-remaining-pages-design.md` §8。
  - **版本 B（后端当前种子，24 张）**：`mateval/backend/app/modules/evalconfig/seed_data.py`（字典 `2026.12.2`）。
- 核查范围：指标 ID、名称、维度、算子绑定与版本、维度内权重、审计级别、数量。
- 结论：两版不仅数量差 1 张，**TRU、GEN、REL、REP、AIU 的指标集合、命名、算子、权重和审计级别均存在差异**，仅 DOC 数量一致但算子名不同。

---

## 1. 汇总对比

| 维度 | 版本 A（原型 P-18，23 张） | 版本 B（后端 `2026.12.2`，24 张） | 差异结论 |
| --- | ---: | ---: | --- |
| TRU | 6 | 4 | 后端合并存证两卡、缺来源主体资质，权重不同 |
| GEN | 3 | 3 | 3 张中 2 张语义/名称不同 |
| REL | 6 | 6 | 第 6 张不同（关键字段完整性 vs 模板校验通过率），权重不同 |
| REP | 3 | 3 | 缺复现环境一致性、多复现偏差，权重不同 |
| AIU | 3 | 6 | 后端为另一套 6 张体系，仅“标注质量”重合 |
| DOC | 2 | 2 | 数量一致，名称与部分算子名不同 |
| **合计** | **23** | **24** | 需产品确认唯一口径 |

- 版本 A 内部各维度权重和均为 `1.00`（DOC 为门槛，不参与加权）。
- 版本 B 内部各维度权重和也均为 `1.00`（DOC 卡登记 `0.5/0.5`，但报告聚合不参与总分加权，仅作报告级门槛）。
- 审计级别：版本 A 为 `强制 / 抽样 / 无 / 门槛`；版本 B 仅 `TRU-01、REL-01、AIU-05` 为 `sampled`，其余全部 `none`。

---

## 2. 版本 A：原型 P-18 指标卡（23 张）

### 2.1 TRU（6 张）

| 指标 ID | 名称 | 二类 | 指标版本 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | --- | ---: | --- |
| TRU-01 | 血缘完整率 | 血缘与事件 | 1.1.0 | `tru-lineage-completeness@1.4.0` | 0.25 | 抽样 |
| TRU-02 | 来源凭证有效率 | 凭证 | 1.0.0 | `tru-credential-coverage@1.2.1` | 0.20 | 强制 |
| TRU-03 | 存证完整性 | 存证 | 1.2.0 | `tru-proof-completeness@1.2.0` | 0.20 | 强制 |
| TRU-04 | 存证可验性 | 存证 | 1.1.0 | `tru-proof-verifiability@1.1.0` | 0.15 | 抽样 |
| TRU-05 | 指纹连续性 | 指纹 | 1.0.0 | `tru-fingerprint-continuity@1.2.0` | 0.10 | 抽样 |
| TRU-06 | 来源主体资质 | 资质 | 1.0.0 | `tru-org-qualification@1.0.2` | 0.10 | 抽样 |

### 2.2 GEN（3 张）

| 指标 ID | 名称 | 二类 | 指标版本 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | --- | ---: | --- |
| GEN-01 | 生成声明完备率 | 声明 | 1.1.0 | `gen-declaration-completeness@1.1.0` | 0.40 | 强制 |
| GEN-02 | 合成占比透明度 | 透明度 | 1.0.0 | `gen-synthesis-transparency@1.0.2` | 0.35 | 抽样 |
| GEN-03 | 生成声明一致性 | 一致性 | 1.0.0 | `gen-declaration-consistency@1.0.0` | 0.25 | 强制 |

### 2.3 REL（6 张）

| 指标 ID | 名称 | 二类 | 指标版本 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | --- | ---: | --- |
| REL-01 | 约束规则违反率 | 规则 | 1.1.0 | `rel-rule-violation@2.0.3` | 0.25 | 抽样 |
| REL-02 | 参考值偏差 | 参考值 | 1.0.0 | `rel-reference-deviation@2.1.0` | 0.20 | 强制 |
| REL-03 | 重复测量一致性 | 统计 | 1.0.0 | `rel-consistency@1.1.4` | 0.15 | 无 |
| REL-04 | 离群率 | 统计 | 1.0.0 | `rel-outlier@1.0.3` | 0.15 | 抽样 |
| REL-05 | 单位与术语规范性 | 单位与术语 · 条款 TC609-Q7 | 1.0.0 | `rel-unit-terminology@1.0.2` | 0.15 | 抽样 |
| REL-06 | 关键字段完整性 | 完整性 · 条款 TC609-Q3 | 1.0.0 | `rel-key-field-completeness@1.2.0` | 0.10 | 强制 |

### 2.4 REP（3 张）

| 指标 ID | 名称 | 二类 | 指标版本 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | --- | ---: | --- |
| REP-01 | 复现环境一致性 | 环境 | 1.0.0 | `repro-environment@1.5.0` | 0.40 | 抽样 |
| REP-02 | 复现要素完备率 | 要素 | 1.1.0 | `repro-element-coverage@1.3.0` | 0.35 | 强制 |
| REP-03 | 复现成功率 | 执行 | 1.1.0 | `repro-success-rate@1.6.0` | 0.25 | 抽样 |

### 2.5 AIU（3 张）

| 指标 ID | 名称 | 二类 | 指标版本 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | --- | ---: | --- |
| AIU-01 | AI 生成检测 | 鉴定 | 1.2.0 | `aiu-gen-detection@2.2.0` | 0.50 | 强制 |
| AIU-02 | 标注质量 | 标注 | 1.1.0 | `aiu-annotation-quality@0.9.4` | 0.30 | 抽样 |
| AIU-03 | 三类证据一致性 | 一致性 · 条款 TC609-Q4 | 1.0.0 | `aiu-evidence-consistency@1.1.0` | 0.20 | 强制 |

### 2.6 DOC（2 张，报告级门槛，不参与加权）

| 指标 ID | 名称 | 二类 | 指标版本 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | --- | ---: | --- |
| DOC-01 | 基本信息项齐备 | 报告级门槛 · 低于 0.60 判受限 · 条款 TC609-D1 | 1.0.0 | `doc-basic-info@1.0.0` | — | 门槛 |
| DOC-02 | 内容特征文档 | 报告级门槛 · 低于 0.60 判受限 · 条款 TC609-D2 | 1.0.0 | `doc-content-feature@1.0.0` | — | 门槛 |

---

## 3. 版本 B：后端当前种子指标卡（24 张）

### 3.1 TRU（4 张）

| 指标 ID | 名称 | 二类 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | ---: | --- |
| TRU-01 | 血缘完整率 | 溯源链 | `tru-lineage-completeness@1.4.0` | 0.30 | sampled |
| TRU-02 | 来源凭证有效性 | 来源凭证 | `tru-credential-validity@1.2.0` | 0.25 | none |
| TRU-03 | 存证覆盖与可验签性 | 存证 | `tru-proof-coverage@1.1.0` | 0.25 | none |
| TRU-04 | 指纹连续性 | 指纹 | `tru-fingerprint-continuity@1.0.3` | 0.20 | none |

### 3.2 GEN（3 张）

| 指标 ID | 名称 | 二类 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | ---: | --- |
| GEN-01 | 标识合规性 | 标识核验 | `gen-label-compliance@1.0.0` | 0.40 | none |
| GEN-02 | 合成占比透明度 | 占比 | `gen-ratio-transparency@1.1.0` | 0.35 | none |
| GEN-03 | 用途受控声明完备度 | 用途受控 | `gen-usage-compliance@1.0.0` | 0.25 | none |

### 3.3 REL（6 张）

| 指标 ID | 名称 | 二类 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | ---: | --- |
| REL-01 | 约束规则违反率 | 领域规则 | `rel-constraint-violation@2.0.1` | 0.20 | sampled |
| REL-02 | 参考值偏差 | 参考值 | `rel-reference-deviation@2.1.0` | 0.20 | none |
| REL-03 | 重复测量一致性 | 一致性 | `rel-replicate-consistency@1.3.0` | 0.15 | none |
| REL-04 | 离群率 | 离群 | `rel-outlier-rate@1.2.0` | 0.15 | none |
| REL-05 | 单位与术语规范性 | 规范 | `rel-unit-norm@1.1.0` | 0.15 | none |
| REL-06 | 模板校验通过率 | 模板 | `rel-template-conformance@1.0.0` | 0.15 | none |

### 3.4 REP（3 张）

| 指标 ID | 名称 | 二类 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | ---: | --- |
| REP-01 | 复现要素完备率 | 快照 | `repro-completeness@1.5.0` | 0.40 | none |
| REP-02 | 复现成功率 | 复现 | `repro-success-rate@1.4.0` | 0.30 | none |
| REP-03 | 复现偏差 | 复现 | `repro-deviation@1.6.2` | 0.30 | none |

### 3.5 AIU（6 张）

| 指标 ID | 名称 | 二类 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | ---: | --- |
| AIU-01 | 模板符合度 | 模板 | `aiu-template-conformance@1.1.0` | 0.15 | none |
| AIU-02 | 结构化率 | 结构化 | `aiu-structure-rate@1.0.2` | 0.15 | none |
| AIU-03 | 标注质量 | 标注 | `aiu-annotation-quality@0.9.4` | 0.20 | none |
| AIU-04 | 可训练性 | 训练 | `aiu-trainability@1.1.0` | 0.15 | none |
| AIU-05 | 泄漏与污染风险 | 污染 | `aiu-contamination@2.0.0` | 0.20 | sampled |
| AIU-06 | 模态对齐度 | 模态 | `aiu-modality-alignment@1.2.0` | 0.15 | none |

### 3.6 DOC（2 张，报告级门槛，不参与总分加权）

| 指标 ID | 名称 | 二类 | 算子@版本 | 维度内权重 | 审计级别 |
| --- | --- | --- | --- | ---: | --- |
| DOC-01 | 文档基本信息完备度 | 基本信息 | `doc-basic-info@1.0.0` | 0.50 | none |
| DOC-02 | 文档内容特征完整性 | 内容特征 | `doc-content-coverage@1.0.0` | 0.50 | none |

---

## 4. 逐卡差异分析

### 4.1 TRU：4 张 vs 6 张

| 版本 A | 版本 B 对应 | 差异 |
| --- | --- | --- |
| TRU-01 血缘完整率（0.25 抽样） | TRU-01 血缘完整率（0.30 sampled） | 名称一致，权重/审计不同 |
| TRU-02 来源凭证有效率（0.20 强制） | TRU-02 来源凭证有效性（0.25 none） | 名称近似，权重/审计不同，算子不同 |
| TRU-03 存证完整性（0.20 强制） | TRU-03 存证覆盖与可验签性（0.25 none） | 后端将“完整性 + 可验性”合并为一张 |
| TRU-04 存证可验性（0.15 抽样） | 合并进 TRU-03 | 缺独立“存证可验性”卡 |
| TRU-05 指纹连续性（0.10 抽样） | TRU-04 指纹连续性（0.20 none） | 编号后移一位，权重/审计不同 |
| TRU-06 来源主体资质（0.10 抽样） | 无 | 后端缺少该卡及算子 |

### 4.2 GEN：数量同为 3，但内容不一致

| 版本 A | 版本 B 对应 | 差异 |
| --- | --- | --- |
| GEN-01 生成声明完备率 | GEN-01 标识合规性 | 语义不同（完整性声明 vs 显式/隐式标识合规） |
| GEN-02 合成占比透明度 | GEN-02 合成占比透明度 | 名称一致，权重一致，算子不同 |
| GEN-03 生成声明一致性 | GEN-03 用途受控声明完备度 | 语义不同（前后声明一致 vs 用途/存储要求声明） |

### 4.3 REL：6 张，仅第 6 张不同

| 差异项 | 版本 A | 版本 B |
| --- | --- | --- |
| REL-06 | 关键字段完整性（条款 TC609-Q3，0.10 强制） | 模板校验通过率（0.15 none） |
| 权重 | 0.25/0.20/0.15/0.15/0.15/0.10 | 0.20/0.20/0.15/0.15/0.15/0.15 |
| 审计 | 强制/抽样/无 | 仅 REL-01 为 sampled，其余 none |

### 4.4 REP：3 张，但指标集合不同

| 版本 A | 版本 B 对应 | 差异 |
| --- | --- | --- |
| REP-01 复现环境一致性（0.40 抽样） | 无 | 后端缺少环境一致性卡及算子 |
| REP-02 复现要素完备率（0.35 强制） | REP-01 复现要素完备率（0.40 none） | 编号前移，权重/审计不同 |
| REP-03 复现成功率（0.25 抽样） | REP-02 复现成功率（0.30 none） | 编号前移，权重/审计不同 |
| 无 | REP-03 复现偏差（0.30 none） | 后端独有 |

### 4.5 AIU：3 张 vs 6 张，差异最大

- 重合项：`标注质量`（版本 A 为 AIU-02、权重 0.30、抽样；版本 B 为 AIU-03、权重 0.20、none）。
- 版本 A 独有：
  - AIU-01 `AI 生成检测`（0.50，强制）
  - AIU-03 `三类证据一致性`（0.20，强制，条款 TC609-Q4）
- 版本 B 独有：
  - AIU-01 模板符合度、AIU-02 结构化率、AIU-04 可训练性、AIU-05 泄漏与污染风险、AIU-06 模态对齐度。
- 结论：两套 AIU 分别面向“AI 合成内容鉴定”与“数据集训练可用性画像”，不是简单重命名关系。

### 4.6 DOC：2 张，语义基本一致

| 版本 A | 版本 B | 差异 |
| --- | --- | --- |
| DOC-01 基本信息项齐备 / `doc-basic-info@1.0.0` | DOC-01 文档基本信息完备度 / `doc-basic-info@1.0.0` | 仅名称措辞不同 |
| DOC-02 内容特征文档 / `doc-content-feature@1.0.0` | DOC-02 文档内容特征完整性 / `doc-content-coverage@1.0.0` | 名称与算子名不同，当前实现/测试/字典使用 `doc-content-coverage` |

---

## 5. 审计级别与 DDL 约束问题

- 版本 A 中大量卡为 `强制`（如 TRU-02/03、GEN-01/03、REL-02/06、REP-02、AIU-01/03）。
- 版本 B 注释说明：任务要求为 `standard`，但 `ck_card_audit` 约束只允许 `none / sampled / mandatory`，
  而历史 DDL 默认值又写 `standard`，两者自相矛盾，落地时全部退化为 `none`（仅 3 张为 `sampled`）。
- 这是当前指标卡“看起来已对齐任务、实际审计级别大面积缺失”的直接原因。

建议统一口径：

- 把版本 A 的 `强制 → mandatory`、`抽样 → sampled`、`无 → none`；
- `门槛` 不作为审计级别，DOC 卡置 `none`，另以报告级门槛字段表达；
- 修正 `ck_card_audit` 与默认值冲突（迁移或种子二选一），避免 `standard` 残留。

---

## 6. 影响面

1. **字典与历史报告**
   - 已发布字典 `2026.12.2` 固定 24 张；`2026.12.1` 固定 22 张。指标卡发布后不可原地改，必须发新字典版本（如 `2026.12.3`）。
   - 历史报告按锁定的字典版本复算，不能因目录调整而漂移；旧版本保留只读/弃用。
2. **权重配置**
   - 指标卡 `default_weight` 影响维度内权重；调整后需同步 `mev.weight.general` 及权重计算/复算口径。
3. **算子目录与实现**
   - 版本 A 中多个算子在后端不存在（如 `tru-credential-coverage`、`tru-org-qualification`、`gen-declaration-completeness`、`gen-declaration-consistency`、`rel-key-field-completeness`、`repro-environment`、`repro-element-coverage`、`aiu-gen-detection`、`aiu-evidence-consistency`、`doc-content-feature`）。
   - 版本 B 的 `aiu-template-conformance`、`aiu-structure-rate`、`aiu-trainability`、`aiu-contamination`、`aiu-modality-alignment`、`rel-template-conformance`、`repro-deviation` 在版本 A 目录中无对应卡。
4. **测试与种子**
   - `test_dict_release.py` 断言 24 张及 DOC-01/02；
   - `test_doc_dimension.py` 断言 DOC 卡已发布与算子绑定；
   - `test_clause_registry.py`、`test_aiu_structure.py` 等与具体指标 ID/条款相关；
   - `bootstrap.py` 处理 DOC 卡发布与字典版本生成。
   目录变更需同步这些断言、种子、字典版本与交付文档。

---

## 7. 建议

### 方案一（推荐）：以原型 P-18 的 23 张为任务口径，做一次“收敛 + 兼容”

理由：

- 原型 P-18 与《剩余页面设计》明确给出 23 张的任务口径（TRU 6 / GEN 3 / REL 6 / REP 3 / AIU 3 / DOC 2），是当前页面/契约的直接来源；
- 版本 A 的 TRU-06 来源主体资质、REL-06 关键字段完整性、AIU-01 AI 生成检测、AIU-03 三类证据一致性都是任务书可信度评价的关键语义，不宜缺失；
- 版本 B 的 6 张 AIU 中，与数据集“可训练性画像”相关的部分卡（模板、结构化、可训练、泄漏污染、模态对齐）可作为扩展观测，不进入五维主权重，或合并到对应主卡口径中。

具体动作：

1. **定版 23 张指标卡**：按版本 A 的 ID、名称、算子绑定、权重、审计级别（映射为 mandatory/sampled/none）落库；
2. **补齐缺失算子**：优先补 `tru-org-qualification`、`tru-proof-completeness`/`tru-proof-verifiability`（拆分现有合并卡）、`rel-key-field-completeness`（可复用 P-17 记录级 `key_missing` 结果）、`repro-environment`、`aiu-gen-detection`、`aiu-evidence-consistency` 等；
3. **命名对齐**：DOC-02 当前已实现 `doc-content-coverage`，是否改名为 `doc-content-feature` 需二选一并保持一致（建议保留已实现算子名，同步修正原型/契约，避免破坏现有字典与测试）；
4. **处理后端独有卡**：
   - `aiu-template-conformance`、`aiu-structure-rate`、`aiu-annotation-quality`、`aiu-trainability`、`aiu-contamination`、`aiu-modality-alignment`、`rel-template-conformance`、`repro-deviation` 等不直接删除代码与算子，先在旧字典保留为 deprecated/历史版本；新字典中按 23 张口径发布，后续如需扩展再新增字典版本；
5. **发新字典版本**（如 `2026.12.3`），不改 `2026.12.2`；历史报告保持锁定旧版本；
6. **同步权重配置与测试**，并更新 `seed_data.py`、`bootstrap.py`、交付文档。

### 方案二（备选）：以当前后端 24 张为准，回改原型与任务契约

适用条件：产品明确认为“需求梳理 §5.5 建议目录”才是最新口径，且任务书/原型是旧稿。

需要做的事：

- 把原型 P-18 的 23 张表改为 24 张（特别是 AIU 从 3 张扩为 6 张，TRU 从 6 缩为 4 张）；
- 说明任务书中 TRU-06 来源主体资质、AIU 生成检测/证据一致性如何被现有卡覆盖（否则存在口径缺口）；
- 更新《剩余页面设计》与所有引用 23 张的文档。

### 建议决策清单（给产品/任务负责人）

1. 指标卡以 **23 张原型** 还是 **24 张后端** 为准？若都不完全合适，请逐维度确认最终卡清单。
2. AIU 是否保留版本 A 的 3 张主卡？后端 6 张是否需要作为辅助观测保留（不参与五维加权）？
3. GEN-01/GEN-03 最终采用哪套语义/命名？TRU 是否拆分存证完整性/可验性并恢复来源主体资质？
4. REL-06 选“关键字段完整性”还是“模板校验通过率”？REP 是否恢复“复现环境一致性”并保留“复现偏差”？
5. 审计级别是否按 `mandatory / sampled / none` 映射，并同步修正 `ck_card_audit` 的 `standard` 残留？
6. DOC-02 算子名统一为 `doc-content-coverage` 还是 `doc-content-feature`？
7. 确认后发布新字典版本（建议 `2026.12.3`），旧字典 `2026.12.2` 保留只读。

---

## 8. 参考文件

- `mateval/backend/app/modules/evalconfig/seed_data.py`
- `mateval/backend/app/bootstrap.py`
- `docs/designs/mateval-hifi-v0.2/p-18-indicator-cards.html`
- `docs/designs/2026-12-16-mateval-remaining-pages-design.md`
- `docs/designs/2026-12-17-mateval-sampling-doc-dimension.md`
- `mateval/backend/tests/test_dict_release.py`
- `mateval/backend/tests/test_doc_dimension.py`
- `mateval/backend/app/models/meta.py`（`ck_card_audit`）
