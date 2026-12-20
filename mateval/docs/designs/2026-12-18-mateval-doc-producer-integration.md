# MatEval DOC 生产端集成方案（eai-doc-engine × document_parse）

- 日期：2026-12-18（P1 已实施落地，见 §7；本文档含评审结论）
- 状态：P1 已落地；P2（解析兜底）待立项
- 背景：DOC 维度（DOC-01 基本信息项齐备 / DOC-02 内容特征文档）的评价端（消费端）已就绪——
  算子读数据快照 `metadata.document_parse`，`doc_score < 0.60` 报告受限。当前部署里 DOC
  恒为 N/A，唯一缺口是**解析产物生产端**：没有人把"文档"变成结构化 `document_parse`。
- 候选生产端：`D:\eai\work\eai-doc-engine`（web 版文档引擎：MCP 工具服务器，C#/.NET 8，
  43+ doc 工具，宿主端口 18910，容器 `eai-flow-docengine`）。

## 1. 消费端契约（已实现，集成方以此为准）

数据快照 `metadata.document_parse`（回退 `metadata.document`）：

```json
{
  "document_parse": {
    "basic":   {"title": "...", "material_system": "...", "process": "...",
                "test_standard": "...", "version": "...", "owner": "..."},
    "content": {"composition": "...", "process": "...", "performance": "...", "conclusion": "..."}
  }
}
```

- DOC-01 = basic 6 项非空比例；DOC-02 = content 4 章节覆盖比例；两者加权 = `doc_score`。
- **无产物 → N/A**（不伪造 0 分）；**产物存在但字段空 → 真实 0 分**。
- 绑定数据快照（即数据集指纹）：文档改版 = 新版本 = 重评。

## 2. 三种集成形态

| 形态 | 链路 | 优点 | 缺点 | 分期 |
| --- | --- | --- | --- | --- |
| **A. 模板撰写 + 导出适配**（推荐先行） | doc-engine 按"材料数据说明文档"模板撰写 → 导出/适配为 `document_parse` JSON → 随数据快照上报 | 字段即模板即 schema，零解析不确定性；人工可编辑可控 | 需要 doc-engine 侧模板与导出适配器 | P1 |
| **B. 上传解析兜底** | 上传 docx/pdf → 平台 OCR（`eai-flow-ocr:8010`）+ LLM 抽取 → 写 `document_parse` | 覆盖存量文档，不需要人重写 | 解析有不确定性；低置信字段不填（N/A 而非猜） | P2 |
| **C. 外部系统直报** | 第三方按 §1 契约直接随快照上报 | 已天然支持，零开发 | 覆盖面取决于外部系统 | 已可用 |

推荐：**A 先行 + B 兜底 + C 天然存在**。评价端代码零改动。

## 3. 方案 A 细节（P1）

1. **模板**：doc-engine 侧建「材料数据说明文档」模板，字段与 §1 契约一一对应
   （标题/材料体系/工艺/测试标准/版本/责任人 + 成分/工艺/性能/结论四章节锚点）。
2. **适配器**（doc-engine 侧）：导出/保存时生成 `document_parse` JSON；字段缺失如实留空
   （消费端会记 0 分项，这是真实不合格信号，不要在适配器里"补默认值"）。
3. **上报路径**（二选一，按部署形态定）：
   - doc-engine → MatEval `POST /api/v1/data/snapshots`（服务通道 `X-Internal-Auth`，
     `modality=mixed`，`metadata.document_parse` + `dataset_id`）；
   - 或 doc-engine 只产出 JSON，由用户在 MatEval 数据集页上传快照时粘贴/导入。
4. **数据集上下文**：集成点为 MatEval 数据集详情页「撰写说明文档」跳转 doc-engine
   （携带 dataset_id/fingerprint），确保产物绑定正确的数据集版本。
5. **鉴权与安全**：服务通道内部令牌；不引入新的写入口到 MatEval 核心表——只走既有
   数据快照 API（append-only 语义天然满足）。
6. **审计**：文档改版 → 新快照新指纹 → 新一轮评价；旧报告按锁定字典可复算不受影响。

## 4. 方案 B 细节（P2）

