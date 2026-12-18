# MatEval P-30 节点隔离规则契约（design-first）

- 依据：`mateval/design/课题1_页面UI原型设计.md` P-30、`docs/designs/mateval-hifi-v0.2/p-30-ops-nodes.html`、
  `docs/designs/2026-12-16-mateval-remaining-pages-design.md` §9。
- 原则：只给节点表增列；新字段先用于展示与审计，**不改变现有 `owner_dept_id` 行级安全执行**；
  规则未复核时页面显示“待复核”，不得宣称已生效。

## 1. 数据模型（只增列）

`mev_node_registry` 新增：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `tenant_id` | text NULL | 租户归属 |
| `data_domain_refs` | jsonb NULL | 允许的数据域列表 |
| `isolation_rules` | jsonb NULL | `{cross_tenant, high_value, ...}` 展示规则 |
| `access_reviewed_at` | timestamptz NULL | 隔离规则复核时间 |
| `access_reviewed_by` | uuid NULL | 复核人 |

历史节点保持 NULL；读取不报错。

## 2. 接口

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/ops/nodes` | `mateval:ops` | 注册时可选 `tenant_id / data_domain_refs / isolation_rules` |
| POST | `/api/v1/ops/nodes/{node_id}/isolation` | `mateval:ops` | 更新隔离字段；`review=true` 时记录复核人与时间 |

- 节点列表 `GET /ops/nodes` 自动带出新字段（DTO 由模型列生成）。
- 导出 CSV 新增租户、数据域、隔离规则、复核时间列。
- 所有写操作写审计 `ops.node.isolation`。

## 3. 页面

- `/ops/nodes`：
  - 增加“权限隔离”提示条，明确只展示与审计、不改变 RLS。
  - 列表新增租户、数据域、权限隔离（已复核/待复核）列；操作新增“隔离”按钮。
  - 隔离弹窗：租户、数据域（逗号分隔）、隔离规则 JSON、复核勾选。
  - 注册弹窗支持填写租户与数据域。
- `/ops/nodes/:id` 接入信息增加租户、数据域、隔离规则（未复核显示“待复核”）、复核时间。

## 4. 验收

1. 迁移 0020 增五列；历史 NULL 正常读取；降级可删。
2. 注册带租户/数据域的节点后列表可见；未复核时 `access_reviewed_at` 为空。
3. `review=true` 更新后记录复核时间与审计。
4. 不改变既有数据范围逻辑（现有 RLS 仍按 `owner_dept_id` 执行）。
