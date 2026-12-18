# 05 DOC 维度与文档生产端

## DOC 是什么

报告级门槛维度，**不参与五维加权**：聚合产出 `doc_score`，低于 **0.60** 报告「受限」
（只能停草稿、出补齐计划）。定位：没有一份合格的数据说明文档，这份材料数据不该被采信。

| 卡 | 评什么 | 数据来源 |
| --- | --- | --- |
| DOC-01 基本信息项齐备 | 标题、材料体系、工艺、测试标准、版本、责任人 6 项 | `metadata.document_parse.basic` |
| DOC-02 内容特征文档 | 成分 / 工艺 / 性能 / 结论 4 章节 | `metadata.document_parse.content` |

无解析产物 → N/A（不伪造 0 分）；产物存在但字段空 → 真实 0 分。文档改版 = 新快照 =
重评；append-only，旧报告按锁定字典可复算。

## 双通道生产

### 模板 docx（P1，推荐新文档）

```powershell
# 1) 生成模板（幂等，可重跑；走 doc-engine MCP）
python mateval/scripts/seed_doc_template.py
# 2) 按模板撰写（Word/WPS/引擎均可）
# 3) 检查解析结果与缺项披露
python mateval/scripts/doc_parse_adapter.py --docx 说明文档.docx
# 4) 上报并重评
python mateval/scripts/doc_parse_adapter.py --docx 说明文档.docx `
    --dataset-id urn:mat:ds:... --mateval-url http://127.0.0.1:8040 `
    --internal-token <服务令牌>
```

模板结构单一事实源：`app/common/docx_parse.py::TEMPLATE_MARKDOWN`；解析契约：
「基本信息」章节的 `字段名：值` 行 → basic，「成分/工艺/性能/结论」标题章节正文 →
content；占位提示不算已填；缺字段如实留空（消费端按 0 分项计）。

### 存量 docx / PDF（P2，OCR + LLM 兜底）

入口与 P1 相同（数据集详情页「上传说明文档」/ `POST /api/v1/doc/parse-and-attach`），
后端自动分流：

```
docx 命中模板契约 → 确定性解析（producer=doc-engine，不调 LLM）
docx 未命中 / PDF → 全文文本 → LLM 单次抽取（producer=ocr_llm）
  └ PDF 先经平台 OCR（eai-flow-ocr，仅 PDF，缺省 20 页）
```

三道闸保证「模型猜的值进不了产物」：

1. **防幻觉硬门**：逐字段要求原文引用 quote，服务端归一化子串匹配，匹配失败 →
   `dropped_fields` 丢弃；
2. **置信门**：`confidence < 0.60` → `low_confidence_fields` 不落产物；
3. **占位符拦截**：模板占位说明被 LLM 抽成"内容"时拦下。

抽取 0 字段 → **不落产物**（DOC 保持 N/A），接口 422 并全量披露——转模板路径人工复核。
产物 metadata 附 `producer` + `extraction`（dropped / low_confidence / truncated /
ocr_pages / llm_channel）供复核与审计。

## 前端入口

数据集详情页 → 样本面 → **上传说明文档**：选 docx/pdf → 解析 → 结果卡展示通道标识、
6+4 字段填写状态 ✓/✗、丢弃/低置信清单；重跑评价任务后 `doc_score` 生效。
