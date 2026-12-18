# MatEval 运行与口径细则（AGENTS.md 迁出内容）

本文件承接 `mateval/AGENTS.md` 因篇幅预算迁出的细节。AGENTS.md 保留陷阱与决策的
一句话版本，改代码前如涉及下列主题，先读这里对应的条目。

## 二期四面对外契约

- 数据快照 `/api/v1/data/snapshots`（高值数据集另需 `mateval:highvalue`）；
- 节点代理 `/api/v1/agent/*`（`mev_` 节点令牌）；
- 外部锚定 `POST /api/v1/trace/anchors`（`MATEVAL_EXTERNAL_ANCHOR_MODE=http`）；
- 只读 MCP（`mateval/mcp/server.py`，stdlib）。
缺省关闭或降级，未配置的能力如实返回不可用，不伪造分数或签名。锚定区间不得重叠
（重复/重叠回 409），否则 `anchor_id` 回填会互相覆盖，唯一约束也只会把冲突暴露成 500。

## OCR 复用平台服务

`eai-flow-ocr:8010`（eai-docker 组，同网络直连，无鉴权、仅 PDF、串行 → 客户端限流
2 并发、超时 300s）。客户端在 `app/common/ocr.py`，对外端点
`POST /api/v1/files/ocr`；不可用抛 `OcrUnavailable`，调用方按详细设计 §12.2 降级
（凭证转人工录入），不得中断业务。

## LLM 复用平台推理端点

平台网内无独立 LLM 容器（gateway 进程内 LangChain 直连外部端点），MatEval 以
OpenAI 兼容 `/chat/completions` 直连同一端点（`MATEVAL_LLM_BASE_URL/_API_KEY/_MODEL`，
Bearer 仅在有 key 时带）。客户端在 `app/common/llm.py`；`MATEVAL_LLM_MODE` 缺省
`direct`，`gateway`（Agent 通道）优先；Agent 通道不返回 per-token logprobs，困惑度
探针此时回退 `direct-fallback`。不可用抛 `LlmUnavailable`。

## GEN 检测器口径

数值三探针（分布异常/仿真特征/复现一致性，纯统计）样本源为复现回传偏差
`MevReproDeviation`（注意 Numeric 列返回 Decimal，须转 float）；文本两探针走 LLM
（gateway → direct 回退），样本面读最近文本快照；图像两探针为元数据与 8×8 DCT 频域
（纯标准库，仅 8 位非隔行 PNG 可评）。融合 weighted_logit 按 `mat.detector.general`
配置集。全部不可评才 failed（MEV-GEN-50301），不可评检测器在
`detector_scores.degraded` 如实披露。

## REL-02~06 指标口径

算子读最近表格快照 + 规则包（最近一次校核所用版本 → 同域最新已发布 → `domain`
为空的通用包）+ `mev_reference_value`；分母按校核类型各自计算（平行样对数 /
有效数值条数 / 声明了单位的字段数 / 可比参考样本数 / required 字段记录数）。缺参考值、
标准不确定度、分组或单位声明时返回 N/A 并写"补齐即可评"，**不得**给 0/1 分；
REL-01 只统计约束族违规，避免同一违规在 REL 维度重复扣分。REL-02~06 共用
`operators._rel_inputs` 在任务上下文里的缓存（`ctx` 每次 `_compute` 新建，无跨任务泄漏）。

## AIU 卡片口径

- **结构化率（旧字典卡算子 `aiu-structure-rate`，2026.12.3 收敛后无对应卡）**：
  分母是 text/image/mixed 快照，tabular 不进分母；证据先取快照
  `metadata.structured_records`，未声明时用**同指纹**的表格快照推导并标
  `assumed_parsed=true`。部分快照未声明只披露不扣分；历史指纹快照不参与本次计分。
- **标注质量（2026.12.3 卡 AIU-02 / 旧卡 AIU-03，算子 `aiu-annotation-quality`）**：
  有 `sampled_items`/`agreed_samples` 就按「一致样本 ÷ 抽检样本」计分，否则准确率与
  F1 等权合成（`AIU_ANNOTATION_COMPONENT_WEIGHTS`）；只有一项时按该项计分并披露
  `missing_component`，全缺才 N/A。`normalize_summary` 的 `annotation_audit` 分支
  识别计数并推导 `agreement_rate`（`sampled_items=0` 视为没抽检）。
- **读 AIU 依赖摘要必须走 `aiu.service.dependency_summary`**：
  `mev_aiu_dependency.summary` 落的是归一化完整结果
  `{"summary": {...}, "missing": [...]}`，直接 `dep.summary.get("accuracy")` 会对不上
  包装层、永远判 N/A（2026-12-01 修复）；该函数兼容早期/外部直写的平铺 dict。

## GEN-03（旧卡：用途受控声明，算子 gen-usage-compliance）

2026.12.3 的 GEN-03 换为「生成声明一致性」（`gen-declaration-consistency`，
`1 − |合规率 − 融合分|`，verdict=conflict 计 0 分转人工）；用途受控卡仅存于旧字典
2026.12.1/2026.12.2，算子保留复算。口径不变：必需项是允许用途、禁用场景、隔离存储
要求（分母固定 3），位置 `metadata.usage_declaration`（别名 `usage`）优先、回退同名
顶层字段；空白串/空数组/对象视为未声明。要求触发缺省 `data_class = high_value`，
快照 `usage_declaration_required: true` 只能加严、**不能**放行高值数据——放行只能改
`data_class`（有审计）。未纳入要求、要求成立但无快照 → N/A；有快照但一项未声明 →
0 分（真实不合格，不是"未知"）。

## 六要素与抽样（补充细节）

- **新注册数据集默认强制六要素**：`MATEVAL_REQUIRE_SIX_ELEMENTS=1`（缺省）时，来源
  主体、样品/计算对象、仪器与软件、生成条件、原始记录、处理版本缺一即 422；仅
  历史/测试兼容设 0。记录级 `key_missing` 会把报告等级上限压到 C。
- **绑定抽样方案由流水线 collect 自动执行**：任务锁定 `sampling_plan_id/version` 后，
  `collect` 用最新数据快照抽样并核查 `key_items`，同一任务复用已有
  `mev_sampling_run`；结果写入报告 `sampling_plan_id/version/sampling_run_id/
  sample_size/sampling_coverage`。方案弃用/缺快照会让 `collect` 失败（错误码透传），
  不要静默跳过；关键项不写成 `mev_record_result`（无指标归属）。

## SQLite 测试/本地的并发写

引擎统一 WAL + busy_timeout=30s（`app/db/engine.py` 连接事件）；血缘批量上报对
`database is locked` 的被拒行整批幂等重放（≤3 轮，edge_id+payload_hash 幂等）；
审计取号 MAX+1 竞态用保存点重试。PG 部署不受影响。
