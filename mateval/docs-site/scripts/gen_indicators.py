#!/usr/bin/env python3
"""从 seed_data 生成 reference/indicators.md（23 张卡总表）——与种子单一事实源。

用法：uv run --project ../../backend python scripts/gen_indicators.py
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]  # mateval/
sys.path.insert(0, str(REPO / "backend"))

from app.modules.evalconfig import seed_data  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "reference" / "indicators.md"
OUT.parent.mkdir(parents=True, exist_ok=True)

AUDIT_LABEL = {"mandatory": "强制", "sampled": "抽样", "none": "无"}


def main() -> int:
    cards = seed_data.indicator_cards()
    by_dim: dict[str, list[dict]] = {}
    for card in cards:
        by_dim.setdefault(card["dim_l1"], []).append(card)

    lines: list[str] = [
        "# 指标卡目录（字典 2026.12.5，23 张）",
        "",
        "> 与 `mateval/backend/app/modules/evalconfig/seed_data.py` 同源（脚本生成：",
        "> `mateval/docs-site/scripts/gen_indicators.py`）。发布即冻结：改口径发新版本 + 新字典。",
        "> 设计思路与公式变量注释见 [指标卡设计思路](indicator-rationale)。",
        "",
    ]
    dim_names = {
        "TRU": "TRU 溯源可信",
        "GEN": "GEN 生成合规",
        "REL": "REL 可靠性",
        "REP": "REP 复现性",
        "AIU": "AIU 可用性",
        "DOC": "DOC 文档门槛（报告级，不参与加权）",
    }
    for dim in ("TRU", "GEN", "REL", "REP", "AIU", "DOC"):
        rows = by_dim[dim]
        lines += [f"## {dim_names[dim]}", ""]
        if dim == "DOC":
            lines += ["权重列仅为种子校验口径（0.5/0.5）；聚合不参与总分加权。", ""]
        lines += [
            "| 指标 | 卡版本 | 名称 | 二类 | 算子@版本 | 权重 | 审计 |",
            "| --- | --- | --- | --- | --- | --: | :-: |",
        ]
        for c in rows:
            lines.append(
                f"| {c['indicator_id']} | {c['version']} | {c['name']} | {c['dim_l2']} "
                f"| {c['operator_id']}@{c['operator_version']} "
                f"| {float(c['default_weight']):.2f} | {AUDIT_LABEL[c['audit_level']]} |"
            )
        lines += ["", "**权重和**："
                  f"{sum(float(c['default_weight']) for c in rows):.2f}", ""]
        lines += ["### 口径要点", ""]
        for c in rows:
            lines.append(f"- **{c['indicator_id']} {c['name']}**：{c['definition']}")
            lines.append(f"  公式：`{c['formula']}`")
            lines.append(f"  N/A 规则：{c['na_rule']}")
        lines.append("")

    lines += [
        "## 算子分发",
        "",
        "`operators.resolve(card)` 先按 `card.operator_id`（目录绑定，含旧字典算子），",
        "缺省回退 `card.indicator_id`（指标别名）。旧字典卡片（tru-proof-coverage、",
        "aiu-template-conformance 等旧算子 ID）与新卡片各自命中各自的实现，历史复算",
        "口径不漂移。旧目录独有算子保留注册：aiu-template-conformance、aiu-structure-rate、",
        "aiu-trainability、aiu-contamination、aiu-modality-alignment、rel-template-conformance、",
        "repro-deviation、gen-usage-compliance 等。",
        "",
    ]
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"OK  {OUT}（{len(cards)} 张卡）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
