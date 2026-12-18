"""REP-01 复现环境一致性（声明-实际强校验，原型 P-18 口径）。

评分 = 0.5 × 声明要素齐备率 + 0.5 × 环境一致率：

- **声明要素齐备率**：快照声明的运行环境要素（运行镜像 image_ref、环境锁定文件
  env_uri、脚本 script_uri、随机种子 random_seed）齐备比例（2026.12.3 一期口径）。
- **环境一致率**：声明 vs 实际的逐项比对（迁移 0026 起执行器回传实际画像）——
  镜像：快照 `image_ref` vs 任务 `actual_image_ref`（digest 精确比对）；
  环境：快照 `elements.software_versions.fingerprint` vs 任务 `actual_env_fingerprint`。
  只比对双方都存在的项（可比项）；执行器未回传画像时一致率不可评，
  整体退回声明齐备率并在 detail 里如实标注 `env_match=not_available`，
  绝不把"没回传"当成"一致"或"不一致"。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

RUN_ENV_ELEMENTS = ("image_ref", "env_uri", "script_uri", "random_seed")

# 可比对：声明侧键 → （快照声明取值函数键, 任务实际画像键）
COMPARABLE_ITEMS = (
    ("image", "image_ref", "actual_image_ref"),
    ("env", "env_fingerprint", "actual_env_fingerprint"),
)


@dataclass
class EnvOutcome:
    """环境一致性结论；score=None 即不可评（无快照）。"""

    score: float | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None
    hits: list[str] = field(default_factory=list)


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def snapshot_env_view(row: Any) -> dict[str, Any]:
    """库行 → 纯量 dict（纯函数只吃 dict，便于单测）。"""
    elements = row.elements if isinstance(row.elements, dict) else {}
    software = elements.get("software_versions") if isinstance(elements.get("software_versions"), dict) else {}
    return {
        "image_ref": row.image_ref,
        "env_uri": row.env_uri,
        "script_uri": row.script_uri,
        "random_seed": row.random_seed,
        "env_fingerprint": software.get("fingerprint"),
    }


def task_env_view(row: Any) -> dict[str, Any]:
    return {
        "status": row.status,
        "actual_image_ref": row.actual_image_ref,
        "actual_env_fingerprint": row.actual_env_fingerprint,
    }


def environment_metric(snapshot: dict[str, Any], task: dict[str, Any] | None) -> EnvOutcome:
    """声明齐备率 + 可比项一致率的加权结论。"""
    declared = {name: _text(snapshot.get(name)) for name in RUN_ENV_ELEMENTS}
    declared["env_fingerprint"] = _text(snapshot.get("env_fingerprint"))
    present = [name for name in RUN_ENV_ELEMENTS if declared[name]]
    missing = [name for name in RUN_ENV_ELEMENTS if not declared[name]]
    declared_rate = len(present) / len(RUN_ENV_ELEMENTS)

    detail: dict[str, Any] = {
        "present_elements": present,
        "missing_elements": missing,
        "declared_rate": round(declared_rate, 4),
    }
    hits: list[str] = [f"env_element_missing:{len(missing)}"] if missing else []

    if task is None:
        detail["env_match"] = "not_available"
        detail["env_match_reason"] = "无可比的复现执行记录（等待复现任务完成）"
        return EnvOutcome(declared_rate, detail=detail, hits=hits)
    if task.get("status") != "succeeded":
        detail["env_match"] = "not_available"
        detail["env_match_reason"] = f"复现任务状态 {task.get('status')} 未成功，实际画像不可比"
        return EnvOutcome(declared_rate, detail=detail, hits=hits)

    actual_image = _text(task.get("actual_image_ref"))
    actual_env = _text(task.get("actual_env_fingerprint"))
    if not actual_image and not actual_env:
        detail["env_match"] = "not_available"
        detail["env_match_reason"] = "执行器未回传实际环境画像（旧回传或供给器路径），暂只按声明齐备计分"
        return EnvOutcome(declared_rate, detail=detail, hits=hits)

    comparable: list[dict[str, Any]] = []
    for name, declared_key, actual_key in COMPARABLE_ITEMS:
        declared_value = declared.get(declared_key, "")
        actual_value = _text(task.get(actual_key))
        if not declared_value or not actual_value:
            continue  # 任一侧缺失 → 不可比，不计入分母（如实披露，不猜测）
        matched = declared_value == actual_value
        comparable.append({"item": name, "declared": declared_value, "actual": actual_value, "matched": matched})
        if not matched:
            hits.append(f"env_mismatch:{name}")

    detail["comparisons"] = comparable
    if not comparable:
        detail["env_match"] = "not_available"
        detail["env_match_reason"] = "声明与实际画像无可比项（快照声明为 digest、回传为镜像名等），暂只按声明齐备计分"
        return EnvOutcome(declared_rate, detail=detail, hits=hits)

    matched = sum(1 for item in comparable if item["matched"])
    match_rate = matched / len(comparable)
    detail["env_match"] = "matched" if matched == len(comparable) else "mismatch"
    detail["match_rate"] = round(match_rate, 4)
    return EnvOutcome(0.5 * declared_rate + 0.5 * match_rate, detail=detail, hits=hits)
