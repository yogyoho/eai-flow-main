# MatEval Subsystem Agent Guide

本目录是 EAI 应用中心的独立数据可信评价子系统（MatEval）：FastAPI +
SQLAlchemy async + Alembic 后端（`backend/`），静态单页前端（`frontend/`，
由前端任务提供）。公共入口为 nginx `/mateval`，API 前缀 `/api/mateval`
（nginx 改写为后端 `/api/v1/*`）。覆盖范围：认证与网关委托、数据集溯源、
可信度评价、评价报告。

## Commands

```powershell
# backend
cd mateval/backend
uv sync
uv run pytest tests -q
uv run ruff check app tests
alembic upgrade head
uv run uvicorn app.main:app --reload --port 8040

# frontend
cd mateval/frontend
pnpm typecheck
pnpm build

# sandbox runner（复现执行器）
cd mateval/sandbox-runner
uv sync
uv run pytest -q
uv run ruff check .

# infra（仓库 backend 测试里的 nginx/compose 契约用例）
cd backend && python -m pytest tests -q -k "nginx or compose"
```

## Boundaries

- 网关委托鉴权必须透传 Cookie 头（HttpOnly access_token），不能改用
  Bearer 头（F-02）；nginx 侧 `/api/mateval/` 已带 `proxy_set_header Cookie
  $http_cookie`，改动路由时不得丢。
- 分区父表不能用 IDENTITY 主键（分区列参与主键）；事实表只追加，不
  UPDATE/DELETE，更正走补偿行。
- 会话验签密钥与 gateway 同源：`MATEVAL_JWT_SECRET` 缺省回退
  `AUTH_JWT_SECRET`，部署上 `JWT_SECRET_KEY` 与 `AUTH_JWT_SECRET` 同值；
  两者皆缺或短于 32 字节时鉴权层 503（fail-closed，不要放宽）。
- 改 `docker/nginx/nginx.conf` 的 mateval 路由后必须跑 nginx/compose 契约
  测试，并重启 nginx 容器才生效。
- 应用中心入口由 `backend/app/extensions/database.py` 的 seed、
  `config/permissions.yaml`、`deploy/offline/config/permissions.yaml` 和
  `config/roles_custom.yaml` 共同定义；新增权限点时保持四处同步。
- **幂等响应先编码再落 JSON 列**：`common/idempotency.save` 用
  `json.dumps(default=str)` 预转；新端点若直接把带 `datetime` 的 dict 交给
  幂等表，PG/SQLite 的 JSON 列都会抛 500（2026-12-01 现场复现）。
- 容器编排在 `docker/docker-compose.mateval.yaml`，由
  `docker-compose.business.yaml` include；前端容器内 ：3040、base=/mateval/，
  不发布宿主端口。
- **RAGFlow 1.0 建库接口不接受 `description`/`chunk_method`**：要
  `parser_id=naive` + `parse_type=1`（整数），解析完成判定看
  `ingestion_status=COMPLETED`，不是旧版的 `run=3`。容器内地址是
  `ragflow:9380`（compose 服务名），根 `.env` 的 `RAGFLOW_BASE_URL` 给宿主脚本
  用（`localhost:9380`），两者不要混用。知识源与灌库脚本：
  `deploy/ragflow/mateval-indicators.md` + `scripts/ragflow_seed.py`。
- **材料语义只从 OntoStudio 读，不在 MatEval 建第二套写入口**：术语与单位
  归一走 MCP（`ONTOSTUDIO_BASE_URL` + `/mcp/ontology` + `X-Internal-Auth`），
  本体不可达时退回本地单位别名表并在 REL check 披露 `unit_source`。指标-单位
  兼容性无法判定时返回 `None`（不可判定），**不得**当作违规。词条实例由
  OntoStudio 的 `scripts/seed_materials_vocabulary.py` 幂等写入（`dg_*` 零
  DDL）；改注册表后必须重启 OntoStudio，改词表后重跑脚本。
