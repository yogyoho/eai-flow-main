# MatEval — 数据可信评价子系统

EAI 应用中心的独立子系统：对数据集做**溯源认证、可信度评价、AI 生成
鉴定、复现性评测与价值评估**。应用中心入口在「数据可信」域，访问路径
`/mateval`（应用中心卡片新 tab 打开）。

## 目录结构

```
mateval/
├── AGENTS.md            # 代理指南（范围 / 验证 / 陷阱 / 决策）
├── README.md            # 本文件
├── backend/             # FastAPI 后端（uv + SQLAlchemy async + Alembic）
│   ├── app/             #   app/main.py 装配；app/modules/<模块>/routers.py 自动发现
│   ├── alembic/         #   迁移（alembic upgrade head）
│   ├── tests/           #   pytest
│   └── Dockerfile
├── frontend/            # 静态单页应用（nginx，base=/mateval/）
│   └── src/lib/nav.ts   # 9 组 38 项导航（对齐原型 V0.2 shell.js）
├── sandbox-runner/      # 复现执行器：每任务一次性容器跑复现脚本（只挂 docker socket）
├── mcp/                 # 只读 MCP 服务（stdlib，stdio + HTTP）
├── deploy/              # 离线交付：环境变量模板与部署说明
└── scripts/             # 离线导出脚本
```

## 平台接入（EAI-CUSTOM）

- compose：`docker/docker-compose.mateval.yaml`，由 `docker-compose.business.yaml`
  include（`eai-ext` 组）；数据库为 business-db 上的独立 `mateval` 库。
- nginx：`/api/mateval/*` → `mateval-backend:8040/api/v1/*`；
  `/mateval/*` → `mateval-frontend:3040`（不发布宿主端口）。
- 鉴权：同源 Cookie 委托网关校验（不使用 Bearer）；验签密钥与 gateway 同源
  （`MATEVAL_JWT_SECRET` → 回退 `AUTH_JWT_SECRET`）。

## 本地起后端

```powershell
cd mateval/backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8040
# 健康检查 http://127.0.0.1:8040/health
```

## compose 起法（含平台入口）

```bash
make eai-ext-up        # 在仓库根目录；浏览器入口 http://localhost:2026/mateval/
make eai-ext-logs      # 跟踪日志
make eai-ext-down      # 停止
```

## 复现执行器（沙箱）

复现任务 `executor=sandbox` 缺省走自有执行器 `mateval-sandbox-runner`：按任务起一次性
容器（无网络、非 root、资源限额、超时 SIGKILL），只回传 `result.json` 与截断日志；
它是唯一挂 `docker.sock` 的进程，MatEval 本体不碰 socket。

1. 预置复算镜像（执行器**不隐式拉取**）：

```bash
docker build -f mateval/sandbox-runner/repro-base/Dockerfile \
  -t mateval-repro-python:3.12.7-r1 mateval/sandbox-runner/repro-base
```

2. 在 `.env` 里设令牌（与执行器同值；空 = 不启用，任务回退供给器或 422）：

```bash
MATEVAL_REPRO_RUNNER_TOKEN=<random>
# 可选覆盖：MATEVAL_REPRO_RUNNER_URL / MATEVAL_REPRO_RUNNER_IMAGE
```

3. 起服务：`mateval-sandbox-runner`，健康检查 `GET /healthz`（容器内不发布宿主端口）。

平台供给器（`PROVISIONER_URL`，K8s）保留为兼容回退；两者都未配置时创建沙箱任务
返回 422 `MEV-REP-50051`，不会伪造执行结果。

## 数据集注册

新注册数据集默认强制六要素：来源主体、样品或计算对象、仪器与软件、生成条件、原始记录、处理版本。历史数据集保持 NULL；测试/历史兼容可设 `MATEVAL_REQUIRE_SIX_ELEMENTS=0`。

## 测试命令

```powershell
cd mateval/backend
uv run pytest tests -q
uv run ruff check app tests

cd mateval/frontend
pnpm typecheck
pnpm build

cd mateval/sandbox-runner
uv run pytest -q
uv run ruff check .
```
