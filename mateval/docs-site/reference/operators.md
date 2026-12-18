# 算子目录与分发

算子是指标卡的实现单元（复合主键 `operator_id + version`，目录表 `mev_operator`）。
**运行时分发不看指标号看算子绑定**：

```python
# app/modules/engine/operators.py
def resolve(card):
    if card.operator_id in REGISTRY:   # 1) 目录绑定优先
        return REGISTRY[card.operator_id]
    return REGISTRY.get(card.indicator_id)  # 2) 指标 ID 别名回退
```

这样设计的原因：新旧字典里**同指标号语义不同**的卡（如 AIU-01 旧=模板符合度、
新=AI 生成检测；GEN-03 旧=用途受控、新=声明一致性；REL-06 旧=模板校验、新=关键字段
完整性；REP-01~03 编号错位）必须各自命中各自的实现——历史任务按 pin 的旧字典加载
旧卡，旧卡绑定旧算子 ID，复算口径不漂移。

## 现行目录（2026.12.5，23 个）

见 [指标卡目录](indicators) 的「算子@版本」列；算子实现都在
`mateval/backend/app/modules/engine/operators.py`（内置读库算子，一期无独立进程）。

## 旧目录独有算子（保留注册，供历史复算）

| 算子 | 旧卡语义 |
| --- | --- |
| `aiu-template-conformance` | 模板符合度 |
| `aiu-structure-rate` | 结构化率（分母只取非结构化来源） |
| `aiu-trainability` | 可训练性 |
| `aiu-contamination` | 泄漏与污染风险 |
| `aiu-modality-alignment` | 模态对齐度 |
| `rel-template-conformance` | 模板校验通过率 |
| `repro-deviation` | 复现偏差 |
| `gen-usage-compliance` | 用途受控声明完备度 |
| `tru-credential-validity` / `tru-proof-coverage` | 旧 TRU 合并卡口径 |
| `rel-constraint-violation` / `rel-replicate-consistency` / `rel-outlier-rate` / `rel-unit-norm` | 旧 REL 算子名（同实现） |

这些算子不再进种子目录；对应卡片仅存于旧字典（2026.11.1～2026.12.2）。

## 算子实现口径（要点）

- 签名合同：`async def compute(session, ctx, card, inputs) -> OperatorResult`；
- 幂等：同上下文同输入同结果（读库计算，无随机/时钟参与分值）；
- 单算子异常 → 该指标 N/A（`MEV-EVL-50001`），不拖垮任务；
- 缺输入 → N/A + "等待上报/补齐" na_reason，不猜值；`score=None ⇔ na_flag=True`；
- REL-02~06 共用 `_rel_inputs`（任务上下文缓存，快照/规则包/参考值只读一次）；
- 每个算子的公式与 N/A 规则以**卡片定义为准**（[指标卡目录](indicators) 每卡小节）。