- 复用 `app/common/ocr.py`（平台 OCR）与 `app/common/llm.py`（抽取）；
- 抽取 prompt 按字段清单输出 JSON，产物写 `metadata.document_parse` 并标注
  `producer: "ocr_llm"` 与字段级置信度；
- 低置信字段留空（N/A），**不得**用模型猜测值冒充申报；
- OCR 不可用按 §12.2 降级（转人工），不中断。

## 5. 验收标准

- 演示数据集经 doc-engine 撰写并上报后：DOC-01/02 可评、`doc_score` 门槛生效
  （< 0.60 → 报告受限 draft）；
- 未上报文档的数据集 DOC 保持 N/A（补齐计划可见）；
- 文档改版后重评分数随版本变化；历史报告复算不漂移；
- 全链路（撰写 → 上报 → 评价 → 报告展示 doc_score）跑通一次端到端演示。

## 6. 边界与不做的事

- **不在 MatEval 内建文档编辑器**——doc-engine 是独立子系统，集成只通过快照契约；
- 不改 DOC 算子与聚合口径（消费端已冻结在字典 2026.12.5 的卡片定义里）；
- doc-engine 自身问题（如工单 72108「文档编辑状态变化后刷新」）在 doc-engine 仓库处理，
  不混入本仓库。

## 7. 评审结论与 P1 落地（2026-12-18）

**评审结论（对照 doc-engine 实地核查修订原方案）**：

- 引擎是 MCP 工具服务器（`POST /mcp` JSON-RPC，无会话态），**没有"导出 JSON"API**；
  引擎本身 119 项测试全绿、是已验证资产——**不在 C# 侧加导出工具**（改动风险 > 收益）；
- 模板生成用引擎现成的 `doc_insert_markdown`（一次成文、Heading1-6 样式落盘正确，
  已活引擎实测）；`doc_insert_paragraph` 的 offset 语义复杂，不采用；
- 适配器落在**本仓库**（原方案写"doc-engine 侧"）：docx 解析用 stdlib（zipfile+ET），
  核心映射放后端 `app/common/docx_parse.py`，P2 的上传解析兜底可直接复用同一映射。

**P1 交付物**：

| 交付物 | 说明 |
| --- | --- |
| `mateval/backend/app/common/docx_parse.py` | 模板契约单一事实源（`TEMPLATE_MARKDOWN` / 占位符 / 标签映射）+ docx 解析映射（纯函数，stdlib） |
| `mateval/scripts/seed_doc_template.py` | 调引擎生成模板 docx → `mateval/deploy/doc-template/材料数据说明文档模板.docx` |
| `mateval/scripts/doc_parse_adapter.py` | docx → `document_parse`（`--docx` 检查 / `--dataset-id` 上报快照），缺字段如实留空并披露 |
| `mateval/backend/tests/test_docx_parse.py` | 10 例：契约完整、占位符跳过、标签别名、编号剥离、截断、空产物、真件回归 |

**E2E 验收（设计文档 §5，2026-12-18 部署实测）**：

- 引擎撰写已填说明文档（6 基本字段 + 4 章节全填）→ 适配器解析 10/10 → 快照上报
  → 评价任务 DOC-01=1.0、DOC-02=1.0、报告 `doc_score=1.0`（字典 2026.12.5）；
- 空模板解析为空产物 `{}`（占位提示不算已填）；`doc_score < 0.60 → limited` 分支
  此前已实测（`doc_score=0.5 → limited → draft`）；
- 未上报文档的数据集 DOC 保持 N/A（补齐计划可见）。

**使用方式**：

```powershell
# 生成模板（幂等，可重跑）
python mateval/scripts/seed_doc_template.py
# 撰写后检查
python mateval/scripts/doc_parse_adapter.py --docx 说明文档.docx
# 上报并重跑评价
python mateval/scripts/doc_parse_adapter.py --docx 说明文档.docx `
    --dataset-id urn:mat:ds:... --mateval-url http://127.0.0.1:8040 `
    --internal-token <MATEVAL_DEPLOY_INTERNAL_TOKEN>
```

**P2 待立项**：上传 docx/pdf → OCR（`eai-flow-ocr:8010`）+ LLM 抽取 → 复用
`docx_parse` 同一映射写 `document_parse`（`producer: "ocr_llm"`，低置信留空）。
