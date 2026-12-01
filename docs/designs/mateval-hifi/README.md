# MatEval 高保真原型

材料数据可信度评价与数据集价值评估系统（MatEval）功能页面的高保真 HTML 原型。界面样式、布局、控件完全参照 EAI 数据集成平台（`D:\eai\eai-platform\web`）。

## 怎么看

直接双击 `index.html`（工作台）即可，各页面之间通过侧栏与按钮互相跳转。也可以在本地起一个静态服务：

```powershell
cd docs/designs/mateval-hifi
python -m http.server 8791 --bind 127.0.0.1
# 浏览器打开 http://127.0.0.1:8791/index.html
```

- 右下角月亮 / 太阳按钮切换亮暗主题；侧栏右缘的圆形按钮折叠侧栏；`Ctrl + K`（Mac 为 `⌘ + K`）搜索菜单。
- `prototype-index.html` 是原型索引：页面清单、三种页面模板、与设计文档的对应关系。
- 原型没有后端。会改数据的按钮以顶部提示说明"将发生什么"，弹窗、确认框、页签、下拉菜单都可以操作。

## 目录

```
mateval-hifi/
  index.html                 工作台（入口）
  *.html                     各功能页面，一个文件一页，可独立打开
  prototype-index.html       原型索引
  PATTERNS.md                样式与标记规范（页面作者必读）
  assets/mev.css             编译产物：平台令牌 + 工具类 + 本地语义类
  assets/icons.js            编译产物：lucide 图标节点
  assets/mev.js              运行时：图标填充、页签、弹窗、菜单、提示
  assets/shell.js            应用外壳：侧栏、顶栏、搜索、折叠、主题
  src/mev.css                本地样式源：基础组件语义类（全部由 @apply 平台工具类组成）
  tools/build-css.mjs        用平台的 Tailwind 与令牌编译样式
  tools/build-icons.mjs      从平台的 lucide-react 导出图标
  tools/lint-html.mjs        校验：未知样式类、缺失图标、失效链接
```

## 保真做法

样式不是手写的。构建时逐字读取平台 `web/src/index.css`（设计令牌、shadcn 语义变量、基础样式），叠加本地的一薄层，再用平台自己的 Tailwind v4 编译器（与平台 Vite 插件同源的 `@tailwindcss/node` + oxide）产出。按钮、输入框、胶囊、卡片、弹窗、表格、分页、页签等基础组件的类名，由平台组件源码原样展开成语义类，对应关系见 `PATTERNS.md`：

| 原型语义类 | 平台来源 |
| --- | --- |
| `.btn*` | `components/ui/button.tsx`、页面里的 `textBtn`、`app-shell.tsx` 的图标按钮 |
| `.input` `.select-*` `.label` | `components/ui/input.tsx`、`select.tsx`、`label.tsx` |
| `.pill` | `components/eai/pill.tsx` |
| `.badge*` `.card*` `.tab*` | `components/ui/badge.tsx`、`card.tsx`、`tabs.tsx` |
| `.dialog-*` `.alert-*` | `components/ui/dialog.tsx`、`alert-dialog.tsx` |
| `.menu-*` `.popover-content` | `components/eai/action-menu.tsx`、`overflow-actions.tsx` |
| 外壳 | `components/app-shell.tsx`（220px / 64px 侧栏、44px 顶栏、菜单搜索、底部状态卡） |
| 图表 | `components/eai/mini-line.tsx`、`mini-bars.tsx`；血缘节点卡沿用 `index.css` 的设计器节点样式 |

## 与平台的差异

相对平台的四处改造，集中在 `assets/shell.js`：

1. 登录态来自 EAI 网关 Cookie，没有独立登录页；原型直接展示已登录用户。
2. 用户信息与"返回主系统"替换了平台的退出登录。
3. 侧栏底部状态卡由"今日运行"改为"今日评价"。
4. 去掉了与本系统无关的入口（导入设计、通知公告等）。

制作过程中发现平台的三处样式缺陷，原型按代码的明显意图处理：

| 平台现象 | 原因 | 原型处理 |
| --- | --- | --- |
| 告警徽标、"移除"按钮用了 `bg-error-600` / `text-error-600` | 主题只定义了 error 的 50 / 500 / 700 三档，这些类生成不出样式 | 用 `error-700` |
| 警示条用了 `border-warn-200` | 主题没有这一档，边框回落为默认色 | 用 `border-warn-700/30` |
| 组件里引用 `var(--color-*)` | 平台用 `@theme inline`，这组变量不保证输出到页面 | 原型专用样式引用 `--eai-*` 色板 |

## 重建

需要本机能访问平台目录（默认 `D:/eai/eai-platform/web`，且其 `node_modules` 已安装；可用环境变量 `EAI_PLATFORM_WEB` 覆盖）。

```powershell
cd docs/designs/mateval-hifi
node tools/build-icons.mjs     # 新增了 data-icon 之后运行
node tools/build-css.mjs       # 新增或修改了页面、src/mev.css 之后运行
node tools/lint-html.mjs       # 校验；"未知样式类"必须为 0
```

## 已知限制

- 页面里的数据都是示例，各页面共用同一套（见 `PATTERNS.md` §17），彼此一致但不对应真实数据。
- 窄视口（约 1200px 以下）下表格会横向滚动、左右分栏会上下堆叠，与平台的响应式行为一致；评审建议 1440px 及以上。
- 原型只表达界面与交互形态，不涉及真实鉴权、接口与权限判定。
