"""首启种子数据常量（幂等种子由 app/bootstrap.py 落库）。

口径来源（2026-12 收敛，方案一）：
- 算子目录与版本：原型 P-18 的 23 个算子绑定（status=active，契约占位 {"type":"object"}）；
- 指标目录：原型 P-18 的 23 张 published 指标卡（TRU 6 / GEN 3 / REL 6 / REP 3 / AIU 3 / DOC 2）；
  审计级别按原型映射：强制 → mandatory、抽样 → sampled、无 → none；
  DOC 的「门槛」不是审计级别（置 none），报告级门槛由聚合 doc_score < 0.60 表达；
- 卡片版本分配规则：原型版本未被任何既有 (indicator_id, version) 行（含草稿）占用则沿用，
  否则按补丁位递增至首个空闲版本（如原型 1.0.0 冲突 → 1.0.1）；全部 23 张显式写 card_version；
- 配置集：mev.weight.general、mat.gate.general（G1–G5）、mat.tolerance.mech、
  mat.rulepack.superalloy、mev.value_weight.training；
- 指标字典 2026.12.5：23 张已发布指标卡（2026.12.3 收敛口径 + TRU-01/GEN-02/REP-01 口径升级）。
  旧字典 2026.11.1～2026.12.4 与旧卡片只保留在既有部署库中
  （发布即冻结），本种子不再产出。
"""

from __future__ import annotations

from typing import Any

SYSTEM_USER_ID = "00000000-0000-0000-0000-000000000001"
OBJECT_SCHEMA: dict[str, Any] = {"type": "object"}

# ── 算子（operator_id, version, name, dim, entrypoint）───────────────────────


def _op(operator_id: str, version: str, name: str, dim: str) -> dict[str, Any]:
    return {
        "operator_id": operator_id,
        "version": version,
        "name": name,
        "dim_scope": [dim],
        "input_schema": dict(OBJECT_SCHEMA),
        "output_schema": dict(OBJECT_SCHEMA),
        "entrypoint": f"app.operators.{dim.lower()}.{operator_id}:compute",
        "resource_class": "cpu",
        "needs_gpu": False,
        "timeout_seconds": 900,
        "status": "active",
    }


OPERATORS: list[dict[str, Any]] = [
    # 原型 P-18 的 23 个算子绑定；历史算子（tru-proof-coverage、aiu-template-conformance 等）
    # 不在本目录：已部署库中的旧行保留原样，旧字典按旧算子版本复算不受影响。
    _op("tru-lineage-completeness", "1.4.0", "血缘完整率算子", "TRU"),
    _op("tru-credential-coverage", "1.2.1", "来源凭证有效率算子", "TRU"),
    _op("tru-proof-completeness", "1.2.0", "存证完整性算子", "TRU"),
    _op("tru-proof-verifiability", "1.1.0", "存证可验性算子", "TRU"),
    _op("tru-fingerprint-continuity", "1.2.0", "指纹连续性算子", "TRU"),
    _op("tru-org-qualification", "1.0.2", "来源主体资质算子", "TRU"),
    _op("gen-declaration-completeness", "1.1.0", "生成声明完备率算子", "GEN"),
    _op("gen-synthesis-transparency", "1.0.2", "合成占比透明度算子", "GEN"),
    _op("gen-declaration-consistency", "1.0.0", "生成声明一致性算子", "GEN"),
    _op("rel-rule-violation", "2.0.3", "约束规则违反率算子", "REL"),
    _op("rel-reference-deviation", "2.1.0", "参考值偏差算子", "REL"),
    _op("rel-consistency", "1.1.4", "重复测量一致性算子", "REL"),
    _op("rel-outlier", "1.0.3", "离群率算子", "REL"),
    _op("rel-unit-terminology", "1.0.2", "单位与术语规范性算子", "REL"),
    _op("rel-key-field-completeness", "1.2.0", "关键字段完整性算子", "REL"),
    _op("repro-environment", "1.5.0", "复现环境一致性算子", "REP"),
    _op("repro-element-coverage", "1.3.0", "复现要素完备率算子", "REP"),
    _op("repro-success-rate", "1.6.0", "复现成功率算子", "REP"),
    _op("aiu-gen-detection", "2.2.0", "AI 生成检测算子", "AIU"),
    _op("aiu-annotation-quality", "0.9.4", "标注质量算子", "AIU"),
    _op("aiu-evidence-consistency", "1.1.0", "三类证据一致性算子", "AIU"),
    _op("doc-basic-info", "1.0.0", "文档基本信息完备度算子", "DOC"),
    _op("doc-content-coverage", "1.0.0", "文档内容特征完整性算子", "DOC"),
]


