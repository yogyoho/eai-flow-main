# 更新记录

## 2026-12-18

- **指标卡目录收敛**：字典 2026.12.3 按原型 P-18 收敛为 23 张（TRU 6/GEN 3/REL 6/
  REP 3/AIU 3/DOC 2）；算子按 `operator_id` 分发，旧字典/旧卡保留只读兼容
- **口径升级**：字典 2026.12.4——TRU-01@1.2.0 连续 N/A 强制 0 分、GEN-02@1.1.0
  申报占比公式；字典 2026.12.5——REP-01@1.0.2 环境声明-实际强校验（迁移 0026 +
  runner 环境指纹探针）
- **报告完整性自动判定**：aggregate 阶段自动落 `integrity_verdict`（硬门 fail /
  证据链全齐 pass / 其余 na）；修复报告详情门控状态渲染的 dict 命中 500
- **DOC 生产端 P1**：doc-engine 模板（`seed_doc_template.py`）+ docx→document_parse
  适配器（`app/common/docx_parse.py` 契约 + `doc_parse_adapter.py` 上报）
- **DOC 生产端 P2**：`POST /api/v1/doc/parse-and-attach`——存量 docx/PDF 经平台
  OCR+LLM 抽取，quote 硬门 + 置信门 + 占位符拦截
- **前端**：数据集详情页「上传说明文档」入口 + 抽取披露展示；样本面「申报合成占比」字段
- **SM2 国密签名**：signing 双算法（Ed25519/SM2，gmssl）；缺省 ed25519 行为不变
- **e2e_demo**：端到端演示/回归脚本（部署实测 9/9 PASS）

## 2026-12-17 及以前

见 [设计与交付索引](/design/)；更早的页面/迁移交付记录（P-0~P-30、迁移 0010~0025、
左侧导航九组等）在各交付契约文档内。
