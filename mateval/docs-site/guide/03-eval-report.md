# 03 评价任务与报告

## 发起评价

入口：数据集详情页「发起评价」或 `POST /api/v1/eval/tasks`（权限 `mateval:evaluate`）。
任务创建时锁定**数据集指纹 + 配置四元组**（字典版本 / 权重配置 / 阈值 / 规则集），此后
复算永远按锁定口径进行。同一数据集同时只允许一个进行中任务。

scope 缺省为五维 `["TRU","GEN","REL","REP","AIU"]`；**DOC 恒加载**（报告级门槛，不受
scope 影响）。

## 流水线八阶段

`prepare → collect → compute → gate → aggregate → explain → review → publish`

- **prepare**：锁定字典卡、权重配置、门控规则，上下文包入对象存储；
- **collect**：血缘齐备度/凭证有效率、AIU 依赖、复现快照与任务、校核与鉴定摘要；
  绑定的抽样方案在此自动执行（同任务复用 `mev_sampling_run`）；缺的记 degraded；
- **compute**：逐指标调算子；单算子失败只影响自己这条指标（N/A，不拖垮任务）；
- **gate**：门控 DSL 求值（G1 凭证伪造 / G2 标识篡改 / G3 数据造假 / G4 泄漏污染 /
  G5 权属违规），命中 → blocked（等级 D）；
- **aggregate**：维度分 / 总分 / 覆盖率 / 置信度 / 等级 / 整改计划 + **双层判定自动落库**
  （见下）；
- **explain**：确定性文本生成器（LLM 可用则润色）；
- **review**：门控命中或置信度 < 0.75 或必审指标 → 建 `mev_review_task` 并轮询
  （10 秒一次，7 天超时不自动发布）；
- **publish**：校验证据链 → `publishable`（实际发布由 API 显式触发）。

## 聚合公式（R⁺ = 可评指标集合）

| 量 | 公式 |
| --- | --- |
| 维度分 | D_d = Σ wᵢ·sᵢ ÷ Σ wᵢ（R⁺ 内，N/A 重归一化） |
| 维度覆盖 | cov_d = 可评权重 ÷ 维度全部权重 |
| 总分 | T = Σ W_d·D_d ÷ Σ W_d（只对 cov_d>0 的维度） |
| 置信度 | C = cov × e（e = 五维 R⁺ 内证据完整占比；DOC 不稀释） |
| 受限 | cov < 0.60 **或 doc_score < 0.60** → 只能作草稿并输出补齐项 |
| 等级 | 门控命中 → D；A ≥ 0.90，B ≥ 0.75，C ≥ 0.60，其余 D；key_downgrade 上限 C |

## 完整性 / 真实性双层判定（自动）

`aggregate` 阶段对每份新报告自动落：

- `integrity = fail`：硬门（G1 凭证伪造 / G2 标识篡改）命中；
- `integrity = pass`：可评指标证据链全齐；
- `integrity = na`：其余（证据不足，无法判定，不伪造）；
- `authenticity = na`：integrity 非 pass 时按守卫强制；pass 时留空（真实性结论待
  SM2/TSA 证据接入后判定）。

未发布前可经 `POST /api/v1/eval/reports/{id}/verdicts` 人工复核改写（完整性非 pass
时真实性必须 na，422 守卫）。

## 复算与携带

`POST /api/v1/eval/reports/{id}/recompute`：定向复算指定指标（沿用原报告锁定的四元组），
未指定的指标从来源任务携带结果（`carried_from_result_id`）。历史报告永远按其锁定的
字典版本复算，口径不随目录演进漂移。
