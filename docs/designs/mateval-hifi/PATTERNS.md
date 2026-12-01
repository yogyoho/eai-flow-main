# MatEval 高保真原型 · 样式与标记规范

本原型的界面**完全参照 EAI 数据集成平台**（`D:\eai\eai-platform\web`）。样式由平台自己的 Tailwind v4 与设计令牌编译（`tools/build-css.mjs`），所以只要按本文的标记写，渲染结果就与平台一致。

写页面前先读三个样板页：`datasets.html`（列表页）、`eval-report-detail.html`（详情页）、`trace-lineage.html`（图页）；工作台见 `index.html`。

## 1. 硬性规则

1. **不发明样式类**。只用本文列出的语义类（`.btn`、`.pill`、`.input` 等）和平台工具类（`flex`、`text-[13px]`、`bg-card` 等）。写完运行 `node tools/lint-html.mjs`，它会列出所有在平台主题下生成不出样式的类。
2. **色板只引用平台已有的档位**：`main-50/100/300/400/500/600/700/800/1000`，`gray-25/50/100/150/200/300/400/500/600/800/900/1000`，`success-50/500/700`，`error-50/500/700`，`warn-50/700/900`，`info-50/700`。平台没有 `error-600`、`warn-200` 这类档位。
3. **不引入任何外部资源**：没有 CDN、没有网络字体、没有图片。图表用内联 SVG，图标用 `<svg data-icon="…">`。
4. **行内 style 只允许**：条形宽度 `width:xx%`、画布节点定位 `left/top`、色点 `background-color`、SVG 自身属性。
5. 字号只用平台出现的档位：页面标题 16px、卡片标题 14px（`text-sm`）、正文与表格 13px、辅助 12px、标签与角标 11px、说明 10.5px。
6. 文案用简体中文；标识、指纹、哈希用等宽（`.mono`）；时间用 `2026-11-27 09:42`；数值用 `tabular-nums`。
7. 每个页面都是**独立可打开**的 HTML，文件之间用相对链接（`data-go="xxx.html"` 或 `href`）。不要引用不存在的页面。
8. 示例数据统一用 §12 的那一套，保证各页面互相说得通。

## 2. 页面骨架（每页都一样）

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>页面名 · MatEval 可信评价</title>
<link rel="stylesheet" href="assets/mev.css">
<script>try{if(localStorage.getItem('meval_theme')==='dark')document.documentElement.classList.add('dark')}catch(e){}</script>
</head>
<body data-page="/菜单路径" data-crumb="详情页在面包屑末尾追加的标题（可省）">
<div class="flex h-screen overflow-hidden">
  <aside id="shell-sidebar"></aside>
  <main class="eai-thin-scrollbar min-w-0 flex-1 overflow-y-auto bg-background">
    <header id="shell-header" class="sticky top-0 z-30 flex h-11 shrink-0 items-center gap-2 border-b border-border bg-background/95 px-4 backdrop-blur"></header>

    <div class="p-5">
      <!-- 页面内容 -->
    </div>
  </main>
</div>
<!-- 弹窗写在这里 -->
<script src="assets/icons.js"></script>
<script src="assets/mev.js"></script>
<script src="assets/shell.js"></script>
</body>
</html>
```

`data-page` 取值（决定侧栏高亮哪一项）：`/`、`/datasets`、`/eval/tasks`、`/eval/reports`、`/leaderboard`、`/trace/lineage`、`/trace/events`、`/trace/credentials`、`/trace/proofs`、`/gen/assays`、`/rel/checks`、`/repro/tasks`、`/value/assessments`、`/reviews`、`/disputes`、`/ops/nodes`、`/ops/contributions`、`/ops/schedules`、`/ops/dashboard`、`/ops/audit`、`/config/indicators`、`/config/operators`、`/config/profiles`、`/config/reference-values`。

## 3. 页头（每页第一个元素）

```html
<div class="mb-4 flex items-center gap-3">
  <div class="flex size-9 items-center justify-center rounded-lg bg-main-100 text-main-600"><svg data-icon="database" class="size-5"></svg></div>
  <div>
    <h2 class="text-base font-semibold leading-tight">页面标题</h2>
    <div class="text-xs text-muted-foreground">分组 / 一句话说明</div>
  </div>
  <div class="ml-auto flex items-center gap-2">
    <button class="btn btn-outline btn-sm">次要动作</button>
    <button class="btn btn-primary btn-sm"><svg data-icon="plus"></svg>主要动作</button>
  </div>
