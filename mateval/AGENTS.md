# MatEval Subsystem Agent Guide

本目录是 EAI 应用中心的独立数据可信评价子系统（MatEval）：FastAPI +
SQLAlchemy async + Alembic 后端（`backend/`），静态单页前端（`frontend/`，
由前端任务提供）。公共入口为 nginx `/mateval`，API 前缀 `/api/mateval`
（nginx 改写为后端 `/api/v1/*`）。覆盖范围：认证与网关委托、数据集溯源、
可信度评价、评价报告。在线文档站 `docs-site/`（VitePress，`/mateval/docs/`，
与 ontostudio/docs-site 同款部署）。篇幅预算迁出的主题细节见
[docs/operating-notes.md](docs/operating-notes.md)。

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

# docs-site（VitePress 文档中心，/mateval/docs/）
cd mateval/docs-site
pnpm install
pnpm build
cd ../backend; uv run python ../docs-site/scripts/gen_indicators.py  # 种子变更后重生成指标卡参考页
```

## Boundaries

- 网关委托鉴权必须透传 Cookie 头（HttpOnly access_token），不能改用 Bearer 头
  （F-02）；nginx 侧 `/api/mateval/` 已带 `proxy_set_header Cookie $http_cookie`，
  改动路由时不得丢。
- 分区父表不能用 IDENTITY 主键（分区列参与主键）；事实表只追加，不
  UPDATE/DELETE，更正走补偿行。
- 会话验签密钥与 gateway 同源：`MATEVAL_JWT_SECRET` 缺省回退
  `AUTH_JWT_SECRET`；两者皆缺或短于 32 字节时鉴权层 503（fail-closed，不要放宽）。
- 改 `docker/nginx/nginx.conf` 的 mateval 路由后必须跑 nginx/compose 契约测试，
  并重启 nginx 容器才生效。
- 应用中心入口由 `backend/app/extensions/database.py` 的 seed、
  `config/permissions.yaml`、`deploy/offline/config/permissions.yaml` 和
  `config/roles_custom.yaml` 共同定义；新增权限点时保持四处同步。
- **幂等响应先编码再落 JSON 列**：`common/idempotency.save` 用
  `json.dumps(default=str)` 预转；新端点直接把带 `datetime` 的 dict 交给幂等表，
  PG/SQLite 的 JSON 列都会抛 500（2026-12-01 现场复现）。
- 容器编排在 `docker/docker-compose.mateval.yaml`，由
  `docker-compose.business.yaml` include；前端容器内 ：3040、base=/mateval/，
  不发布宿主端口。
- **RAGFlow 1.0 建库接口不接受 `description`/`chunk_method`**：要
  `parser_id=naive` + `parse_type=1`（整数），解析完成判定看
  `ingestion_status=COMPLETED`，不是旧版的 `run=3`；容器内地址 `ragflow:9380` 与
  根 `.env` 的宿主地址不要混用。
- **材料语义只从 OntoStudio 读**：术语与单位归一走 MCP，本体不可达退回本地别名表
  并在 REL check 披露 `unit_source`；兼容性无法判定返回 `None`（不可判定），
  **不得**当作违规；改注册表要重启 OntoStudio，改词表要重跑
  `scripts/seed_materials_vocabulary.py`。
- **沙箱执行器是唯一挂 docker socket 的进程**：MatEval 后端/worker 不挂 socket、
  也不 `docker run`；执行器只接受白名单镜像、`NetworkMode=none`、非 root，
  **不要**给它加 exec 端点。启用条件是 `MATEVAL_REPRO_RUNNER_URL` 与
  `MATEVAL_REPRO_RUNNER_TOKEN` 同时非空（否则回退 `PROVISIONER_URL`，都没有则
  422 `MEV-REP-50051`）。
- **复算镜像必须 pin tag 且预置**：`mateval-repro-python:3.12.7-r1` 由
  `repro-base/Dockerfile` 构建，执行器不隐式拉取；改依赖版本就换新 tag，
  别复用旧 tag（否则"同环境重跑"无法复述）。执行器回传实际环境画像
  （`actual_image_ref` 镜像 digest / `actual_env_fingerprint` 依赖指纹，迁移 0026），
  REP-01 据此做声明-实际强校验；未回传时如实降级为声明齐备率，不伪造一致。

## Decisions

- 设计决策 D-01～D-14 见 MatEval 详细设计文档，不在此复制；文档入库后在此补充路径。
- Temporal 缺省关闭（`TEMPORAL_ENABLED=0`），争议仲裁走内置状态机；二期
  `workflow` 模式已实现，不可达时本地受理并标 `workflow_status=unreachable`。
- **二期四面对外契约**（快照/节点代理/锚定/MCP）缺省关闭或降级，未配置的能力如实
  返回不可用，不伪造分数或签名；锚定区间不得重叠（重叠回 409）。细节见
  [docs/operating-notes.md](docs/operating-notes.md)。
- **OCR 复用平台服务**（`eai-flow-ocr:8010`，仅 PDF、串行 → 客户端限流 2 并发），
  不可用按 §12.2 降级为凭证人工录入，不得中断业务。
- **LLM 复用平台推理端点**（OpenAI 兼容 `/chat/completions`，`MATEVAL_LLM_MODE`
  缺省 `direct`，gateway 优先）；不可用抛 `LlmUnavailable`，按降级处理。
- **GEN 检测器口径**：数值三探针样本源为复现回传偏差（Numeric 须转 float），文本
  两探针走 LLM，图像两探针为元数据与 8×8 DCT；融合按 `mat.detector.general`。
  全部不可评才 failed（MEV-GEN-50301），不可评检测器在 `degraded` 如实披露。
- **指标目录以原型 P-18 的 23 张为任务口径（字典 2026.12.3 收敛，现行 2026.12.5）**：TRU 6 / GEN 3 /
  REL 6 / REP 3 / AIU 3 / DOC 2；落地明细与版本分配规则见
  `docs/designs/2026-12-18-mateval-indicator-catalog-convergence.md`；
  IND/RTM 基线口径修订见
  `docs/designs/2026-12-20-mateval-indicator-catalog-baseline-change-record.md`。
- **字典发布即冻结，改指标要升版本**：`mev_dict_release.cards` 点名
  `(indicator_id, version)`，历史任务按 pin 字典加载——**不要原地改已发布卡片**，
  也不要复用旧字典版本号。改单张卡在 `_INDICATOR_META` 写 `card_version` 单张推进，
  再新增 `DICT_VERSION`；`bootstrap` 幂等插入，旧卡与旧字典原样保留。新增/下线指标
  必须复核维度内建议权重和为 1（`test_dict_release.py` 固定校验）。
- **算子按 operator_id 分发，旧算子 ID 全部保留**：`operators.resolve(card)` 先按
  `card.operator_id`、缺省回退指标 ID；新旧字典里同指标号语义不同的卡（AIU-01/03、
  GEN-03、REL-06、REP-01~03 等）各自命中各自实现，历史复算口径不漂移。算子测试
  要用带 `operator_id` 的卡对象。
- **REL-02~06 从快照现算，缺依据判不可评**（N/A 写"补齐即可评"，不得给 0/1 分）；
  REL-01 只统计约束族违规，避免维度内重复扣分。口径细节见 operating-notes。
- **DOC 是报告级门槛维度，恒加载不参与五维加权**：`doc_score < 0.60` 报告受限
  （draft）；证据只读快照 `metadata.document_parse`，无解析产物记 N/A 不伪造 0 分。
  生产端双通道已落地：模板 docx 走 P1（doc-engine 模板 + `doc_parse_adapter`），
  存量 docx/PDF 走 P2（`POST /api/v1/doc/parse-and-attach`，OCR+LLM 抽取 + quote
  硬门/置信门/占位符拦截）；契约与用法见
  `docs/designs/2026-12-18-mateval-doc-producer-integration.md` §7 与
  `docs/designs/2026-12-18-mateval-doc-p2-ocr-llm-extraction.md` §8。
- **audit_required 只落在可评指标上**：mandatory 卡有分才落必审并触发复核；N/A 是
  "等待上报"、没有可审对象。sampled/none 不触发流水线必审。
- **读 AIU 依赖摘要必须走 `aiu.service.dependency_summary`**：直接
  `dep.summary.get("accuracy")` 对不上归一化包装层、永远判 N/A（2026-12-01 修复）。
- **SQLite 测试/本地的并发写**：WAL + busy_timeout=30s；血缘批量上报对
  `database is locked` 整批幂等重放；审计取号竞态用保存点重试。细节见 operating-notes。
