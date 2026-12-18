# MatEval 指标卡目录收敛落地（2026.12.3，原型 P-18 的 23 张）

- 日期：2026-12-18
- 决策：**方案一（收敛 + 兼容）**——以原型 P-18 的 23 张指标卡为任务口径发布新字典
  `2026.12.3`，旧字典（`2026.11.1` / `2026.12.1` / `2026.12.2`）与旧卡片/旧算子原样保留只读，
  历史任务按 pin 的旧字典复算，口径不漂移。
- 对照依据：[2026-12-17-mateval-indicator-card-catalog-compare.md](2026-12-17-mateval-indicator-card-catalog-compare.md)
- 本次不提交 git（工作区保留大量未提交改动）。

---

## 1. 落地范围

| 层 | 变更 |
| --- | --- |
| 种子 `evalconfig/seed_data.py` | 算子目录 23 个（原型绑定）；指标卡 23 张（TRU 6 / GEN 3 / REL 6 / REP 3 / AIU 3 / DOC 2）；字典 `2026.12.3` |
| 算子分发 `engine/operators.py` | `REGISTRY` 键改为 operator_id + 指标 ID 别名双注册；`resolve(card)` 先按 `card.operator_id`、缺省回退 `indicator_id`；旧算子 ID 全部保留注册 |
| 流水线 `engine/pipeline.py` | `_load_cards` 恒加载 DOC 维度（不进 `DIMENSIONS`）；`_CardView.audit_level` 缺省 `standard` → `none`；`audit_required` 仅落在可评（有分）指标上 |
| 聚合 `engine/aggregate.py` | 证据完整度只统计五维加权口径条目（DOC 不稀释置信度）；`doc_score` 门槛不变（< 0.60 受限） |
| 条款种子 | 按 23 张口径复核映射（REL-06↔Q3、AIU-03↔Q4、AIU-01↔M2、REP-01↔M4）；Q7/Q8 保持 pending，pending 条款不映射 |
| 说明文档 | `bootstrap._amain` 文案；`rel/scan.py` 新增 `key_field_metric`（REL-06 纯口径） |

无数据库结构变更：迁移 head 保持 `0025`（`mev_indicator_card.audit_level` 的 DDL
自 0001 起就是 `DEFAULT 'none'` 且 CHECK 域 `none/sampled/mandatory`，对照文档第 5 节的
"`standard` 残留"只存在于旧种子注释，本次已删除注释，无需迁移）。

## 2. 卡片版本分配规则

规则：**原型版本未被任何既有 `(indicator_id, version)` 行（含草稿）占用则沿用；否则按
补丁位递增至首个空闲版本。** 全部 23 张显式写 `card_version`，字典逐卡点名版本。

| 卡 | 原型版本 | 落地版本 | 原因 |
| --- | --- | --- | --- |
| TRU-02 | 1.0.0 | **1.0.1** | 与已发布旧行冲突 |
| GEN-02 | 1.0.0 | **1.0.1** | 与已发布旧行冲突 |
| GEN-03 | 1.0.0 | **1.0.1** | 被历史草稿行（GEN-03@1.0.0）占用 |
| REL-02～06 | 1.0.0 | **1.0.1** | 与已发布旧行冲突 |
| REP-01 | 1.0.0 | **1.0.1** | 与已发布旧行冲突 |
| AIU-03 | 1.0.0 | **1.0.1** | 与已发布旧行冲突 |
| DOC-01/02 | 1.0.0 | **1.0.1** | 与已发布旧行冲突 |
| 其余 15 张 | — | 沿用原型版本 | TRU-01@1.1.0、TRU-03@1.2.0、TRU-04@1.1.0、TRU-05/06@1.0.0、GEN-01@1.1.0、REL-01@1.1.0、REP-02/03@1.1.0、AIU-01@1.2.0、AIU-02@1.1.0 等 |

审计级别按原型映射：`强制 → mandatory`（9 张）、`抽样 → sampled`（11 张）、`无 → none`
（REL-03）；DOC 的「门槛」不是审计级别（置 none），由报告级 `doc_score < 0.60` 表达。

## 3. 算子目录与实现绑定

目录落 23 个原型算子（`OPERATORS`），实现按语义复用/新增，**缺证据一律 N/A，不伪造分数**：