</div>
```

详情页在图标前加返回按钮，标题行放状态胶囊：

```html
<button class="btn btn-ghost btn-icon-sm" data-go="上一级页面.html" aria-label="返回"><svg data-icon="arrow-left"></svg></button>
<div class="min-w-0">
  <div class="flex items-center gap-2"><h2 class="truncate text-base font-semibold leading-tight">评价报告</h2><span class="pill pill-ok">已发布</span></div>
  <div class="truncate text-xs text-muted-foreground">对象名称 · 标识 · 时间</div>
</div>
```

## 4. 统计条（详情页与工作台；不超过 5 格）

```html
<div class="mb-4 overflow-hidden rounded-lg border border-border bg-card">
  <div class="grid auto-cols-fr grid-flow-col border-border [&:not(:first-child)]:border-t">
    <div class="flex items-center gap-2.5 border-l border-border px-3.5 py-2.5 first:border-l-0">
      <span class="flex size-[26px] shrink-0 items-center justify-center rounded-[7px] bg-main-50 text-main-600"><svg data-icon="target" class="size-3.5"></svg></span>
      <div class="min-w-0"><div class="text-lg font-bold leading-[1.15] tabular-nums text-gray-800">0.913</div><div class="whitespace-nowrap text-[11px] leading-tight text-muted-foreground">总分</div></div>
    </div>
  </div>
</div>
```

图标块色调：`bg-main-50 text-main-600`（主）、`bg-success-50 text-success-700`（好）、`bg-warn-50 text-warn-700`（注意）、`bg-error-50 text-error-700`（坏）、`bg-info-50 text-info-700`（信息）、`bg-gray-100 text-gray-500`（中性）。可点击的格子把外层 `div` 换成 `button` 并加 `cursor-pointer transition-colors hover:bg-gray-25`。

## 5. 筛选卡

```html
<div class="mb-4 rounded-lg border border-border bg-card px-4 py-2.5">
  <div class="flex flex-wrap items-center gap-2">
    <span class="text-[13px] text-muted-foreground">节点：</span>
    <button class="select-trigger w-[160px]"><span class="select-value text-[13px]">全部节点</span><svg data-icon="chevron-down"></svg></button>
    <input class="input w-[220px]" placeholder="名称 / 标识" />
    <button class="btn btn-primary h-8"><svg data-icon="search" class="size-3.5"></svg>查询</button>
    <button class="btn btn-outline h-8">重置</button>
  </div>
  <div class="mt-2 flex flex-wrap items-center gap-2">
    <span class="text-[11px] text-muted-foreground">一句业务提示。</span>
    <div class="ml-auto flex items-center gap-2"><button class="btn btn-outline btn-sm"><svg data-icon="download"></svg>导出</button></div>
  </div>
