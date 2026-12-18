# 总体技术架构

> 组件怎么摆、数据怎么流、边界在哪。设计动机见 [系统设计思路](system-design)。

## 1. 技术栈

| 层 | 选型 |
| --- | --- |
| 后端 | Python 3.12 + FastAPI + SQLAlchemy async + Alembic（PG：PostgreSQL 16；测试：SQLite WAL） |
| 前端 | 静态单页应用（nginx 托管，base=/mateval/） |
| 文档站 | VitePress 静态站（本站，base=/mateval/docs/） |
| 任务面 | 进程内流水线驱动器（缺省）；Temporal 可选（`TEMPORAL_ENABLED`，缺省关） |
| 执行器 | `mateval/sandbox-runner`（唯一挂 docker socket；NetworkMode=none、非 root、白名单镜像） |
| 基础设施 | Docker Compose（业务组 `-p eai-ext`）、主 nginx 单一入口（:2026） |

## 2. 服务拓扑（compose 实况）

```
                      ┌────────────────────────── nginx :2026 ──────────────────────────┐
浏览器 / Agent ──────▶│  /mateval/          → mateval-frontend:3040（SPA，透传）          │
                      │  /mateval/docs/     → mateval-docs:3041（VitePress，透传）        │
                      │  /api/mateval/*     → mateval-backend:8040（rewrite /api/v1/*）  │
                      │  /api/ontostudio/*  → ontostudio-backend:8005（平台其余服务）     │
                      └──────────────────────────────────────────────────────────────────┘
                                          │
   mateval-backend:8040 ──┬─ PG(business-db:5432/mateval)
   mateval-worker        ─┤   对象存储（本地盘/AIO）
   mateval-sandbox-runner ┘   docker socket（白名单镜像一次性容器）
                                          │ 平台复用面（同网络直连）
        eai-flow-ocr:8010（PDF OCR）  ·  LLM 端点（OpenAI 兼容）  ·  ragflow:9380
        OntoStudio MCP（术语/单位归一）  ·  eai-flow-docengine:18910（MCP 文档引擎）
```

| 服务 | 容器 | 端口 | 说明 |
| --- | --- | --- | --- |
| nginx | deer-flow-nginx | 2026 | 单一入口；cookie 同源透传（网关委托鉴权 F-02） |
| backend | eai-ext-mateval-backend | 127.0.0.1:8040 | API + 内嵌流水线驱动；lifespan 建表 + 幂等种子 |
| worker | eai-ext-mateval-worker | — | outbox/轮询侧工作（Temporal 关闭时） |
| frontend | eai-ext-mateval-frontend | 内部 3040 | SPA，不发布宿主端口 |
| docs | eai-ext-mateval-docs | 内部 3041 | VitePress 文档站 |
| sandbox-runner | eai-ext-mateval-sandbox-runner | 内部 8041 | 复现执行器（fail-closed 令牌） |
| migrate | eai-ext-mateval-migrate | 一次性 | `alembic upgrade head`（先于 backend） |

## 3. 后端模块分层（`app/modules/`）

