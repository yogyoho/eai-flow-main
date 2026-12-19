# 指标卡目录（字典 2026.12.5，23 张）

> 与 `mateval/backend/app/modules/evalconfig/seed_data.py` 同源（脚本生成：
> `mateval/docs-site/scripts/gen_indicators.py`）。发布即冻结：改口径发新版本 + 新字典。
> 设计思路与公式变量注释见 [指标卡设计思路](indicator-rationale)。

## TRU 溯源可信

| 指标 | 卡版本 | 名称 | 二类 | 算子@版本 | 权重 | 审计 |
| --- | --- | --- | --- | --- | --: | :-: |
| TRU-01 | 1.2.0 | 血缘完整率 | 血缘与事件 | tru-lineage-completeness@1.4.0 | 0.25 | 抽样 |
| TRU-02 | 1.0.1 | 来源凭证有效率 | 凭证 | tru-credential-coverage@1.2.1 | 0.20 | 强制 |
| TRU-03 | 1.2.0 | 存证完整性 | 存证 | tru-proof-completeness@1.2.0 | 0.20 | 强制 |
| TRU-04 | 1.1.0 | 存证可验性 | 存证 | tru-proof-verifiability@1.1.0 | 0.15 | 抽样 |
| TRU-05 | 1.0.0 | 指纹连续性 | 指纹 | tru-fingerprint-continuity@1.2.0 | 0.10 | 抽样 |
| TRU-06 | 1.0.0 | 来源主体资质 | 资质 | tru-org-qualification@1.0.2 | 0.10 | 抽样 |

**权重和**：1.00

### 口径要点

- **TRU-01 血缘完整率**：数据集从采集到发布全生命周期内，关键血缘事件按权重折算后的登记完整程度；人工补录事件因缺少参数快照，权重减半并计入指纹连续性扣分。
  公式：`score = sum_i(w_i * present_i) / sum_i(w_i * expected_i)；w：collect/parse/transform/annotate/evaluate/authorize/publish=1.0（人工补录 0.5）`
  N/A 规则：数据集未接入血缘上报（事件流为空）记 N/A：不计权，按维度重归一化；同一数据集连续两次已完成评价均为 N/A 时，下一次评价强制记 0 分并通知节点管理员，中间任一次可评即清零（按评价任务计数，携带行不算）
- **TRU-02 来源凭证有效率**：数据集与节点名下凭证中，可解析、未吊销、未过期（或长期有效）的有效凭证比例。
  公式：`score = valid_credentials / total_credentials`
  N/A 规则：名下无任何凭证登记时不可评（等待凭证登记或验签）
- **TRU-03 存证完整性**：该数据集血缘事件中已锚定存证（proof_seq 非空）的比例。
  公式：`score = anchored_events / total_events`
  N/A 规则：血缘事件流为空时不可评
- **TRU-04 存证可验性**：数据级存证包中通过验签（verify_status=pass）的比例；fail/expired 视为不可验。
  公式：`score = verified_proofs / total_proofs`
  N/A 规则：无数据级存证记录时不可评（等待存证或验签回写）
- **TRU-05 指纹连续性**：相邻血缘边输入/输出指纹衔接一致的比例；断链或指纹不一致直接计为断裂。
  公式：`score = linked_fingerprint_edges / total_fingerprint_edges（= 1 − 断点比例）`
  N/A 规则：血缘边数 < 2 时不可评
- **TRU-06 来源主体资质**：数据集与节点名下 org_qualification 类型资质凭证的有效（未吊销且未过期）比例。
  公式：`score = valid_org_qualifications / total_org_qualifications`
  N/A 规则：名下无资质凭证登记时不可评（等待资质登记）

## GEN 生成合规

| 指标 | 卡版本 | 名称 | 二类 | 算子@版本 | 权重 | 审计 |
| --- | --- | --- | --- | --- | --: | :-: |
| GEN-01 | 1.1.0 | 生成声明完备率 | 声明 | gen-declaration-completeness@1.1.0 | 0.40 | 强制 |
| GEN-02 | 1.1.0 | 合成占比透明度 | 透明度 | gen-synthesis-transparency@1.0.2 | 0.35 | 抽样 |
| GEN-03 | 1.0.1 | 生成声明一致性 | 一致性 | gen-declaration-consistency@1.0.0 | 0.25 | 强制 |

**权重和**：1.00

### 口径要点

- **GEN-01 生成声明完备率**：生成内容项中已具备合规 AI 生成声明（显式/隐式标识核验通过）的比例；一期取最新鉴定的标识核验合规率。
  公式：`score = declared_items / generated_items（一期 = label_check 合规率）`
  N/A 规则：数据集未执行生成鉴定、鉴定执行中或失败时不可评