</div>
```

## 6. 列表卡：工具条 + 页签 + 表格 + 分页

```html
<div class="overflow-hidden rounded-lg border border-border bg-card">
  <div class="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5">
    <div class="text-[13px] font-semibold">评价任务</div>
    <span class="text-[12px] text-muted-foreground">共 128 条</span>
    <span class="flex-1"></span>
  </div>
  <!-- 可选：状态页签。激活项 border-main-600 + text-main-600 + 计数 bg-main-50 -->
  <div class="flex flex-wrap items-center border-b border-border px-3">
    <button class="-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 border-main-600 px-3.5 text-[13px] font-semibold text-main-600">全部<span class="rounded-full bg-main-50 px-1.5 text-[10.5px] leading-4 tabular-nums">128</span></button>
    <button class="-mb-px inline-flex h-8 items-center gap-1.5 border-b-2 border-transparent px-3.5 text-[13px] text-muted-foreground hover:text-foreground">进行中<span class="rounded-full bg-gray-100 px-1.5 text-[10.5px] leading-4 tabular-nums text-gray-500">12</span></button>
  </div>
  <div class="eai-thin-scrollbar overflow-x-auto">
    <table class="w-full text-[13px]">
      <thead>
        <tr class="border-b border-border bg-gray-25">
          <th class="w-9 px-3 py-2 text-xs font-medium whitespace-nowrap text-muted-foreground"><input type="checkbox" aria-label="全选" class="checkbox size-3.5" /></th>
          <th class="px-3 py-2 text-xs font-medium whitespace-nowrap text-muted-foreground">列名</th>
          <th class="px-3 py-2 text-xs font-medium whitespace-nowrap text-muted-foreground"><button class="inline-flex items-center gap-1 hover:text-foreground">可排序列<svg data-icon="arrow-up-down" class="size-3.5 text-gray-400"></svg></button></th>
          <th class="sticky right-0 z-20 bg-gray-25 px-3 py-2 text-xs font-medium whitespace-nowrap text-muted-foreground shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)]">操作</th>
        </tr>
      </thead>
      <tbody>
        <tr class="group border-b border-border transition-colors last:border-0 hover:bg-gray-25">
          <td class="px-3 py-2 align-middle"><input type="checkbox" aria-label="选择" class="checkbox size-3.5" /></td>
          <td class="px-3 py-2 align-middle whitespace-nowrap"><div class="font-medium">主文案</div><div class="mono text-gray-500">次文案</div></td>
          <td class="px-3 py-2 text-right tabular-nums">1,286</td>
          <td class="sticky right-0 z-10 bg-card px-3 py-2 whitespace-nowrap shadow-[-6px_0_6px_-6px_rgba(0,0,0,0.25)] transition-colors group-hover:bg-gray-25">
            <div class="flex items-center justify-end gap-0.5"><button class="btn btn-ghost btn-text">详情</button></div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
  <div class="flex items-center gap-2 border-t border-border bg-gray-25 px-4 py-2 text-xs text-muted-foreground">
    <span>共 1,286 条</span><span class="flex-1"></span>
    <button class="select-trigger h-6 w-[92px] gap-1 text-xs"><span class="select-value">15 条/页</span><svg data-icon="chevron-down"></svg></button>
    <button class="btn btn-ghost btn-sm h-6 px-1.5" disabled><svg data-icon="chevron-left" class="size-3.5"></svg></button>
    <span class="tabular-nums">第 1 / 86 页</span>
    <button class="btn btn-ghost btn-sm h-6 px-1.5"><svg data-icon="chevron-right" class="size-3.5"></svg></button>
  </div>