| 模块 | 职责 | 对应需求 |
| --- | --- | --- |
| auth / common | 网关委托鉴权（Cookie 透传）、审计、幂等、对象存储、出箱、签名、OCR/LLM 客户端 | 平台底座 |
| lineage（trace） | 数据集/版本/血缘边/术语/凭证/存证/交叉核验/自助验签 | 溯源与存证 |
| data | 数据快照（样本面，append-only） | 证据上报 |
| gen | 鉴定任务、检测器融合、用途声明、语料/划分/区域/一致性（P-08~P-12） | AI 合成鉴定 |
| rel / repro | 可靠性扫描与参考值；复现快照/任务/偏差/沙箱 | 可靠性与复现 |
| engine | 评价流水线（八阶段）、算子注册与分发、聚合、门控 | 质量评定（执行面） |
| evalconfig | 指标卡/算子目录/配置集/字典/条款台账/抽样方案/插件/模型注册（种子与治理面） | 质量评定（治理面） |
| sampling | 抽样方案与执行 | 抽样 |
| aiu | AI 可用性依赖与评分入口 | AIU 维度 |
| doc | 文档解析生产端（P2：OCR+LLM 抽取 → document_parse） | DOC 维度 |
| value / rerun / benchmark | 对照实验、贡献、复测、价值评估（P-23~P-26） | 价值评估 |
| ops | 复核队列、考核指标、审计视图、节点隔离（P-29/P-30） | 运营与审计 |
| provenance / model | 报告溯源证据包、模型注册与校准（P-27/P-28） | 报告与证据包 / 模型辅助 |
| agent / dispute / metrics / aiops | 节点代理、争议仲裁、考核统计、AI 运营页面 | 运营与底座 |

## 4. 数据架构要点

- **事实表只追加**：评价结果（HASH×16 分区）、审计、存证、违规明细（月分区）、血缘边
  （月分区）禁止 UPDATE/DELETE，更正走补偿行；守卫触发器强制；
- **治理面可版本化**：指标卡/配置集/字典/抽样方案/检测器组合发布即冻结，任务 pin
  四元组（字典/权重/阈值/规则集）；
- **报告双层判定列** + 守卫 CHECK（完整性非 pass → 真实性必须 na）；
- 大文本（样本包/报告 bundle/证据）进对象存储，库内只留 key + 指纹；
- SQLite（测试）与 PG（部署）双方言：模型层不表达 PG 方言特性（正则/数组子集/分区），
  迁移 0001 为 PG 专用 DDL。

## 5. 集成面（平台复用，不自建）

| 能力 | 复用点 | 降级 |
| --- | --- | --- |
| 鉴权 | EAI 网关委托（HttpOnly Cookie，`JWT_SECRET` 同源） | 密钥缺失 503 fail-closed |
| OCR | eai-flow-ocr:8010（仅 PDF，串行→客户端限流 2） | `OcrUnavailable` → 转人工 |
| LLM | OpenAI 兼容端点（gateway→direct 降级链） | `LlmUnavailable` → 降级不阻断 |
| 术语/单位 | OntoStudio MCP | 退回本地别名表并披露 `unit_source` |
| 检索 | RAGFlow 1.0（报告解释引用） | 未配置返回 disabled |
| 文档引擎 | docengine MCP（DOC 模板生成） | 脚本直跑不可达即报错 |
| 时间戳 | TSA / 外部锚定（**未接入**，如实 false） | 不伪造时间证明 |

## 6. 安全边界

- 沙箱执行器是**唯一**挂 docker socket 的进程；白名单镜像 + `NetworkMode=none` +
  非 root + 资源限额 + 超时 SIGKILL；无 exec/文件读写入口；
- 内部服务通道 `X-Internal-Auth`（fail-closed：令牌为空拒绝一切业务请求）；
- 数据范围行级安全：None 不过滤 / [] 全拒 / 节点白名单（`*dept*` 按部门展开）；
  高值数据另需 `mateval:highvalue`；
- 权限点四处同步：extension seed、`config/permissions.yaml`、离线权限、
  `config/roles_custom.yaml`。

## 7. 测试与质量门

| 层 | 手段 |
| --- | --- |
| 后端 | 403 例 pytest（ruff check/format），含聚合纯函数、算子口径、迁移 DDL 快照、字典冻结与分发 |
| 前端 | `pnpm typecheck` + `pnpm build` |
| 执行器 | 独立 pytest（容器边界/超时/幂等） |
| 接线 | 仓库 nginx/compose 契约测试（`-k "nginx or compose"`） |
| 端到端 | `mateval/scripts/e2e_demo.py`（六要素注册 → 样本面 → 说明文档 → 评价 → doc_score/integrity 断言） |
