// 一次性自检脚本：图标名、弹窗 id、页签配对、站内链接、旧样式残留
const fs = require('fs')
const path = require('path')

const dir = path.resolve(__dirname, '..')
const files = fs.readdirSync(dir).filter((f) => f.endsWith('.html'))
const iconsSrc = fs.readFileSync(path.join(dir, 'assets/icons.js'), 'utf8')
const iconKeys = new Set(Object.keys(JSON.parse(iconsSrc.slice(iconsSrc.indexOf('{'), iconsSrc.lastIndexOf('}') + 1))))

// 导航标签：用于检查面包屑是否与当前页标签重复（会出现「X › X」）
const shellSrc = fs.readFileSync(path.join(dir, 'assets/shell.js'), 'utf8')
const navLabel = new Map()
for (const m of shellSrc.matchAll(/label:\s*'([^']+)',\s*path:\s*'([^']+)'/g)) navLabel.set(m[2], m[1])

const OLD_CLASSES = [
  'class="app"', 'class="main"', 'class="content"', 'class="page"', 'page-head', 'page-title',
  'card-head', 'card-body', 'card-title', 'filter-bar', 'filter-row', 'table-wrap', 'table-foot',
  'pill ok', 'pill warn', 'pill bad', 'pill na', 'pill info', 'drawer',
  'modal-wrap', 'modal-head', 'modal-body', 'modal-foot', 'kv"', 'tiny muted', 'link-btn',
  'bar-list', 'bar-row', 'mini-table', 'g-2-1', 'g3"', 'mb16', 'mt16', 'row-warn', 'row-bad',
  'cell-mono', 'tl-item', 'data-drawer-open', 'data-modal-open', 'data-drawer-close', 'data-modal-close',
  'proto.css', 'proto.js',
]

let problems = 0
const report = (file, msg) => {
  problems++
  console.log(`  [${file}] ${msg}`)
}

// 校验类名是否真的进了编译产物：Tailwind 转义 [ ] / ( ) . : % # , 等字符
const css = fs.readFileSync(path.join(dir, 'assets/mev.css'), 'utf8')
const escapeClass = (name) => name.replace(/[[\]/()\\.:%#,!+*~'"<>=&$@^`{}|;?]/g, (c) => '\\' + c)
// 纯标记类：Tailwind 的 group/peer、mev.js 用 .dialog 作为弹窗选择器，本身不带样式
const MARKERS = new Set(['group', 'peer', 'dialog', 'eai-thin-scrollbar'])
const isKnown = (name) => {
  if (MARKERS.has(name)) return true
  const escaped = escapeClass(name).replace(/[.*+?^${}()|[\]\\]/g, (c) => '\\' + c)
  // 选择器后面必须紧跟边界，避免 .btn 命中 .btn-outline 这类前缀误判
  return new RegExp('\\.' + escaped + '(?=[\\s,{:>~+)])').test(css)
}

for (const file of files) {
  const html = fs.readFileSync(path.join(dir, file), 'utf8')
  const label = file

  // 1 图标
  const icons = [...html.matchAll(/data-icon="([a-z0-9-]+)"/g)].map((m) => m[1])
  const missingIcons = [...new Set(icons)].filter((n) => !iconKeys.has(n))
  if (missingIcons.length) report(label, `图标缺失: ${missingIcons.join(', ')}`)

  // 2 data-open -> id
  const ids = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]))
  const opens = [...new Set([...html.matchAll(/data-open="([^"]+)"/g)].map((m) => m[1]))]
  const missingOpen = opens.filter((id) => !ids.has(id))
  if (missingOpen.length) report(label, `data-open 目标不存在: ${missingOpen.join(', ')}`)

  // 3 页签配对（按 [data-tabs] 容器逐组校验，支持同页多组页签）
  const tabGroups = html.match(/<[^>]*\bdata-tabs\b[^>]*>/g)
  if (tabGroups && tabGroups.length) {
    // 将每组容器的范围截到下一组开始处，避免最后一组之前的页面内容混入
    const starts = [...html.matchAll(/<[^>]*\bdata-tabs\b[^>]*>/g)].map((m) => m.index)
    const ranges = starts.map((start, i) => html.slice(start, i + 1 < starts.length ? starts[i + 1] : html.length))
    for (const body of ranges) {
      const tabs = [...body.matchAll(/data-tab="([^"]+)"/g)].map((m) => m[1])
      const panels = [...body.matchAll(/data-panel="([^"]+)"/g)].map((m) => m[1])
      for (const t of tabs) if (!panels.includes(t)) report(label, `data-tab="${t}" 无对应 data-panel`)
      for (const p of panels) if (!tabs.includes(p)) report(label, `data-panel="${p}" 无对应 data-tab`)
      const active = [...body.matchAll(/<[^>]*data-tab="[^"]+"[^>]*>/g)].filter((m) => /data-active="true"/.test(m[0]))
      if (tabs.length && active.length !== 1) report(label, `页签激活数异常: ${active.length}`)
    }
  } else {
    const tabs = [...html.matchAll(/data-tab="([^"]+)"/g)].map((m) => m[1])
    const panels = [...html.matchAll(/data-panel="([^"]+)"/g)].map((m) => m[1])
    for (const t of tabs) if (!panels.includes(t)) report(label, `data-tab="${t}" 无对应 data-panel`)
    for (const p of panels) if (!tabs.includes(p)) report(label, `data-panel="${p}" 无对应 data-tab`)
    if (tabs.length) {
      const active = [...html.matchAll(/<[^>]*data-tab="[^"]+"[^>]*>/g)].filter((m) => /data-active="true"/.test(m[0]))
      if (active.length !== 1) report(label, `页签激活数异常: ${active.length}`)
    }
  }

  // 4 站内链接
  const hrefs = [...new Set([...html.matchAll(/href="([^"]+)"/g)].map((m) => m[1]))]
  const gos = [...new Set([...html.matchAll(/data-go="([^"]+)"/g)].map((m) => m[1]))]
  for (const h of [...hrefs, ...gos]) {
    if (/^(https?:|#|mailto:)/.test(h)) continue
    const target = path.resolve(dir, h.split('#')[0])
    if (!fs.existsSync(target)) report(label, `链接目标不存在: ${h}`)
  }

  // 5 旧样式残留
  for (const token of OLD_CLASSES) {
    if (html.includes(token)) report(label, `旧标记残留: ${token}`)
  }

  // 5b 类名是否被编译（未命中的类在页面上静默失效）
  const unknown = new Set()
  for (const m of html.matchAll(/class="([^"]*)"/g)) {
    for (const cls of m[1].split(/\s+/)) {
      if (!cls) continue
      if (!isKnown(cls)) unknown.add(cls)
    }
  }
  if (unknown.size) report(label, `类名未编译: ${[...unknown].join(', ')}`)

  // 6 脚本引用顺序
  if (!html.includes('assets/mev.css')) report(label, '未引用 assets/mev.css')
  if (!/assets\/icons\.js[\s\S]*assets\/mev\.js[\s\S]*assets\/shell\.js/.test(html)) report(label, '脚本引入顺序不符')

  // 7 面包屑不能与当前页导航标签重复
  const page = (html.match(/data-page="([^"]*)"/) || [])[1]
  const crumbAttr = (html.match(/data-crumb="([^"]*)"/) || [])[1]
  if (page && crumbAttr && navLabel.get(page) === crumbAttr) {
    report(label, `面包屑与导航标签重复: ${crumbAttr}`)
  }
}

console.log(`\n检查 ${files.length} 个文件，问题 ${problems} 个`)
console.log(`可用图标 ${iconKeys.size} 个`)
