// MatEval 高保真原型 · 图标表
//
// 从平台使用的 lucide-react 包里导出本原型用到的图标节点，生成 assets/icons.js。
// 页面里写 <svg data-icon="database" class="size-4"></svg>，运行时由 assets/mev.js 填充。
//
// 用法：node tools/build-icons.mjs
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL, fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '..')
const platform = process.env.EAI_PLATFORM_WEB || 'D:/eai/eai-platform/web'
const iconsDir = path.join(platform, 'node_modules/lucide-react/dist/esm/icons')

// 外壳、通用控件用到的图标（页面里的 data-icon 会被自动扫描并补充进来）
const base = [
  'layout-dashboard',
  'database',
  'list-checks',
  'file-text',
  'trophy',
  'git-branch',
  'git-commit-horizontal',
  'badge-check',
  'shield-check',
  'scan-search',
  'flask-conical',
  'repeat',
  'gauge',
  'clipboard-check',
  'gavel',
  'server',
  'chart-column',
  'calendar-clock',
  'activity',
  'scroll-text',
  'book-marked',
  'blocks',
  'sliders-horizontal',
  'table-properties',
  'box',
  'search',
  'chevron-left',
  'chevron-right',
  'chevron-up',
  'chevron-down',
  'bell',
  'bell-ring',
  'sun',
  'moon',
  'book-open',
  'external-link',
  'refresh-cw',
  'plus',
  'minus',
  'upload',
  'download',
  'more-horizontal',
  'check',
  'x',
  'triangle-alert',
  'circle-check',
  'circle-alert',
  'octagon-x',
  'info',
  'arrow-left',
  'arrow-right',
  'arrow-up-down',
  'loader-circle',
  'settings-2',
  'pencil',
  'trash-2',
  'eye',
  'play',
  'clock',
  'filter',
  'list-filter',
  'circle-plus',
  'history',
  'copy',
  'fingerprint-pattern',
  'hash',
  'key-round',
  'building-2',
  'user-round',
  'users-round',
  'network',
  'layers',
  'target',
  'award',
  'trending-up',
  'trending-down',
  'percent',
  'ruler',
  'cpu',
  'sparkles',
  'bot',
  'file-search',
  'file-check-2',
  'package-check',
  'link',
  'lock',
  'unlock',
  'zap',
  'calendar-days',
  'timer',
  'microscope',
  'beaker',
  'coins',
  'scale',
  'tags',
  'inbox',
  'send',
  'save',
  'circle-x',
  'ban',
  'rotate-ccw',
  'git-compare-arrows',
  'braces',
  'wand-sparkles',
  'flag',
  'mail',
  'layout-grid',
  'list',
  'square-pen',
  'file-warning',
  'file-clock',
  'chart-line',
  'chart-pie',
  'file-json',
  'file-code',
  'file-spreadsheet',
  'clipboard-list',
  'git-fork',
  'git-merge',
  'waypoints',
  'shuffle',
  'arrow-left-right',
  'lightbulb',
  'wrench',
  'crosshair',
  'scan-line',
  'notebook-pen',
  'library',
  'rocket',
  'message-square-text',
  'hourglass',
  'calculator',
]

const used = new Set(base)
for (const file of fs.readdirSync(root)) {
  if (!file.endsWith('.html')) continue
  for (const m of fs.readFileSync(path.join(root, file), 'utf8').matchAll(/data-icon="([a-z0-9-]+)"/g)) used.add(m[1])
}

const out = {}
const missing = []
for (const name of [...used].sort()) {
  let file = path.join(iconsDir, `${name}.mjs`)
  if (!fs.existsSync(file)) { missing.push(name); continue }
  // 别名模块（如 circle-alert → circle-exclamation-point）只转发默认导出，顺着转发路径读真身
  const text = fs.readFileSync(file, 'utf8')
  const alias = text.match(/export \{ default \} from '\.\/([a-z0-9-]+)\.mjs'/)
  if (alias) file = path.join(iconsDir, `${alias[1]}.mjs`)
  const mod = await import(pathToFileURL(file).href)
  const data = mod.__iconData
  if (!data) { missing.push(name); continue }
  out[name] = data.node
}
fs.mkdirSync(path.join(root, 'assets'), { recursive: true })
fs.writeFileSync(path.join(root, 'assets/icons.js'), `// 由 tools/build-icons.mjs 生成：lucide-react v1.70 图标节点\nwindow.MEV_ICONS = ${JSON.stringify(out)}\n`)
console.log(`icons.js written: ${Object.keys(out).length} icons${missing.length ? `; missing: ${missing.join(', ')}` : ''}`)