</div>
```

行高亮：整行加 `bg-warn-50/40`（轻警示）。

**列宽**：表格是自动布局。长文本列（说明、原因、条件、要点等）必须给表头加最小宽度，如 `<th class="… min-w-[220px]">变更说明</th>`，否则会被其余列挤成竖排；需要截断的长文本用 `<span class="block max-w-[320px] truncate" title="全文">…</span>`。一行里放多个胶囊的列（维度、领域、校核项）给 `min-w-[150px]` 并让胶囊在同一行。自检标准：表格行高不超过约 76px（两行文字以内）。

## 7. 按钮

| 用途 | 类 |
| --- | --- |
| 主要 | `btn btn-primary`（默认高 32px） |
| 次要 | `btn btn-outline` |
| 页头动作 | 在上面基础上加 `btn-sm`（高 28px） |
| 与输入框等高 | 加 `h-8` |
| 图标按钮（顶栏） | `icon-btn`（32px）；页内 `btn btn-ghost btn-icon-sm`（28px） |
| 表格行内文字操作 | `btn btn-ghost btn-text`；危险操作 `btn btn-ghost btn-text-danger` |
| 小切换按钮 | `btn btn-primary btn-xs h-6 px-2 text-[12px]` / `btn btn-ghost btn-xs h-6 px-2 text-[12px]` |

按钮里的图标不写尺寸类（组件自动给 16px），特殊时写 `size-3.5`。

## 8. 胶囊与徽标

状态一律用 `.pill .pill-<tone>`，高 20px、11px 字。

| 语义 | 色调 | 用法 |
| --- | --- | --- |
| 等级 | A `ok` / B `main` / C `warn` / D `err` / 受限 `gray` | `<span class="pill pill-ok">A</span>` |
| 判定 | 优 `ok` / 良 `main` / 合格 `info` / 不合格 `err` / 不可评 `gray` | |
| 任务状态 | 进行中 `main` / 待复核 `warn` / 挂起 `warn` / 成功 `ok` / 失败 `err` / 取消 `gray` / 超时 `err` | |
| 报告状态 | 草稿 `gray` / 复核中 `warn` / 已驳回 `err` / 可发布 `info` / 已发布 `ok` / 已被替代 `gray` | |
| 数据分级 | 公开 `gray` / 内部 `info` / 高值 `err` | |
| 血缘来源 | 流水线 `ok` / Agent `info` / 人工补录 `warn` | |
| 存证 | 已锚定 `ok` / 已入链 `main` / 缺失 `err` | |
| 凭证 | 有效 `ok` / 临期 `warn` / 过期 `err` / 已吊销 `gray` | |
| 维度 | TRU / REL / REP / AIU / GEN 一律 `gray` | |
| 鉴定结论 | 未见迹象 `ok` / 疑似 `warn` / 可能 `warn` / 属于 `err` / 冲突待裁定 `err` | |

引用编号（规则号、条款号）用 `<button class="badge badge-outline">R-REL-02-03</button>`。

## 9. 提示条

```html
<div class="alert-bar alert-bar-err"><svg data-icon="octagon-x" class="size-4"></svg><span>命中门控 G4 成规模泄漏/污染：与基准集近似比例 23.6%，超过阈值 20%。</span></div>
```

色调类：`alert-bar-err`、`alert-bar-warn`、`alert-bar-info`、`alert-bar-ok`。门控命中用 `err`。

## 10. 卡片与页签

```html
<!-- 带标题栏的卡片（首页同款） -->
<div class="overflow-hidden rounded-lg border border-border bg-card">
  <div class="flex items-center gap-2 border-b border-border px-4 py-2">
    <svg data-icon="chart-column" class="size-4 text-main-600"></svg>
    <span class="text-sm font-semibold">卡片标题</span><span class="flex-1"></span>
    <button class="btn btn-ghost btn-sm h-6 px-1.5 text-[13px] text-main-600">查看全部</button>
  </div>
  <div class="p-4">内容</div>
</div>

<!-- 无标题栏的卡片（右侧栏） -->
<div class="rounded-lg border border-border bg-card p-4"><div class="mb-3 text-[13px] font-semibold">标题</div>内容</div>
```

详情页的分区页签（可切换）：外层加 `data-tabs`，页签按钮加 `data-tab="键"` 与 `data-active="true|false"`，每个面板 `data-panel="键"`，非当前面板加 `hidden`。页签按钮的类同 §6 的状态页签。激活样式需要页签按钮有 `data-active="true"`。

左右分栏：`<div class="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">`，左列加 `min-w-0`，右列 `<aside class="space-y-4">`。窄屏自动上下堆叠。

## 11. 弹窗、确认框、菜单、下拉

**弹窗**（`sm:max-w-sm` 默认；表单用 `sm:max-w-lg`；大表单或代码用 `sm:max-w-2xl` / `sm:max-w-4xl`）

```html
<div class="dialog" id="dlg-唯一键" data-layer hidden>
  <div class="dialog-overlay"></div>
  <div class="dialog-content sm:max-w-lg" role="dialog" aria-modal="true" aria-labelledby="dlg-唯一键-title">
    <div class="dialog-header">
      <div class="dialog-title" id="dlg-唯一键-title">标题</div>
      <div class="dialog-description">一句话说明。</div>
    </div>
    <div class="dialog-body eai-thin-scrollbar eai-dialog-body">
      <div class="space-y-1.5"><div class="label text-[13px]">字段名</div><input class="input" placeholder="…" /></div>
      <div class="space-y-1.5"><div class="label text-[13px]">下拉</div><button class="select-trigger w-full"><span class="select-value text-[13px]">当前值</span><svg data-icon="chevron-down"></svg></button></div>
      <div class="space-y-1.5"><div class="label text-[13px]">多行</div><textarea class="input h-20 w-full resize-none py-1.5"></textarea></div>
      <label class="flex items-center gap-2 text-[13px]"><input type="checkbox" class="checkbox size-3.5" />复选</label>
      <label class="flex items-center gap-2 text-[13px]"><input type="radio" name="组名" class="checkbox size-3.5" checked />单选</label>
    </div>
    <div class="dialog-footer">
      <button class="btn btn-outline" data-close>取消</button>
      <button class="btn btn-primary" data-close data-toast="已提交" data-toast-type="success">确定</button>
    </div>
    <button class="btn btn-ghost btn-icon-sm absolute top-2 right-2" data-close aria-label="关闭"><svg data-icon="x"></svg></button>
  </div>
