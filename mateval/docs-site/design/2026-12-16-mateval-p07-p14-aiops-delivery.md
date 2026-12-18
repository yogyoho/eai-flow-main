# MatEval P-07 / P-08 / P-10 / P-12 / P-13 / P-14 交付说明

- 日期：2026-12-16
- 范围：原型 UI-V0.2 中此前未落地的六个 AI 合成鉴定 / 模型服务视图，以及左侧导航升级到最新 9 组 38 项。
- 契约来源：`docs/designs/mateval-hifi-v0.2/*`、`docs/designs/2026-12-16-mateval-remaining-pages-design.md`。

## 1. 页面与路由

| 原型 | 页面 | 路由 | 后端 |
| --- | --- | --- | --- |
| P-07 | 对照样本库管理 | `/gen/corpus` | `/api/v1/aiops/corpus/*` |
| P-08 | 划分配置与泄漏校验 | `/gen/splits` | `/api/v1/aiops/splits/*` |
| P-10 | 异常区域热图 | `/gen/anomalies` | `/api/v1/aiops/anomalies/*` |
| P-12 | 声明—日志—证据一致性核验 | `/gen/consistency` | `/api/v1/aiops/consistency/*` |
| P-13 | 训练与推理任务看板 | `/models/training` | `/api/v1/aiops/training-jobs/*` |
| P-14 | 泛化与鲁棒性报告 | `/gen/robustness` | `/api/v1/aiops/robustness/*` |

左侧导航按原型 `assets/shell.js` 改为 9 组：工作台、溯源认证、可信度评价、AI 合成鉴定、可靠性复现、价值评估、标准与配置、模型服务、运营与审计。原 `数据集/评价任务/评价报告` 入口收敛为 `数据集注册 / 任务发起 / 任务列表 / 记录级明细 / 报告详情`，并补齐 `样本库 / 划分配置 / 异常区域 / 一致性核验 / 鲁棒性报告 / 训练任务 / 报告留痕`。

## 2. 数据表（迁移 `0021_aiops_pages.py`）

| 表 | 用途 | 关键约束 |
| --- | --- | --- |
| `mev_gen_corpus_sample` | P-07 样本库 | 四类构成互斥；许可 `open/internal_only/restricted`；`restricted` 不进入划分 |
| `mev_gen_split` | P-08 划分版本 | `(corpus_id, version)` 唯一；冻结后只读 |
| `mev_gen_split_group` | 组分布矩阵 | `(split_id, group_key, split_type)` 唯一 |
| `mev_gen_anomaly_region` | P-10 区域坐标与得分 | 区域得分独立于样本级融合分 |
| `mev_gen_consistency_check` | P-12 三栏核验 | 证据不齐时服务端强制 `insufficient` |
| `mev_training_job` | P-13 任务与产物 | 产物指纹登记后不可改；失败可重试 |
| `mev_gen_robustness_report` | P-14 报告版本 | 覆盖缺口 → `coverage_incomplete`；确认后才对外 |

## 3. 业务口径

- **P-07**：重复指纹只保留一条参与划分，其余计入 `merged_duplicates`；`restricted` 计入 `excluded_restricted`；`internal-only` 在页面标“禁入训练集”。
- **P-08**：同组样本只进一个 `split_type`；任一组跨两个及以上 split 即阻断冻结。整组迁回会追加新版本，不改历史冻结版本。冻结必须填写泄漏校验证明号。
- **P-10**：区域得分 `≥0.80` 高置信、`0.50–0.80` 中置信；区域不改变样本级融合分；人工复核写入 `mev_review_task`，保留模型输出。
- **P-12**：三栏任一类为空时，服务端把结论降为 `insufficient`；分项判定与 RAG 佐证作为 AIU 输入。
- **P-13**：任务锁定模型与数据集；失败重试按原快照创建新任务；产物指纹登记前不可被模型注册引用。
- **P-14**：基线取“无扰动”行；最差 AUC 与退化幅度由行数据计算；未覆盖组合计入覆盖缺口；确认前不得对外引用。

## 4. 验证

```bash
cd mateval/backend && uv run pytest tests -q
cd mateval/frontend && pnpm typecheck && pnpm build
```

已覆盖：后端 `316 passed`；新增 `tests/test_aiops_pages.py` 覆盖样本库统计、划分生成/校验/冻结阻断、异常区域与人工复核、三栏一致性、训练产物、鲁棒性覆盖缺口；前端 1440/768 无横向溢出。
