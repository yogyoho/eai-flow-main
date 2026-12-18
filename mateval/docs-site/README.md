# MatEval 文档中心（docs-site）

VitePress 静态文档站，部署于 nginx `/mateval/docs/` 子路径（容器 `mateval-docs:3041`），
与 `ontostudio/docs-site` 同款模式。

## 结构

```
overview/    总体设计三份总纲：需求规格说明 / 系统设计思路 / 总体技术架构（依据课题1任务书）
guide/       操作指南（快速上手 → 数据集/证据 → 评价与报告 → 指标字典 → DOC 生产端
             → 抽样六要素 → 复现沙箱 → 条款台账 → 国密签名 → 前端速览）
operating/   运行口径细则（与 mateval/docs/operating-notes.md 同源）
reference/   指标卡目录（脚本生成自 seed_data）/ 算子分发 / 字典版本沿革
design/      设计与交付文档快照（复制自仓库 docs/designs/2026-12-*mateval*.md）
scripts/     gen_indicators.py：从 seed_data 生成指标卡参考页（单一事实源）
```

## 命令

```powershell
pnpm install
pnpm dev        # 本地预览
pnpm build      # 产出 .vitepress/dist
# 重新生成指标卡参考页（种子变更后）
cd ../backend; uv run python ../docs-site/scripts/gen_indicators.py
```

## 部署

容器编排在 `docker/docker-compose.mateval.yaml` 的 `mateval-docs` 服务；nginx 路由
`/mateval/docs/`（`docker/nginx/nginx.conf`，前缀透传不改写）。改 nginx 路由后必须跑
仓库契约测试（`cd backend && python -m pytest tests -q -k "nginx or compose"`）。

## 内容同源约定

- `reference/indicators.md` 由脚本从 `seed_data.py` 生成，**不要手改**；
- `operating/notes.md` 与 `mateval/docs/operating-notes.md` 同步复制（AGENTS 细节的
  迁出载体），改口径时两处一起改；
- `design/` 是快照，仓库 `docs/designs/` 为原文——交付文档先写仓库，再同步快照。
