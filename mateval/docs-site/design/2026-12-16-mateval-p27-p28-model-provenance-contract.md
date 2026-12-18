# MatEval P-27 / P-28 模型注册与报告留痕契约（design-first）

- 依据：`mateval/design/课题1_页面UI原型设计.md` P-27/P-28、`docs/designs/mateval-hifi-v0.2/p-27-model-registry.html`、
  `p-28-report-provenance.html`、`docs/designs/2026-12-16-mateval-remaining-pages-design.md` §6。
- 原则：模型版本不可覆盖；同一产物指纹不可重复注册；ECE > 0.08 只能以辅助模式使用，不能手工提升；
  无锚点段落必须高亮且不得对外发布；留痕只追加，人工修改保留原文与修改记录。

## 1. P-27 数据模型

### 1.1 `mev_model_registry`（复合主键 `(model_id, version)`）

`name / kind / training_job_ref / training_data_ref / test_split_id / artifact_uri /
artifact_digest（唯一，sha256）/ metrics json / ece / brier / rule_consistency /
usage_mode（primary|assistant）/ status（draft|evaluated|published|retired）/
created_by / created_at / published_at / retired_at`。

### 1.2 `mev_model_eval`（append-only）

`eval_id / model_id / version / test_split_id / metrics json / calibration_curve json /
ece / brier / rule_consistency / passed / evaluated_by / evaluated_at`。

### 1.3 规则

- 注册：`artifact_digest` 必须为 `sha256:<64 hex>`；重复指纹 → `MEV-EVL-40901`。
- 评估：写入 eval 记录并回填 registry 指标；`passed = ece <= 0.08`；
  `usage_mode = primary if passed else assistant`；状态 → `evaluated`。
- 发布：必须已有评估；`status=evaluated`；发布后冻结，修改必须升版。
- 手工提升主用模式：不允许（`MEV-EVL-42262`）；只能重训/重校准后重新评估。
- 规则一致率 < 0.9：页面提示“需人工复核全部输出”，不自动阻断发布。
- 未登记产物指纹的模型不出现在下游选择器（本项目当前无模型选择器，保留字段）。

## 2. P-27 接口（前缀 `/api/v1/models`）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `` | read | 列表：usage_mode/status/keyword/分页 |
| GET | `/stats` | read | 版本数、达标/未达标、辅助模式数 |
| GET | `/export` | read | 清单 CSV |
| GET | `/{model_id}/{version}` | read | 详情 + 评估记录 |
| POST | `` | config | 注册 |
| POST | `/{model_id}/{version}/evaluate` | config | 写入评估并联动使用模式 |
| POST | `/{model_id}/{version}/publish` | approve | 发布（冻结） |
| POST | `/{model_id}/{version}/retire` | approve | 退役 |

## 3. P-28 数据模型

### 3.1 `mev_report_feature_attr`（append-only）

`id / report_id / feature / indicator_id / contribution / direction（positive|negative|na）/
method（shap|permutation）/ rank / note / created_at`；唯一 `(report_id, feature, method)`。

### 3.2 `mev_report_llm_section`（append-only，段落版本）

`id / report_id / section_no / title / text / anchors json / has_anchor / version_no /
edited_by / edit_note / created_at`。

- 同一 `(report_id, section_no)` 允许多个 `version_no`；最新版本为当前展示。
- `anchors`：`[{type: indicator|clause, ref: "REL-02"}]`；为空则 `has_anchor=false`。
- 人工修改写新版本，不覆盖原文；`edit_note` 必填。
- 报告发布前若存在任一最新段落 `has_anchor=false` → 页面警示；发布接口增加校验（42271）。

### 3.3 接口

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/eval/reports/{report_id}/provenance` | read | 特征贡献 + 段落最新版本 + 无锚点统计 + 人工修改次数 |
| POST | `/eval/reports/{report_id}/feature-attrs` | config | 批量登记特征贡献（幂等：重复 feature+method 跳过） |
| POST | `/eval/reports/{report_id}/llm-sections` | config | 批量登记 LLM 段落（version_no 自动递增） |
| POST | `/eval/reports/{report_id}/llm-sections/{section_no}/edit` | config | 人工修改，写新版本 |
| GET | `/eval/reports/{report_id}/provenance/export` | read | 留痕包 CSV |

## 4. 页面

- `/models`（P-27）：统计条、筛选、模型版本表、注册/评估/发布/退役；右侧留出测试与阈值说明。
- `/eval/reports/:id/provenance`（P-28）：特征贡献条形图、特征明细、LLM 段落锚点、无锚点警示、人工修改记录。
- 报告详情页增加“生成留痕”入口。

## 5. 验收

1. 迁移 0017 建三表 + 唯一键；降级可删。
2. 重复产物指纹 409；ECE=0.104 的模型评估后 `usage_mode=assistant`，手工提升返回 42262。
3. 发布后不可修改；退役保留记录。
4. 无锚点段落被统计并在页面高亮；人工修改生成新版本且保留原文。
5. 页面在 Docker 部署环境可打开，数字与接口一致。