# ── 指标卡（原型 P-18，23 张；发布即冻结，改口径须新版本 + 新字典）────────────
# 审计级别：强制 → mandatory、抽样 → sampled、无 → none；DOC「门槛」不是审计级别
# （置 none），报告级门槛由聚合 doc_score < 0.60 表达。default_weight 为维度内建议值
# （五维各和为 1；DOC 0.5/0.5 仅保持「和为 1」的种子校验，聚合不参与总分加权）。
_INDICATOR_META: list[dict[str, Any]] = [
    # ── TRU（6 张）──
    {
        "indicator_id": "TRU-01",
        "dim_l1": "TRU",
        "dim_l2": "血缘与事件",
        "name": "血缘完整率",
        "definition": "数据集从采集到发布全生命周期内，关键血缘事件按权重折算后的登记完整程度；"
        "人工补录事件因缺少参数快照，权重减半并计入指纹连续性扣分。",
        "formula": "score = sum_i(w_i * present_i) / sum_i(w_i * expected_i)；"
        "w：collect/parse/transform/annotate/evaluate/authorize/publish=1.0（人工补录 0.5）",
        "operator": ("tru-lineage-completeness", "1.4.0"),
        "card_version": "1.2.0",
        "thresholds": {"excellent": 0.95, "good": 0.85, "pass": 0.70},
        "na_rule": "数据集未接入血缘上报（事件流为空）记 N/A：不计权，按维度重归一化；"
        "同一数据集连续两次已完成评价均为 N/A 时，下一次评价强制记 0 分并通知节点管理员，"
        "中间任一次可评即清零（按评价任务计数，携带行不算）",
        "default_weight": "0.2500",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "TRU-02",
        "dim_l1": "TRU",
        "dim_l2": "凭证",
        "name": "来源凭证有效率",
        "definition": "数据集与节点名下凭证中，可解析、未吊销、未过期（或长期有效）的有效凭证比例。",
        "formula": "score = valid_credentials / total_credentials",
        "operator": ("tru-credential-coverage", "1.2.1"),
        "card_version": "1.0.1",  # 原型 1.0.0 与已发布旧行冲突，按补丁位递增
        "thresholds": {"excellent": 0.98, "good": 0.90, "pass": 0.75},
        "na_rule": "名下无任何凭证登记时不可评（等待凭证登记或验签）",
        "default_weight": "0.2000",
        "audit_level": "mandatory",
    },
    {
        "indicator_id": "TRU-03",
        "dim_l1": "TRU",
        "dim_l2": "存证",
        "name": "存证完整性",
        "definition": "该数据集血缘事件中已锚定存证（proof_seq 非空）的比例。",
        "formula": "score = anchored_events / total_events",
        "operator": ("tru-proof-completeness", "1.2.0"),
        "card_version": "1.2.0",
        "thresholds": {"excellent": 1.0, "good": 0.98, "pass": 0.90},
        "na_rule": "血缘事件流为空时不可评",
        "default_weight": "0.2000",
        "audit_level": "mandatory",
    },
    {
        "indicator_id": "TRU-04",
        "dim_l1": "TRU",
        "dim_l2": "存证",
        "name": "存证可验性",
        "definition": "数据级存证包中通过验签（verify_status=pass）的比例；fail/expired 视为不可验。",
        "formula": "score = verified_proofs / total_proofs",
        "operator": ("tru-proof-verifiability", "1.1.0"),
        "card_version": "1.1.0",
        "thresholds": {"excellent": 1.0, "good": 0.98, "pass": 0.90},
        "na_rule": "无数据级存证记录时不可评（等待存证或验签回写）",
        "default_weight": "0.1500",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "TRU-05",
        "dim_l1": "TRU",
        "dim_l2": "指纹",
        "name": "指纹连续性",
        "definition": "相邻血缘边输入/输出指纹衔接一致的比例；断链或指纹不一致直接计为断裂。",
        "formula": "score = linked_fingerprint_edges / total_fingerprint_edges（= 1 − 断点比例）",
        "operator": ("tru-fingerprint-continuity", "1.2.0"),
        "card_version": "1.0.0",
        "thresholds": {"excellent": 1.0, "good": 0.98, "pass": 0.95},
        "na_rule": "血缘边数 < 2 时不可评",
        "default_weight": "0.1000",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "TRU-06",
        "dim_l1": "TRU",
        "dim_l2": "资质",
        "name": "来源主体资质",
        "definition": "数据集与节点名下 org_qualification 类型资质凭证的有效（未吊销且未过期）比例。",
        "formula": "score = valid_org_qualifications / total_org_qualifications",
        "operator": ("tru-org-qualification", "1.0.2"),
        "card_version": "1.0.0",
        "thresholds": {"excellent": 0.98, "good": 0.90, "pass": 0.75},
        "na_rule": "名下无资质凭证登记时不可评（等待资质登记）",
        "default_weight": "0.1000",
        "audit_level": "sampled",
    },
    # ── GEN（3 张）──
    {
        "indicator_id": "GEN-01",
        "dim_l1": "GEN",
        "dim_l2": "声明",
        "name": "生成声明完备率",
        "definition": "生成内容项中已具备合规 AI 生成声明（显式/隐式标识核验通过）的比例；"
        "一期取最新鉴定的标识核验合规率。",
        "formula": "score = declared_items / generated_items（一期 = label_check 合规率）",
        "operator": ("gen-declaration-completeness", "1.1.0"),
        "card_version": "1.1.0",
        "thresholds": {"excellent": 1.0, "good": 0.95, "pass": 0.80},
        "na_rule": "数据集未执行生成鉴定、鉴定执行中或失败时不可评",
        "default_weight": "0.4000",
        "audit_level": "mandatory",
    },
    {
        "indicator_id": "GEN-02",
        "dim_l1": "GEN",
        "dim_l2": "透明度",
        "name": "合成占比透明度",
        "definition": "申报合成占比与检出占比的偏差，偏差越小越透明。申报随数据快照"
        " metadata.declared_synthesis_ratio 上报，检出取最新鉴定 synthetic_ratio；"
        "未申报时以鉴定融合分档为代理口径（1.1.0 起收录原型公式，证据驱动切换）。",
        "formula": "score = 1 − min(1, |declared − detected| / max(declared, 0.01))；"
        "无申报时 fusion ≤0.20→0.95、≤0.40→0.80、≤0.65→0.65、>0.65→0.30",
        "operator": ("gen-synthesis-transparency", "1.0.2"),
        "card_version": "1.1.0",
        "thresholds": {"excellent": 0.90, "good": 0.75, "pass": 0.60},
        "na_rule": "无鉴定融合分、鉴定失败或标识与检测结论冲突时不可评；"
        "有申报但检出无 synthetic_ratio 时不可评（缺对账面）",
        "default_weight": "0.3500",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "GEN-03",
        "dim_l1": "GEN",
        "dim_l2": "一致性",
        "name": "生成声明一致性",
        "definition": "声明面（标识核验合规率）与检出面（合成概率融合分）的一致程度；"
        "两者结论冲突（verdict=conflict）计 0 分并转人工复核。",
        "formula": "score = 1 − |label_compliance − fusion_score|；verdict=conflict → 0",
        "operator": ("gen-declaration-consistency", "1.0.0"),
        "card_version": "1.0.1",  # 原型 1.0.0 被历史草稿行占用，按补丁位递增
        "thresholds": {"excellent": 0.90, "good": 0.75, "pass": 0.60},
        "na_rule": "缺声明面或检出面（鉴定未产出标识核验或融合分）时不可评",
        "default_weight": "0.2500",
        "audit_level": "mandatory",
    },
    # ── REL（6 张）──
    {
        "indicator_id": "REL-01",
        "dim_l1": "REL",
        "dim_l2": "规则",
        "name": "约束规则违反率",
        "definition": "通过领域规则集（物理/冶金约束）校验的记录比例；只统计约束族违规，"
        "偏离/离群/单位类分别归 REL-02/04/05，避免维度内重复扣分。",
        "formula": "score = 1 − violation_count / checked_records",
        "operator": ("rel-rule-violation", "2.0.3"),
        "card_version": "1.1.0",
        "thresholds": {"excellent": 0.99, "good": 0.95, "pass": 0.85},
        "na_rule": "无适用领域规则包或校核未完成时不可评",
        "default_weight": "0.2500",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "REL-02",
        "dim_l1": "REL",
        "dim_l2": "参考值",
        "name": "参考值偏差",
        "definition": "与标准参考值库的归一化平均绝对偏差 MAD_norm = mean(|x−x_ref|/σ_ref)；"
        "σ_ref 取标准不确定度或文献散布。",
        "formula": "score = 1 / (1 + MAD_norm)",
        "operator": ("rel-reference-deviation", "2.1.0"),
        "card_version": "1.0.1",  # 原型 1.0.0 与已发布旧行冲突，按补丁位递增
        "thresholds": {"excellent": 0.80, "good": 0.65, "pass": 0.50},
        "na_rule": "参考值库无对应牌号/属性、缺不确定度或无可比样本时不可评",
        "default_weight": "0.2000",
        "audit_level": "mandatory",
    },
    {
        "indicator_id": "REL-03",
        "dim_l1": "REL",
        "dim_l2": "统计",
        "name": "重复测量一致性",
        "definition": "平行样/重复实验中，同组任意两样落在重复性限内的比例。",
        "formula": "score = within_r_pairs / total_pairs",
        "operator": ("rel-consistency", "1.1.4"),
        "card_version": "1.0.1",  # 原型 1.0.0 与已发布旧行冲突，按补丁位递增
        "thresholds": {"excellent": 0.95, "good": 0.85, "pass": 0.70},
        "na_rule": "无重复测量记录（同组少于 2 条）或规则包未定义重复测量规则时不可评",
        "default_weight": "0.1500",
        "audit_level": "none",
    },
    {
        "indicator_id": "REL-04",
        "dim_l1": "REL",
        "dim_l2": "统计",
        "name": "离群率",
        "definition": "稳健离群检测（median ± sigma·1.4826·MAD）标记比例，越低越好。",
        "formula": "score = 1 − outlier_ratio",
        "operator": ("rel-outlier", "1.0.3"),
        "card_version": "1.0.1",  # 原型 1.0.0 与已发布旧行冲突，按补丁位递增
        "thresholds": {"excellent": 0.98, "good": 0.95, "pass": 0.90},
        "na_rule": "有效数值记录 < 8 条时不做离群判定，记不可评",
        "default_weight": "0.1500",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "REL-05",
        "dim_l1": "REL",
        "dim_l2": "单位与术语",
        "name": "单位与术语规范性",
        "definition": "单位可解析且与规则声明单位一致的字段比例（单位先经本体/本地别名表归一）；"
        "对应条款 TC609-Q7（正式文本待核对，台账保持 pending）。术语归一随词表扩展。",
        "formula": "score = normalized_fields / total_fields",
        "operator": ("rel-unit-terminology", "1.0.2"),
        "card_version": "1.0.1",  # 原型 1.0.0 与已发布旧行冲突，按补丁位递增
        "thresholds": {"excellent": 1.0, "good": 0.98, "pass": 0.90},
        "na_rule": "规则包未声明单位规范规则或无数值型字段的单位可校验时不可评",
        "default_weight": "0.1500",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "REL-06",
        "dim_l1": "REL",
        "dim_l2": "完整性",
        "name": "关键字段完整性",
        "definition": "表格快照记录中关键字段（规则包 required/not_null 约束字段）全部非空的比例；对应条款 TC609-Q3。",
        "formula": "score = complete_records / total_records",
        "operator": ("rel-key-field-completeness", "1.2.0"),
        "card_version": "1.0.1",  # 原型 1.0.0 与已发布旧行冲突，按补丁位递增
        "thresholds": {"excellent": 1.0, "good": 0.98, "pass": 0.90},
        "na_rule": "无表格快照或规则包未定义关键字段约束时不可评（补配置即可评）",
        "default_weight": "0.1000",
        "audit_level": "mandatory",
    },
    # ── REP（3 张）──
    {
        "indicator_id": "REP-01",
        "dim_l1": "REP",
        "dim_l2": "环境",
        "name": "复现环境一致性",
        "definition": "复现环境「说清楚」且「说的=做的」：一半评快照声明的运行环境要素"
        "（运行镜像 image_ref、环境锁定文件 env_uri、脚本 script_uri、随机种子 random_seed）齐备比例，"
        "一半评声明与实际执行的一致率（镜像按 digest 精确比对，环境按依赖指纹比对；"
        "实际画像由执行器回传，未回传时一致率不可评、如实降级）。",
        "formula": "score = 0.5 × 声明要素齐备率 + 0.5 × 环境一致率（可比项中一致占比）；"
        "无可比项或未回传画像时 score = 声明要素齐备率",
        "operator": ("repro-environment", "1.5.0"),
        "card_version": "1.0.2",  # 1.0.1 为声明齐备率口径；1.0.2 起接入声明-实际强校验
        "thresholds": {"excellent": 1.0, "good": 0.75, "pass": 0.50},
        "na_rule": "无复现快照时不可评；实际画像未回传只降级不判不可评（detail 披露 env_match）",
        "default_weight": "0.4000",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "REP-02",
        "dim_l1": "REP",
        "dim_l2": "要素",
        "name": "复现要素完备率",
        "definition": "齐备要素数 / 应备要素数。要素集={配方/成分、工艺参数、测试标准、仪器与校准、"
        "脚本与代码、随机种子、软件版本、数据快照}。",
        "formula": "score = present_elements / 8",
        "operator": ("repro-element-coverage", "1.3.0"),
        "card_version": "1.1.0",
        "thresholds": {"excellent": 0.95, "good": 0.80, "pass": 0.60},
        "na_rule": "无复现快照时不可评",
        "default_weight": "0.3500",
        "audit_level": "mandatory",
    },
    {
        "indicator_id": "REP-03",
        "dim_l1": "REP",
        "dim_l2": "执行",
        "name": "复现成功率",
        "definition": "复现任务中结果落入容差区间的比例（按可复现子集计算；要素不足不判失败，记不可评）。",
        "formula": "score = succeeded_tasks / evaluable_tasks",
        "operator": ("repro-success-rate", "1.6.0"),
        "card_version": "1.1.0",
        "thresholds": {"excellent": 0.90, "good": 0.75, "pass": 0.60},
        "na_rule": "无可复现任务、复现执行中或未完成时不可评",
        "default_weight": "0.2500",
        "audit_level": "sampled",
    },
    # ── AIU（3 张）──
    {
        "indicator_id": "AIU-01",
        "dim_l1": "AIU",
        "dim_l2": "鉴定",
        "name": "AI 生成检测",
        "definition": "鉴定检测结论的明确与可信程度：score = 1 − 合成概率融合分，"
        "融合分越低说明检测支持「真实数据」的结论越强。",
        "formula": "score = 1 − fusion_score",
        "operator": ("aiu-gen-detection", "2.2.0"),
        "card_version": "1.2.0",
        "thresholds": {"excellent": 0.80, "good": 0.60, "pass": 0.35},
        "na_rule": "鉴定未执行、执行中、失败（检测器不可用）或标识与检测结论冲突时不可评",
        "default_weight": "0.5000",
        "audit_level": "mandatory",
    },
    {
        "indicator_id": "AIU-02",
        "dim_l1": "AIU",
        "dim_l2": "标注",
        "name": "标注质量",
        "definition": "标注金标准抽检一致率（一致样本 ÷ 抽检样本）；来源只给准确率/F1 时按加权合成。",
        "formula": "score = agreed_samples / sampled_items（无计数时 accuracy·w + f1·w）",
        "operator": ("aiu-annotation-quality", "0.9.4"),
        "card_version": "1.1.0",
        "thresholds": {"excellent": 0.95, "good": 0.85, "pass": 0.70},
        "na_rule": "无标注审计产物（指纹匹配）或缺准确率/F1 摘要时不可评",
        "default_weight": "0.3000",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "AIU-03",
        "dim_l1": "AIU",
        "dim_l2": "一致性",
        "name": "三类证据一致性",
        "definition": "实验记录/计算日志/文献三类证据交叉核验结论的一致比例（partial 计半分，"
        "insufficient 剔除分母）；对应条款 TC609-Q4。",
        "formula": "score = (consistent + 0.5 × partial) / (consistent + partial + inconsistent)",
        "operator": ("aiu-evidence-consistency", "1.1.0"),
        "card_version": "1.0.1",  # 原型 1.0.0 与已发布旧行冲突，按补丁位递增
        "thresholds": {"excellent": 0.95, "good": 0.85, "pass": 0.70},
        "na_rule": "无交叉核验记录、或全部记录证据不足（insufficient）时不可评",
        "default_weight": "0.2000",
        "audit_level": "mandatory",
    },
    # ── DOC（2 张，报告级门槛：不参与总分加权，doc_score < 0.60 报告受限）──
    {
        "indicator_id": "DOC-01",
        "dim_l1": "DOC",
        "dim_l2": "基本信息",
        "name": "基本信息项齐备",
        "definition": "文档基本信息项齐备率（标题、材料体系、工艺、测试标准、版本与责任人）。"
        "报告级门槛维度，不参与总分加权；DOC < 0.60 报告受限。对应条款 TC609-D1。",
        "formula": "score = present_basic_fields / required_basic_fields",
        "operator": ("doc-basic-info", "1.0.0"),
        "card_version": "1.0.1",  # 原型 1.0.0 与已发布旧行冲突，按补丁位递增
        "thresholds": {"excellent": 0.90, "good": 0.75, "pass": 0.60},
        "na_rule": "文档解析产物未接入时不可评（na_rule=missing_document_parse）",
        "default_weight": "0.5000",
        "audit_level": "none",
        "evaluation_level": "dataset",
        "sampling_mode": "full",
    },
    {
        "indicator_id": "DOC-02",
        "dim_l1": "DOC",
        "dim_l2": "内容特征",
        "name": "内容特征文档",
        "definition": "文档内容特征（配方/工艺/性能/结论）章节覆盖与关键字段齐备率。"
        "报告级门槛维度，不参与总分加权；DOC < 0.60 报告受限。对应条款 TC609-D2。"
        "算子沿用已实现的 doc-content-coverage（原型稿 doc-content-feature 为笔误，契约按此修正）。",
        "formula": "score = covered_content_sections / required_content_sections",
        "operator": ("doc-content-coverage", "1.0.0"),
        "card_version": "1.0.1",  # 原型 1.0.0 与已发布旧行冲突，按补丁位递增
        "thresholds": {"excellent": 0.90, "good": 0.75, "pass": 0.60},
        "na_rule": "文档解析产物未接入时不可评（na_rule=missing_document_parse）",
        "default_weight": "0.5000",
        "audit_level": "none",
        "evaluation_level": "dataset",
        "sampling_mode": "full",
    },
]

