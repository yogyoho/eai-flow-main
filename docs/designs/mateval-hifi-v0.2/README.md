# MatEval 高保真原型 · V0.2 补充页

《课题1 功能模块页面 UI 原型设计（UI-V0.2）》34 页清单里，本目录补齐既有原型缺的页面，并对
P-18 指标卡、P-22 价值画像、P-30 节点接入三页做本地覆盖改造（原件保持不动）。
样式与 `../mateval-hifi/` 完全一致：同一套 EAI 平台设计令牌、同一份 `assets/mev.css`、同一个外壳
`assets/shell.js`（9 组导航 + P 编号页面 + 自助验签 P-02b）。本目录不改动 `mateval/frontend`，也不改动
`../mateval-hifi/` 里的原件；复用页面通过相对路径直接链接过去。

## 怎么看

```powershell
# 在 docs/designs 下起静态服务（推荐，跨目录复用的相对路径同样可用）
cd docs/designs
python -m http.server 8124 --bind 127.0.0.1
# 打开 http://127.0.0.1:8124/mateval-hifi-v0.2/prototype-index.html
```

直接双击 `prototype-index.html` 也能看。右下角切换亮/暗主题，侧栏右缘圆形按钮折叠侧栏，
`Ctrl + K` 搜索菜单。原型没有后端：会改数据的按钮用顶部提示说明"将发生什么"，
弹窗、页签、权重滑块、样本量计算器都可以实际操作。

## 角色矩阵与操作导航

[`roles-matrix.html`](roles-matrix.html) 汇总 9 个业务角色的功能矩阵、角色操作导航图、38 个视图的
操作索引与权限点口径（含 `config/permissions.yaml` 的 14 个用户权限点、数据范围、与当前
`mateval/frontend/src/lib/nav.ts` 7 组 25 项导航的差异）。**角色授权口径仍待评审**：配置中
MatEval 的角色映射尚未落库，当前仅 `superadmin` 通配生效；矩阵中的权限包为建议方案，不代表
生产已分配权限。入口也从 `prototype-index.html` 页头与右侧“角色与权限”卡片提供。

## 页面清单

38 个视图 = 24 个新增与补充 + 3 个覆盖页 + 11 个复用（P-31 拆 4 个视图，另补充自助验签 P-02b）。
缺口编号对应 UI-V0.2 的缺口清单；覆盖页只在本目录改造，不修改既有原型原件。

| 组 | 编号 | 页面 | 文件 | 缺口 |
| --- | --- | --- | --- | --- |
| 工作台 | P-00 | 工作台首页 | `../mateval-hifi/index.html` | 复用 |
| 溯源认证 | P-01 | 数据集注册（六要素填报） | `p-01-dataset-register.html` | G1105 |
| 溯源认证 | P-02 | 证据链 | `p-02-proof-chain.html` | G1101 |
| 溯源认证 | P-02b | 自助验签（第三方独立核验） | `p-02b-self-verify.html` | G1101 补充 |
| 溯源认证 | P-03 | 血缘图谱 | `../mateval-hifi/trace-lineage.html` | 复用 |
| 溯源认证 | P-04 | 版本谱系 | `p-04-version-lineage.html` | G1106 |
| 溯源认证 | P-06 | 交叉核验 | `p-06-cross-check.html` | G1104 |
| 可信度评价 | P-05 | 报告详情 | `p-05-report-detail.html` | — |
| 可信度评价 | P-17 | 记录级明细 | `p-17-record-results.html` | G2103 |
| 可信度评价 | P-31a | 评价任务发起 | `../mateval-hifi/datasets.html` | 复用 |
| 可信度评价 | P-31b | 评价任务列表 | `../mateval-hifi/eval-tasks.html` | 复用 |
| 可信度评价 | P-32 | 争议仲裁 | `../mateval-hifi/disputes.html` | 复用 |
| AI 合成鉴定 | P-07 | 样本库 | `p-07-sample-corpus.html` | G1201 |
| AI 合成鉴定 | P-08 | 划分配置 | `p-08-split-config.html` | G1202 |
| AI 合成鉴定 | P-09 | 鉴定结果 | `../mateval-hifi/gen-assay-detail.html` | 复用 |
| AI 合成鉴定 | P-10 | 异常区域 | `p-10-anomaly-heatmap.html` | G1203 |
| AI 合成鉴定 | P-11 | 规则集 | `../mateval-hifi/rel-checks.html` | 复用 |
| AI 合成鉴定 | P-12 | 一致性核验 | `p-12-consistency-check.html` | G1206 |
| AI 合成鉴定 | P-14 | 鲁棒性报告 | `p-14-robustness.html` | G1208 |
| 可靠性复现 | P-16 | 复现要素填报 | `p-16-repro-elements.html` | G1210 |
| 可靠性复现 | P-31c | 复现任务 | `../mateval-hifi/repro-tasks.html` | 复用 |
| 可靠性复现 | P-31d | 复现失败归因 | `../mateval-hifi/repro-task-detail.html` | 复用 |
| 价值评估 | P-22 | 价值画像 | `p-22-value-profile.html` | 覆盖 |
| 价值评估 | P-23 | 权重配置 | `p-23-value-weights.html` | G2201 |
| 价值评估 | P-24 | 对照实验配置 | `p-24-benchmark-config.html` | G2202 |
| 价值评估 | P-25 | 前后对比 | `p-25-before-after.html` | G2202/G2203 |
| 价值评估 | P-26 | 稳定性分析 | `p-26-stability.html` | G2205 |
| 标准与配置 | P-18 | 指标卡 | `p-18-indicator-cards.html` | 覆盖 |
| 标准与配置 | P-19 | 条款台账 | `p-19-clause-registry.html` | G2101 |
| 标准与配置 | P-20 | 抽样方案 | `p-20-sampling-plan.html` | G2104 |
| 标准与配置 | P-21 | 插件管理 | `p-21-plugin-management.html` | G2108 |
| 模型服务 | P-13 | 训练看板 | `p-13-training-board.html` | G1207 |
| 模型服务 | P-15 | 低置信复核 | `../mateval-hifi/reviews.html` | 复用 |
| 模型服务 | P-27 | 模型版本 | `p-27-model-registry.html` | G2206/G2207 |
| 模型服务 | P-28 | 报告留痕 | `p-28-report-provenance.html` | G2209 |
| 运营与审计 | P-29 | 考核指标 | `p-29-acceptance-dashboard.html` | G2210 |
| 运营与审计 | P-30 | 节点接入 | `p-30-ops-nodes.html` | 覆盖 |
| 运营与审计 | P-33 | 审计日志 | `../mateval-hifi/ops-audit.html` | 复用 |