| 新口径卡 | 算子 | 实现 |
| --- | --- | --- |
| TRU-01 血缘完整率 | `tru-lineage-completeness@1.4.0` | 复用 `trace.service.lineage_completeness`（6 环节覆盖 × 连续性） |
| TRU-02 来源凭证有效率 | `tru-credential-coverage@1.2.1` | 数据集+节点名下凭证有效率（旧 `tru-credential-validity` 同实现） |
| TRU-03 存证完整性 | `tru-proof-completeness@1.2.0` | 血缘边 `proof_seq` 锚定比例（旧合并卡同实现） |
| TRU-04 存证可验性 | `tru-proof-verifiability@1.1.0` | **新增**：`mev_lineage_proof` 中 `verify_status=pass` 占比 |
| TRU-05 指纹连续性 | `tru-fingerprint-continuity@1.2.0` | 1 − 断点比例；边数 < 2 判不可评（对齐卡片 na_rule） |
| TRU-06 来源主体资质 | `tru-org-qualification@1.0.2` | **新增**：名下 `org_qualification` 凭证有效率 |
| GEN-01 生成声明完备率 | `gen-declaration-completeness@1.1.0` | 鉴定标识核验合规率（`label_check`） |
| GEN-02 合成占比透明度 | `gen-synthesis-transparency@1.0.2` | 融合分档代理口径（申报占比待接入，见 §6） |
| GEN-03 生成声明一致性 | `gen-declaration-consistency@1.0.0` | **新增**：`1 − |合规率 − 融合分|`；verdict=conflict 计 0 分并转人工 |
| REL-01 | `rel-rule-violation@2.0.3` | 旧实现（约束族违规率） |
| REL-02～05 | `rel-reference-deviation` / `rel-consistency` / `rel-outlier` / `rel-unit-terminology` | 旧实现换目录名（旧算子 ID 同实现保留） |
| REL-06 关键字段完整性 | `rel-key-field-completeness@1.2.0` | **新增**：规则包 required/not_null 字段全非空的记录比例（`scan.key_field_metric`） |
| REP-01 复现环境一致性 | `repro-environment@1.5.0` | **新增**：快照运行环境要素（镜像/环境锁定/脚本/种子）齐备比例 |
| REP-02 要素完备率 | `repro-element-coverage@1.3.0` | 旧 REP-01 实现（八要素 completeness） |
| REP-03 复现成功率 | `repro-success-rate@1.6.0` | 旧 REP-02 实现 |
| AIU-01 AI 生成检测 | `aiu-gen-detection@2.2.0` | **新增**：`1 − 融合分`；conflict → N/A |
| AIU-02 标注质量 | `aiu-annotation-quality@0.9.4` | 旧 AIU-03 实现（一致率优先 → accuracy/f1 加权） |
| AIU-03 三类证据一致性 | `aiu-evidence-consistency@1.1.0` | **新增**：交叉核验 `(consistent + 0.5·partial) / 可判定数`（insufficient 剔除分母） |
| DOC-01/02 | `doc-basic-info` / `doc-content-coverage` | 不变；DOC-02 算子名保留已实现的 `doc-content-coverage`（原型稿 `doc-content-feature` 为笔误，契约按此修正） |

旧目录独有算子（`aiu-template-conformance`、`aiu-structure-rate`、`aiu-trainability`、
`aiu-contamination`、`aiu-modality-alignment`、`rel-template-conformance`、`repro-deviation`、
`gen-usage-compliance` 等）**代码与注册保留**，供旧字典历史复算；不再进种子目录。

## 4. 行为变化

1. **DOC 纳入评估链路**：无论任务 scope 如何都计算 DOC-01/02；结果写
   `mev_indicator_result`，聚合产出 `doc_score`；`< 0.60` 报告受限（draft）。DOC 不进
   `dim_scores`、不参与总分与置信度。
2. **mandatory 必审**：9 张强制卡可评时结果行 `audit_required=true`，触发复核
   （低置信/门控规则不变）。
3. **N/A 不落必审**：`audit_required` 仅在有结论（score 非空）时落库——等待上报的
   指标没有可审对象，补齐后复评出分才触发人工复核。
4. **低置信转人工不变**：全 N/A 的数据集 coverage=0 → 置信度 0 → `waiting_review`
   （既有规则，本轮部署实测确认）。