INDICATOR_CARD_VERSION = "1.0.0"  # 卡片版本缺省值；23 张新卡全部显式写 card_version，此缺省仅兜底


def indicator_cards() -> list[dict[str, Any]]:
    """展开为可落库的指标卡字典。

    卡片版本缺省取 ``INDICATOR_CARD_VERSION``，单张卡需要独立演进时在 meta 里写
    ``card_version``；这样新增或修订一张卡不必把其余卡整体复制成新版本。
    23 张原型卡的版本分配规则见模块 docstring（原型版本冲突 → 补丁位递增）。
    """
    from decimal import Decimal

    cards: list[dict[str, Any]] = []
    for meta in _INDICATOR_META:
        operator = meta["operator"]
        cards.append(
            {
                "indicator_id": meta["indicator_id"],
                "version": meta.get("card_version", INDICATOR_CARD_VERSION),
                "dim_l1": meta["dim_l1"],
                "dim_l2": meta["dim_l2"],
                "name": meta["name"],
                "definition": meta["definition"],
                "formula": meta["formula"],
                "operator_id": operator[0] if operator else None,
                "operator_version": operator[1] if operator else None,
                "inputs": [],
                "value_domain": {"type": "range", "min": 0, "max": 1},
                "thresholds": meta["thresholds"],
                "na_rule": meta["na_rule"],
                "default_weight": Decimal(meta["default_weight"]),
                "is_key": bool(meta.get("is_key", False)),
                "evaluation_level": meta.get("evaluation_level", "dataset"),
                "sampling_mode": meta.get("sampling_mode", "full"),
                "applicability": meta.get("applicability"),
                "audit_level": meta["audit_level"],
                "status": meta.get("status", "published"),
            }
        )
    return cards


