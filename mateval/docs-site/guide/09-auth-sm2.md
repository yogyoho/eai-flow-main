# 09 存证与国密签名

## 存证链

血缘事件 / 数据级存证按 Merkle 树组织（`mev_proof_chain` / `mev_lineage_proof`），
锚定时本地私钥签名（私钥不进库，`MATEVAL_SIGNING_KEY_FILE` 或 SM2 hex 配置）。
未配置密钥时 `sign()` 返回 `("none", None)`——锚定只落 Merkle 根与头哈希，页面如实
标注"签名待补"；**不伪造签名，也不把未签名当作已验证**。

## 双算法（Ed25519 / SM2）

`app/common/signing.py` 按配置分派：

| 配置 | 值 | 说明 |
| --- | --- | --- |
| `MATEVAL_SIGNING_ALG` | `ed25519`（缺省）/ `sm2` | 非法值回落 ed25519 |
| `MATEVAL_SIGNING_SM2_PRIVATE_KEY` | 64 hex（d） | 与公钥配齐才启用 |
| `MATEVAL_SIGNING_SM2_PUBLIC_KEY` | 128 hex（x‖y） | |
| `MATEVAL_CREDENTIAL_PUBKEY_FILE` | PEM/hex | 凭证签发方 Ed25519 公钥 |
| `MATEVAL_CREDENTIAL_SM2_PUBKEY` | 128 hex | 凭证签发方 SM2 公钥 |

- `sign(message)` 按 `MATEVAL_SIGNING_ALG` 返回 `(算法, 签名 hex)`；算法进
  `signature_alg` 字段，锚定/凭证验签调用点零改动；
- `verify_signature(message, sig, alg)` 按字段分派：未知算法返回 **None**（未知 ≠
  失败），验不过返回 False；
- 凭证验签双算法过渡口径：Ed25519 公钥优先，不中且配置了 SM2 公钥再试 SM2；
- **历史锚定不受影响**：Ed25519 配置在位时，按锚上记录的 `signature_alg=ed25519`
  仍走 Ed25519 验签。

## 数据级存证验签

`mev_lineage_proof.verify_status`（unverified/pass/fail/expired）与 `verify_detail`
四项：`hash`（Merkle 根一致）、`sig`（签名有效）、`ts`（权威时间戳）、`ver`（版本）。
**SM2 已接入签名；TSA 尚未接入**——`ts` 项在无 TSA 回执时如实 false
（`TSA_RECEIPT_MISSING` / `TSA_VERIFY_UNAVAILABLE`），不伪造。TRU-04 存证可验性
按 `verify_status=pass` 占比计分。

TSA 接入两案（待平台供给）与验收口径见设计文档
`docs/designs/2026-12-18-mateval-authenticity-sm2-tsa-plan.md`。
