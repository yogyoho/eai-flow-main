# MatEval 真实性判定与 SM2/TSA 接入方案（§7.1 存证链国产密码与权威时间戳）

- 日期：2026-12-18
- 状态：③a 真实性自动判定**已落地**（见 §1）；③b SM2/TSA **立项方案**（待批准，见 §2/§3）
- 前置：PATCH P0 已建 `integrity_verdict` / `authenticity_verdict` 双层判定列、
  `ck_report_authenticity_gate` 守卫与发布门（完整性非 pass 时真实性必须 na）；
  存证签名 Ed25519 已接（`app/common/signing.py`），SM2/TSA 未接入且
  `verify_detail` 对应项如实为 false（不伪造）。

## 1. ③a 真实性自动判定（已落地）

流水线 `aggregate` 阶段对每份新报告自动落判定（未发布报告仍可经
`POST /reports/{id}/verdicts` 人工复核改写）：

```
integrity = fail   硬门命中（G1 凭证伪造 / G2 标识篡改）
         = pass    可评指标证据链全齐（evidence_complete）
         = na      其余（证据不足，无法判定，不伪造）
authenticity = na   守卫口径：integrity 非 pass 时强制 na
             = NULL  integrity=pass 时留空（真实性结论待 SM2/TSA 证据接入后由 §2 判定）
```

- 判定进报告 bundle 与 `POST /reports` 聚合返回，前端报告详情可直接展示；
- 发布门不变：`integrity=fail/na` 时真实性非 na → 422 拒绝发布；
- 修复潜伏 bug：报告详情的 G1..G5 状态推导对 dict 型命中项 `set()` 会 500
  （命中项现在是 `{"gate": "G1", ...}` 形态，dict 与历史裸字符串都认）。

## 2. SM2 接入方案（③b-1，**已落地** 2026-12-18）

**现状**：`signing.py` 支持 Ed25519 / SM2 双算法（gmssl 3.2.2，纯 Python，已入依赖锁定）。

**方案**（已按此落地）：

1. **依赖**：`gmssl==3.2.2`（纯 Python SM2；连带 pycryptodomex）。
2. **配置**：`MATEVAL_SIGNING_ALG`（缺省 `ed25519`，可配 `sm2`）+
   `MATEVAL_SIGNING_SM2_PRIVATE_KEY`（64 hex d）+ `MATEVAL_SIGNING_SM2_PUBLIC_KEY`
   （128 hex x||y）；凭证验签公钥 `MATEVAL_CREDENTIAL_SM2_PUBKEY`（Ed25519 优先、
   不中再试 SM2 的过渡期双算法口径）。
3. **代码**：`signing.py` `sign()` 按配置分派（`("sm2", r||s 128 hex)`）；
   `verify_signature` 按 `signature_alg` 分派（未知算法仍返回 None）；
   锚定/凭证验签调用点零改动。
4. **测试**：`tests/test_signing_sm2.py` 9 例——SM2 签名/验签往返、篡改失败、
   非法签名不崩、未知算法返回 None、Ed25519 缺省不变（无密钥不伪造）、
   SM2 配置在位时历史 Ed25519 锚定仍按其 alg 验签（跨算法验不过=False）、
   凭证 SM2 公钥验签与无密钥 unknown。

## 3. TSA 接入方案（③b-2，待批准）

**现状**：`mev_lineage_proof.tsa_receipt` 列已有；verify 链的 `ts` 项因"无权威源"
如实 false（`TSA_VERIFY_UNAVAILABLE`）。

**方案（二选一，取决于平台供给）**：

- **A. RFC3161 时间戳服务**：平台部署/对接 TSA（如 `tsd` 或厂商网关）；
  MatEval 锚定时请求 time-stamp token（`POST` 存 `tsa_receipt`），verify 时校验
  token 签名与消息 imprint。依赖：RFC3161 客户端（建议 `python-rfc3161` 或平台
  SDK；ASN.1 解析重，不自研）。
- **B. 复用外部锚定服务**：`MATEVAL_EXTERNAL_ANCHOR_MODE=http` 已能落外部
  `anchor_id` + 签名；若锚定服务附带时间戳回执，把回执映射进 `tsa_receipt` 并在
  verify 时按服务约定校验（`ts=pass`），不改 MatEval 的锚定协议。

两案的共同验收：`verify_detail.ts` 从"恒 false"变为"按回执如实判定"；
未配置 TSA 时维持现状（false + `TSA_RECEIPT_MISSING`），不伪造。

## 4. 工作量预估

| 项 | 工作量 | 依赖 |
| --- | --- | --- |
| SM2（gmssl 双算法） | ~0.5 天 + 测试 | 依赖引入决策、密钥配置约定 |
| TSA（案 A RFC3161） | ~1 天 + 测试 | 平台侧 TSA 服务在位 |
| TSA（案 B 锚定回执映射） | ~0.5 天 + 测试 | 锚定服务回执格式确认 |
