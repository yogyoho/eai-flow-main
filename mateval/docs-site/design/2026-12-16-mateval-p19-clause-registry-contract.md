# MatEval P-19 标准条款登记与映射契约（design-first）

- 依据：`mateval/design/课题1_页面UI原型设计.md` P-19、`docs/designs/mateval-hifi-v0.2/p-19-clause-registry.html`、
  `docs/designs/2026-12-16-mateval-remaining-pages-design.md` §2。
- 原则：条款台账只登记与建议映射，不冒充“已核对正式文本”；未确认条款保持 `pending` 并锁定；
  报表引用条款时锁定出具时的条款版本；删除只允许 `deprecated`，不物理删除。

## 1. 数据模型

### 1.1 `mev_clause_registry`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `clause_id` | text PK | 条款码，如 `TC609-Q3` |
| `standard_id` | text NOT NULL | 标准号，如 `TC609-5-2025-04` |
| `standard_version` | text NOT NULL | 版本，如 `2025-04` |
| `dimension` | text NOT NULL | `document / data_quality / model_application` |
| `sub_indicator` | text NOT NULL | 子指标，如 `完整性` |
| `intent` | text NOT NULL | 检查意图 |
| `source_ref` | text NULL | 正式文本定位（章/节/页）；`verified` 必填 |
| `note` | text NULL | 核对备注 |
| `status` | text NOT NULL | `pending / mapped / verified / deprecated` |
| `verified_by` / `verified_at` | uuid / timestamptz NULL | 核对人与时间 |
| `created_by` / `created_at` / `updated_at` | | 审计字段 |

### 1.2 `mev_clause_indicator_map`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | bigserial PK | |
| `clause_id` | text FK → `mev_clause_registry` | 不级联删除 |
| `indicator_id` | text NOT NULL | 指标编号，如 `REL-02` |
| `indicator_version` | text NOT NULL DEFAULT `''` | 空串 = 指标卡尚未登记（P-18 DOC 卡先于卡片发布） |
| `relation` | text NOT NULL | `primary / supporting` |
| `created_at` | timestamptz | |

唯一键：`(clause_id, indicator_id, indicator_version, relation)`。

> `indicator_version` 用空串而非 NULL，避免 PostgreSQL 与 SQLite 对 NULL 唯一性判断不一致。

## 2. 状态机

```
pending --confirm(source_ref + primary)--> mapped --verify--> verified
   ^                                        |                    |
   |                                        +----map 变更--------+
   |                                                   |
   +---------------- update（内容/来源被改）-------------+
deprecated <- deprecate（任意非 deprecated）
```

- `pending`：整行锁定，禁止映射、禁止进入报告条款依据。
- `mapped`：已登记映射，但未完成正式文本核对；报告引用时必须标注“待核对”。
- `verified`：`source_ref` 非空且已记录 `verified_by/verified_at`；可作报告条款依据。
- 修改已核对条款的正文/来源 → 回到 `pending`，映射保留但失效（需重新 `confirm`）。
- 修改 `mapped/verified` 条款的映射 → 回到 `mapped`，清空核对人/时间（需重新核对）。
- `deprecate` 保留行与映射，禁止再次启用。

## 3. 映射规则

- `mapped` 状态必须至少一条 `primary`；`supporting` 可选、可多条。
- 指标编号格式 `^[A-Z]{3}-\d{2}$`。
- 若请求未给 `indicator_version`：服务端取该指标最近一个 `published` 卡版本；无已发布卡则存 `''`，
  覆盖率结果里列入 `unregistered_indicators`，不阻断登记。当前字典只有 TRU-01～04、无 DOC/VAL 卡，
  因此 D1～D4、Q5、M5 会如实披露“指标卡未登记”，等指标字典补齐后自动消失。
- 同一指标不能同时是同一 clause 的 `primary` 与 `supporting`（422）。
- 一个指标可映射多个条款，允许。

## 4. 覆盖率

`GET /api/v1/meta/clauses/coverage?standard_id=&standard_version=`：

```json
{
  "standard_id": "TC609-5-2025-04",
  "standard_version": "2025-04",
  "total": 17,
  "pending": 2,
  "mapped": 15,
  "verified": 0,
  "deprecated": 0,
  "coverage_rate": 0.8824,
  "pending_clauses": ["TC609-Q7", "TC609-Q8"],
  "clauses_without_primary": [],
  "unregistered_indicators": ["DOC-01"],
  "by_dimension": {"document": 4, "data_quality": 8, "model_application": 5}
}
```

- `coverage_rate = (total - deprecated 中已映射? 不计)……` 口径固定为：
  `(mapped + verified) / (total - deprecated)`，分母为 0 时返回 0。
- `clauses_without_primary`：`mapped/verified` 但没有 `primary` 的条款（正常应为空，用于发现脏数据）。
- `pending_clauses` 必须显式列出，页面不得把 pending 计入覆盖。