- **沙箱执行器是唯一挂 docker socket 的进程**：复现 `sandbox` 缺省走
  `mateval/sandbox-runner`（compose `mateval-sandbox-runner`，`POST /api/runs`），
  MatEval 后端/worker 不挂 socket、也不 `docker run`。执行器只接受白名单镜像、
  `NetworkMode=none`、非 root，接口里没有通用 exec/文件读写，**不要**为了顺手
  跑个命令给它加 exec 端点。启用条件是 `MATEVAL_REPRO_RUNNER_URL` 与
  `MATEVAL_REPRO_RUNNER_TOKEN` 同时非空，缺一视为未启用（回退
  `PROVISIONER_URL`，都没有则 422 `MEV-REP-50051`）。
- **复算镜像必须 pin tag 且预置**：`mateval-repro-python:3.12.7-r1` 由
  `mateval/sandbox-runner/repro-base/Dockerfile` 构建，执行器不隐式拉取；改依赖
  版本就换新 tag，别复用旧 tag（否则"同环境重跑"无法复述）。快照 `image_ref`
  存 `sha256:` digest 时只作证据，实际镜像取 `MATEVAL_REPRO_RUNNER_IMAGE`。

## Decisions

- 设计决策 D-01～D-14 见 MatEval 详细设计文档，不在此复制；文档入库后在此
  补充路径。
- Temporal 缺省关闭（`TEMPORAL_ENABLED=0`），争议仲裁走内置状态机
  （`MATEVAL_DISPUTE_FLOW_MODE=builtin`）；二期 `workflow` 模式已实现，执行
  需 EAI Workflow 在位，不可达时本地受理并标 `workflow_status=unreachable`。
- **二期四面对外契约**：数据快照 `/api/v1/data/snapshots`（高值数据集另需
  `mateval:highvalue`）、节点代理 `/api/v1/agent/*`（`mev_` 节点令牌）、外部
  锚定 `POST /api/v1/trace/anchors`（`MATEVAL_EXTERNAL_ANCHOR_MODE=http`）与
  只读 MCP（`mateval/mcp/server.py`，stdlib）。缺省关闭或降级，未配置的能力
  如实返回不可用，不伪造分数或签名。锚定区间不得重叠（重复/重叠回 409），
  否则 `anchor_id` 回填会互相覆盖，唯一约束也只会把冲突暴露成 500。
- **OCR 复用平台服务**：`eai-flow-ocr:8010`（eai-docker 组，同网络直连，无鉴权、
  仅 PDF、串行 → 客户端限流 2 并发、超时 300s）。客户端在
  `app/common/ocr.py`，对外端点 `POST /api/v1/files/ocr`；不可用抛
  `OcrUnavailable`，调用方按 §12.2 降级（凭证转人工录入），不得中断业务。
- **LLM 复用平台推理端点**：平台网内无独立 LLM 容器（gateway 进程内
  LangChain 直连外部端点），MatEval 以 OpenAI 兼容 `/chat/completions` 直连
  同一端点（`MATEVAL_LLM_BASE_URL/_API_KEY/_MODEL`，Bearer 仅在有 key 时带）。
  客户端在 `app/common/llm.py`；`MATEVAL_LLM_MODE` 缺省 `direct`，`gateway`
  （Agent 通道）优先；Agent 通道不返回 per-token logprobs，困惑度探针此时
  回退 `direct-fallback`。不可用抛 `LlmUnavailable`。
- **GEN 检测器口径**：数值三探针（分布异常/仿真特征/复现一致性，纯统计）
  样本源为复现回传偏差 `MevReproDeviation`（注意 Numeric 列返回 Decimal，须转
  float）；文本两探针走 LLM（gateway → direct 回退），样本面读最近文本快照；
  图像两探针为元数据与 8×8 DCT 频域（纯标准库，仅 8 位非隔行 PNG 可评）。
  融合 weighted_logit 按 `mat.detector.general` 配置集。全部不可评才 failed
  （MEV-GEN-50301），不可评检测器在 `detector_scores.degraded` 如实披露。
