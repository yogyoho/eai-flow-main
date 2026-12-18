# MatEval DOC 生产端 P2：OCR + LLM 解析兜底存量文档（立项方案）

- 日期：2026-12-18（**已实施落地**，见 §8；评审记录见 §3/§8）
- 状态：P2 已落地（API 先行；前端入口待补）
- 前置：P1 已落地（模板 docx → `doc_parse_adapter` → 快照，见
  [2026-12-18-mateval-doc-producer-integration.md](2026-12-18-mateval-doc-producer-integration.md) §7）。
- P2 目标：**存量文档**（任意结构的 docx / 扫描版 PDF）自动产出
  `metadata.document_parse`，让 DOC-01/02 对历史文档可评；OCR 与 LLM 复用 EAI 平台
  既有能力，MatEval 不新增基础设施。

## 1. 复用面（已核实，零新基建）

| 能力 | 复用点 | 事实 |
| --- | --- | --- |
| OCR | `app/common/ocr.py`（eai-flow-ocr:8010） | 仅 PDF；端限流 2 并发、超时 300s；返回分页文本+表格；`OcrUnavailable` 抛降级 |
| LLM | `app/common/llm.py::chat(json_mode=True)` | OpenAI 兼容直连平台推理端点，gateway→direct 降级链内建；`LlmUnavailable` 抛降级 |
| 映射契约 | `app/common/docx_parse.py` | basic 标签映射 / content 章节映射 / 占位符跳过 / 截断，纯函数可直接复用 |
| 落库面 | `POST /api/v1/data/snapshots` | append-only、metadata 透传、绑定数据集指纹（P1 已验证） |

## 2. 三条解析路径（统一入口，按文件类型与结构分流）

```
上传文件（docx / pdf）
  ├─ docx 且命中模板契约（标题/标签可辨）→ docx_parse 确定性解析
  │    producer="doc-engine"（同 P1 产物），【不调 LLM】——零成本零幻觉
  ├─ docx 未命中模板契约 → 提取全文段落文本 → LLM 抽取
  └─ pdf → OCR（text_pages 缺省 20）→ 全文文本 → LLM 抽取
                                    producer="ocr_llm"
```

抽取核（新模块 `app/common/doc_extract.py`，纯函数 + 客户端编排分离）：

- LLM **单次调用**（temperature=0、json_mode、输入截断 12k 字符并披露 `truncated`），
  prompt = 契约字段清单 + 逐字段要求附**原文引用**（quote）+ 置信度（0~1）；
- 输出 shape：`{"basic": {field: {value, quote, confidence}}, "content": {section: {...}}}`；
- **防幻觉硬门**：每个 value 服务端做归一化匹配（空白/标点折叠后 quote 须为原文子串），
  匹配失败 → 丢弃该字段并写入 `dropped_fields`——模型猜的值进不了产物；
- 置信门：`confidence < 0.60` 的字段不落产物，写入 `low_confidence_fields`。

## 3. 口径关键决策（本方案的核心，请重点确认）

消费端语义是「产物存在但字段空 = 真实 0 分」（模板申报口径）。P2 的"低置信"是
**生产端能力缺陷**，不能让数据背锅。处置：

1. **高置信字段**：落 `document_parse`，参与计分——OCR/LLM 产物按"已解析文档"计，
   字段空 = 该字段未达置信门（宁可少给分，不给错分）；
2. **全部字段低置信 / 抽取为 0 字段**：**不落产物**（DOC 保持 N/A），接口返回失败详情
   + 提示转 P1 人工路径（doc-engine 撰写 → 适配器上报）；
3. 产物 metadata 附 `producer: "ocr_llm"`、`extraction: {dropped_fields[],
   low_confidence_fields[], truncated, ocr_pages, llm_channel}`——复核与审计依据；
4. 交付文档与报告补齐计划中写明：ocr_llm 产物的补齐路径是**人工复核后经 P1 链路
   覆盖上报**（append-only，旧快照不改）。

## 4. API 形态（一期同步，上限护航）

`POST /api/v1/doc/parse-and-attach`（multipart：`file` + `dataset_id`，权限同数据快照上传）：

- 同步执行，**上限护航**：PDF 按 `text_pages=20`（现有 files/ocr 缺省）+ 文本截断
  12k 字符；OCR 300s + LLM 120s 的最坏链路 ~7 分钟，超时由 httpx 层控制并如实报错；
  文档量大的批量场景留待异步化（worker）——不在 P2 范围；
