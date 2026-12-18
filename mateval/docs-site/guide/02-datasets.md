# 02 数据集与证据上报

## 数据集注册（六要素）

入口：`POST /api/v1/trace/datasets`（前端：数据集页 → 注册）。

**新注册数据集默认强制六要素**（`MATEVAL_REQUIRE_SIX_ELEMENTS=1`，缺省开）：来源主体、
样品/计算对象、仪器与软件、生成条件、原始记录、处理版本——缺一即 422。仅历史/测试兼容
可设 0。记录级 `key_missing` 会把报告等级上限压到 C。

数据集是中心实体（业务键 `urn:mat:ds:<node>:<domain>:<seq>`）；版本 = 指纹变化，当前
版本指纹在评价任务创建时锁定。

## 样本面（数据快照）

入口：数据集详情页 → 样本面 → **上传样本面**；`POST /api/v1/data/snapshots`
（权限 `mateval:evaluate`，高值数据集另需 `mateval:highvalue`）。

- 记录为 JSON 数组：表格按列名取值；文本带 `text`；图像带 `image_b64`（base64 PNG/JPEG）。
- 样本整包按 canonical JSON 存对象存储，库内只留 key、指纹与列定义（append-only，
  上传/下载计审计）。
- **谁消费样本面**：REL-02~06 从最近表格快照现算；AIU-02（旧卡）结构化率；GEN 文本/
  图像探针读最近文本快照；DOC 算子读 `metadata.document_parse`。
- 历史指纹的快照不参与当前计分——指标只对当前版本的数据负责。

### 申报合成占比（GEN-02 对账面）

上传对话框的「申报合成占比（可选，0~1）」写入快照
`metadata.declared_synthesis_ratio`。GEN-02@1.1.0 在申报 + 检出占比齐备时用原型公式
`1 − min(1, |d−r| / max(d, 0.01))`；不填走融合分档代理口径。

## 说明文档（DOC 生产端）

让 DOC-01/02 可评的证据是快照 `metadata.document_parse`。两条生产通道：

| 通道 | 适用 | 入口 |
| --- | --- | --- |
| 模板 docx（P1） | 按模板撰写的新文档 | 数据集详情页 → **上传说明文档**；或 `mateval/scripts/doc_parse_adapter.py` |
| 存量 docx/PDF（P2） | 任意结构的已有文档 | 数据集详情页 → **上传说明文档**（同一入口，后端自动分流） |

后端分流规则：docx 命中模板契约 → 确定性解析（不调 LLM）；否则 OCR（仅 PDF）+ LLM
抽取，逐字段附原文引用过**防幻觉硬门**、置信 < 0.60 不落产物、占位提示拦截——
模型猜的值进不了产物。详见 [05 DOC 维度与文档生产端](05-doc-producer)。

## 凭证与存证

- 凭证（来源资质 / 仪器检定 / 文献 DOI / 节点签名）挂在数据集或节点名下，TRU-02/06
  按有效期与吊销状态计分；签发方可配公钥验签（Ed25519 / SM2）。
- 血缘事件（collect/parse/transform/annotate/evaluate/authorize/publish）经
  `POST /api/v1/trace/events` 上报，TRU-01/03/05 直接消费；人工补录事件权重减半并
  计入指纹连续性。
