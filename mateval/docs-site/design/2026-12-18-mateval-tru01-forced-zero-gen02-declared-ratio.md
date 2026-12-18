# MatEval TRU-01 强制 0 分与 GEN-02 申报占比落地（字典 2026.12.4）

- 日期：2026-12-18
- 范围：指标目录待确认项 ①（TRU-01 连续 N/A 强制 0 分）与 ②（GEN-02 申报占比字段）
  的落地；合并发字典 **`2026.12.4`**（TRU-01@1.2.0、GEN-02@1.1.0，其余 21 张沿用 2026.12.3）。
- 前置：[2026-12-18-mateval-indicator-catalog-convergence.md](2026-12-18-mateval-indicator-catalog-convergence.md)

## 1. TRU-01 连续 N/A 强制 0 分（@1.2.0）

**口径（原型倒逼规则的"周期"落地）**：

- 「周期」= 一次已完成（`succeeded`）的评价任务；同一数据集连续 **2** 轮 TRU-01 为 N/A
  （未接入血缘上报），第 3 轮强制记 `score=0`（verdict=fail）并通知运维角色
  （节点管理员通知走站内通知 `indicator.forced_zero`）。
- 中间任一轮可评（有分）→ 计数清零；数据集级事实，换指纹不重置。
- 判定从 `mev_indicator_result` 推导（事实表只追加，无计数状态表）：取该数据集
  最近 2 条 TRU-01 **实时计算行**（排除 carried 携带行，限定 succeeded 任务），
  两条均 `na_flag` → 强制 0。强制 0 的结果行本身有分，天然把计数归位。
- raw 披露：`forced_zero / na_streak / history`；`rule_hits` 记
  `lineage_forced_zero`；卡片 na_rule 已写明口径。

**兼容**：判定由历史状态驱动——旧字典历史复算时，有分的数据集永不触发；确实连续
N/A 的数据集从本次起进入倒逼（预期行为）。

## 2. GEN-02 申报占比（@1.1.0）

**关键事实**：检出面一直存在——`mev_gen_assay.synthetic_ratio`（合成占比检出值）此前
未被 GEN-02 使用；缺的只有申报面。

**申报契约**：数据快照 `metadata.declared_synthesis_ratio`（0~1 数值；非数值/越界/
布尔视为未声明，只披露不报错），与 GEN-03 用途声明同一条快照上报路径，无新端点、
无 DDL。读数取**最近一份快照**的申报值。

**算子口径（证据驱动切换，不按卡版本分叉）**（`app/modules/gen/transparency.py`）：

| 证据组合 | 口径 | raw.formula |
| --- | --- | --- |
| 申报 + 检出占比齐备 | 原型公式 `1 − min(1, \|d−r\| / max(d, 0.01))` | `declared_vs_detected` |
| 无申报（有融合分） | 融合分档代理（2026.12.3 一期口径） | `fusion_band_proxy` |
| 有申报、检出无 `synthetic_ratio` | 回退融合分档代理（缺对账面，不伪造公式结果） | `fusion_band_proxy` |
| 鉴定缺失/执行中/失败/conflict | N/A（不变） | — |

**兼容**：旧数据集没有申报字段，历史复算自然走代理口径，零漂移；节点按契约补
申报后无需改代码即切换到原型公式。

## 3. 验证

- 后端 361 passed（新增 `tests/test_gen_transparency.py` 8 例 + TRU-01 强制 0 状态机
  4 例：2 轮 N/A → 强制 0 且通知落库、1 轮 → N/A、有分清零、携带行不计数）；
  `ruff check` / `ruff format --check` 通过。
- 部署实测（Docker，2026-12-18）：字典 `2026.12.4`（23 张）落库且 `2026.12.3` 保留；
  TRU-01@1.2.0 / GEN-02@1.1.0 卡片规则生效；演示数据集新一轮评价 TRU-01
  `na_streak=0`（此前无 succeeded 历史行，计数起点正确）、GEN-02 无鉴定如实 N/A；
  任务 pin `2026.12.4`。

## 4. 后续

- REP-01 声明-实际强校验：待执行器回传契约扩展（`actual_image_ref` /
  `actual_env_fingerprint`）+ 迁移加列后实施（第二批）。
- TC609-Q7/Q8：按正式文本走条款台账 confirm/verify 流程（纯流程，见收敛文档 §6）。
