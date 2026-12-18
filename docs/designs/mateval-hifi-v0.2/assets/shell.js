/* MatEval 高保真原型 · 应用外壳
 *
 * 结构与类名逐项对照 EAI 数据集成平台 web/src/components/app-shell.tsx（220px 可折叠侧栏 + 44px 顶栏）。
 * 相对平台的四处改造：会话改为 EAI 登录态（原型里直接展示已登录用户）、用户信息与返回主系统、
 * 底部状态卡换成本系统的"今日评价"、去掉与本系统无关的入口。
 *
 * 页面约定：<body data-page="/datasets" data-crumb="数据集详情">；
 *   data-page 用于高亮菜单，data-crumb 是详情页在面包屑末尾追加的标题。
 */
(function () {
  const NAV = [
    { label: null, items: [{ label: '工作台首页', path: '/', file: '../mateval-hifi/index.html', icon: 'layout-dashboard' }] },
    {
      label: '溯源认证',
      items: [
        { label: '数据集注册', path: '/p-01', file: 'p-01-dataset-register.html', icon: 'database' },
        { label: '证据链', path: '/p-02', file: 'p-02-proof-chain.html', icon: 'shield-check' },
        { label: '自助验签', path: '/p-02b', file: 'p-02b-self-verify.html', icon: 'file-search' },
        { label: '血缘图谱', path: '/p-03', file: '../mateval-hifi/trace-lineage.html', icon: 'git-branch' },
        { label: '版本谱系', path: '/p-04', file: 'p-04-version-lineage.html', icon: 'layers' },
        { label: '交叉核验', path: '/p-06', file: 'p-06-cross-check.html', icon: 'link' },
      ],
    },
    {
      label: '可信度评价',
      items: [
        { label: '任务发起', path: '/p-31a', file: '../mateval-hifi/datasets.html', icon: 'play' },
        { label: '任务列表', path: '/p-31b', file: '../mateval-hifi/eval-tasks.html', icon: 'list-checks' },
        { label: '记录级明细', path: '/p-17', file: 'p-17-record-results.html', icon: 'table-properties' },
        { label: '报告详情', path: '/p-05', file: 'p-05-report-detail.html', icon: 'file-text' },
        { label: '争议仲裁', path: '/p-32', file: '../mateval-hifi/disputes.html', icon: 'gavel' },
      ],
    },
    {
      label: 'AI 合成鉴定',
      items: [
        { label: '样本库', path: '/p-07', file: 'p-07-sample-corpus.html', icon: 'library' },
        { label: '划分配置', path: '/p-08', file: 'p-08-split-config.html', icon: 'layout-grid' },
        { label: '鉴定结果', path: '/p-09', file: '../mateval-hifi/gen-assay-detail.html', icon: 'scan-search' },
        { label: '异常区域', path: '/p-10', file: 'p-10-anomaly-heatmap.html', icon: 'scan-line' },
        { label: '规则集', path: '/p-11', file: '../mateval-hifi/rel-checks.html', icon: 'flask-conical' },
        { label: '一致性核验', path: '/p-12', file: 'p-12-consistency-check.html', icon: 'link' },
        { label: '鲁棒性报告', path: '/p-14', file: 'p-14-robustness.html', icon: 'activity' },
      ],
    },
    {
      label: '可靠性复现',
      items: [
        { label: '复现要素', path: '/p-16', file: 'p-16-repro-elements.html', icon: 'repeat' },
        { label: '复现任务', path: '/p-31c', file: '../mateval-hifi/repro-tasks.html', icon: 'list' },
        { label: '失败归因', path: '/p-31d', file: '../mateval-hifi/repro-task-detail.html', icon: 'triangle-alert' },
      ],
    },
    {
      label: '价值评估',
      items: [
        { label: '价值画像', path: '/p-22', file: 'p-22-value-profile.html', icon: 'gauge' },
        { label: '对照实验', path: '/p-24', file: 'p-24-benchmark-config.html', icon: 'flask-conical' },
        { label: '前后对比', path: '/p-25', file: 'p-25-before-after.html', icon: 'chart-column' },
        { label: '稳定性分析', path: '/p-26', file: 'p-26-stability.html', icon: 'activity' },
        { label: '权重配置', path: '/p-23', file: 'p-23-value-weights.html', icon: 'sliders-horizontal' },
      ],
    },
    {
      label: '标准与配置',
      items: [
        { label: '指标卡', path: '/p-18', file: 'p-18-indicator-cards.html', icon: 'book-marked' },
        { label: '条款映射', path: '/p-19', file: 'p-19-clause-registry.html', icon: 'scale' },
        { label: '抽样方案', path: '/p-20', file: 'p-20-sampling-plan.html', icon: 'target' },
        { label: '插件管理', path: '/p-21', file: 'p-21-plugin-management.html', icon: 'blocks' },
      ],
    },
    {
      label: '模型服务',
      items: [
        { label: '训练任务', path: '/p-13', file: 'p-13-training-board.html', icon: 'cpu' },
        { label: '模型注册', path: '/p-27', file: 'p-27-model-registry.html', icon: 'box' },
        { label: '报告留痕', path: '/p-28', file: 'p-28-report-provenance.html', icon: 'sparkles' },
        { label: '低置信复核', path: '/p-15', file: '../mateval-hifi/reviews.html', icon: 'clipboard-check' },
      ],
    },
    {
      label: '运营与审计',
      items: [
        { label: '考核指标', path: '/p-29', file: 'p-29-acceptance-dashboard.html', icon: 'target' },
        { label: '节点接入', path: '/p-30', file: 'p-30-ops-nodes.html', icon: 'server' },
        { label: '审计日志', path: '/p-33', file: '../mateval-hifi/ops-audit.html', icon: 'scroll-text' },
      ],
    },
  ]
  const ALL = NAV.flatMap((group) => group.items.map((item) => ({ ...item, group: group.label || '工作台' })))
  const COLLAPSED_KEY = 'meval_sidebar_collapsed'
  const THEME_KEY = 'meval_theme'
  const IS_MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.userAgent)

  const store = {
    get(key) { try { return localStorage.getItem(key) } catch (_) { return null } },
    set(key, value) { try { localStorage.setItem(key, value) } catch (_) { /* 忽略 */ } },
  }

  const page = document.body.dataset.page || '/'
  const crumb = document.body.dataset.crumb || ''
  const current = ALL.find((item) => item.path === page)
  const activeGroup = current ? ALL.find((item) => item.path === page).group : ''

  function render() {
    const sidebar = document.getElementById('shell-sidebar')
    const header = document.getElementById('shell-header')
    if (!sidebar || !header) return
    const collapsed = store.get(COLLAPSED_KEY) === '1'
    const dark = document.documentElement.classList.contains('dark')

    /* ── 侧栏 ── */
    sidebar.className = `eai-sidebar relative z-40 flex shrink-0 flex-col border-r border-border bg-card ${collapsed ? 'w-[64px]' : 'w-[220px]'}`
    sidebar.innerHTML = `
      <button type="button" data-act="toggle" aria-label="${collapsed ? '展开侧栏' : '折叠侧栏'}" aria-expanded="${!collapsed}"
        class="absolute -right-[11px] top-[27px] z-30 grid size-[22px] place-items-center rounded-full border border-border bg-card text-gray-600 opacity-70 shadow-sm transition hover:border-main-300 hover:text-main-600 hover:opacity-100">
        <svg data-icon="chevron-left" data-stroke="1.7" class="size-3 transition-transform ${collapsed ? 'rotate-180' : ''}"></svg>
      </button>
      <div class="flex items-center gap-2.5 ${collapsed ? 'justify-center px-0 pb-2.5 pt-[15px]' : 'px-4 pb-3 pt-4'}">
        <a href="../mateval-hifi/index.html" aria-label="返回首页" class="grid size-[34px] shrink-0 place-items-center rounded-[10px] bg-linear-to-br from-main-500 to-main-700 text-white shadow-[0_7px_15px_-8px_rgba(79,70,229,0.9)]">
          <svg data-icon="shield-check" data-stroke="1.7" class="size-[18px]"></svg>
        </a>
        ${collapsed ? '' : `
        <div class="min-w-0">
          <div class="truncate text-[13.5px] font-semibold leading-tight text-gray-1000">MatEval 可信评价</div>
          <div class="mt-0.5 truncate text-[9.5px] tracking-[0.02em] text-gray-500">Data Credibility Platform</div>
        </div>`}
      </div>

      <div data-slot="nav-search" class="relative z-20 px-3 pt-0.5 ${collapsed ? 'pb-1.5' : 'pb-2'}"></div>

      <nav class="eai-thin-scrollbar min-h-0 flex-1 overflow-y-auto overflow-x-hidden px-2.5 pb-2.5" aria-label="主导航">
        ${NAV.map((group) => `
          <div class="${collapsed ? 'py-[3px]' : 'pt-0.5'}">
            ${group.label === null ? '' : collapsed
              ? '<div class="mx-[15px] my-[9px] h-px bg-gray-200"></div>'
              : `<div class="flex items-center gap-1.5 px-2.5 pb-1.5 pt-3">
                   <span class="shrink-0 text-[10px] font-semibold tracking-[0.08em] text-gray-500">${group.label}</span>
                   <span class="h-px flex-1 bg-gray-150"></span>
                 </div>`}
            <div class="${collapsed ? 'space-y-0' : 'space-y-0.5'}">
              ${group.items.map((item) => {
                const on = item.path === page
                return `
                <a href="${item.file}" title="${collapsed ? item.label : ''}"
                   class="group relative flex items-center rounded-lg text-[12.5px] transition-colors ${collapsed ? 'mx-auto my-0.5 h-[38px] w-[42px] justify-center' : 'h-[34px] gap-[9px] px-[9px]'} ${on ? 'bg-main-50 font-semibold text-main-700' : 'text-gray-800 hover:bg-gray-100 hover:text-gray-1000'}">
                  ${on && !collapsed ? '<span class="absolute bottom-2 left-0 top-2 w-[3px] rounded-r bg-main-600"></span>' : ''}
                  <svg data-icon="${item.icon}" data-stroke="1.7" class="size-4 shrink-0 transition-colors ${on ? 'text-main-600' : 'text-gray-500 group-hover:text-gray-600'}"></svg>
                  ${collapsed ? '' : `<span class="truncate">${item.label}</span>`}
                </a>`
              }).join('')}
            </div>
          </div>`).join('')}
      </nav>

      <div class="shrink-0 border-t border-border ${collapsed ? 'px-0 pb-3 pt-2.5' : 'px-3 pb-3 pt-2.5'}">
        ${collapsed ? '' : `
        <button type="button" data-go="../mateval-hifi/eval-tasks.html" class="mb-2 w-full rounded-[10px] border border-border bg-gray-25 px-2.5 py-2 text-left transition-colors hover:border-gray-300 hover:bg-gray-50">
          <span class="flex items-center gap-1.5 text-[11px] font-semibold text-gray-1000">
            <span class="size-1.5 rounded-full bg-success-500 shadow-[0_0_0_3px_rgba(34,197,94,0.15)]"></span>
            今日评价
            <span class="ml-auto text-[10px] font-normal text-gray-600">运行中</span>
          </span>
          <span class="mt-1.5 flex items-baseline justify-between">
            <b class="text-base font-semibold tabular-nums text-gray-1000">12</b>
            <span class="text-[9.5px] text-gray-600">成功 10 · 失败 1</span>
          </span>
          <span class="mt-1.5 block h-1 overflow-hidden rounded-full bg-gray-150"><i class="block h-full rounded-full bg-linear-to-r from-main-500 to-main-400" style="width:83%"></i></span>
        </button>`}
        <div class="flex items-center ${collapsed ? 'flex-col justify-center gap-1' : 'gap-2 px-0.5'}">
          ${collapsed ? '' : `
          <div class="grid size-[30px] shrink-0 place-items-center rounded-full bg-linear-to-br from-main-500 to-[#8b5cf6] text-[11.5px] font-semibold text-white">张</div>
          <div class="min-w-0 flex-1">
            <div class="truncate text-[11.5px] font-semibold text-gray-1000">张晓明</div>
            <div class="truncate text-[9.5px] text-gray-600">材料中心 · 评价运营</div>
          </div>`}
          <div class="flex ${collapsed ? 'flex-col gap-1' : 'gap-0.5'}">
            <button type="button" data-act="theme" title="切换${dark ? '亮色' : '暗色'}模式" aria-label="切换${dark ? '亮色' : '暗色'}模式" class="grid size-7 place-items-center rounded-md text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-1000">
              <svg data-icon="${dark ? 'sun' : 'moon'}" data-stroke="1.7" class="size-3.5"></svg>
            </button>
            <button type="button" data-toast="原型环境：将跳转到主系统应用中心" data-toast-type="info" title="返回主系统" aria-label="返回主系统" class="grid size-7 place-items-center rounded-md text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-1000">
              <svg data-icon="external-link" data-stroke="1.7" class="size-3.5"></svg>
            </button>
          </div>
        </div>
      </div>`

    /* ── 菜单搜索（点击或 Ctrl/⌘+K） ── */
    const search = sidebar.querySelector('[data-slot="nav-search"]')
    search.innerHTML = `
      <button type="button" data-act="search" aria-label="搜索菜单" class="flex w-full items-center gap-2 rounded-lg border border-border bg-gray-25 text-left text-xs text-gray-500 transition-colors hover:border-gray-300 hover:text-gray-600 ${collapsed ? 'mx-auto h-9 w-[38px] justify-center' : 'h-[34px] px-[9px]'}">
        <svg data-icon="search" data-stroke="1.7" class="size-3.5"></svg>
        ${collapsed ? '' : `<span class="flex-1">搜索菜单</span><kbd class="rounded border border-border bg-card px-1 py-px text-[9.5px] text-gray-500">${IS_MAC ? '⌘K' : 'Ctrl K'}</kbd>`}
      </button>`

    /* ── 顶栏 ── */
    const crumbs = current
      ? current.path === '/'
        ? [current.label]
        : ['首页', activeGroup, current.label, ...(crumb ? [crumb] : [])]
      : [crumb || '工作台']
    header.innerHTML = `
      <nav aria-label="面包屑" class="flex min-w-0 items-center gap-1 overflow-hidden text-[12px]">
        ${crumbs.map((label, index) => {
          const last = index === crumbs.length - 1
          return `<span class="flex min-w-0 items-center gap-1">
            ${index > 0 ? '<svg data-icon="chevron-right" data-stroke="1.7" class="size-3 shrink-0 text-gray-400"></svg>' : ''}
            ${last ? `<span aria-current="page" class="truncate font-medium text-gray-1000">${label}</span>`
              : index === 0 ? `<a href="../mateval-hifi/index.html" class="shrink-0 text-gray-500 transition-colors hover:text-main-600">${label}</a>`
              : `<span class="shrink-0 text-gray-500">${label}</span>`}
          </span>`
        }).join('')}
      </nav>
      <span class="flex-1"></span>
      <a href="prototype-index.html" title="原型索引" aria-label="原型索引" class="icon-btn"><svg data-icon="book-open"></svg></a>
      <button type="button" data-go="../mateval-hifi/reviews.html" title="待办（3）" aria-label="待办，3 条" class="icon-btn relative">
        <svg data-icon="bell-ring"></svg>
        <span class="absolute -right-0.5 -top-0.5 min-w-4 rounded-full bg-main-600 px-1 text-center text-[9px] leading-4 text-white">3</span>
      </button>
      <button type="button" data-go="../mateval-hifi/ops-dashboard.html" title="告警（2）" aria-label="告警，2 条" class="icon-btn relative hover:text-error-700">
        <svg data-icon="bell"></svg>
        <span class="absolute -right-0.5 -top-0.5 min-w-4 rounded-full bg-error-700 px-1 text-center text-[9px] leading-4 text-white">2</span>
      </button>`

    window.MEV && window.MEV.mountIcons(sidebar)
    window.MEV && window.MEV.mountIcons(header)
    bind(sidebar, search)
  }

  function bind(sidebar, search) {
    sidebar.querySelector('[data-act="toggle"]').addEventListener('click', () => {
      store.set(COLLAPSED_KEY, store.get(COLLAPSED_KEY) === '1' ? '0' : '1')
      render()
    })
    sidebar.querySelector('[data-act="theme"]').addEventListener('click', () => {
      const dark = document.documentElement.classList.toggle('dark')
      store.set(THEME_KEY, dark ? 'dark' : 'light')
      render()
    })
    sidebar.querySelector('[data-act="search"]').addEventListener('click', openSearch)

    function openSearch() {
      if (store.get(COLLAPSED_KEY) === '1') {
        store.set(COLLAPSED_KEY, '0')
        render()
        setTimeout(openSearch, 0)
        return
      }
      search.innerHTML = `
        <div class="relative">
          <svg data-icon="search" data-stroke="1.7" class="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-gray-500"></svg>
          <input autofocus placeholder="搜索功能、数据集、报告…" aria-label="搜索菜单" value=""
            class="h-[34px] w-full rounded-lg border border-main-400 bg-card pl-8 pr-11 text-xs text-gray-1000 outline-none ring-2 ring-main-500/15 placeholder:text-gray-500" />
          <kbd class="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded border border-border bg-gray-25 px-1 py-px text-[9.5px] text-gray-500">ESC</kbd>
        </div>
        <div id="nav-search-results" role="listbox" class="eai-thin-scrollbar absolute inset-x-3 top-full z-50 max-h-[380px] overflow-y-auto rounded-xl border border-border bg-popover p-1 shadow-xl"></div>`
      const input = search.querySelector('input')
      const results = search.querySelector('#nav-search-results')
      let highlight = 0
      const paint = () => {
        const q = input.value.trim().toLowerCase()
        const found = q ? ALL.filter((item) => item.label.toLowerCase().includes(q) || item.group.toLowerCase().includes(q)) : ALL
        highlight = Math.min(highlight, Math.max(0, found.length - 1))
        results.innerHTML = found.length === 0
          ? '<div class="px-3 py-8 text-center text-xs text-muted-foreground">没有匹配的菜单，换个关键词试试</div>'
          : found.map((item, index) => `
            <a href="${item.file}" id="nav-search-result-${index}" role="option" aria-selected="${index === highlight}" data-index="${index}"
               class="flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[13px] transition-colors ${index === highlight ? 'bg-main-50 text-main-700' : 'text-gray-800 hover:bg-gray-50'}">
              <svg data-icon="${item.icon}" data-stroke="1.7" class="size-4 shrink-0 ${index === highlight ? 'text-main-600' : 'text-gray-500'}"></svg>
              <span class="truncate">${item.label}</span>
              <span class="ml-auto max-w-[84px] shrink-0 truncate text-[10px] text-gray-500">${item.group}</span>
            </a>`).join('') + '<div class="mt-1 border-t border-border px-2.5 py-1.5 text-[10px] text-gray-500">↑↓ 选择 · Enter 打开 · Esc 关闭</div>'
        window.MEV.mountIcons(results)
        results.querySelectorAll('[data-index]').forEach((node) => {
          node.addEventListener('mouseenter', () => { highlight = Number(node.dataset.index); paint() })
        })
        results.dataset.count = String(found.length)
      }
      const restore = () => render()
      input.addEventListener('input', () => { highlight = 0; paint() })
      input.addEventListener('keydown', (event) => {
        const count = Number(results.dataset.count || 0)
        if (event.key === 'ArrowDown') { event.preventDefault(); highlight = Math.min(highlight + 1, Math.max(0, count - 1)); paint() }
        else if (event.key === 'ArrowUp') { event.preventDefault(); highlight = Math.max(highlight - 1, 0); paint() }
        else if (event.key === 'Enter') { const node = results.querySelector(`[data-index="${highlight}"]`); if (node) location.href = node.getAttribute('href') }
        else if (event.key === 'Escape') { event.preventDefault(); restore() }
      })
      document.addEventListener('mousedown', function onDown(event) {
        if (!search.contains(event.target)) { document.removeEventListener('mousedown', onDown); restore() }
      })
      paint()
      input.focus()
    }

    document.addEventListener('keydown', (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        if (document.querySelector('#nav-search-results')) restoreSearch()
        else openSearch()
      }
    })
    function restoreSearch() { render() }
  }

  window.addEventListener('DOMContentLoaded', render)
})()

