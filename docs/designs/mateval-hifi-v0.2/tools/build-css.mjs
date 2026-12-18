// MatEval 高保真原型 · 样式构建
//
// 用 EAI 数据集成平台（D:\eai\eai-platform\web）自己的 Tailwind v4 与设计令牌编译原型样式，
// 走的是平台 Vite 插件底层同一个编译器（@tailwindcss/node），保证工具类的产出与线上完全一致：
//   1. 逐字读取平台 web/src/index.css（设计令牌、shadcn 语义变量、基础样式、.eai-* 工具类）
//   2. 叠加本目录 src/mev.css（基础组件的语义类，全部由 @apply 平台工具类组成，外加极少量原型专用样式）
//   3. 用 @tailwindcss/oxide 扫描本目录的 HTML/JS，生成 assets/mev.css
//
// 用法：node tools/build-css.mjs
// 平台目录可用环境变量 EAI_PLATFORM_WEB 覆盖（默认 D:/eai/eai-platform/web）。
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { pathToFileURL, fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '..')
const platform = process.env.EAI_PLATFORM_WEB || 'D:/eai/eai-platform/web'
const nm = path.join(platform, 'node_modules')

if (!fs.existsSync(path.join(nm, '@tailwindcss/node'))) {
  console.error(`找不到平台的依赖目录：${nm}\n请确认 D:/eai/eai-platform/web 已执行 npm install，或用 EAI_PLATFORM_WEB 指定平台目录。`)
  process.exit(1)
}

// 平台的样式入口里有三个裸包导入（tailwindcss、tw-animate-css、shadcn/tailwind.css），
// 由 @tailwindcss/node 的解析器经 NODE_PATH 解析到平台 node_modules（它原生支持该变量）。
process.env.NODE_PATH = [nm, process.env.NODE_PATH].filter(Boolean).join(path.delimiter)

const loadEsm = (rel) => import(pathToFileURL(path.join(nm, rel)).href)
const requireFromPlatform = createRequire(path.join(nm, 'package.json'))
const { compile } = await loadEsm('@tailwindcss/node/dist/index.mjs')
const { Scanner } = requireFromPlatform('@tailwindcss/oxide')

const platformCss = fs.readFileSync(path.join(platform, 'src/index.css'), 'utf8')
const localCss = fs.readFileSync(path.join(root, 'src/mev.css'), 'utf8')
const source = `${platformCss}\n\n/* ═══ MatEval 原型：基础组件语义类与原型专用样式 ═══ */\n${localCss}\n`

const compiler = await compile(source, { base: path.join(root, 'src'), onDependency() {} })

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) walk(full, out)
    else if (/\.(html|js)$/.test(entry.name) && !full.endsWith(path.join('assets', 'icons.js'))) out.push(full)
  }
  return out
}

const files = walk(root)
const scanner = new Scanner({ sources: [{ base: root, pattern: '**/*.{html,js}', negated: false }] })
// 本版 oxide 的 scanFiles 接收 { path, extension } 描述对象，而不是纯路径
const descriptors = files.map((file) => ({ file, extension: path.extname(file).slice(1) }))
const candidates = scanner.scanFiles(descriptors)
const css = compiler.build(candidates)
fs.mkdirSync(path.join(root, 'assets'), { recursive: true })
fs.writeFileSync(path.join(root, 'assets/mev.css'), css)
console.log(`mev.css written: ${(css.length / 1024).toFixed(1)} KB from ${files.length} files, ${candidates.length} candidates`)
