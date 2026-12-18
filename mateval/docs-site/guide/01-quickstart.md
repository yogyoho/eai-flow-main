# 01 快速上手与部署

## 这个系统解决什么问题

一批材料数据交到你手里，你要回答四个问题：它是哪儿来的、有没有被改过？里面有没有
机器编的内容？质量怎么样、能不能用？对某个研发任务它值不值？MatEval 就是把这四件事
做成一条流水线：登记数据 → 留证据 → 跑评价 → 出报告 → 有人不服走申诉。

## 谁用这个系统

| 你是谁 | 你主要做什么 | 从哪开始 |
| --- | --- | --- |
| 数据提供方 | 登记数据集、传证据、填复现要素、发起自己数据的评价 | 数据集页 → 注册 |
| 评价运营 | 发起评价、看报告、发布、管节点 | 工作台 → 评价任务 |
| 复核专家 | 系统拿不准的事交给你裁决 | 复核中心 |
| 规则管理员 | 维护指标卡、条款、抽样方案、权重 | 标准与配置 |
| 配置审批人 | 审批并发布上述配置 | 标准与配置 → 待审批 |
| 审计员 | 查审计日志、验哈希链 | 运维 → 审计 |

角色的详细划分见[功能矩阵](/roles/matrix)。

## 打开系统

浏览器访问 `http://<服务器地址>:2026/mateval/`，左侧导航共九组。登录走 EAI 平台
账号（同一套登录态，不需要单独注册）。

## 本地开发（给开发者）

```powershell
# 后端
cd mateval/backend
uv sync                        # 装依赖
uv run pytest tests -q         # 跑测试（403 个）
uv run uvicorn app.main:app --reload --port 8040

# 前端
cd mateval/frontend
pnpm install
pnpm dev                       # 开发预览
pnpm build                     # 出产物

# 复现执行器
cd mateval/sandbox-runner
uv sync
uv run pytest -q

# 文档站（本站）
cd mateval/docs-site
pnpm install
pnpm dev
```

## Docker 部署

容器编排在 `docker/docker-compose.mateval.yaml`，由 `docker/docker-compose.business.yaml`
引入（项目名 `eai-ext`）。

| 容器 | 干什么 | 端口 |
| --- | --- | --- |
| nginx | 总入口（:2026），分发页面和 API | 2026 |
| eai-ext-mateval-backend | 后端 API + 评价流水线 | 宿主 8040 |
| eai-ext-mateval-worker | 后台队列工作 | 不对外 |
| eai-ext-mateval-frontend | 网页界面 | 容器内 3040 |
| eai-ext-mateval-docs | 本文档站 | 容器内 3041 |
| eai-ext-mateval-sandbox-runner | 复现计算沙箱 | 不对外 |
| eai-ext-mateval-migrate | 数据库升级（一次性） | 不对外 |

```powershell
# 构建并启动
docker compose --env-file .env -p eai-ext -f docker/docker-compose.business.yaml build mateval-backend mateval-frontend mateval-docs
docker compose --env-file .env -p eai-ext -f docker/docker-compose.business.yaml up -d mateval-backend mateval-worker mateval-frontend mateval-docs
```

第一次启动时系统自动建表、写入基础数据（23 张指标卡、字典 2026.12.5、条款台账等）。
数据库结构变更走 alembic 迁移，compose 里的 migrate 容器会在后端启动前自动执行。

改了 nginx 路由后必须跑契约测试并重启 nginx：

```powershell
cd backend
python -m pytest tests -q -k "nginx or compose"
docker restart deer-flow-nginx
```

## 常用环境变量

| 变量 | 干什么 | 缺省 |
| --- | --- | --- |
| `MATEVAL_JWT_SECRET` | 登录验签密钥（回退用 `AUTH_JWT_SECRET`） | 无则 503 |
| `MATEVAL_REQUIRE_SIX_ELEMENTS` | 新数据集是否强制填六要素 | 1（强制） |
| `MATEVAL_SIGNING_ALG` | 存证签名算法：`ed25519` 或 `sm2` | ed25519 |
| `OCR_BASE_URL` | PDF 文字识别服务地址 | 容器内 ocr:8010 |
| `MATEVAL_LLM_BASE_URL` 等 | 大模型接口（文本检测、文档解析用） | 未配则相关功能如实报不可用 |
| `MATEVAL_REPRO_RUNNER_URL` / `_TOKEN` | 复现沙箱地址与令牌 | 未配则复现不可用 |

完整清单见 `mateval/backend/app/config.py`。
