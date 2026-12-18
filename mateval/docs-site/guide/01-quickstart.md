# 01 快速上手与部署

## 本地开发

```powershell
# backend
cd mateval/backend
uv sync
uv run pytest tests -q          # 403 例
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

# 文档站（本目录）
cd mateval/docs-site
pnpm install
pnpm dev        # 本地预览
pnpm build      # 产出 .vitepress/dist
```

## Docker 部署（业务组）

容器编排在 `docker/docker-compose.mateval.yaml`，由 `docker/docker-compose.business.yaml`
include（`-p eai-ext`）。服务拓扑：

| 服务 | 容器 | 端口 | 角色 |
| --- | --- | --- | --- |
| nginx | deer-flow-nginx | 2026 | 单一入口：`/mateval/` 前端、`/api/mateval/*` → 后端 `/api/v1/*`、`/mateval/docs/` 文档站 |
| mateval-backend | eai-ext-mateval-backend | 127.0.0.1:8040 | FastAPI API + 内嵌流水线驱动 |
| mateval-worker | eai-ext-mateval-worker | — | outbox / 轮询侧工作（Temporal 关闭时） |
| mateval-frontend | eai-ext-mateval-frontend | 容器内 3040（不发布宿主端口） | 静态单页应用，base=/mateval/ |
| mateval-sandbox-runner | eai-ext-mateval-sandbox-runner | — | 复现执行器，**唯一挂 docker socket 的进程** |
| mateval-docs | eai-ext-mateval-docs | 容器内 3041（不发布宿主端口） | VitePress 文档站（本站） |

部署与升级：

```powershell
# 构建后端/前端/文档站镜像并重启
docker compose --env-file .env -p eai-ext -f docker/docker-compose.business.yaml build mateval-backend mateval-frontend mateval-docs
docker compose --env-file .env -p eai-ext -f docker/docker-compose.business.yaml up -d mateval-backend mateval-worker mateval-frontend mateval-docs
```

- 启动时 lifespan 先补建缺失表再落种子（幂等）；**DDL 变更走 alembic**（compose 的
  `mateval-migrate` 一次性服务会先于 backend 执行 `alembic upgrade head`）。
- 种子内容见 `mateval/backend/app/modules/evalconfig/seed_data.py`：23 张指标卡、
  23 个算子、字典 2026.12.5、条款台账、抽样方案示例、指标目标（未确认口径）。
- **改 `docker/nginx/nginx.conf` 的 mateval 路由后必须跑 nginx/compose 契约测试**
  （`cd backend && python -m pytest tests -q -k "nginx or compose"`），并重启 nginx 容器。

## 关键环境变量

| 变量 | 作用 |
| --- | --- |
| `MATEVAL_JWT_SECRET` | 会话验签密钥，缺省回退 `AUTH_JWT_SECRET`；两者皆缺或短于 32 字节时鉴权层 503（fail-closed） |
| `MATEVAL_REQUIRE_SIX_ELEMENTS` | 缺省 1：新注册数据集强制六要素，缺一即 422 |
| `MATEVAL_SIGNING_ALG` | 存证签名算法：`ed25519`（缺省）/ `sm2` |
| `MATEVAL_SIGNING_SM2_PRIVATE_KEY` / `_PUBLIC_KEY` | SM2 hex 密钥对（64/128 位），配齐并选 `sm2` 即启用国密签名 |
| `MATEVAL_CREDENTIAL_SM2_PUBKEY` | 凭证验签 SM2 公钥（Ed25519 优先、不中再试 SM2） |
| `OCR_BASE_URL` | 平台 OCR 服务（缺省 `http://eai-flow-ocr:8010`，仅 PDF） |
| `MATEVAL_LLM_BASE_URL/_API_KEY/_MODEL` | 平台 LLM 端点（OpenAI 兼容），GEN 文本探针与 DOC P2 抽取共用 |
| `MATEVAL_REPRO_RUNNER_URL` / `_TOKEN` | 沙箱执行器地址与令牌；与 `PROVISIONER_URL` 二选一 |
| `MATEVAL_REPRO_RUNNER_IMAGE` | 复算镜像 tag（如 `mateval-repro-python:3.12.7-r1`），预置、不隐式拉取 |

完整清单见 `mateval/backend/app/config.py`。
