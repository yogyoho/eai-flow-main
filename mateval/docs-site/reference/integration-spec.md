# MatEval 数据接入接口规范（供课题 3 RestCloud 团队）

> 版本：1.0 · 日期：2026-12-19 · 状态：正式发布
> 目标读者：课题 3 数据集成平台（RestCloud）开发团队

## 1. 接口概述

课题 3 治理后的数据集通过本接口推送至课题 1 MatEval 系统，触发可信度评价。
推送走**服务通道**（`X-Internal-Auth` 内部令牌鉴权），不需要用户登录态。

| 项 | 值 |
| --- | --- |
| 接口地址 | `POST /api/mateval/data/snapshots/sync`（nginx 代理至后端 `/api/v1/data/snapshots/sync`） |
| 鉴权方式 | `X-Internal-Auth` 请求头，值为 MatEval 部署侧分配的服务令牌 |
| Content-Type | `application/json` |
| 幂等性 | 同一 `(dataset_id, fingerprint)` 重复推送 → 创建新快照（append-only） |

## 2. 前置条件

在推送样本数据之前，目标数据集必须已在 MatEval 中注册（含六要素）。如未注册，先调用注册接口：

```
POST /api/mateval/trace/datasets
X-Internal-Auth: <服务令牌>
Content-Type: application/json

{
  "node_id": "your-node-id",
  "domain": "steel",
  "title": "数据集标题",
  "data_class": "internal",
  "fingerprint": "sha256:<64位hex>",
  "source_subject": "提供方名称",
  "sample_object": "材料/样品描述",
  "instrument_software": "测试仪器或计算软件",
  "generation_conditions": "生成环境描述",
  "raw_record_ref": "原始记录编号或URI",
  "processing_version": "加工版本号"
}
```

**六要素缺一不可**（缺一返回 422），这是评价的前提条件。

## 3. 推送样本数据

```
POST /api/mateval/data/snapshots/sync
X-Internal-Auth: <服务令牌>
Content-Type: application/json

{
  "dataset_id": "urn:mat:ds:<node>:<domain>:<seq>",
  "modality": "tabular",
  "records": [...],
  "metadata": { ... },
  "source": "restcloud-pipeline"
}
```

### 3.1 请求参数

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | :-: | --- |
| `dataset_id` | string | ✅ | MatEval 数据集标识（注册接口返回） |
| `modality` | string | ✅ | 数据模态：`tabular`（表格）/ `text`（文本）/ `image`（图像）/ `mixed`（混合） |
| `records` | array | ✅ | 数据记录数组，每条为一个 JSON 对象；**上限 5000 条/批**（服务端限流 `MATEVAL_DATA_SNAPSHOT_MAX_RECORDS`，超限 413） |
| `schema` | array | 可选 | 列定义 `[{"name":"列名","type":"number","unit":"MPa"}, ...]` |
| `metadata` | object | 可选 | 自定义元数据（如 `document_parse`、`declared_synthesis_ratio`） |
| `source` | string | 可选 | 数据来源标识（如 `"restcloud-pipeline-v2"`） |

### 3.2 records 格式约定

| 模态 | 记录格式 | 示例 |
| --- | --- | --- |
| tabular | 每条记录为一个对象，键为字段名 | `{"composition.total": 99.5, "tensile_strength": 812.0, "batch": "B01"}` |
| text | 每条记录含 `text` 字段 | `{"text": "拉伸断口呈沿晶断裂特征。"}` |
| image | 每条记录含 `image_b64`（base64）+ `media_type` | `{"image_b64": "iVBORw0KGgo...", "media_type": "image/png"}` |
| mixed | 可同时含 `text` 和 `image_b64` | 混合格式 |

### 3.3 metadata 中的特殊键

| 键 | 用途 |
| --- | --- |
| `document_parse` | 说明文档解析产物（DOC 维度证据），结构见下 |
| `declared_synthesis_ratio` | 申报合成占比 0~1（GEN-02 对账用） |
| `structured_records` | 声明已结构化的记录数（AIU-02 旧卡用） |

`document_parse` 结构：

```json
{
  "basic": {
    "title": "文档标题",
    "material_system": "材料体系",
    "process": "工艺描述",
    "test_standard": "测试标准编号",
    "version": "V1.0",
    "owner": "责任人"
  },
  "content": {
    "composition": "成分描述文本",
    "process": "工艺描述文本",
    "performance": "性能描述文本",
    "conclusion": "结论描述文本"
  }
}
```

### 3.4 响应

成功（201）：

```json
{
  "code": "OK",
  "data": {
    "snapshot_id": "mev.data.<uuid>",
    "dataset_id": "urn:mat:ds:...",
    "dataset_fingerprint": "sha256:...",
    "modality": "tabular",
    "sample_count": 100,
    "storage_key": "mev/data-snapshot/<hash>.json",
    "storage_fingerprint": "sha256:...",
    "created_at": "2026-12-19T00:00:00Z"
  }
}
```

## 4. 错误码

| HTTP | 错误码 | 场景 | 建议 |
| --- | --- | --- | --- |
| 401 | — | X-Internal-Auth 令牌不匹配 | 检查令牌配置 |
| 403 | MEV-COM-403xx | 权限不足 | 联系管理员 |
| 404 | MEV-DAT-40401 | dataset_id 不存在 | 先注册数据集 |
| 413 | MEV-DAT-41301 | records 超过上限 | 分批推送 |
| 413 | MEV-DAT-41302 | 样本包超大小限制 | 减少单批数据量 |
| 422 | MEV-TRC-422xx | 六要素缺失 | 补全后重新注册 |

## 5. 推荐对接流程

```
1. 双方交换服务令牌（线下安全渠道）
2. RestCloud 注册目标数据集（或使用已有数据集）
3. RestCloud ETL 管道清洗完成后调用 snapshots/sync 推送
4. MatEval 收到快照后可发起评价任务
5. 评价完成后 MatEval 回调或 RestCloud 轮询评价结果
```

### 5.1 分批推送建议

大数据集（>5000 条）建议分批推送：

- 每批 ≤ 5000 条记录（服务端限流；另受 50MB 单包上限 `MATEVAL_DATA_SNAPSHOT_MAX_BYTES` 约束）
- 每批使用相同的 `dataset_id`（创建多个快照）
- 最后一批推送完后，通过 `POST /api/v1/eval/tasks` 发起评价

### 5.2 幂等与重试

- 接口具备 append-only 语义：重复推送创建新快照，不覆盖旧快照
- 网络超时可安全重试，不会产生重复副作用
- 建议设置 HTTP 超时 ≥ 60s（大样本包处理需要时间）

## 6. 环境与联调

| 环境 | MatEval 地址 | 服务令牌 |
| --- | --- | --- |
| 开发 | `http://127.0.0.1:8040` | `mateval-test-internal-token` |
| 部署 | `http://<host>:2026/api/mateval` | 部署侧分配（联系管理员） |

联调步骤：

1. RestCloud 配置 MatEval 接口地址和服务令牌
2. 先用一条测试记录验证连通性（`POST /snapshots/sync`）
3. 确认 MatEval 收到快照（`GET /snapshots?dataset_id=` 可查）
4. 切换到正式数据管道