</div>
```

表单字段两列排布：`<div class="grid grid-cols-2 gap-4">`。上传区：

```html
<label class="flex cursor-pointer flex-col items-center gap-2 rounded-lg border border-dashed border-gray-300 bg-gray-25 px-4 py-8 text-center hover:border-main-400">
  <svg data-icon="upload" class="size-6 text-gray-500"></svg><span class="text-[13px] text-muted-foreground">点击选择文件，或拖拽到此处</span>
</label>
```

**确认框**（破坏性或不可逆操作）

```html
<div class="dialog" id="confirm-唯一键" data-layer hidden>
  <div class="dialog-overlay"></div>
  <div class="alert-content" role="alertdialog" aria-modal="true" aria-labelledby="confirm-唯一键-title">
    <div class="alert-header"><div class="alert-title" id="confirm-唯一键-title">确认吊销该凭证？</div><div class="alert-description">吊销后不可恢复，依赖该凭证的报告将触发复评。</div></div>
    <div class="alert-footer"><button class="btn btn-outline" data-close>取消</button><button class="btn btn-destructive" data-close data-toast="凭证已吊销" data-toast-type="success">确认吊销</button></div>
  </div>
</div>
```

**行内下拉菜单**（触发按钮与菜单放在同一个 `relative` 容器里）

```html
<div class="relative">
  <button class="btn btn-ghost btn-text" data-menu="menu-唯一键"><svg data-icon="more-horizontal" class="size-3.5"></svg></button>
  <div id="menu-唯一键" data-layer hidden class="menu-content absolute right-0 top-full z-50 mt-1">
    <div class="menu-item" data-go="目标页面.html">菜单项</div>
    <div class="menu-separator"></div>
    <div class="menu-item menu-item-danger" data-toast="原型：需二次确认" data-toast-type="warning">危险项</div>
  </div>
</div>
```

## 12. 交互声明（写在元素的 data 属性上，脚本自动生效）

| 属性 | 作用 |
| --- | --- |
| `data-go="xxx.html"` | 点击跳转到另一页 |
| `data-open="弹窗id"` | 打开弹窗 |
| `data-menu="菜单id"` | 开合下拉菜单，点击别处自动关闭 |
| `data-close` | 关闭所在弹窗；可与 `data-go`、`data-toast` 同时写在同一个按钮上 |
| `data-toast="文案" data-toast-type="success|error|warning|info"` | 顶部提示 |
| `data-copy="文本"` | 复制并提示 |
| `data-tabs` + `data-tab` / `data-panel` | 页签切换 |

原型里没有后端：凡是真正会改数据的按钮，至少给一个 `data-toast` 说明"将发生什么"。

## 13. 图表（内联 SVG）

- 折线：`<svg viewBox="0 0 680 220" class="h-[220px] w-full">`；网格线 `class="stroke-border"`，轴文字 `class="fill-muted-foreground text-[10px]"`，折线用固定色 `#4f46e5`、`#059669`、`#d97706`、`#dc2626`、`#0284c7`；图例色点 `legend-dot`。坐标算法见 `index.html`。
- 条形：`grid grid-cols-[120px_1fr_60px] items-center gap-3 text-[13px]`，轨道 `h-2 overflow-hidden rounded-full bg-muted`，填充 `h-full rounded-full bg-main-500`。多序列用 `success-500`、`warn-700`、`error-500`、`second-500`。
- 环形占比：两个 `<circle>`，底环 `stroke-border`，数据环 `stroke-main-600` + `stroke-dasharray`。
- 迷你趋势：`<svg viewBox="0 0 120 32" class="h-8 w-[120px]">` + `<polyline class="stroke-main-600" stroke-width="2" fill="none">`。

## 14. 图标