# ── 配置集 ────────────────────────────────────────────────
WEIGHT_GENERAL: dict[str, Any] = {
    "profile_type": "weight",
    "profile_id": "mev.weight.general",
    "version": "1.0.0",
    "domain": None,
    "scenario": None,
    "change_note": "默认维度权重（详细设计 §7.3 建议值）",
    "payload": {"TRU": 0.25, "REL": 0.25, "AIU": 0.20, "REP": 0.15, "GEN": 0.15},
}

GATE_GENERAL: dict[str, Any] = {
    "profile_type": "gate",
    "profile_id": "mat.gate.general",
    "version": "1.0.0",
    "domain": None,
    "scenario": None,
    "change_note": "通用五门控（需求梳理 §5.4）；G3–G5 占比阈值为占位值，待评审",
    "payload": {
        "gates": [
            {
                "id": "G1",
                "name": "凭证伪造",
                "conditions": {"all": [{"metric": "credentials.invalid_count", "op": ">", "value": 0}]},
            },
            {
                "id": "G2",
                "name": "标识篡改",
                "conditions": {
                    "any": [
                        {"metric": "fingerprint.mismatch", "op": "==", "value": True},
                        {"metric": "label.tampered", "op": "==", "value": True},
                    ]
                },
            },
            {
                "id": "G3",
                "name": "数据造假",
                "conditions": {
                    "all": [
                        {"metric": "data.duplicate_ratio", "op": ">", "value": 0.2},
                        {"metric": "repro.out_of_tolerance_rate", "op": ">", "value": 0.3},
                    ]
                },
            },
            {
                "id": "G4",
                "name": "成规模泄漏污染",
                "conditions": {
                    "any": [
                        {"metric": "benchmark.overlap_ratio", "op": ">", "value": 0.2},
                        {"metric": "sensitive.hit_ratio", "op": ">", "value": 0.3},
                    ]
                },
            },
            {
                "id": "G5",
                "name": "权属违规",
                "conditions": {
                    "any": [
                        {"metric": "authz.missing", "op": "==", "value": True},
                        {"metric": "authz.out_of_scope", "op": "==", "value": True},
                    ]
                },
            },
        ]
    },
}