- **GEN-02 合成占比透明度**：申报合成占比与检出占比的偏差，偏差越小越透明。申报随数据快照 metadata.declared_synthesis_ratio 上报，检出取最新鉴定 synthetic_ratio；未申报时以鉴定融合分档为代理口径（1.1.0 起收录原型公式，证据驱动切换）。
  公式：`score = 1 − min(1, |declared − detected| / max(declared, 0.01))；无申报时 fusion ≤0.20→0.95、≤0.40→0.80、≤0.65→0.65、>0.65→0.30`
  N/A 规则：无鉴定融合分、鉴定失败或标识与检测结论冲突时不可评；有申报但检出无 synthetic_ratio 时不可评（缺对账面）
- **GEN-03 生成声明一致性**：声明面（标识核验合规率）与检出面（合成概率融合分）的一致程度；两者结论冲突（verdict=conflict）计 0 分并转人工复核。
  公式：`score = 1 − |label_compliance − fusion_score|；verdict=conflict → 0`
  N/A 规则：缺声明面或检出面（鉴定未产出标识核验或融合分）时不可评

## REL 可靠性

| 指标 | 卡版本 | 名称 | 二类 | 算子@版本 | 权重 | 审计 |
| --- | --- | --- | --- | --- | --: | :-: |
| REL-01 | 1.1.0 | 约束规则违反率 | 规则 | rel-rule-violation@2.0.3 | 0.25 | 抽样 |
| REL-02 | 1.0.1 | 参考值偏差 | 参考值 | rel-reference-deviation@2.1.0 | 0.20 | 强制 |
| REL-03 | 1.0.1 | 重复测量一致性 | 统计 | rel-consistency@1.1.4 | 0.15 | 无 |
| REL-04 | 1.0.1 | 离群率 | 统计 | rel-outlier@1.0.3 | 0.15 | 抽样 |
| REL-05 | 1.0.1 | 单位与术语规范性 | 单位与术语 | rel-unit-terminology@1.0.2 | 0.15 | 抽样 |
| REL-06 | 1.0.1 | 关键字段完整性 | 完整性 | rel-key-field-completeness@1.2.0 | 0.10 | 强制 |

**权重和**：1.00

### 口径要点

- **REL-01 约束规则违反率**：通过领域规则集（物理/冶金约束）校验的记录比例；只统计约束族违规，偏离/离群/单位类分别归 REL-02/04/05，避免维度内重复扣分。
  公式：`score = 1 − violation_count / checked_records`
  N/A 规则：无适用领域规则包或校核未完成时不可评
- **REL-02 参考值偏差**：与标准参考值库的归一化平均绝对偏差 MAD_norm = mean(|x−x_ref|/σ_ref)；σ_ref 取标准不确定度或文献散布。
  公式：`score = 1 / (1 + MAD_norm)`
  N/A 规则：参考值库无对应牌号/属性、缺不确定度或无可比样本时不可评
- **REL-03 重复测量一致性**：平行样/重复实验中，同组任意两样落在重复性限内的比例。
  公式：`score = within_r_pairs / total_pairs`
  N/A 规则：无重复测量记录（同组少于 2 条）或规则包未定义重复测量规则时不可评
- **REL-04 离群率**：稳健离群检测（median ± sigma·1.4826·MAD）标记比例，越低越好。
  公式：`score = 1 − outlier_ratio`
  N/A 规则：有效数值记录 < 8 条时不做离群判定，记不可评
- **REL-05 单位与术语规范性**：单位可解析且与规则声明单位一致的字段比例（单位先经本体/本地别名表归一）；对应条款 TC609-Q7（正式文本待核对，台账保持 pending）。术语归一随词表扩展。
  公式：`score = normalized_fields / total_fields`
  N/A 规则：规则包未声明单位规范规则或无数值型字段的单位可校验时不可评
- **REL-06 关键字段完整性**：表格快照记录中关键字段（规则包 required/not_null 约束字段）全部非空的比例；对应条款 TC609-Q3。
  公式：`score = complete_records / total_records`
  N/A 规则：无表格快照或规则包未定义关键字段约束时不可评（补配置即可评）

## REP 复现性

| 指标 | 卡版本 | 名称 | 二类 | 算子@版本 | 权重 | 审计 |
| --- | --- | --- | --- | --- | --: | :-: |
| REP-01 | 1.0.2 | 复现环境一致性 | 环境 | repro-environment@1.5.0 | 0.40 | 抽样 |
| REP-02 | 1.1.0 | 复现要素完备率 | 要素 | repro-element-coverage@1.3.0 | 0.35 | 强制 |
| REP-03 | 1.1.0 | 复现成功率 | 执行 | repro-success-rate@1.6.0 | 0.25 | 抽样 |

**权重和**：1.00

### 口径要点

