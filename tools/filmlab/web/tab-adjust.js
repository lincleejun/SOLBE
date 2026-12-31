// 调整: every slider, built from the schema the daemon sends (lab/schema.py). Nothing here names a parameter.
import { $, $$, el, film, S } from './core.js'
import { edit } from './develop.js'

const fmt = (v, i) => typeof v !== 'number' ? v : i.step >= 1 ? String(Math.round(v)) : v.toFixed(i.step < .01 ? 3 : 2)
export function drawAdjust() {
  const box = $('#adjust'), open = new Set($$('#adjust details').filter(d => d.open).map(d => d.dataset.g)), first = !$$('#adjust details').length, top = box.scrollTop
  box.replaceChildren()
  if (!S.L) return box.append(el('p', { className: 'dim', textContent: '先在“风格”里选一种，才有参数可调。' }))
  const f = film(S.L.film), head = el('details', { open: true }); head.dataset.g = '流程'
  head.append(el('summary', { textContent: '流程' }))
  if (!f.positive) head.append(knobRow({ label: '不印相，直接扫描底片', kind: 'bool' }, S.L.scan, v => edit(() => { S.L.scan = v; if (v) { S.L.scanner = S.L.scanner || 'drum'; delete S.L.print } else { S.L.print = f.paper; delete S.L.scanner } }, true)))
  if (S.L.scan) head.append(knobRow({ label: '扫描仪', kind: 'choice', options: Object.entries(S.st.scanners) }, S.L.scanner, v => edit(() => S.L.scanner = v, true)))
  else head.append(knobRow({ label: '相纸', kind: 'choice', options: S.st.papers.map(p => [p.id, p.name]) }, S.L.print, v => edit(() => S.L.print = v, true)))
  box.append(head)
  for (const g of S.st.schema) {
    const items = g.items.filter(i => !i.when || (i.when === 'scan') === S.L.scan); if (!items.length) continue
    const d = el('details', { open: first ? g.group !== '扫描与锐化' : open.has(g.group) }); d.dataset.g = g.group; d.append(el('summary', { textContent: g.group }))
    for (const i of items) {
      const own = i.path === 'ev' || i.path === 'mm', val = own ? S.L[i.path] : (i.path in S.L.p ? S.L.p[i.path] : S.defs[i.path]), def = S.defs[i.path]
      if (val == null) continue
      const row = knobRow(i, val, v => edit(() => { if (own) S.L[i.path] = v; else if (v === def) delete S.L.p[i.path]; else S.L.p[i.path] = v }), def)
      if (!own && i.path in S.L.p && S.L.p[i.path] !== def || own && val !== def) row.classList.add('set')
      d.append(row)
    }
    box.append(d)
  }
  box.append(el('p', { className: 'dim', style: 'margin:12px 2px 0', textContent: '橙色 = 改过。双击名字回到这种胶片的默认值。' }))
  box.scrollTop = top
}
function knobRow(i, val, set, def) {
  const row = el('div', { className: 'knob' + (i.kind === 'bool' ? ' bool' : '') }), lab = el('label', { textContent: i.label })
  if (def !== undefined) { lab.title = '双击恢复默认'; lab.ondblclick = () => { set(def); drawAdjust() } }
  if (i.kind === 'bool') { const c = el('input', { type: 'checkbox', checked: !!val, ariaLabel: i.label }); c.onchange = () => { set(c.checked); row.classList.toggle('set', def !== undefined && c.checked !== def) }; row.append(lab, c) }
  else if (i.kind === 'choice') { const s = el('select', { ariaLabel: i.label }, ...i.options.map(o => el('option', { value: o[0], textContent: o[1], selected: String(o[0]) === String(val) })))
    s.onchange = () => set(typeof i.options[0][0] === 'number' ? +s.value : s.value); row.append(lab, s) }
  else { const out = el('output', { textContent: fmt(val, i) }), r = el('input', { type: 'range', min: i.min, max: i.max, step: i.step, value: val, ariaLabel: i.label })
    r.oninput = () => { out.textContent = fmt(+r.value, i); row.classList.toggle('set', +r.value !== def); set(+r.value) }; row.append(lab, out, r) }
  return row
}
