// MatEval 高保真原型 · 页面校验
//
// 检查每个 HTML 页面：
//   1. 样式类：是否在平台主题 + 本地层下真的能生成样式（找出写错或平台未定义的类，如 error-600）
//   2. 图标：data-icon 是否存在于 assets/icons.js
//   3. 链接：href / data-go 指向的页面是否存在
//
// 用法：node tools/lint-html.mjs        （先运行 build-icons.mjs 与 build-css.mjs）
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { pathToFileURL, fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '..')
const platform = process.env.EAI_PLATFORM_WEB || 'D:/eai/eai-platform/web'
const nm = path.join(platform, 'node_modules')
process.env.NODE_PATH = [nm, process.env.NODE_PATH].filter(Boolean).join(path.delimiter)
const { compile } = await import(pathToFileURL(path.join(nm, '@tailwindcss/node/dist/index.mjs')).href)

const localCss = fs.readFileSync(path.join(root, 'src/mev.css'), 'utf8')
const source = fs.readFileSync(path.join(platform, 'src/index.css'), 'utf8') + '\n' + localCss
const compiler = await compile(source, { base: path.join(root, 'src'), onDependency() {} })
const baseline = compiler.build([])

// 本地层与平台里手写的普通类（不是 Tailwind 工具类），不参与工具类校验
const plainClasses = new Set([
  ...[...localCss.matchAll(/\.([a-zA-Z][\w-]*)/g)].map((m) => m[1]),
  ...[...fs.readFileSync(path.join(platform, 'src/index.css'), 'utf8').matchAll(/\.((?:eai|mev)-[\w-]*)/g)].map((m) => m[1]),
  'dialog', 'relative', 'dark', 'group',
])

const htmlFiles = fs.readdirSync(root).filter((f) => f.endsWith('.html'))
const iconFile = fs.readFileSync(path.join(root, 'assets/icons.js'), 'utf8')
const icons = Object.keys(JSON.parse(iconFile.slice(iconFile.indexOf('{')).trim()))
const iconSet = new Set(icons)
const problems = []
const where = new Map() // 样式类 → 出现位置
let classCount = 0

for (const file of htmlFiles) {
  const text = fs.readFileSync(path.join(root, file), 'utf8')
  for (const m of text.matchAll(/class="([^"]*)"/g)) {
    const line = text.slice(0, m.index).split('\n').length
    for (const token of m[1].split(/\s+/).filter(Boolean)) {
      if (plainClasses.has(token) || token.includes('${')) continue
      classCount++
      if (!where.has(token)) where.set(token, [])
      where.get(token).push(`${file}:${line}`)
    }
  }
  for (const m of text.matchAll(/data-icon="([a-z0-9-]+)"/g)) {
    if (!iconSet.has(m[1])) problems.push(`${file} 缺少图标 \`${m[1]}\`（请重新运行 tools/build-icons.mjs）`)
  }
  for (const m of text.matchAll(/(?:href|data-go)="([a-z0-9-]+\.html)"/g)) {
    if (!htmlFiles.includes(m[1])) problems.push(`${file} 链接到不存在的页面 \`${m[1]}\``)
  }
}

// 同一个类只判断一次：单独编译它，输出与空基线相同即为未知样式类
let unknown = 0
for (const [token, places] of where) {
  if (compiler.build([token]) === baseline) {
    unknown++
    problems.push(`未知样式类 \`${token}\`  ${places.slice(0, 3).join('  ')}${places.length > 3 ? `  …等 ${places.length} 处` : ''}`)
  }
}

console.log(`已检查 ${htmlFiles.length} 个页面、${classCount} 个样式类（${where.size} 个不同类）、${iconSet.size} 个图标`)
if (problems.length) {
  console.log(`\n发现 ${problems.length} 个问题（其中未知样式类 ${unknown} 个）：`)
  for (const p of [...new Set(problems)]) console.log('  - ' + p)
  process.exit(1)
}
console.log('未发现问题。')