TOLERANCE_MECH: dict[str, Any] = {
    "profile_type": "tolerance",
    "profile_id": "mat.tolerance.mech",
    "version": "1.1",
    "domain": None,
    "scenario": None,
    "change_note": "力学性能复现容差 ±5% 相对偏差",
    "payload": {
        "tolerance_pct": 5.0,
        "mode": "relative",
        "applies_to": ["mechanical_performance"],
    },
}

RULEPACK_SUPERALLOY: dict[str, Any] = {
    "profile_type": "rule_set",
    "profile_id": "mat.rulepack.superalloy",
    "version": "1.3.0",
    "domain": "superalloy",
    "scenario": None,
    "change_note": "高温合金领域规则包（示例规则两条）",
    "payload": {
        "rules": [
            {
                "id": "R-REL-01-07",
                "severity": "error",
                "kind": "range",
                "field": "composition.total",
                "condition": {"op": "between", "min": 99.0, "max": 101.0, "unit": "wt%"},
            },
            {
                "id": "R-REL-02-03",
                "severity": "warning",
                "kind": "reference_dev",
                "field": "tensile_strength",
                "condition": {"op": "mad_norm_lt", "sigma": 3.0, "reference": "standard_range"},
            },
        ]
    },
}

RULEPACK_ALUMINUM: dict[str, Any] = {
    "profile_type": "rule_set",
    "profile_id": "mat.rulepack.aluminum",
    "version": "1.0.0",
    "domain": "aluminum",
    "scenario": None,
    "change_note": "铝合金领域规则包（成分约束 + 力学性能区间 + 关键字段）",
    "payload": {
        "rules": [
            {
                "id": "R-AL-COMP-01",
                "severity": "error",
                "kind": "range",
                "field": "composition.total",
                "condition": {"op": "between", "min": 99.0, "max": 101.0, "unit": "wt%"},
            },
            {
                "id": "R-AL-COMP-02",
                "severity": "error",
                "kind": "range",
                "field": "composition.Si",
                "condition": {"op": "between", "min": 0.0, "max": 14.0, "unit": "wt%"},
            },
            {
                "id": "R-AL-COMP-03",
                "severity": "error",
                "kind": "range",
                "field": "composition.Cu",
                "condition": {"op": "between", "min": 0.0, "max": 7.0, "unit": "wt%"},
            },
            {
                "id": "R-AL-MECH-01",
                "severity": "warning",
                "kind": "range",
                "field": "tensile_strength",
                "condition": {"op": "between", "min": 50.0, "max": 800.0, "unit": "MPa"},
            },
            {
                "id": "R-AL-MECH-02",
                "severity": "warning",
                "kind": "range",
                "field": "elongation",
                "condition": {"op": "between", "min": 0.5, "max": 50.0, "unit": "%"},
            },
            {
                "id": "R-AL-REQ-01",
                "severity": "error",
                "kind": "constraint",
                "field": "alloy_designation",
                "condition": {"op": "required"},
            },
            {
                "id": "R-AL-REQ-02",
                "severity": "error",
                "kind": "constraint",
                "field": "heat_treatment",
                "condition": {"op": "required"},
            },
            {
                "id": "R-AL-DENS-01",
                "severity": "warning",
                "kind": "range",
                "field": "density",
                "condition": {"op": "between", "min": 2.5, "max": 3.2, "unit": "g/cm³"},
            },
        ]
    },
}

