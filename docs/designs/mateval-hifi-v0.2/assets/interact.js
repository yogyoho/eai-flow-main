/* MatEval UI-V0.2 补充原型 · 页面级交互
 *
 * 只补充 assets/mev.js 没有覆盖的演示交互，样式与外壳完全沿用
 * mateval-hifi/assets 中的 EAI 平台基线。
 *
 *   [data-weight] + [data-weight-out] / [data-weight-total] / [data-weight-warn] / [data-weight-save]
 *   [data-sample-pop] / [data-sample-conf] / [data-sample-margin] + [data-sample-result]
 *   [data-range] + [data-range-out] / [data-range-layer]
 *   [data-region] + [data-region-box]
 */
(function () {
  'use strict'

  function toast(message, type) {
    if (window.MEV && window.MEV.toast) window.MEV.toast(message, type || 'success')
  }

  function updateWeightSum() {
    const inputs = Array.from(document.querySelectorAll('[data-weight]'))
    if (!inputs.length) return
    let sum = 0
    inputs.forEach((input) => {
      const value = parseFloat(input.value) || 0
      sum += value
      const out = document.querySelector('[data-weight-out="' + input.dataset.weight + '"]')
      if (out) out.textContent = (value * 100).toFixed(0) + '%'
      const bar = document.querySelector('[data-weight-bar="' + input.dataset.weight + '"]')
      if (bar) bar.style.width = (value * 100).toFixed(0) + '%'
    })
    const total = document.querySelector('[data-weight-total]')
    if (total) total.textContent = sum.toFixed(2)
    const ok = Math.abs(sum - 1) < 0.001
    const warn = document.querySelector('[data-weight-warn]')
    if (warn) warn.hidden = ok
    const save = document.querySelector('[data-weight-save]')
    if (save) {
      save.disabled = !ok
      save.setAttribute('aria-disabled', ok ? 'false' : 'true')
    }
  }

  function updateSampleSize() {
    const pop = document.querySelector('[data-sample-pop]')
    const out = document.querySelector('[data-sample-result]')
    if (!pop || !out) return
    const confEl = document.querySelector('[data-sample-conf]')
    const marginEl = document.querySelector('[data-sample-margin]')
    const N = parseFloat(pop.value) || 0
    const conf = parseFloat(confEl ? confEl.value : '95') || 95
    const e = (parseFloat(marginEl ? marginEl.value : '5') || 5) / 100
    const z = conf >= 99 ? 2.576 : conf >= 95 ? 1.96 : conf >= 90 ? 1.645 : 1.282
    const p = 0.5
    const n0 = (z * z * p * (1 - p)) / (e * e)
    const n = Math.ceil(n0 / (1 + (n0 - 1) / Math.max(N, 1)))
    out.textContent = n.toLocaleString('en-US')
  }

  document.addEventListener('input', (event) => {
    const target = event.target
    if (target.matches('[data-weight]')) updateWeightSum()
    if (target.matches('[data-sample-pop],[data-sample-conf],[data-sample-margin]')) updateSampleSize()
    if (target.matches('[data-range]')) {
      const key = target.dataset.range
      const out = document.querySelector('[data-range-out="' + key + '"]')
      if (out) out.textContent = target.value + '%'
      const layer = document.querySelector('[data-range-layer="' + key + '"]')
      if (layer) layer.style.opacity = (parseFloat(target.value) / 100).toFixed(2)
    }
  })

  document.addEventListener('click', (event) => {
    const region = event.target.closest('[data-region]')
    if (region) {
      const key = region.dataset.region
      document.querySelectorAll('[data-region]').forEach((node) => {
        node.setAttribute('data-active', node === region ? 'true' : 'false')
        node.classList.toggle('border-main-500', node === region)
        node.classList.toggle('bg-main-50', node === region)
        node.classList.toggle('text-main-700', node === region)
      })
      document.querySelectorAll('[data-region-box]').forEach((node) => {
        const on = node.dataset.regionBox === key
        node.setAttribute('data-active', on ? 'true' : 'false')
        node.classList.toggle('ring-2', on)
        node.classList.toggle('ring-main-500', on)
        node.classList.toggle('bg-main-500/10', on)
      })
      return
    }

    const weightSave = event.target.closest('[data-weight-save]')
    if (weightSave) {
      if (weightSave.disabled) {
        toast('权重之和必须等于 1.00 才能保存', 'warning')
        return
      }
      toast('权重配置已保存为草稿', 'success')
      return
    }
  })

  function boot() {
    updateWeightSum()
    updateSampleSize()
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
  else boot()
})()
