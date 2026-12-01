"""首启种子数据常量（幂等种子由 app/bootstrap.py 落库）。

口径来源：
- 算子目录与版本：任务指定（21 个，status=active，契约占位 {"type":"object"}）；
- 指标目录：需求梳理 §5.5 建议目录（除 GEN-03 草稿外全部发布，21 张 published）；
  审计级别：TRU-01 / REL-01 / AIU-05 为 sampled，其余 standard；
- 配置集：mev.weight.general、mat.gate.general（G1–G5）、mat.tolerance.mech、
  mat.rulepack.superalloy、mev.value_weight.training；
- 指标字典 2026.11.1：上述 21 张已发布指标卡。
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
    _op("tru-lineage-completeness", "1.4.0", "血缘完整率算子", "TRU"),
    _op("tru-credential-validity", "1.2.0", "来源凭证有效性算子", "TRU"),
    _op("tru-proof-coverage", "1.1.0", "存证覆盖与可验签算子", "TRU"),
    _op("tru-fingerprint-continuity", "1.0.3", "指纹连续性算子", "TRU"),
    _op("rel-constraint-violation", "2.0.1", "约束规则违反率算子", "REL"),
    _op("rel-reference-deviation", "2.1.0", "参考值偏差算子", "REL"),
    _op("rel-replicate-consistency", "1.3.0", "重复测量一致性算子", "REL"),
    _op("rel-outlier-rate", "1.2.0", "离群率算子", "REL"),
    _op("rel-unit-norm", "1.1.0", "单位与术语规范性算子", "REL"),
    _op("rel-template-conformance", "1.0.0", "模板校验通过率算子", "REL"),
    _op("repro-completeness", "1.5.0", "复现要素完备率算子", "REP"),
    _op("repro-success-rate", "1.4.0", "复现成功率算子", "REP"),
    _op("repro-deviation", "1.6.2", "复现偏差算子", "REP"),
    _op("aiu-template-conformance", "1.1.0", "模板符合度算子", "AIU"),
    _op("aiu-structure-rate", "1.0.2", "结构化率算子", "AIU"),
    _op("aiu-annotation-quality", "0.9.4", "标注质量算子", "AIU"),
    _op("aiu-trainability", "1.1.0", "可训练性算子", "AIU"),
    _op("aiu-contamination", "2.0.0", "泄漏与污染风险算子", "AIU"),
    _op("aiu-modality-alignment", "1.2.0", "模态对齐度算子", "AIU"),
    _op("gen-label-compliance", "1.0.0", "标识合规性算子", "GEN"),
    _op("gen-ratio-transparency", "1.1.0", "合成占比透明度算子", "GEN"),
    _op("gen-usage-compliance", "1.0.0", "用途受控声明完备度算子", "GEN"),
]


# ── 指标卡（需求梳理 §5.5 建议目录；GEN-03 为草稿）──────────────────────────
# audit_level：TRU-01 / REL-01 / AIU-05 为 sampled（抽检）；
# 其余任务要求为 "standard"，但 ck_card_audit 只允许 none/sampled/mandatory（DDL 自相矛盾：
# 列 DEFAULT 'standard' 不在其自己的 CHECK 内），故按最接近的合法值落 'none'，见任务报告。
# default_weight 为维度内建议值（和为 1）。
_INDICATOR_META: list[dict[str, Any]] = [
    {
        "indicator_id": "TRU-01",
        "dim_l1": "TRU",
        "dim_l2": "溯源链",
        "name": "血缘完整率",
        "definition": "关键事件齐备数 / 应齐备数。关键事件集={采集、解析、转换、标注、评价、授权、发布}；"
        "每条边须含算子版本、操作者、时间、输入输出指纹；人工补录计入折扣。",
        "formula": "score = count(齐备且指纹齐备的关键事件) / count(应齐备关键事件) × 人工补录折扣",
        "operator": ("tru-lineage-completeness", "1.4.0"),
        "thresholds": {"excellent": 0.95, "good": 0.85, "pass": 0.70},
        "na_rule": "数据集无任何血缘事件时不可评（na_rule=missing_lineage）",
        "default_weight": "0.3000",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "TRU-02",
        "dim_l1": "TRU",
        "dim_l2": "来源凭证",
        "name": "来源凭证有效性",
        "definition": "有效凭证记录数 / 抽样记录数。有效指可解析、主体可验签、未过期、授权范围匹配。",
        "formula": "score = valid_credentials / sampled_records",
        "operator": ("tru-credential-validity", "1.2.0"),
        "thresholds": {"excellent": 0.98, "good": 0.90, "pass": 0.75},
        "na_rule": "无凭证要求的数据集（origin=manual_entry 且无外部来源）不可评",
        "default_weight": "0.2500",
        "audit_level": "none",
    },
    {
        "indicator_id": "TRU-03",
        "dim_l1": "TRU",
        "dim_l2": "存证",
        "name": "存证覆盖与可验签性",
        "definition": "可成功核验（哈希/签名/时间戳）的存证项 / 存证项总数。",
        "formula": "score = verified_proofs / total_proofs",
        "operator": ("tru-proof-coverage", "1.1.0"),
        "thresholds": {"excellent": 1.0, "good": 0.98, "pass": 0.90},
        "na_rule": "无存证项且数据分级为 public 时不可评",
        "default_weight": "0.2500",
        "audit_level": "none",
    },
    {
        "indicator_id": "TRU-04",
        "dim_l1": "TRU",
        "dim_l2": "指纹",
        "name": "指纹连续性",
        "definition": "相邻血缘边输入/输出指纹衔接一致的比例；断链或无版本事件的指纹不一致直接计为断裂。",
        "formula": "score = linked_fingerprint_edges / total_fingerprint_edges",
        "operator": ("tru-fingerprint-continuity", "1.0.3"),
        "thresholds": {"excellent": 1.0, "good": 0.98, "pass": 0.95},
        "na_rule": "血缘边数 < 2 时不可评",
        "default_weight": "0.2000",
        "audit_level": "none",
    },
    {
        "indicator_id": "GEN-01",
        "dim_l1": "GEN",
        "dim_l2": "标识核验",
        "name": "标识合规性",
        "definition": "具备合规显式/隐式 AI 生成标识的生成内容项 / 生成内容项总数（非生成内容记 N/A 并剔除）。",
        "formula": "score = compliant_labeled_items / generated_items",
        "operator": ("gen-label-compliance", "1.0.0"),
        "thresholds": {"excellent": 1.0, "good": 0.95, "pass": 0.80},
        "na_rule": "数据集不含 AI 生成/合成内容时不可评",
        "default_weight": "0.4000",
        "audit_level": "none",
    },
    {
        "indicator_id": "GEN-02",
        "dim_l1": "GEN",
        "dim_l2": "占比",
        "name": "合成占比透明度",
        "definition": "申报合成占比与检出占比的偏差；偏差越小编明度越高。",
        "formula": "score = 1 - min(1, |declared_ratio - detected_ratio| / max(declared_ratio, 0.01))",
        "operator": ("gen-ratio-transparency", "1.1.0"),
        "thresholds": {"excellent": 0.90, "good": 0.75, "pass": 0.60},
        "na_rule": "未申报占比且无检出结果时不可评",
        "default_weight": "0.3500",
        "audit_level": "none",
    },
    {
        # 卡片版本单独推进到 1.1.0：既有 1.0.0 草稿行在已部署库里保留（未发布、
        # 不进任何字典），新版本从这里开始随字典 2026.12.1 生效。
        "indicator_id": "GEN-03",
        "dim_l1": "GEN",
        "dim_l2": "用途受控",
        "name": "用途受控声明完备度",
        "definition": "元数据中用途声明（允许用途、禁用场景、隔离存储要求）的完备项比例。",
        "formula": "score = declared_usage_fields / required_usage_fields",
        "operator": ("gen-usage-compliance", "1.0.0"),
        "card_version": "1.1.0",
        "thresholds": {"excellent": 1.0, "good": 0.90, "pass": 0.70},
        "na_rule": "无用途声明要求的数据集不可评",
        "default_weight": "0.2500",
        "audit_level": "none",
    },
    {
        "indicator_id": "REL-01",
        "dim_l1": "REL",
        "dim_l2": "领域规则",
        "name": "约束规则违反率",
        "definition": "通过领域规则集（物理/冶金约束，如成分和≈100%、相温度区间合理）校验的记录比例。",
        "formula": "score = passed_records / total_records",
        "operator": ("rel-constraint-violation", "2.0.1"),
        "thresholds": {"excellent": 0.99, "good": 0.95, "pass": 0.85},
        "na_rule": "无适用领域规则包时不可评",
        "default_weight": "0.2000",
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
        "thresholds": {"excellent": 0.80, "good": 0.65, "pass": 0.50},
        "na_rule": "参考值库无对应牌号/属性时不可评",
        "default_weight": "0.2000",
        "audit_level": "none",
    },
    {
        "indicator_id": "REL-03",
        "dim_l1": "REL",
        "dim_l2": "一致性",
        "name": "重复测量一致性",
        "definition": "平行样/重复实验中，落在重复性限 r 内的比例。",
        "formula": "score = within_r_pairs / total_pairs",
        "operator": ("rel-replicate-consistency", "1.3.0"),
        "thresholds": {"excellent": 0.95, "good": 0.85, "pass": 0.70},
        "na_rule": "无重复测量记录时不可评",
        "default_weight": "0.1500",
        "audit_level": "none",
    },
    {
        "indicator_id": "REL-04",
        "dim_l1": "REL",
        "dim_l2": "离群",
        "name": "离群率",
        "definition": "稳健离群检测（MAD/IQR）标记比例，越低越好。",
        "formula": "score = 1 - outlier_ratio",
        "operator": ("rel-outlier-rate", "1.2.0"),
        "thresholds": {"excellent": 0.98, "good": 0.95, "pass": 0.90},
        "na_rule": "记录数 < 8 时不做离群判定，记不可评",
        "default_weight": "0.1500",
        "audit_level": "none",
    },
    {
        "indicator_id": "REL-05",
        "dim_l1": "REL",
        "dim_l2": "规范",
        "name": "单位与术语规范性",
        "definition": "单位可解析且符合模板单位约束、术语归一的字段数 / 单位与术语字段总数。",
        "formula": "score = normalized_fields / total_fields",
        "operator": ("rel-unit-norm", "1.1.0"),
        "thresholds": {"excellent": 1.0, "good": 0.98, "pass": 0.90},
        "na_rule": "无数值型字段时不可评",
        "default_weight": "0.1500",
        "audit_level": "none",
    },
    {
        "indicator_id": "REL-06",
        "dim_l1": "REL",
        "dim_l2": "模板",
        "name": "模板校验通过率",
        "definition": "通过课题 2 模板校验的记录比例（一期桩接入）。",
        "formula": "score = template_passed_records / total_records",
        "operator": ("rel-template-conformance", "1.0.0"),
        "thresholds": {"excellent": 1.0, "good": 0.95, "pass": 0.85},
        "na_rule": "未登记模板版本时不可评",
        "default_weight": "0.1500",
        "audit_level": "none",
    },
    {
        "indicator_id": "REP-01",
        "dim_l1": "REP",
        "dim_l2": "快照",
        "name": "复现要素完备率",
        "definition": "齐备要素数 / 应备要素数。要素集={配方/成分、工艺参数、测试标准、仪器与校准、"
        "脚本与代码、随机种子、软件版本、数据快照}。",
        "formula": "score = present_elements / 8",
        "operator": ("repro-completeness", "1.5.0"),
        "thresholds": {"excellent": 0.95, "good": 0.80, "pass": 0.60},
        "na_rule": "无复现快照时不可评",
        "default_weight": "0.4000",
        "audit_level": "none",
    },
    {
        "indicator_id": "REP-02",
        "dim_l1": "REP",
        "dim_l2": "复现",
        "name": "复现成功率",
        "definition": "复现任务中结果落入容差区间的比例（按可复现子集计算；要素不足不判失败，记不可评）。",
        "formula": "score = succeeded_tasks / evaluable_tasks",
        "operator": ("repro-success-rate", "1.4.0"),
        "thresholds": {"excellent": 0.90, "good": 0.75, "pass": 0.60},
        "na_rule": "无可复现任务时不可评",
        "default_weight": "0.3000",
        "audit_level": "none",
    },
    {
        "indicator_id": "REP-03",
        "dim_l1": "REP",
        "dim_l2": "复现",
        "name": "复现偏差",
        "definition": "复现值与原始值的标准化偏差绝对值均值，越低越好。",
        "formula": "score = 1 / (1 + mean(|std_deviation|))",
        "operator": ("repro-deviation", "1.6.2"),
        "thresholds": {"excellent": 0.67, "good": 0.50, "pass": 0.33},
        "na_rule": "复现任务无有效偏差数据时不可评",
        "default_weight": "0.3000",
        "audit_level": "none",
    },
    {
        "indicator_id": "AIU-01",
        "dim_l1": "AIU",
        "dim_l2": "模板",
        "name": "模板符合度",
        "definition": "记录符合课题 2 目标模板结构约束的比例（一期桩接入）。",
        "formula": "score = conforming_records / total_records",
        "operator": ("aiu-template-conformance", "1.1.0"),
        "thresholds": {"excellent": 0.98, "good": 0.90, "pass": 0.80},
        "na_rule": "未登记目标模板时不可评",
        "default_weight": "0.1500",
        "audit_level": "none",
    },
    {
        "indicator_id": "AIU-02",
        "dim_l1": "AIU",
        "dim_l2": "结构化",
        "name": "结构化率",
        "definition": "成功映射/解析为结构化记录的比例（依据映射与解析日志）。",
        "formula": "score = structured_records / total_records",
        "operator": ("aiu-structure-rate", "1.0.2"),
        "thresholds": {"excellent": 0.95, "good": 0.85, "pass": 0.70},
        "na_rule": "无非结构化来源时不可评",
        "default_weight": "0.1500",
        "audit_level": "none",
    },
    {
        "indicator_id": "AIU-03",
        "dim_l1": "AIU",
        "dim_l2": "标注",
        "name": "标注质量",
        "definition": "标注金标准抽检一致率（一期桩接入）。",
        "formula": "score = agreed_samples / sampled_items",
        "operator": ("aiu-annotation-quality", "0.9.4"),
        "thresholds": {"excellent": 0.95, "good": 0.85, "pass": 0.70},
        "na_rule": "无标注金标准时不可评",
        "default_weight": "0.2000",
        "audit_level": "none",
    },
    {
        "indicator_id": "AIU-04",
        "dim_l1": "AIU",
        "dim_l2": "训练",
        "name": "可训练性",
        "definition": "数据画像（样本量、分布均衡性、特征覆盖）映射的可训练性得分。",
        "formula": "score = f(sample_size, balance, feature_coverage) ∈ [0,1]",
        "operator": ("aiu-trainability", "1.1.0"),
        "thresholds": {"excellent": 0.85, "good": 0.70, "pass": 0.55},
        "na_rule": "数据画像缺失时不可评",
        "default_weight": "0.1500",
        "audit_level": "none",
    },
    {
        "indicator_id": "AIU-05",
        "dim_l1": "AIU",
        "dim_l2": "污染",
        "name": "泄漏与污染风险",
        "definition": "与基准/评测集重复或近似比例（课题 2 污染检测，一期桩接入），越低越好。",
        "formula": "score = 1 - contamination_ratio",
        "operator": ("aiu-contamination", "2.0.0"),
        "thresholds": {"excellent": 0.98, "good": 0.95, "pass": 0.90},
        "na_rule": "无基准集可比对时不可评",
        "default_weight": "0.2000",
        "audit_level": "sampled",
    },
    {
        "indicator_id": "AIU-06",
        "dim_l1": "AIU",
        "dim_l2": "模态",
        "name": "模态对齐度",
        "definition": "多模态数据中配对算子判定的图文/成分-性能对齐比例。",
        "formula": "score = aligned_pairs / total_pairs",
        "operator": ("aiu-modality-alignment", "1.2.0"),
        "thresholds": {"excellent": 0.95, "good": 0.85, "pass": 0.70},
        "na_rule": "单模态数据集不可评",
        "default_weight": "0.1500",
        "audit_level": "none",
    },
]

INDICATOR_CARD_VERSION = "1.0.0"


def indicator_cards() -> list[dict[str, Any]]:
    """展开为可落库的指标卡字典。

    卡片版本缺省取 ``INDICATOR_CARD_VERSION``，单张卡需要独立演进时在 meta 里写
    ``card_version``；这样新增或修订一张卡不必把其余卡整体复制成新版本。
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
    VALUE_WEIGHT_TRAINING,
    DETECTOR_GENERAL,
]

DICT_VERSION = "2026.12.1"
DICT_NOTE = "第二版指标字典：22 张已发布指标卡（新增 GEN-03@1.1.0 用途受控声明完备度）"


def dict_cards() -> list[dict[str, str]]:
    """字典快照：全部 published 指标卡（当前为 22 张，含 GEN-03@1.1.0）。"""
    return [
        {"indicator_id": c["indicator_id"], "version": c["version"]}
        for c in indicator_cards()
        if c["status"] == "published"
    ]