RULEPACK_TITANIUM: dict[str, Any] = {
    "profile_type": "rule_set",
    "profile_id": "mat.rulepack.titanium",
    "version": "1.0.0",
    "domain": "titanium",
    "scenario": None,
    "change_note": "钛合金领域规则包（成分约束 + 力学性能区间 + 关键字段）",
    "payload": {
        "rules": [
            {
                "id": "R-TI-COMP-01",
                "severity": "error",
                "kind": "range",
                "field": "composition.total",
                "condition": {"op": "between", "min": 99.0, "max": 101.0, "unit": "wt%"},
            },
            {
                "id": "R-TI-COMP-02",
                "severity": "error",
                "kind": "range",
                "field": "composition.Al",
                "condition": {"op": "between", "min": 0.0, "max": 9.0, "unit": "wt%"},
            },
            {
                "id": "R-TI-COMP-03",
                "severity": "error",
                "kind": "range",
                "field": "composition.V",
                "condition": {"op": "between", "min": 0.0, "max": 16.0, "unit": "wt%"},
            },
            {
                "id": "R-TI-COMP-04",
                "severity": "warning",
                "kind": "range",
                "field": "composition.O",
                "condition": {"op": "between", "min": 0.0, "max": 0.40, "unit": "wt%"},
            },
            {
                "id": "R-TI-MECH-01",
                "severity": "warning",
                "kind": "range",
                "field": "tensile_strength",
                "condition": {"op": "between", "min": 300.0, "max": 1600.0, "unit": "MPa"},
            },
            {
                "id": "R-TI-MECH-02",
                "severity": "warning",
                "kind": "range",
                "field": "yield_strength",
                "condition": {"op": "between", "min": 200.0, "max": 1500.0, "unit": "MPa"},
            },
            {
                "id": "R-TI-REQ-01",
                "severity": "error",
                "kind": "constraint",
                "field": "alloy_designation",
                "condition": {"op": "required"},
            },
            {
                "id": "R-TI-REQ-02",
                "severity": "error",
                "kind": "constraint",
                "field": "microstructure",
                "condition": {"op": "required"},
            },
            {
                "id": "R-TI-DENS-01",
                "severity": "warning",
                "kind": "range",
                "field": "density",
                "condition": {"op": "between", "min": 3.8, "max": 5.2, "unit": "g/cm³"},
            },
        ]
    },
}

RULEPACK_COMPOSITE: dict[str, Any] = {
    "profile_type": "rule_set",
    "profile_id": "mat.rulepack.composite",
    "version": "1.0.0",
    "domain": "composite",
    "scenario": None,
    "change_note": "纤维复合材料领域规则包（铺层参数 + 力学区间 + 关键字段）",
    "payload": {
        "rules": [
            {
                "id": "R-CF-FIB-01",
                "severity": "error",
                "kind": "range",
                "field": "fiber_volume_fraction",
                "condition": {"op": "between", "min": 20.0, "max": 80.0, "unit": "%"},
            },
            {
                "id": "R-CF-FIB-02",
                "severity": "error",
                "kind": "range",
                "field": "void_content",
                "condition": {"op": "between", "min": 0.0, "max": 5.0, "unit": "%"},
            },
            {
                "id": "R-CF-MECH-01",
                "severity": "warning",
                "kind": "range",
                "field": "tensile_strength",
                "condition": {"op": "between", "min": 100.0, "max": 6000.0, "unit": "MPa"},
            },
            {
                "id": "R-CF-MECH-02",
                "severity": "warning",
                "kind": "range",
                "field": "interlaminar_shear_strength",
                "condition": {"op": "between", "min": 20.0, "max": 200.0, "unit": "MPa"},
            },
            {
                "id": "R-CF-REQ-01",
                "severity": "error",
                "kind": "constraint",
                "field": "fiber_type",
                "condition": {"op": "required"},
            },
            {
                "id": "R-CF-REQ-02",
                "severity": "error",
                "kind": "constraint",
                "field": "matrix_type",
                "condition": {"op": "required"},
            },
            {
                "id": "R-CF-REQ-03",
                "severity": "error",
                "kind": "constraint",
                "field": "layup_sequence",
                "condition": {"op": "required"},
            },
            {
                "id": "R-CF-REQ-04",
                "severity": "error",
                "kind": "constraint",
                "field": "curing_process",
                "condition": {"op": "required"},
            },
        ]
    },
}

VALUE_WEIGHT_TRAINING: dict[str, Any] = {
    "profile_type": "value_weight",
    "profile_id": "mev.value_weight.training",
    "version": "1.0.0",
    "domain": None,
    "scenario": "training",
    "change_note": "训练场景价值七维权重",
    "payload": {
        "scarcity": 0.10,
        "demand": 0.15,
        "coverage": 0.15,
        "reuse": 0.10,
        "enablement": 0.30,
        "rights_clarity": 0.10,
        "econ_ref": 0.10,
    },
}