- 返回：`snapshot_id` + `document_parse` + 抽取披露（dropped / low_confidence /
  truncated），前端可直接渲染"哪些字段自动抽取、哪些需人工补"；
- 新路由挂 `mateval/doc/` 前缀（权限点复用数据快照上传，不新增权限面——四处同步
  规则不受影响）。

## 5. 降级矩阵（§12.2 口径）

| 故障 | 处置 |
| --- | --- |
| OCR 不可用（仅 PDF 路径） | 503 + 明确提示转 P1 人工路径；docx 路径不受影响 |
| LLM 不可用 | docx 模板命中路径不受影响（确定性）；其余路径失败返回详情，转人工 |
| LLM 输出非法 JSON | 重试 0 次，直接判失败（不猜），返回原始输出片段供人工排查 |
| 抽取 0 字段 | 不落产物（保持 N/A），返回 `dropped/low_confidence` 全量披露 |

## 6. 测试与验收

单测（不依赖真实 OCR/LLM，mock 两个客户端）：

1. 模板 docx 命中 → 确定性路径，LLM 未被调用；
2. 非模板 docx → LLM mock 抽取 → 硬门匹配值落产物、不匹配值丢弃并披露；
3. 低置信字段不落产物、全低置信不落快照；
4. 输入截断披露；非法 JSON 判失败；
5. OCR / LLM 不可用降级返回；
6. 产物 metadata 带 `producer/extraction`，消费端 `metadata.document_parse` 读取兼容
   （现有 DOC 算子不改）。

验收（部署实测）：向演示数据集上传一份**非模板 PDF** → 自动落 `document_parse` →
重评 → `doc_score` 按"高置信字段"计分且披露清单可见；上传一份扫描件在 OCR 停用时
得到明确降级提示。

## 7. 工作量与边界

- 新增：`app/common/doc_extract.py`（抽取核+硬门）、`app/modules/doc/`（router+service，
  薄层）、schemas；改动：无迁移（metadata 透传）、无新权限点、无配置新增
  （阈值/截断为模块常量，集中一处）；
- 前端：数据集详情页「上传说明文档」入口 + 披露展示（API 先行，前端可随后补）；
- 不做的事：不做批量异步队列；不做表格→结构化字段映射（表格内容进章节文本）；
  不改消费端算子与聚合。

## 8. 落地记录（2026-12-18）

**交付物**：

| 交付物 | 说明 |
| --- | --- |
| `app/common/doc_extract.py` | 抽取核：分流（模板命中→确定性 / 否则 OCR+LLM）、防幻觉硬门、置信门、占位符拦截、输入截断 12k |
| `app/modules/doc/{__init__,service,routers}.py` | `POST /api/v1/doc/parse-and-attach`（multipart，权限同快照上传），落库复用 `data.service.create_snapshot`（append-only + 审计） |
| `MODULE_DOC = "DOC"` | 新模块错误码（common/errors.py） |
| `tests/test_doc_extract.py` | 12 例：路径分流（模板不调 LLM / 非模板 / PDF / 类型拒绝）、quote 硬门、置信门、全低置信不落产物、非法 JSON、截断披露、占位符拦截、API 落库与 422 |

**实施中发现的补充设计（评审驱动）**：LLM 会把模板占位提示抽成"内容"（quote 硬门拦不住
——占位符本来就在原文里）。硬门增加**占位符归一化黑名单**（复用 `TEMPLATE_PLACEHOLDERS`），
命中的值进 `low_confidence_fields` 不落产物。空模板上传 → 抽取仅剩真实文档名 → 按口径落
最小产物（字段空=0 分），人工复核路径不变。

**部署实测（真实平台服务）**：

- 非模板 PDF（手写单页）：OCR 1 页提取 → LLM（channel=direct）抽取 → 硬门通过 →
  产物落库 `basic.title` + `content.performance`，披露
  `{dropped:[], low_confidence:[], truncated:false, ocr_pages:1}`；
- 空模板 docx：LLM 抽到的四个占位提示全部被拦截，产物仅剩真实标题；
- 后端 391 passed，ruff 通过；消费端 DOC 算子零改动（`metadata.document_parse` 读取兼容）。
