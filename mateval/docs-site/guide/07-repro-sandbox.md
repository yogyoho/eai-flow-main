# 07 复现与沙箱执行器

## 复现要素快照（P-16）

八要素：配方成分、工艺参数、测试标准、仪器与校准、脚本与代码、随机种子、软件版本、
数据快照；另有 8 项头元数据（数据集标识/指纹/模板/密级/包指纹/登记人/环境镜像/环境说明）。
模板：`general@1.0`（通用 16 项）/ `vasp@2.1` / `qe@1.4`（各 22 项 + 6 项模板必填）。
要素完备率低于 0.70 判「复现性不可评」（`MEV-REP-42201`），不判不合格。

## 复现任务

`POST /api/v1/repro/tasks`（executor = sandbox / node / offline）。回传回填后出箱
`repro.task.completed`，并自动创建 scope=["REP"]、trigger_type="repro" 的定向评价任务。

回传体（`ReproTaskReport`）可带**实际环境画像**（迁移 0026）：

| 字段 | 含义 | 来源 |
| --- | --- | --- |
| `actual_image_ref` | 实际执行镜像 digest | 沙箱路径：runner 回执透传；节点路径：节点采集 |
| `actual_env_fingerprint` | 实际环境（依赖锁定）指纹 | 沙箱路径：runner 环境探针（`pip freeze --all` sha256）；节点路径：节点采集 |

## 沙箱执行器安全边界

- **唯一挂 docker socket 的进程**：`mateval/sandbox-runner`；MatEval 后端/worker 不挂
  socket、也不 `docker run`；
- 只接受**白名单镜像**（`MATEVAL_SANDBOX_ALLOWED_IMAGES`），空白名单 = 全部拒绝；
- 容器边界写进 spec：`NetworkMode=none`、`CapDrop=ALL`、非 root 65534、内存/CPU/pids
  限额、超时 SIGKILL 按 `timeout` 回传（不伪装成"数据不合格"）；
- 接口只有三个：健康检查、发起 run、按 run_id 取回结果——**没有** exec/文件读写入口；
  **不要**为顺手跑命令给它加 exec 端点；
- 启用条件：`MATEVAL_REPRO_RUNNER_URL` 与 `_TOKEN` 同时非空（缺一视为未启用，回退
  `PROVISIONER_URL`，都没有则 422 `MEV-REP-50051`）。

## 复算镜像

`mateval-repro-python:3.12.7-r1` 由 `repro-base/Dockerfile` 构建（compose 的
`mateval-repro-image` 一次性服务预置），执行器**不隐式拉取**；改依赖版本就换新 tag，
别复用旧 tag——"同环境重跑"靠 tag 可复述。

## REP-01 环境强校验

`score = 0.5 × 声明要素齐备率 + 0.5 × 环境一致率`。可比项 = 镜像（快照 `image_ref`
vs 回传 digest，精确比对）+ 环境（`software_versions.fingerprint` vs 回传指纹）；
执行器未回传画像时如实降级为声明齐备率（`detail.env_match=not_available`），不一致
→ `env_mismatch:{item}` 命中。