- **REL-02~05 从快照现算，缺依据判不可评**：算子读最近表格快照 + 规则包
  （最近一次校核所用版本 → 同域最新已发布 → `domain` 为空的通用包）+
  `mev_reference_value`；分母按校核类型各自计算（平行样对数 / 有效数值条数 /
  声明了单位的字段数 / 可比参考样本数）。缺参考值、标准不确定度、分组或单位
  声明时返回 N/A 并写"补齐即可评"，**不得**给 0/1 分；REL-01 只统计约束族
  违规，避免同一违规在 REL 维度重复扣分。四条指标共用 `operators._rel_inputs`
  在任务上下文字典里的缓存（`ctx` 每次 `_compute` 新建，无跨任务泄漏）。
- **AIU-02 结构化率只看非结构化来源**：分母是 text/image/mixed 快照，tabular
  不进分母；证据先取快照 `metadata.structured_records`，未声明时用**同指纹**的
  表格快照推导并标 `assumed_parsed=true`。部分快照未声明只披露不扣分，无非结构化
  来源或无解析产物判不可评（卡片 `na_rule`）。历史指纹快照不参与本次计分——
  否则改版后旧解析产物会把当前版本的分数拉偏。
- **AIU-03 标注质量按卡片公式优先**：有 `sampled_items`/`agreed_samples` 就按「一致样本 ÷
  抽检样本」计分（不等价改写成准确率），否则准确率与 F1 等权合成
  （`AIU03_COMPONENT_WEIGHTS`，集中一处便于按维度偏好调整）；只有一项时按该项计分并
  披露 `missing_component`，全缺才 N/A。`normalize_summary` 的 `annotation_audit` 分支负责
  识别计数并推导 `agreement_rate`（`sampled_items=0` 视为没抽检）。
- **字典发布即冻结，改指标要升版本**：`mev_dict_release.cards` 点名
  `(indicator_id, version)`，历史任务按任务 pin 的字典加载，所以**不要原地改已发布卡片**，
  也不要复用旧字典版本号。新增或修订单张卡时在 `_INDICATOR_META` 里写 `card_version`
  单张推进（缺省仍是 `INDICATOR_CARD_VERSION`），再新增一个 `DICT_VERSION`；`bootstrap`
  幂等插入，旧卡片与旧字典原样保留。新增/下线指标必须同步复核维度内建议权重和为 1
  （`tests/test_dict_release.py` 固定校验），否则维度分会被暗中缩放。
- **GEN-03 用途声明随快照上报，缺省只限高值数据**：必需项是允许用途、禁用场景、隔离存储
  要求（分母固定 3），位置 `metadata.usage_declaration`（别名 `usage`）优先、回退同名顶层
  字段；空白串/空数组/对象视为未声明。要求触发缺省 `data_class = high_value`，快照
  `usage_declaration_required: true` 只能加严、**不能**放行高值数据——放行只能改
  `data_class`（有审计）。未纳入要求、要求成立但无快照 → N/A；有快照但一项未声明 → 0 分
  （真实不合格，不是"未知"）。卡片 1.1.0 已随字典 2026.12.1 发布，旧字典 2026.11.1 保留。
- **读 AIU 依赖摘要必须走 `aiu.service.dependency_summary`**：`mev_aiu_dependency.summary`
  落的是归一化完整结果 `{"summary": {...}, "missing": [...]}`，算子直接
  `dep.summary.get("accuracy")` 会对不上包装层、永远判 N/A（2026-12-01 修复）。
  该函数同时兼容早期/外部直写的平铺 dict。
- **SQLite 测试/本地的并发写**：引擎统一 WAL + busy_timeout=30s
  （`app/db/engine.py` 连接事件）；血缘批量上报对 `database is locked` 的
  被拒行整批幂等重放（≤3 轮，edge_id+payload_hash 幂等）；审计取号
  MAX+1 竞态用保存点重试。PG 部署不受影响。
