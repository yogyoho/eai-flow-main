# MatEval P-18 DOC 维度契约（design-first）

- 依据：`mateval/design/课题1_页面UI原型设计.md` P-18、`docs/designs/2026-12-16-mateval-remaining-pages-design.md` §8。
- 原则：DOC 是**报告级门槛维度**，不参与总分加权；DOC 缺失表示“不可判定”，不默认 0；
  DOC 指标卡与算子已接入（2026-12-17），无解析产物时 N/A 并如实披露。

## 1. 模型与校验

- `mev_eval_report.doc_score numeric(6,4) NULL`（历史报告 NULL）。
- `mev_indicator_card.dim_l1` 允许 `DOC`（CHECK 扩展）；任务 `scope` 仍只允许五维，
  DOC 不在评价任务维度内。
- 权重配置 `weight` 仍只含 `TRU/GEN/REL/REP/AIU`；`DOC` 键出现在权重 payload 时 422。

## 2. 聚合

- `aggregate.evaluate_report` 增加 `doc_score = dim_score(DOC 指标)`：
  - 无 DOC 指标或全部 N/A → `None`（不可判定）。
  - `doc_score < 0.60` → `limited=True`，报告状态停在 draft。
  - `doc_score >= 0.60` → 不影响总分与等级。
- 报告 DTO 增加 `doc_score` 与 `doc_threshold=0.6`。

## 3. 指标卡与种子

- 新增 `DOC-01 文档基本信息完备度`、`DOC-02 文档内容特征完整性`，`dim_l1=DOC`，
  默认权重各 0.5（维度内），`status=draft`（算子未接入，不伪造已发布）。
- 字典发布只收录已发布卡，DOC 卡在算子接入后按单卡 `card_version` 推进并新增字典版本。

## 4. 页面

- 指标卡页维度筛选增加 `DOC 文档完备`。
- 报告详情增加 DOC 门槛卡：`doc_score` 为 NULL 显示“不可判定”，低于 0.60 显示受限。
- 维度雷达图仍只用五维，不把 DOC 混入加权总分。

## 5. 验收

1. 迁移 0019 增列并扩展 CHECK；降级恢复。
2. 权重 payload 含 DOC → 422；DOC 指标卡可创建（草稿）。
3. `evaluate_report` 无 DOC → `doc_score=None, limited` 不受影响；
   DOC=0.55 → `limited=True`；DOC=0.80 → 不影响。
4. 报告列表/详情可读 `doc_score`；历史 NULL 正常显示“不可判定”。
5. 页面在 Docker 部署环境可打开。
