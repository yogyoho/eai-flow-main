/* MatEval 高保真原型 · 运行时交互（无依赖，可直接以 file:// 打开）
 *
 * 约定（全部用 data 属性声明）：
 *   <svg data-icon="database" class="size-4" data-stroke="1.7"></svg>   图标，由 assets/icons.js 提供
 *   <div data-tabs> <button data-tab="a">… <div data-panel="a">…</div> </div>  页签
 *   <button data-open="dlg-id">…</button>  打开弹窗或菜单；弹窗内 [data-close] 关闭；点遮罩、Esc 关闭
 *   <button data-menu="menu-id">…</button>  下拉菜单（自动关闭）
 *   <button data-go="datasets.html">…</button>  原型内跳转
 *   <button data-toast="已发布" data-toast-type="success">…</button>  顶部提示
 *   <button data-copy="sha256:…">…</button>  复制并提示
 */
(function () {
  const ICONS = window.MEV_ICONS || {}

  function iconInner(name) {
    const nodes = ICONS[name]
    if (!nodes) return ''
    return nodes
      .map(([tag, attrs]) => {
        const a = Object.entries(attrs || {})
          .filter(([k]) => k !== 'key')
          .map(([k, v]) => `${k}="${String(v).replace(/"/g, '&quot;')}"`)
          .join(' ')
        return `<${tag}${a ? ' ' + a : ''}></${tag}>`
      })
      .join('')
  }

  /** 填充页面里全部 <svg data-icon>。属性与 lucide-react 的输出一致。 */
  function mountIcons(scope) {
    ;(scope || document).querySelectorAll('svg[data-icon]').forEach((svg) => {
      if (svg.dataset.mounted) return
      svg.dataset.mounted = '1'
      svg.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
      svg.setAttribute('viewBox', '0 0 24 24')
      svg.setAttribute('fill', 'none')
      svg.setAttribute('stroke', 'currentColor')
      svg.setAttribute('stroke-width', svg.dataset.stroke || '2')
      svg.setAttribute('stroke-linecap', 'round')
      svg.setAttribute('stroke-linejoin', 'round')
      svg.setAttribute('width', '24')
      svg.setAttribute('height', '24')
      svg.setAttribute('aria-hidden', 'true')
      if (svg.dataset.stroke) delete svg.dataset.stroke
      svg.innerHTML = iconInner(svg.dataset.icon)
    })
  }

  /* ── 页签 ── */
  // 下划线式状态页签（平台 StageTabs 的写法）：按 data-active 切换高亮，计数徽章随之变色
  function setStageActive(bar, tab) {
    for (const node of bar.children) {
      if (!node.classList || !node.classList.contains('-mb-px')) continue
      const on = node === tab
      node.setAttribute('data-active', on ? 'true' : 'false')
      node.classList.toggle('border-main-600', on)
      node.classList.toggle('font-semibold', on)
      node.classList.toggle('text-main-600', on)
      node.classList.toggle('border-transparent', !on)
      node.classList.toggle('text-muted-foreground', !on)
      for (const badge of node.children) {
        if (!badge.classList.contains('rounded-full')) continue
        badge.classList.toggle('bg-main-50', on)
        badge.classList.toggle('text-main-600', on)
        badge.classList.toggle('bg-gray-100', !on)
        badge.classList.toggle('text-gray-500', !on)
      }
    }
  }

  function initTabs(root) {
    // 只处理"最近的一层" data-tabs：页签与面板的最近 data-tabs 祖先必须是本容器，从而支持嵌套
    const tabs = Array.from(root.querySelectorAll('[data-tab]')).filter((t) => t.closest('[data-tabs]') === root)
    const panels = Array.from(root.querySelectorAll('[data-panel]')).filter((p) => p.closest('[data-tabs]') === root)
    const activate = (tab) => {
      tabs.forEach((t) => t.setAttribute('data-active', t === tab ? 'true' : 'false'))
      panels.forEach((panel) => { panel.hidden = panel.dataset.panel !== tab.dataset.tab })
      if (tab.classList.contains('-mb-px')) setStageActive(tab.parentElement, tab)
    }
    tabs.forEach((tab) => tab.addEventListener('click', () => activate(tab)))
  }

  /* ── 弹窗 / 菜单 ── */
  const stack = []
  function openLayer(id, trigger) {
    const layer = document.getElementById(id)
    if (!layer) return
    layer.hidden = false
    layer.dataset.trigger = trigger ? 'menu' : 'dialog'
    stack.push(layer)
    const autofocus = layer.querySelector('[autofocus]')
    if (autofocus) setTimeout(() => autofocus.focus(), 30)
  }
  function closeLayer(layer) {
    layer.hidden = true
    const i = stack.indexOf(layer)
    if (i >= 0) stack.splice(i, 1)
  }
  function closeMenus() {
    for (let i = stack.length - 1; i >= 0; i--) {
      if (stack[i].dataset.trigger === 'menu') closeLayer(stack[i])
    }
  }

  /* ── 提示 ── */
  let toastTimer = null
  function toast(message, type) {
    document.querySelectorAll('.mev-toast').forEach((node) => node.remove())
    clearTimeout(toastTimer)
    const icon = { success: 'circle-check', error: 'octagon-x', warning: 'triangle-alert', info: 'info' }[type] || 'info'
    const color = { success: 'text-success-700', error: 'text-error-700', warning: 'text-warn-700', info: 'text-info-700' }[type] || 'text-info-700'
    const node = document.createElement('div')
    node.className = 'mev-toast'
    node.setAttribute('role', 'status')
    node.innerHTML = `<svg data-icon="${icon}" class="size-4 ${color}"></svg><span>${message}</span>`
    document.body.appendChild(node)
    mountIcons(node)
    toastTimer = setTimeout(() => node.remove(), 2600)
  }

  document.addEventListener('click', (event) => {
    const opener = event.target.closest('[data-open]')
    const menu = event.target.closest('[data-menu]')
    const closer = event.target.closest('[data-close]')
    const go = event.target.closest('[data-go]')
    const t = event.target.closest('[data-toast]')
    const copy = event.target.closest('[data-copy]')

    // 关闭不提前返回：同一个按钮可以同时声明 data-go / data-toast，关闭后继续执行
    if (closer) {
      const layer = closer.closest('[data-layer]')
      if (layer) closeLayer(layer)
    }
    if (opener) {
      event.stopPropagation()
      closeMenus()
      openLayer(opener.dataset.open, false)
      return
    }
    if (menu) {
      event.stopPropagation()
      const layer = document.getElementById(menu.dataset.menu)
      const wasOpen = layer && !layer.hidden
      closeMenus()
      if (layer && !wasOpen) openLayer(menu.dataset.menu, true)
      return
    }
    if (go) {
      location.href = go.dataset.go
      return
    }
    if (t) {
      toast(t.dataset.toast, t.dataset.toastType || 'success')
      return
    }
    if (copy) {
      try { navigator.clipboard && navigator.clipboard.writeText(copy.dataset.copy) } catch (_) { /* 原型忽略 */ }
      toast('已复制到剪贴板', 'success')
      return
    }
    // 点在遮罩上：关闭最上层弹窗
    if (event.target.classList && event.target.classList.contains('dialog-overlay')) {
      closeLayer(event.target.closest('[data-layer]'))
      return
    }
    closeMenus()
  })

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      const top = stack[stack.length - 1]
      if (top) {
        closeLayer(top)
        event.preventDefault()
      }
    }
  })

  window.MEV = { mountIcons, toast }
  window.addEventListener('DOMContentLoaded', () => {
    mountIcons(document)
    document.querySelectorAll('[data-tabs]').forEach(initTabs)
    // 不带面板的状态页签（纯筛选）：只切换高亮
    document.querySelectorAll('[class~="-mb-px"]').forEach((tab) => {
      if (tab.closest('[data-tabs]')) return
      tab.addEventListener('click', () => setStageActive(tab.parentElement, tab))
    })
  })
})()