DETECTOR_GENERAL: dict[str, Any] = {
    "profile_type": "detector",
    "profile_id": "mat.detector.general",
    "version": "1.0.0",
    "domain": None,
    "scenario": None,
    "change_note": "通用检测器组合（一期：数值统计三探针；文本探针随 LLM 直连与数据快照面启用）",
    "payload": {
        "detectors": [
            {"detector_id": "numeric-distribution-anomaly", "enabled": True, "category": "statistical"},
            {"detector_id": "numeric-simulation-signature", "enabled": True, "category": "statistical"},
            {"detector_id": "numeric-repro-consistency", "enabled": True, "category": "statistical"},
            {"detector_id": "text-style-probe", "enabled": True, "category": "model_based"},
            {"detector_id": "text-perplexity-probe", "enabled": True, "category": "model_based"},
            {"detector_id": "text-watermark-verify", "enabled": False, "category": "watermark"},
        ],
        "fusion": {
            "method": "weighted_logit",
            "category_weights": {"model_based": 0.5, "statistical": 0.3, "watermark": 0.2},
        },
        "verdict_bands": {"no_sign": 0.35, "suspected": 0.60, "likely": 0.80},
    },
}

CONFIG_PROFILES: list[dict[str, Any]] = [
    WEIGHT_GENERAL,
    GATE_GENERAL,
    TOLERANCE_MECH,
    RULEPACK_SUPERALLOY,
    RULEPACK_ALUMINUM,
    RULEPACK_TITANIUM,
    RULEPACK_COMPOSITE,
    VALUE_WEIGHT_TRAINING,
    DETECTOR_GENERAL,
]

# ── P0-1 参考值库种子（常用牌号力学性能，来源标注 GB/AMS/HB 标准）────────
# 每条：(domain, material_system, property, value, uncertainty, unit, template_field, source_ref)
REFERENCE_VALUES: list[tuple[str, str, str, float, float, str, str, str]] = [
    # 铝合金
    ("aluminum", "6061-T6", "tensile_strength", 310.0, 12.0, "MPa", "tensile_strength", "GB/T 3191-2020"),
    ("aluminum", "6061-T6", "yield_strength", 276.0, 10.0, "MPa", "yield_strength", "GB/T 3191-2020"),
    ("aluminum", "6061-T6", "elongation", 12.0, 1.5, "%", "elongation", "GB/T 3191-2020"),
    ("aluminum", "7075-T6", "tensile_strength", 572.0, 20.0, "MPa", "tensile_strength", "AMS 4045"),
    ("aluminum", "7075-T6", "yield_strength", 503.0, 18.0, "MPa", "yield_strength", "AMS 4045"),
    ("aluminum", "7075-T6", "elongation", 11.0, 1.0, "%", "elongation", "AMS 4045"),
    ("aluminum", "2024-T4", "tensile_strength", 469.0, 15.0, "MPa", "tensile_strength", "AMS 4037"),
    ("aluminum", "2024-T4", "yield_strength", 324.0, 12.0, "MPa", "yield_strength", "AMS 4037"),
    # 钛合金
    ("titanium", "TC4", "tensile_strength", 950.0, 30.0, "MPa", "tensile_strength", "GB/T 3621-2022"),
    ("titanium", "TC4", "yield_strength", 880.0, 25.0, "MPa", "yield_strength", "GB/T 3621-2022"),
    ("titanium", "TC4", "elongation", 14.0, 1.5, "%", "elongation", "GB/T 3621-2022"),
    ("titanium", "TC11", "tensile_strength", 1030.0, 35.0, "MPa", "tensile_strength", "GJB 2218A"),
    ("titanium", "TC11", "yield_strength", 930.0, 30.0, "MPa", "yield_strength", "GJB 2218A"),
    ("titanium", "TA15", "tensile_strength", 930.0, 30.0, "MPa", "tensile_strength", "GB/T 3621-2022"),
    # 高温合金（补充）
    ("superalloy", "GH4169", "tensile_strength", 1270.0, 40.0, "MPa", "tensile_strength", "GB/T 14993-2014"),
    ("superalloy", "GH4169", "yield_strength", 1030.0, 35.0, "MPa", "yield_strength", "GB/T 14993-2014"),
    ("superalloy", "GH4169", "elongation", 12.0, 1.0, "%", "elongation", "GB/T 14993-2014"),
    ("superalloy", "GH3536", "tensile_strength", 795.0, 25.0, "MPa", "tensile_strength", "GB/T 14992-2005"),
    ("superalloy", "GH3536", "yield_strength", 350.0, 15.0, "MPa", "yield_strength", "GB/T 14992-2005"),
    # 钢铁（补充）
    ("steel", "Q690D", "tensile_strength", 770.0, 25.0, "MPa", "tensile_strength", "GB/T 1591-2018"),
    ("steel", "Q690D", "yield_strength", 690.0, 20.0, "MPa", "yield_strength", "GB/T 1591-2018"),
    ("steel", "Q550D", "tensile_strength", 650.0, 20.0, "MPa", "tensile_strength", "GB/T 1591-2018"),
    ("steel", "Q550D", "yield_strength", 550.0, 18.0, "MPa", "yield_strength", "GB/T 1591-2018"),
    # 纤维复合材料
    ("composite", "T300/epoxy", "tensile_strength", 1800.0, 60.0, "MPa", "tensile_strength", "HB 7404-1996"),
    ("composite", "T700/epoxy", "tensile_strength", 2500.0, 80.0, "MPa", "tensile_strength", "HB 7404-1996"),
    (
        "composite",
        "T300/epoxy",
        "interlaminar_shear_strength",
        80.0,
        5.0,
        "MPa",
        "interlaminar_shear_strength",
        "HB 7404-1996",
    ),
]

DICT_VERSION = "2026.12.5"
DICT_NOTE = (
    "第六版指标字典：REP-01@1.0.2（复现环境声明-实际强校验，执行器回传实际画像后启用一致率比对），"
    "其余 22 张沿用 2026.12.4 版本；旧字典保留只读"
)