样例数据在页面之间保持一致：数据集 `urn:mat:ds:steel:0042`、报告 `rpt-20261215-0042`
（0.812 / B / 置信度 0.87）、记录 `r-000812`、样本 `img-TEM-000219`、价值评估
`va-2026-12-0088`、抽样方案 `sp-strength-2026-3`、指标卡 `ic-2026-11`、条款
`TC609-5-2025-04`、实验组 `br-2026-12-0091`、口径版本 `kpi-def@2026-11`。

## 目录

```
mateval-hifi-v0.2/
  p-*.html                   新增 / 补充页面与覆盖页（P-18、P-22、P-30），一个文件一页，可独立打开
  prototype-index.html       原型索引：34 页清单、走查路径、缺口映射
  roles-matrix.html          角色功能矩阵与页面操作导航：角色包、操作导航、38 视图索引、权限口径
  assets/mev.css             编译产物：平台令牌 + 工具类 + 本地语义类
  assets/icons.js            编译产物：lucide 图标节点
  assets/mev.js              运行时：图标、页签、弹窗、菜单、提示
  assets/interact.js         本目录补充交互：七维权重求和、样本量计算、热图联动
  assets/shell.js            应用外壳：9 组导航、顶栏、搜索、折叠、主题
  src/mev.css                本地样式源（与既有原型同源，@apply 平台工具类）
  tools/build-css.mjs        用平台 Tailwind 与令牌编译 assets/mev.css
  tools/build-icons.mjs      从平台 lucide-react 导出图标
  tools/lint-html.mjs        官方校验：类名可编译、图标存在、链接可达
  tools/selfcheck.cjs        补充校验：弹窗 id、页签配对、脚序、面包屑重复
```

## 校验

改了页面之后跑这三条（第一条需要平台源码 `D:/eai/eai-platform/web`，其余纯静态）：

```powershell
node tools/build-css.mjs     # 新增工具类必须重新编译，否则页面上静默失效
node tools/lint-html.mjs
node tools/selfcheck.cjs
```

`build-css.mjs` 用环境变量 `EAI_PLATFORM_WEB` 覆盖平台目录。写页面时守
`../mateval-hifi/PATTERNS.md` 的约定：标题 16px、卡片标题 14px、正文与表格 13px、
辅助 12px、标签 11px；颜色只用平台档位；行内 style 只用于条形宽度、定位、色点和 SVG 属性；
图标一律 `<svg data-icon="…">`，名字取自 `assets/icons.js`。
