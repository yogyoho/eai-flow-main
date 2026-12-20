# 设计与交付文档索引

本目录是仓库 `docs/designs/` 中 MatEval 相关交付文档的**快照副本**（构建时复制，以
仓库原文为准）。按日期倒序：

## 2026-12-20

| 文档 | 内容 |
| --- | --- |
| [指标卡目录基线变更记录](2026-12-20-mateval-indicator-catalog-baseline-change-record.md) | IND-V0.1/RTM-V0.1 口径同步：23 卡目录、DOC 门槛模型、DOC-03/04 检查归属、等级阈值 0.90/0.75/0.60 |

## 2026-12-18

| 文档 | 内容 |
| --- | --- |
| [指标卡目录收敛落地](2026-12-18-mateval-indicator-catalog-convergence.md) | 字典 2026.12.3：23 张卡、版本分配规则、算子分发、兼容性验证（本轮主线） |
| [TRU-01 强制 0 分与 GEN-02 申报占比](2026-12-18-mateval-tru01-forced-zero-gen02-declared-ratio.md) | 字典 2026.12.4：倒逼规则落地、申报占比公式 |
| [REP-01 环境强校验](2026-12-18-mateval-rep01-env-strong-check.md) | 字典 2026.12.5 + 迁移 0026：执行器回传实际环境画像 |
| [真实性判定与 SM2/TSA 方案](2026-12-18-mateval-authenticity-sm2-tsa-plan.md) | ③a 完整性自动判定已落地；SM2 已接入；TSA 两案待平台供给 |
| [DOC 生产端集成方案](2026-12-18-mateval-doc-producer-integration.md) | P1 模板/适配器落地记录 + 评审结论 |
| [DOC P2 OCR+LLM 抽取](2026-12-18-mateval-doc-p2-ocr-llm-extraction.md) | 防幻觉硬门/置信门/占位符拦截，部署实测 |

## 2026-12-17

- [指标卡目录两版对照与对齐建议](2026-12-17-mateval-indicator-card-catalog-compare.md)（方案一的依据）
- [流水线自动抽样](2026-12-17-mateval-pipeline-sampling-hook.md)
- [抽样与 DOC 维度](2026-12-17-mateval-sampling-doc-dimension.md)

## 2026-12-16（P 系列契约）

P-0 六要素闭环 · P-07~P-14 AI 运营交付 · P-16 复现要素 · P-17 记录级结果 ·
P-18 DOC 维度 · P-19 条款台账 · P-20 抽样方案 · P-21 插件登记 · P-23~P-26 价值链 ·
P-27/P-28 模型与报告溯源 · P-29 验收指标 · P-30 节点隔离 ·
[剩余页面设计总纲](2026-12-16-mateval-remaining-pages-design.md)

## 2026-12-15

- [P-0 第一批血缘草案](2026-12-15-mateval-p0-batch1-lineage-draft.md)

---

页面 UI 原型（HTML）在仓库 `docs/designs/mateval-hifi*/`；课题任务书 docx 在
`mateval/design/`。本站不复制二进制与原型，需要时回仓库查看。
