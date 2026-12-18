# 08 条款台账（P-19）

标准条款台账把 TC609-5-2025-04（2025-04）的条款映射到指标卡，覆盖页披露覆盖率与
未建卡指标。前端：标准与配置 → 条款映射；API：`/api/v1/meta/clauses`。

## 状态机

```
pending（整行锁定，禁止映射/引用）
  → confirm（补 source_ref + 映射）→ mapped
  → verify（核对通过）→ verified
map / update 会把 verified 打回 mapped / pending（版本变更复核）
deprecate：终态，禁止再编辑
```

- **pending 条款禁止映射与报告引用**——核对前不知道条款说什么，映射了就是伪造事实；
- 种子 17 条：15 mapped + 2 pending（TC609-Q7/Q8，正式文本待核对）；种子**不得预置
  verified**；
- 主指标（primary）至少一条，辅助（supporting）可选；引用指标未建卡时在覆盖页如实披露
  （`unregistered_indicators`，如 DOC-04 / VAL-01）。

## 与 23 张目录的映射

| 条款 | 主指标 | 说明 |
| --- | --- | --- |
| TC609-D1 / D2 | DOC-01 / DOC-02 | 文档基本信息 / 内容特征 |
| TC609-Q3 | REL-06 | 关键字段完整性 |
| TC609-Q4 | AIU-03 | 三类证据一致性 |
| TC609-Q5 / Q1 | REL-01 | 约束族（唯一性 / 字段规范） |
| TC609-M1 / M2 | GEN-01 / AIU-01 | 声明完备 / 生成检测 |
| TC609-M3 / M4 | REP-02 / REP-01 | 要素完备 / 环境一致 |
| TC609-Q7 | —（pending） | 原型把 REL-05 挂到 Q7，但 Q7 正式文本未核对；卡片 na_rule 如实注明，台账保持 pending |

正式文本到位后：核对 → `POST /meta/clauses/TC609-Q7/confirm`（source_ref + 映射）→
`/verify`。若条款含义对不上，则发对应指标卡新版本改条款引用。