def dict_cards() -> list[dict[str, str]]:
    """字典快照：全部 published 指标卡（当前为 23 张，按原型 P-18 口径点名版本）。"""
    return [
        {"indicator_id": c["indicator_id"], "version": c["version"]}
        for c in indicator_cards()
        if c["status"] == "published"
    ]


# ── P-19 标准条款台账种子（TC609-5-2025-04 / 2025-04）───────────────────────
# 15 条 mapped 的映射取自 P-19 设计稿；source_ref 标注“设计稿待核对”，不预置 verified。
# TC609-Q7/Q8 保持 pending（正式文本未核对），页面整行锁定。
CLAUSE_STANDARD_ID = "TC609-5-2025-04"
CLAUSE_STANDARD_VERSION = "2025-04"
CLAUSE_DRAFT_SOURCE = "设计稿 P-19（正式文本待核对）"
CLAUSE_DRAFT_NOTE = "映射依据 P-19 设计稿；正式文本核对后置 verified"
CLAUSE_PENDING_NOTE = "待正式文本核对；核对前禁止映射与报告引用"

CLAUSES: list[dict[str, Any]] = [
    {
        "clause_id": "TC609-D1",
        "dimension": "document",
        "sub_indicator": "基本信息",
        "intent": "基本信息项齐备",
        "primary": ["DOC-01"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-D2",
        "dimension": "document",
        "sub_indicator": "内容特征",
        "intent": "文档含内容特征描述",
        "primary": ["DOC-02"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-D3",
        "dimension": "document",
        "sub_indicator": "格式规范",
        "intent": "文件格式与命名符合规范",
        "primary": ["DOC-04"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-D4",
        "dimension": "document",
        "sub_indicator": "更新记录",
        "intent": "版本变更可追溯",
        "primary": ["TRU-05"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-Q1",
        "dimension": "data_quality",
        "sub_indicator": "字段规范",
        "intent": "字段命名与类型符合字典",
        "primary": ["REL-01"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-Q2",
        "dimension": "data_quality",
        "sub_indicator": "取值范围",
        "intent": "数值落在物理合理区间",
        "primary": ["REL-03"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-Q3",
        "dimension": "data_quality",
        "sub_indicator": "完整性",
        "intent": "关键字段非空且单位齐备",
        "primary": ["REL-06"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-Q4",
        "dimension": "data_quality",
        "sub_indicator": "一致性",
        "intent": "三类证据交叉一致",
        "primary": ["AIU-03"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-Q5",
        "dimension": "data_quality",
        "sub_indicator": "唯一性",
        "intent": "同一记录不重复登记",
        "primary": ["REL-01"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-Q6",
        "dimension": "data_quality",
        "sub_indicator": "时效性",
        "intent": "采集时间在有效窗口内",
        "primary": ["REL-05"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-Q7",
        "dimension": "data_quality",
        "sub_indicator": "（待核对）",
        "intent": "待正式文本核对",
        "primary": [],
        "supporting": [],
        "status": "pending",
    },
    {
        "clause_id": "TC609-Q8",
        "dimension": "data_quality",
        "sub_indicator": "（待核对）",
        "intent": "待正式文本核对",
        "primary": [],
        "supporting": [],
        "status": "pending",
    },
    {
        "clause_id": "TC609-M1",
        "dimension": "model_application",
        "sub_indicator": "模型适用性",
        "intent": "适用条件已声明",
        "primary": ["GEN-01"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-M2",
        "dimension": "model_application",
        "sub_indicator": "生成检测",
        "intent": "AI 生成样本可检出",
        "primary": ["AIU-01"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-M3",
        "dimension": "model_application",
        "sub_indicator": "复现能力",
        "intent": "复现要素完备率达标",
        "primary": ["REP-02"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-M4",
        "dimension": "model_application",
        "sub_indicator": "环境一致",
        "intent": "声明环境与实际一致",
        "primary": ["REP-01"],
        "supporting": [],
        "status": "mapped",
    },
    {
        "clause_id": "TC609-M5",
        "dimension": "model_application",
        "sub_indicator": "价值支撑",
        "intent": "价值结论有对照实验支撑",
        "primary": ["VAL-01"],
        "supporting": ["VAL-04"],
        "status": "mapped",
    },
]


# ── P-20 抽样方案种子（P-20 设计稿示例，固定为 draft，不预置审核人）─────────────
SAMPLING_PLANS: list[dict[str, Any]] = [
    {
        "plan_id": "sp-strength-2026-3",
        "version": "v3",
        "name": "高强钢力学性能抽样方案（设计示例）",
        "domain": "steel",
        "dataset_id": None,
        "linked_indicator": "REL-02@1.0.0",
        "sampling_method": "stratified_random",
        "round_no": "第 2 轮",
        "population_size": 18422,
        "confidence": 0.95,
        "margin": 0.022,
        "min_per_stratum": 30,
        "extra_samples": 50,
        "strata_dimensions": ["label", "batch", "source"],
        "strata": [
            {"key": "Q690D / B03", "population": 3420},
            {"key": "Q690D / B05", "population": 2880},
            {"key": "Q690D / B06", "population": 2140},
            {"key": "Q550D / B01", "population": 620},
            {"key": "Q550D / B02", "population": 310},
            {"key": "Q460D / B09", "population": 9052},
        ],
        "key_items": [
            {
                "item": "单位齐备",
                "field": "composition.*.unit",
                "rule": "RULE-STL-UNIT-07",
                "weight": 1.0,
                "required": True,
            },
            {"item": "主键完整", "field": "meta.batch_no", "rule": "RULE-STL-KEY-01", "weight": 1.0, "required": True},
            {
                "item": "数值区间",
                "field": "mech.yield_strength",
                "rule": "RULE-STL-RANGE-02",
                "weight": 0.8,
                "required": True,
            },
            {
                "item": "采集时间",
                "field": "meta.collected_at",
                "rule": "RULE-STL-TIME-05",
                "weight": 0.5,
                "required": False,
            },
        ],
        "note": "P-20 设计稿示例（N=18422 / 95% / 2.2%）；按真实数据集重建后提交审核。",
    }
]