写 `<svg data-icon="名称" class="size-4"></svg>`。名称取 lucide 的短横线命名；先看 `assets/icons.js` 里有没有，没有就照写，然后运行 `node tools/build-icons.mjs` 自动补全。常用：`layout-dashboard` `database` `list-checks` `file-text` `trophy` `git-branch` `git-commit-horizontal` `badge-check` `shield-check` `scan-search` `flask-conical` `repeat` `gauge` `clipboard-check` `gavel` `server` `chart-column` `calendar-clock` `activity` `scroll-text` `book-marked` `blocks` `sliders-horizontal` `table-properties` `search` `plus` `upload` `download` `refresh-cw` `more-horizontal` `chevron-down` `chevron-left` `chevron-right` `chevron-up` `arrow-left` `arrow-right` `arrow-up-down` `check` `x` `circle-check` `circle-alert` `triangle-alert` `octagon-x` `info` `clock` `history` `eye` `play` `pencil` `trash-2` `copy` `fingerprint-pattern` `hash` `key-round` `building-2` `user-round` `users-round` `network` `layers` `target` `award` `trending-up` `trending-down` `percent` `ruler` `cpu` `sparkles` `bot` `file-search` `file-check-2` `package-check` `link` `lock` `unlock` `zap` `calendar-days` `timer` `microscope` `beaker` `coins` `scale` `tags` `filter` `list-filter` `external-link` `inbox` `send` `save` `circle-plus` `circle-x` `ban` `loader-circle` `rotate-ccw` `git-compare-arrows` `braces` `book-open` `wand-sparkles` `flag` `mail` `bell`。

## 15. 详情页专用

描述网格：

```html
<dl class="desc-grid"><dt>标签</dt><dd>值</dd></dl>          <!-- 标签列 120px -->
<dl class="desc-grid grid-cols-[88px_minmax(0,1fr)]">…</dl>  <!-- 右侧栏用窄标签列 -->
```

步骤条（阶段进度、流程时间线）：

```html
<ol class="relative ml-3 border-l border-border">
  <li class="relative ml-5 pb-5 last:pb-0"><span class="absolute top-1 -left-[27px] size-2.5 rounded-full bg-main-600 ring-4 ring-main-50"></span><div class="text-[13px]"><span class="font-semibold">准备</span><span class="pill pill-ok ml-2">完成</span><span class="ml-2 text-muted-foreground">09:10:02 · 12 秒</span></div><div class="mt-0.5 text-[11px] text-muted-foreground">说明</div></li>
</ol>
```

未到的步骤圆点用 `bg-gray-300`（无光圈）；失败步骤用 `bg-error-500 ring-4 ring-error-50`。

信息块（只读说明、代码）：

```html
<div class="rounded-lg border border-border bg-gray-25 p-3 font-mono text-[12px] leading-5 whitespace-pre-wrap text-gray-800">…</div>
```

## 16. 空态、加载态

```html
<div class="flex flex-col items-center gap-2 py-16"><svg data-icon="inbox" class="size-8 text-gray-300"></svg><p class="text-sm text-muted-foreground">暂无数据</p><p class="text-xs text-gray-400">提示文字</p></div>
<div class="space-y-3 p-4"><div class="animate-pulse rounded-md bg-muted h-4"></div><div class="animate-pulse rounded-md bg-muted h-4 w-2/3"></div></div>
```

## 17. 示例数据（各页面统一使用）

**节点**：`node01` 华东材料节点（宝钢股份）· `node02` 中南材料节点（中铝研究院）· `node03` 西部材料节点（西北有色金属研究院）· `center` 主平台

**数据集**

| 名称 | 标识 | 节点 | 领域 | 分级 | 版本 | 记录数 | 等级 / 置信度 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| GH4169 高温合金 900℃ 持久性能数据集 | `urn:mat:ds:node03:frontier:000007` | node03 | 前沿材料 | 高值 | v4 | 18,420 | A / 0.95 |
| 6061-T6 铝合金薄板拉伸试验数据 | `urn:mat:ds:node02:nonferrous:000042` | node02 | 有色金属 | 内部 | v2 | 6,310 | B / 0.86 |
| TP2 紫铜管材高温蠕变试验数据 | `urn:mat:ds:center:inorganic:000113` | center | 无机非金属 | 内部 | v3 | 3,980 | B / 0.82 |
| 碳纤维 T300 复合材料层合板性能 | `urn:mat:ds:node01:fiber_composite:000021` | node01 | 纤维复合材料 | 内部 | v1 | 2,240 | C / 0.79 |
| Q235B 热轧钢板力学性能汇总 | `urn:mat:ds:node01:steel:000318` | node01 | 钢铁 | 公开 | v5 | 96,400 | D（门控 G4）/ 0.94 |
| 7075-T651 铝合金厚板疲劳裂纹扩展数据 | `urn:mat:ds:node02:nonferrous:000057` | node02 | 有色金属 | 内部 | v1 | 1,120 | 评价中 |
| TC4 钛合金电子束焊缝疲劳性能 | `urn:mat:ds:node03:nonferrous:000088` | node03 | 有色金属 | 高值 | v2 | 860 | 未评价 |
| 硅酸盐水泥 28 天抗压强度台帐 | `urn:mat:ds:center:inorganic:000206` | center | 无机非金属 | 公开 | v1 | 12,905 | 受限 / 0.41 |

