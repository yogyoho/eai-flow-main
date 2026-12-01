# MatEval 后端开发公约（模块开发者必读）

分层：`routers.py`（FastAPI，薄）→ `service.py`（业务逻辑，收 `AsyncSession` 与 `RequestContext`）→ `app/models/*`。
模块目录：`app/modules/<模块>/{__init__.py,routers.py,schemas.py,service.py}`；`main.py` 自动发现并挂载 `router`，新增模块**不需要**改 main.py。

## 模型类名合同（app/models/*，由模型任务交付）

MevOperator, MevIndicatorCard, MevConfigProfile, MevDictRelease, MevNodeRegistry, MevDataset, MevDatasetVersion, MevLineageNode, MevLineageEdge, MevCredential, MevTermDictionary, MevEvalTask, MevEvalTaskStage, MevIndicatorResult, MevEvalReport, MevReviewTask, MevGenAssay, MevGenAssaySample, MevGenDetectorMetrics, MevRelCheck, MevRelViolation, MevReferenceValue, MevUnitConversion, MevReproSnapshot, MevReproTask, MevReproDeviation, MevAiuDependency, MevValueAssessment, MevValueBenchmark, MevUsageEvent, MevEnablementFeedback, MevDispute, MevReevalPolicy, MevBatchSchedule, MevContribution, MevNotification, MevAuditLog, MevIdempotency, MevEventOutbox, MevProofChain, MevProofAnchor, MevTermDictionary

列名按 DDL 文档（snake_case）。**不要修改 `app/models/*`**——那是模型任务的交付物；缺列时在报告里说明，不要自行加。

## 路由模板

```python
from fastapi import APIRouter, Depends, Request

from app.auth.deps import current_context, require, require_read
from app.auth.core import RequestContext
from app.common.responses import ok, paged, created, accepted
from app.common.errors import biz, not_found, MODULE_XXX

router = APIRouter(prefix="/api/v1/<模块>", tags=["<模块>"])

@router.get("/资源")
async def list_资源(request: Request, page: int = 1, page_size: int = 20,
                   ctx: RequestContext = Depends(require_read),
                   session=Depends(get_db)):
    ...
    return paged(items, total, page, page_size)
```

权限点：读 `mateval:read`（require_read）；写按模块用 `mateval:trace/evaluate/assay/review/publish/appeal/arbitrate/value/ops/config/approve/audit/highvalue`（`Depends(require("mateval:xxx"))`）。服务/节点通道用 `Depends(require_service)`。

## 信封与错误

- 成功一律 `ok/created/accepted/paged`（不要直接返回 dict）。
- 失败一律 `raise biz(MODULE_XXX, HTTP状态, 序号, 消息, details)` 或 `not_found(MODULE_XXX, "评价任务")`；不要 raise HTTPException（除 401/403 由鉴权层抛）。
- 错误码表见详细设计附录 A（`MEV-<模块>-<HTTP三位><两位序号>`）。

## 会话与提交

- 服务层函数收 `session: AsyncSession` 并负责 `await session.commit()`（一个业务动作一个事务）；routers 不 commit。
- 数据范围：凡查询 `MevDataset`（或经 dataset 关联的报告/任务）必须先
  `node_ids = await dataset_scope(request, ctx)`，`None` 不过滤、`[]` 全拒（直接返回空页）、
  `["*dept*"]` 表示按"节点归属部门 ∈ 用户部门"过滤（join `mev_node_registry.owner_dept_id`）。
- 行级安全会话变量：进入服务层前 `await set_scope(session, is_admin=ctx.is_admin, node_ids=…, can_high_value=ctx.can("mateval:highvalue"))`。

## 幂等、审计、出箱、存证

- `POST` 支持 `Idempotency-Key` 头：`req_hash = request_hash(body_dict)`；`check()` 命中直接 `ok(缓存data)`；落库前 `save()`。
- 每个写操作（发布、仲裁、配置审批、吊销、导出等）调用 `await audit.record(session, action="xxx.yyy", target_type=…, target_id=…, detail=…)`——同事务。
- 领域事件 `await outbox.enqueue(session, event_type=…, aggregate_type=…, aggregate_id=…, payload=…, destination=回调URL或"platform", secret_ref=None)`——同事务。
- 存证链 `await proof.append(session, event_type=…, target_type=…, target_id=…, payload_hash=…)`；核验 `await proof.verify(session, a, b)`。

## 评价流水线

缺省执行路径是**进程内驱动器** `app/modules/eval/pipeline.py`（阶段写 `mev_eval_task_stage`，Saga 只打标不删除）；Temporal 骨架（app/workflows + app/worker.py）已具备，MATEVAL_TEMPORAL_ENABLED=1 时启用。模块代码调用 `pipeline.start(task_id)` 即可，不要自建 asyncio 编排。

## N/A 与证据链

`score=None ⇔ na_flag=True ⇔ verdict="not_evaluable"`（数据库 CHECK 强制）；非 N/A 结果必须 `chain_complete=True` 且 `input_fingerprint`、`operator_version`、`evidence_uri` 齐备（CHECK 强制）。

## 测试

- 单测跑 SQLite（conftest 已配好）；需要 PG 分区/触发器/存证函数的测试加 `@pytest.mark.integration`。
- 服务层测试用 `app.db.engine.new_session()` + 手工构造数据；路由测试用 TestClient + `auth_headers`（内部令牌通道，权限全开）。

## 禁止

- 不要 import 平台网关的 `app.*`（那是另一个进程的包）；
- 不要修改 `app/models/*`、`app/main.py`、`app/auth/*`、`app/common/*`、`app/db/*`、`tests/conftest.py`；
- 不要引入新的第三方依赖；
- 不要运行 uv / pip / pytest（依赖正在安装，由汇总人统一验证）——写完用 `python -m py_compile` 自检语法。
