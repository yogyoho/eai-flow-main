# 材料数据集溯源存证技术规范

> 编号：Q1-MATEVAL-TRACE-2026 · 版本：1.0 · 状态：发布
> 本规范基于 MatEval 溯源认证模块的实际实现编制。

## 1 范围

本规范规定了材料数据集的溯源存证技术要求，包括六要素登记、指纹计算、
Merkle 树存证、签名算法、血缘事件记录、版本谱系管理与三类证据交叉核验。

## 2 六要素登记

数据集注册时**必须**登记以下六项元数据（缺一不可注册）：

| 序号 | 要素 | 说明 |
| :-: | --- | --- |
| 1 | 来源主体 | 数据提供方名称/单位 |
| 2 | 样品或计算对象 | 材料牌号/试样描述/计算体系 |
| 3 | 仪器与软件 | 测试设备型号或计算软件版本 |
| 4 | 生成条件 | 实验环境或计算参数摘要 |
| 5 | 原始记录 | 原始数据编号或存储位置 |
| 6 | 处理版本 | 数据加工流水线版本标识 |

**规则**：六要素缺失时注册接口返回 422。可通过 `MATEVAL_REQUIRE_SIX_ELEMENTS=0`
关闭（仅限测试环境）。

## 3 指纹计算

### 3.1 算法

数据集与原始文件的指纹使用 SHA-256 算法，格式为 `sha256:<64 位小写 hex>`。

### 3.2 版本指纹

数据集每次变更产生新版本（新指纹）。版本号由服务端自动递增（v1, v2, …），
版本间记父子关系（`parent_version_no`）与变更摘要（`change_summary`）。

### 3.3 规则

- 指纹相同的数据集版本会被拒绝（唯一约束）；
- 登记新版本后需重新评价，不自动继承旧等级；
- 历史报告绑定当时的版本指纹。

## 4 Merkle 树存证

### 4.1 结构

一批文件/事件的指纹作为叶子节点构建二叉 Merkle 树。根哈希（Merkle root）
作为整批数据的存证摘要。

### 4.2 验证

单个文件的存证证明 = Merkle 路径（从叶子到根的兄弟哈希序列）。
验证时重算路径哈希，与根哈希比对即可确认该文件在存证批次中。

### 4.3 分区

存证链按 `notarized_at` 月分区（RANGE 分区），主键 `(proof_id, notarized_at)`。

### 4.4 签名算法

| 配置 | 算法 | 密钥来源 |
| --- | --- | --- |
| `MATEVAL_SIGNING_ALG=ed25519`（缺省） | Ed25519 | `MATEVAL_SIGNING_KEY_FILE`（PEM 或 64 hex 种子） |
| `MATEVAL_SIGNING_ALG=sm2` | SM2（国密） | `MATEVAL_SIGNING_SM2_PRIVATE_KEY`（64 hex） |

签名结果记录 `signature_alg` 字段，验签按字段分派。

### 4.5 时间戳

数据级存证（`mev_lineage_proof`）预留 `tsa_receipt` 列用于存储权威时间戳回执。
时间戳验证项（`ts`）在无 TSA 服务时**如实标注为未验证**，不伪造。

## 5 血缘事件记录

### 5.1 事件类型

血缘事件按处理环节分类，事件类型枚举：
`collect / parse / transform / annotate / evaluate / authorize / publish`
（图像类追加 `extract / clean / crop / denoise`）。

### 5.2 事件属性

每条血缘事件必须包含：

- 边标识（edge_id，上报方幂等键）；
- 数据集 ID 与事件类型；
- 源引用（from_ref）与目标引用（to_ref）；
- 操作者（operator）与操作者版本；
- 输入指纹与输出指纹；
- 来源（pipeline / agent / manual）；
- 发生时间（occurred_at）。

### 5.3 规则

- 事件只增不改：更正通过 void 标记 + 新事件替代；
- 人工补录（source=manual）在血缘完整率中权重减半（0.5 vs 系统上报的 1.0）；
- 指纹连续性断裂（continuity_broken）不可回改历史，必须补录并留痕；
- 连续两轮血缘完整率 N/A 的数据集，第三轮强制 0 分。

## 6 版本谱系

版本表（`mev_dataset_version`）记录：

| 字段 | 说明 |
| --- | --- |
| version_no | 版本号（自动递增） |
| fingerprint | 该版本数据指纹 |
| parent_version_no | 父版本号 |
| change_summary | 变更摘要 |
| change_type | 变更类型：append/correct/reprocess/retract |
| proof_id | 存证关联 |

**规则**：版本只追加不改写。历史报告绑定当时的版本指纹，重新评价生成新记录。

## 7 三类证据交叉核验

### 7.1 证据类型

对同一数据集，三类独立证据交叉比对：

1. **原始实验记录**（exp_record）
2. **计算日志**（calc_log）
3. **文献原文**（literature）

### 7.2 核验结论

每条交叉核验记录输出四态结论：

| 结论 | 含义 | 对 AIU-03 的影响 |
| --- | --- | --- |
| consistent | 三方证据一致 | 计 1 分 |
| partial | 部分一致 | 计 0.5 分 |
| inconsistent | 三方矛盾 | 计 0 分 |
| insufficient | 证据不足 | **剔除分母**（不是不一致，是没法比） |

### 7.3 脱敏

交叉核验记录与结果明细表按 HASH 分区，不可变（触发器守卫）。

## 8 凭证管理

凭证分四种类型：来源资质（org_qualification）、仪器检定（instrument_calibration）、
文献 DOI（literature_doi）、节点签名（node_signature）。

每条凭证记录：签发方、签发时间、过期时间、吊销状态、签名与验签结果。
凭证验签使用配置的签发方公钥（Ed25519 或 SM2）。

凭证有效率（TRU-02）= 有效凭证数 ÷ 全部凭证数。
来源主体资质（TRU-06）= 有效 org_qualification 数 ÷ 全部 org_qualification 数。

## 9 数据不出域

- 高值数据（`data_class = high_value`）只登记指纹与摘要，**明细不出域**；
- 节点侧部署（1+N 架构）时，评价可在节点侧执行，中心只汇聚结论与证据摘要；
- 跨租户/跨数据域的明细查询受行级安全约束（RLS），越权请求返回 403 并写审计。
