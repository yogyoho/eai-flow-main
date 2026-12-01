# MatEval 离线部署说明（二期设计 §6.5）

离线包由 `mateval/scripts/offline-export.sh` 在联网构建机导出，包含镜像 tar、
compose 文件、环境变量模板与只读 MCP 服务。断网机器按下面步骤部署。

## 1. 解包与导入镜像

```bash
mkdir -p /opt/mateval && tar -xzf mateval-offline.tar.gz -C /opt/mateval
cd /opt/mateval
docker load -i images/mateval-backend.tar
docker load -i images/mateval-frontend.tar
docker load -i images/postgres-16-alpine.tar
```

## 2. 配置环境变量

```bash
cp env/.env.example .env
```

必须填写的变量：

- `JWT_SECRET_KEY` / `AUTH_JWT_SECRET`：与平台 gateway 同值，长度 ≥ 32 字节；
- `MATEVAL_INTERNAL_TOKEN`：MatEval 服务通道令牌；
- `BUSINESS_DB_USER` / `BUSINESS_DB_PASSWORD`：business-db 账号。

可选能力缺省关闭或降级：

- `MATEVAL_DISPUTE_FLOW_MODE=workflow` 且 `WORKFLOW_BASE_URL` 可达才启用平台仲裁；
- `MATEVAL_EXTERNAL_ANCHOR_MODE=none` 时不对外锚定，接口如实返回未配置；
- `MATEVAL_LLM_MODE=direct` 需配齐 `MATEVAL_LLM_BASE_URL/_MODEL`，否则文本探针判不可评；
- RAGFlow 三件套（`RAGFLOW_BASE_URL/_API_KEY/MATEVAL_RAGFLOW_DATASET_ID`）缺省不检索，解释正文照常生成。

## 3. 启动

```bash
docker compose -p eai-docker --env-file .env \
  -f compose/docker-compose.business.yaml \
  -f compose/docker-compose.mateval.yaml \
  -f compose/docker-compose.mateval.offline.yaml up -d
```

`mateval-db-init` 在 business-db 上创建 `mateval` 库（已存在则跳过），
`mateval-migrate` 执行 `alembic upgrade head`，两者成功后才启动后端。

## 4. 验收

```bash
docker compose -p eai-docker ps
curl -fsS http://127.0.0.1:8040/health
```

全部服务 healthy、`/health` 返回 200，即离线交付完成。业务入口仍为平台 nginx
的 `/mateval/`；`mateval-backend` 默认只绑定 `127.0.0.1`，不额外暴露端口。

## 5. 只读 MCP（可选）

`mcp/server.py` 仅用标准库，宿主上有 Python 3.10+ 即可运行：

```bash
export MATEVAL_API_BASE=http://127.0.0.1:8040/api/v1
export MATEVAL_INTERNAL_TOKEN=...
python3 mcp/server.py                 # stdio
python3 mcp/server.py --http 8765     # HTTP：POST /mcp，GET /health
```

HTTP 模式在非回环地址部署时，必须设置 `MATEVAL_MCP_TOKEN` 并要求
`Authorization: Bearer <token>`。
