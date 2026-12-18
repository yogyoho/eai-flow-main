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

- `MATEVAL_REQUIRE_SIX_ELEMENTS`：缺省 1，新注册数据集必须填写六要素；仅历史/测试兼容时设 0。
- 身份与会话验签：`JWT_SECRET_KEY` / `AUTH_JWT_SECRET`，与平台 gateway 同值，长度 ≥ 32 字节；
- `MATEVAL_INTERNAL_TOKEN`：MatEval 服务通道令牌；
- `BUSINESS_DB_USER` / `BUSINESS_DB_PASSWORD`：business-db 账号。

可选能力缺省关闭或降级：

- `MATEVAL_DISPUTE_FLOW_MODE=workflow` 且 `WORKFLOW_BASE_URL` 可达才启用平台仲裁；
- `MATEVAL_EXTERNAL_ANCHOR_MODE=none` 时不对外锚定，接口如实返回未配置；
- `MATEVAL_LLM_MODE=direct` 需配齐 `MATEVAL_LLM_BASE_URL/_MODEL`，否则文本探针判不可评；
- RAGFlow 三件套（`RAGFLOW_BASE_URL/_API_KEY/MATEVAL_RAGFLOW_DATASET_ID`）缺省不检索，解释正文照常生成；
- 本体语义层：`ONTOSTUDIO_BASE_URL` + `ONTOSTUDIO_INTERNAL_AUTH_TOKEN`（与
  `ontostudio-backend` 同值）。未配或不可达时单位归一退回本地别名表，
  REL 结果如实披露 `unit_source=local`，不阻断评价（详见 §6）。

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

## 6. 本体语义层（OntoStudio `materials` 域，可选）

材料体系 / 性能指标 / 试验标准 / 单位 / 仪器词表由平台 OntoStudio 提供，MatEval
只读消费（MCP `/mcp/ontology` + `X-Internal-Auth`），不在本系统建第二套写入口。
`materials` 域沿用零 DDL 模式，词条与 `market`/`eia` 同驻 `dg_entities`/`dg_relations`。

**6.1 启用**

1. 部署并启动 `ontostudio-backend`（平台侧服务，离线包已含镜像时按平台文档启动，
   默认 `0.0.0.0:8005`），确认 `_manifest.yaml` 已登记 `materials.yaml`。
2. 把同一个令牌写进两侧：`ontostudio-backend` 的
   `ONTOSTUDIO_INTERNAL_AUTH_TOKEN` 与 MatEval `.env` 的同名变量。
3. 灌词表实例（幂等，可重复执行）：

   ```bash
   docker exec -e PYTHONPATH=/app -w /app ontostudio-backend \
     /app/.venv/bin/python scripts/seed_materials_vocabulary.py --dry-run
   docker exec -e PYTHONPATH=/app -w /app ontostudio-backend \
     /app/.venv/bin/python scripts/seed_materials_vocabulary.py
   ```

   脚本写前校验 etype/谓词已在注册表声明（fail-closed），二次执行应为
   `relations_inserted=0`。**改注册表 `materials.yaml` 后必须重启
   `ontostudio-backend`**，改词表后重跑脚本。

**6.2 验收**

```bash
curl -fsS -X POST http://127.0.0.1:8005/mcp/ontology \
  -H "Content-Type: application/json" \
  -H "X-Internal-Auth: $ONTOSTUDIO_INTERNAL_AUTH_TOKEN" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"describe_ontology","arguments":{}}}'
```

返回对象含 `registry_version`/`fingerprint` 且对象与链接计数覆盖 `materials` 即接通。
再跑一次单位规范（`unit_norm`）REL 校核，结果 `unit_source=ontology` 表示走了本体；
`local` 表示已降级。

**6.3 降级矩阵（不得把「未知」当「违规」）**

| 情况 | 行为 |
| --- | --- |
| 未配置 `ONTOSTUDIO_BASE_URL` / `MATEVAL_ONTOLOGY_ENABLED=0` | 单位归一用本地别名表，`unit_source=local` |
| 请求超时（`MATEVAL_ONTOLOGY_TIMEOUT`，默认 3s）或非 200 / 响应畸形 | 同上，记 `local`，不阻断扫描 |
| 术语未登记 | 按精确匹配判断；指标-单位兼容性返回 `None`（不可判定），不判违规 |
| 已登记 | 按 `same_as` 别名链归一，`unit_source=ontology`，结果带 TTL 缓存（`MATEVAL_ONTOLOGY_CACHE_TTL`，默认 300s） |
