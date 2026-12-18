# MatEval REP-01 复现环境强校验落地（字典 2026.12.5，迁移 0026）

- 日期：2026-12-18
- 范围：指标目录待确认项 ③（REP-01 声明-实际强校验）落地。发字典 **`2026.12.5`**
  （REP-01@1.0.2，其余 22 张沿用 2026.12.4）+ 迁移 **`0026`**（`mev_repro_task` 加
  实际环境画像回传列）。
- 前置：[2026-12-18-mateval-indicator-catalog-convergence.md](2026-12-18-mateval-indicator-catalog-convergence.md)、
  [2026-12-18-mateval-tru01-forced-zero-gen02-declared-ratio.md](2026-12-18-mateval-tru01-forced-zero-gen02-declared-ratio.md)

## 1. 回传契约（迁移 0026 + schema 扩展）

`mev_repro_task` 新增两列 nullable：

| 列 | 含义 | 来源 |
| --- | --- | --- |
| `actual_image_ref` | 实际执行镜像 digest | 沙箱路径：runner 回执的 `image_digest`（`repro/sandbox.py` 透传）；节点路径：节点采集回传 |
| `actual_env_fingerprint` | 实际环境（依赖锁定）指纹 | 沙箱路径：runner 对同一镜像跑一次性探针容器（`pip freeze --all`，与主运行同安全边界），输出 sha256 后回传；节点路径：节点采集回传 |

- `ReproTaskReport` 与 agent 通道 `TaskReportIn` 同步加两个可选字段（max 长度约束），
  `report_task` 落库，`_task_dict` 在任务详情暴露。
- runner 响应带 `image_digest` 与 `env_fingerprint`（探针 best-effort：失败/超时为
  `null`，不阻断回传、不编指纹）；探针只在主运行 succeeded 后执行（失败/超时的
  环境与"复现成功"无关）。
- 未回传（旧任务 / 供给器路径）为 NULL → 算子如实判"不可比"，**不伪造一致性**。

## 2. REP-01 口径升级（@1.0.2，`repro/environment.py` 纯函数）

```
score = 0.5 × 声明要素齐备率 + 0.5 × 环境一致率
声明要素齐备率 = 4 项运行环境要素（镜像/环境锁定/脚本/种子）齐备比例（2026.12.3 口径）
环境一致率     = 可比项中一致占比
可比项         = 镜像（快照 image_ref vs actual_image_ref，digest 精确比对）
                 + 环境（elements.software_versions.fingerprint vs actual_env_fingerprint）
                 双方都存在才计入分母；任一侧缺失即"不可比"，如实披露
无任务 / 任务未成功 / 未回传画像 / 无可比项 → 一致率不可评，score 退回声明齐备率，
detail.env_match = "not_available" 并写明原因；不一致 → rule_hits 记 env_mismatch:{item}
```

算子取该快照最近一次 **succeeded** 复现任务的回传画像做比对（失败任务的环境与
"复现成功"无关）。

## 3. 兼容性

- 列 nullable、字段可选：旧回传 / 节点代理不回传 → 行为与 2026.12.4 完全一致
  （只按声明齐备率计分）。
- 公式由证据驱动：执行器一旦开始回传 digest，一致率自动生效，无需再发版。
- 镜像比对会真实暴露"声明的 digest ≠ 实际钉死的镜像 digest"——这正是本指标的
  职责；节点管理员按 `env_mismatch:image` 命中整改申报或调整预置镜像。

## 4. 验证

- 后端 369 passed（新增：`repro/environment.py` 算子接线 6 例——仅声明/镜像一致/
  镜像不一致/无画像回退/失败任务不比对；runner digest 与 env_fingerprint 透传 3 例；
  API 级回传落库 1 例）；`test_migrations` head 0026 + PG 升降级片段断言更新。
- 执行器 23 passed（新增：探针容器边界与主运行同锁、探针失败 best-effort、
  超时不探针）；`ruff check` 通过。
- 部署实测（2026-12-18）：迁移 0026 应用、字典 2026.12.5 落库、runner/后端健康，
  任务详情暴露 `actual_*` 字段（旧任务 null 如实显示）。

## 5. 后续

- 节点代理路径的 `actual_env_fingerprint`：由节点采集回传（契约已就位）。
- TC609-Q7/Q8：等正式文本走条款台账 confirm/verify 流程（收敛文档 §6）。