- **REP-01 复现环境一致性**：复现环境「说清楚」且「说的=做的」：一半评快照声明的运行环境要素（运行镜像 image_ref、环境锁定文件 env_uri、脚本 script_uri、随机种子 random_seed）齐备比例，一半评声明与实际执行的一致率（镜像按 digest 精确比对，环境按依赖指纹比对；实际画像由执行器回传，未回传时一致率不可评、如实降级）。
  公式：`score = 0.5 × 声明要素齐备率 + 0.5 × 环境一致率（可比项中一致占比）；无可比项或未回传画像时 score = 声明要素齐备率`
  N/A 规则：无复现快照时不可评；实际画像未回传只降级不判不可评（detail 披露 env_match）
- **REP-02 复现要素完备率**：齐备要素数 / 应备要素数。要素集={配方/成分、工艺参数、测试标准、仪器与校准、脚本与代码、随机种子、软件版本、数据快照}。
  公式：`score = present_elements / 8`
  N/A 规则：无复现快照时不可评
- **REP-03 复现成功率**：复现任务中结果落入容差区间的比例（按可复现子集计算；要素不足不判失败，记不可评）。
  公式：`score = succeeded_tasks / evaluable_tasks`
  N/A 规则：无可复现任务、复现执行中或未完成时不可评

## AIU 可用性

| 指标 | 卡版本 | 名称 | 二类 | 算子@版本 | 权重 | 审计 |
| --- | --- | --- | --- | --- | --: | :-: |
| AIU-01 | 1.2.0 | AI 生成检测 | 鉴定 | aiu-gen-detection@2.2.0 | 0.50 | 强制 |
| AIU-02 | 1.1.0 | 标注质量 | 标注 | aiu-annotation-quality@0.9.4 | 0.30 | 抽样 |
| AIU-03 | 1.0.1 | 三类证据一致性 | 一致性 | aiu-evidence-consistency@1.1.0 | 0.20 | 强制 |

**权重和**：1.00

### 口径要点

- **AIU-01 AI 生成检测**：鉴定检测结论的明确与可信程度：score = 1 − 合成概率融合分，融合分越低说明检测支持「真实数据」的结论越强。
  公式：`score = 1 − fusion_score`
  N/A 规则：鉴定未执行、执行中、失败（检测器不可用）或标识与检测结论冲突时不可评
- **AIU-02 标注质量**：标注金标准抽检一致率（一致样本 ÷ 抽检样本）；来源只给准确率/F1 时按加权合成。
  公式：`score = agreed_samples / sampled_items（无计数时 accuracy·w + f1·w）`
  N/A 规则：无标注审计产物（指纹匹配）或缺准确率/F1 摘要时不可评
- **AIU-03 三类证据一致性**：实验记录/计算日志/文献三类证据交叉核验结论的一致比例（partial 计半分，insufficient 剔除分母）；对应条款 TC609-Q4。
  公式：`score = (consistent + 0.5 × partial) / (consistent + partial + inconsistent)`
  N/A 规则：无交叉核验记录、或全部记录证据不足（insufficient）时不可评

## DOC 文档门槛（报告级，不参与加权）

权重列仅为种子校验口径（0.5/0.5）；聚合不参与总分加权。

| 指标 | 卡版本 | 名称 | 二类 | 算子@版本 | 权重 | 审计 |
| --- | --- | --- | --- | --- | --: | :-: |
| DOC-01 | 1.0.1 | 基本信息项齐备 | 基本信息 | doc-basic-info@1.0.0 | 0.50 | 无 |
| DOC-02 | 1.0.1 | 内容特征文档 | 内容特征 | doc-content-coverage@1.0.0 | 0.50 | 无 |

**权重和**：1.00

### 口径要点

- **DOC-01 基本信息项齐备**：文档基本信息项齐备率（标题、材料体系、工艺、测试标准、版本与责任人）。报告级门槛维度，不参与总分加权；DOC < 0.60 报告受限。对应条款 TC609-D1。
  公式：`score = present_basic_fields / required_basic_fields`
  N/A 规则：文档解析产物未接入时不可评（na_rule=missing_document_parse）
- **DOC-02 内容特征文档**：文档内容特征（配方/工艺/性能/结论）章节覆盖与关键字段齐备率。报告级门槛维度，不参与总分加权；DOC < 0.60 报告受限。对应条款 TC609-D2。算子沿用已实现的 doc-content-coverage（原型稿 doc-content-feature 为笔误，契约按此修正）。
  公式：`score = covered_content_sections / required_content_sections`
  N/A 规则：文档解析产物未接入时不可评（na_rule=missing_document_parse）

## 算子分发

`operators.resolve(card)` 先按 `card.operator_id`（目录绑定，含旧字典算子），
缺省回退 `card.indicator_id`（指标别名）。旧字典卡片（tru-proof-coverage、
aiu-template-conformance 等旧算子 ID）与新卡片各自命中各自的实现，历史复算
口径不漂移。旧目录独有算子保留注册：aiu-template-conformance、aiu-structure-rate、
aiu-trainability、aiu-contamination、aiu-modality-alignment、rel-template-conformance、
repro-deviation、gen-usage-compliance 等。