**任务与报告**：评价任务 `mev.evaltask.7c1f9a3e`（GH4169，成功，耗时 14:22，2026-11-27 09:10–09:24）；`mev.evaltask.2d84b6f1`（7075，进行中，阶段"指标计算"，进度 62%）；`mev.evaltask.9a1c04d7`（Q235B，门控命中，D）；`mev.evaltask.4be07a22`（碳纤维 T300，待复核，置信度 0.79）。报告 `mev.evalreport.5b2d8c41@v3`（GH4169，A，0.913，已发布）；`mev.evalreport.c83d1e92@v1`（Q235B，D，0.418，门控 G4）；`mev.evalreport.a17f60b3@v2`（碳纤维 T300，C，复核中）。

**人物**：张晓明（评价运营）· 李清源（复核专家）· 周正（仲裁专家）· 陈规（规则管理员）· 赵审批（配置审批人）· 钱审计（审计员）· 节点用户：刘节点（主平台）、吴数据（node03）、郑工（node02）。

**其他编号**：凭证 `urn:mat:cred:node03:C-2026-0093`（节点签名，有效）、`C-2026-0071`（仪器校准，2026-12-05 到期 → 临期）、`C-2025-0114`（机构资质，已过期）；复现任务 `mev.reprotask.6f2a9c14`（GH4169，成功 17 个样本中 14 个在容差内）、`mev.reprotask.8d10e3b5`（超时）；鉴定任务 `mev.genassay.31c8d0a6`（GH4169，未见迹象，占比 0.4%）、`mev.genassay.77e5b2f9`（Q235B，属于，占比 31.2%，冲突待裁定）；可靠性校核 `mev.relcheck.b4e2f7a0`（GH4169，0 错误 2 警告）、`mev.relcheck.5c9a1d83`（Q235B，412 错误）；申诉 `D-2026-1121`（6061-T6，REL-02，证据审核中）、`D-2026-1108`（TP2，整体，仲裁中）、`D-2026-1096`（GH4169，REL-02，已驳回）；价值评估 `mev.valueassess.e2f8a6d4`（GH4169，训练用，78.6）。

**规则编号**：`R-REL-01-07`（屈服强度下限）、`R-REL-02-03`（持久寿命参考值下限）、`R-TRU-04-01`（指纹断点）、`TPL-REQ-012`（模板必填项）。门控 G1 凭证伪造、G2 标识篡改、G3 数据造假、G4 成规模泄漏/污染、G5 权属违规。

**配置**：指标字典 `2026.11.1`；权重配置 `mev.weight.general@1.0.0`（TRU 0.25 · REL 0.25 · AIU 0.20 · REP 0.15 · GEN 0.15）；规则包 `mat.rulepack.superalloy@1.3.0`、`mat.rulepack.steel@1.3.0`；容差 `mat.tolerance.mech@1.1`；检测器配置 `mat.detector.general@1.0.0`；场景权重 `mev.value_weight.training@1.0.0` / `trading@1.0.0` / `regulation@1.0.0`。

## 18. 自检

写完一个页面后：

1. `node tools/build-icons.mjs` 补图标（不要运行 `build-css.mjs`，由汇总人统一编译）。
2. `node tools/lint-html.mjs`：未知样式类必须为 0；"缺少图标"在补图标后必须消失；"链接到不存在的页面"只允许指向本次任务清单之外、尚未产出的页面。
