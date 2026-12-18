"""GEN-02 合成占比透明度（原型 P-18 公式的申报面接入）。

原型公式：``score = 1 − min(1, |declared_ratio − detected_ratio| / max(declared_ratio, 0.01))``。
申报随数据快照 ``metadata.declared_synthesis_ratio`` 上报并绑定指纹（与 GEN-03 用途
声明同一条上报路径）；检出面取最新鉴定的 ``synthetic_ratio``。

证据驱动的口径切换（不按卡版本分叉，历史复算自然漂移不到）：

1. 申报 + 检出齐备 → 原型公式（declared_vs_detected）；
2. 只有检出（无申报）→ 融合分档代理（2026.12.3 起的一期口径）；
3. 都没有 → 不可评，不伪造分数。
"""

from __future__ import annotations

from typing import Any

DECLARED_RATIO_KEY = "declared_synthesis_ratio"

# 原型公式的分母下限：申报占比极低时避免除零放大偏差。
DECLARED_RATIO_FLOOR = 0.01


def read_declared_ratio(metadata: dict[str, Any] | None) -> float | None:
    """从快照 metadata 读取申报合成占比；非数值、越界、布尔都视为未声明（只披露不报错）。"""
    value = (metadata or {}).get(DECLARED_RATIO_KEY)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    ratio = float(value)
    if not 0.0 <= ratio <= 1.0:
        return None
    return ratio


def declared_vs_detected_score(declared: float, detected: float) -> float:
    """原型公式：score = 1 − min(1, |d − r| / max(d, 0.01))，截断到 [0, 1]。"""
    deviation = abs(float(declared) - float(detected)) / max(float(declared), DECLARED_RATIO_FLOOR)
    return max(0.0, min(1.0, 1.0 - deviation))