## 5. 接口

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/meta/clauses` | `mateval:read` | 列表：`standard_id`、`standard_version`、`dimension`、`status`、`keyword`、分页 |
| GET | `/api/v1/meta/clauses/stats` | `mateval:read` | 按标准/版本的状态与维度计数 |
| GET | `/api/v1/meta/clauses/coverage` | `mateval:read` | 覆盖率与缺口清单 |
| GET | `/api/v1/meta/clauses/export` | `mateval:read` | 映射表 CSV |
| GET | `/api/v1/meta/clauses/{clause_id}` | `mateval:read` | 详情（含 primary/supporting） |
| POST | `/api/v1/meta/clauses` | `mateval:config` | 登记条款，强制 `pending` |
| POST | `/api/v1/meta/clauses/import` | `mateval:config` | CSV 导入，新增行一律 `pending` |
| POST | `/api/v1/meta/clauses/{clause_id}/confirm` | `mateval:config` | `pending → mapped`：`source_ref` + `primary` 必填 |
| POST | `/api/v1/meta/clauses/{clause_id}/map` | `mateval:config` | 更新映射；`verified` 回退 `mapped` |
| POST | `/api/v1/meta/clauses/{clause_id}/verify` | `mateval:approve` | `mapped → verified` |
| POST | `/api/v1/meta/clauses/{clause_id}/deprecate` | `mateval:approve` | 弃用，需理由 |
| POST | `/api/v1/meta/clauses/{clause_id}/update` | `mateval:config` | 改正文/来源，回退 `pending` |

写接口支持 `Idempotency-Key`，同键同载荷返回首次响应。

## 6. 错误

| 场景 | 错误码 |
| --- | --- |
| 条款不存在 | `MEV-EVL-40401` |
| 条款码/标准号重复 | `MEV-EVL-40901` |
| pending 行尝试映射/核对 | `MEV-EVL-42211` |
| 无 primary / 指标编号非法 / primary 与 supporting 冲突 | `MEV-EVL-42212` |
| `verified` 缺 `source_ref` | `MEV-EVL-42213` |
| 已 deprecated 再改 | `MEV-EVL-42214` |
| CSV 导入格式错误 | `MEV-EVL-42215` |

## 7. 种子数据

`seed_data.CLAUSES` 登记 TC609-5-2025-04 / 2025-04 的 17 条条款：

- 15 条 `mapped`：映射取自 P-19 设计稿，`source_ref` 标注“设计稿 P-19（正式文本待核对）”，
  `note` 说明需正式文本核对后 `verify`。**不预置 `verified`**，避免把未核对文本写成事实。
- `TC609-Q7`、`TC609-Q8`：`pending`，无映射，页面整行锁定。

对应映射：D1→DOC-01；D2→DOC-02 primary / DOC-03 supporting；D3→DOC-04；D4→TRU-05；
Q1→REL-01 / AIU-02；Q2→REL-03；Q3→REL-02 / AIU-03；Q4→AIU-04 / TRU-07；Q5→TRU-06；
Q6→REL-05；M1→GEN-01；M2→AIU-01 / AIU-02；M3→REP-02；M4→REP-03；M5→VAL-01 / VAL-04。

## 8. 页面（`/config/clauses`）

- 页头：登记条款、导入条款表 CSV、导出映射表、覆盖率检查。
- 指标条：条款总数、已映射、已核对、待核对（禁止进入报告）、覆盖率。
- 警示条：列出 pending 条款码，明确“整行灰显锁定、报告不得引用”。
- 维度 Tab：说明文档 / 数据质量 / 模型应用，标签显示条数与待核对数。
- 表格列：条款码、子指标、检查意图、主指标、辅助指标、状态、操作。
  pending 行灰显、无操作按钮，仅显示“锁定”。
- 详情弹窗：条款码/子指标/检查意图/主指标/辅助指标/状态/来源文本/核对备注；
  pending 时禁用映射区，提示先核对；`mapped` 可编辑映射；`verified` 显示核对人/时间。
- 覆盖率卡：进度条、pending 缺口、无 primary 条款、未登记指标卡。
- 映射规则卡：映射基数、指标卡约束、pending 行为、版本绑定。
- 前端不自行推断状态；按钮可用性以服务端返回状态为准，失败展示错误码。

## 9. 验收

1. 迁移 0013 可在 PG 生成两张表、唯一键、CHECK 与授权；SQLite 建表通过；降级可删。
2. 种子 17 条：15 `mapped`、2 `pending`；覆盖率 15/17 = 88.24%；`verified` 为 0。
3. `pending` 条款 confirm/map 返回 42211；confirm 缺 primary 返回 42212。
4. `verify` 缺 `source_ref` 返回 42213；补齐后成功并记录 `verified_by/at`。
5. 改映射使 `verified` 回退 `mapped`；改正文回退 `pending`。
6. 重复条款码创建返回 40901；指标编号非法返回 42212。
7. 导出 CSV 行数 = 条款数，primary/supporting 以 `;` 连接。
8. 页面在 Docker 部署环境可打开、三 Tab 有数据、pending 行锁定、覆盖率与接口一致。