## 5. 兼容性验证（部署实测，2026-12-18）

- 种子幂等升级：`2026.12.3`（23 张）落库，`2026.12.2`（24 张）/`2026.12.1`（22 张）/
  `2026.11.1`（21 张）保留；新旧卡并存（如 REL-06@1.0.1 关键字段完整性 与
  REL-06@1.0.0 模板校验通过率）。
- 新任务按新字典评估：23 张新卡全部按 operator_id 分发；mandatory→audit_required 映射
  生效；23 行 N/A 全部 `audit_required=false`。
- DOC 门槛：上传带 `document_parse`（basic 3/6、content 2/4）快照后重评 →
  `doc_score=0.5`、`limited=true`、报告 `draft`；无产物 → `doc_score=null`（N/A 不伪造 0 分）。
- 旧字典定向复算：对 pin `2026.12.2` 的旧报告 recompute GEN-03/TRU-01 → 任务加载旧 22 张
  卡，GEN-03@1.1.0 走 `gen-usage-compliance`（用途受控旧语义），定向指标重算、其余携带，
  全部按旧算子 ID 分发正确。
- 后端测试 349 passed；`ruff check` / `ruff format --check` 通过；迁移 head 0025 不变。

## 6. 待确认与后续项

| 项 | 说明 |
| --- | --- |
| ~~TRU-01 连续 N/A 强制 0 分~~ | **已落地（字典 2026.12.4，TRU-01@1.2.0）**：「周期」= 已完成评价任务，连续 2 轮 N/A 第 3 轮强制 0 分并通知运维；见 [2026-12-18-mateval-tru01-forced-zero-gen02-declared-ratio.md](2026-12-18-mateval-tru01-forced-zero-gen02-declared-ratio.md) |
| ~~GEN-02 申报占比口径~~ | **已落地（字典 2026.12.4，GEN-02@1.1.0）**：申报随快照 `metadata.declared_synthesis_ratio` 上报，检出取 `assay.synthetic_ratio`，齐备即切原型公式（证据驱动，无版本分叉）；见同上文档 |
| ~~REP-01 声明-实际强校验~~ | **已落地（字典 2026.12.5 + 迁移 0026，REP-01@1.0.2）**：`mev_repro_task` 回传实际环境画像（镜像 digest / 依赖指纹），算子评 0.5×声明齐备率 + 0.5×一致率；未回传如实降级；见 [2026-12-18-mateval-rep01-env-strong-check.md](2026-12-18-mateval-rep01-env-strong-check.md) |
| DOC 生产端 | **P1 已落地**（doc-engine 模板 + `doc_parse_adapter` 上报，映射契约 `app/common/docx_parse.py`）；**P2 已落地**：`POST /api/v1/doc/parse-and-attach` OCR+LLM 解析兜底存量文档（防幻觉硬门+置信门+占位符拦截），见 [2026-12-18-mateval-doc-p2-ocr-llm-extraction.md](2026-12-18-mateval-doc-p2-ocr-llm-extraction.md) §8；前端入口待补 |
| AIU 扩展观测卡 | 旧 6 张 AIU（模板/结构化/可训练/污染/模态）如需作为"训练可用性画像"扩展观测，发新字典版本，不进五维主权重 |
| 条款 TC609-Q7/Q8 | 按正式文本走台账 confirm/verify 流程：确认 Q7=单位与术语 → 补 REL-05 映射；对不上则发 REL-05 新卡版本改条款引用（pending 条款禁止映射的锁定不变） |

## 7. 相关文件

- `mateval/backend/app/modules/evalconfig/seed_data.py`（算子/卡片/字典/条款种子）
- `mateval/backend/app/modules/engine/operators.py`（分发与新算子）
- `mateval/backend/app/modules/engine/pipeline.py`、`aggregate.py`
- `mateval/backend/app/modules/rel/scan.py`（`key_field_metric`）
- `mateval/backend/app/bootstrap.py`
- 测试：`tests/test_dict_release.py`、`tests/test_indicator_catalog.py`（新增）、
  `tests/test_aiu_annotation.py`、`tests/test_aiu_structure.py`、`tests/test_gen_usage.py`、
  `tests/test_gen_detectors.py`、`tests/test_rel_indicators.py`、`tests/test_clause_registry.py`
