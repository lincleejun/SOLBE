// 调整: every control, built from the schema the daemon sends (lab/schema.py). Nothing here names a parameter:
// a slider, a switch, a choice, the point curves of a group in one editor (kind 'curve') or a cell of a grid (items with row and col).
import { $, $$, el, film, S, shows } from './core.js'
import { edit, setFilm, upgrade } from './develop.js'
import { drag, histPath } from './stage.js'

let find = '', only = false                 // the search box and "只看改过的"
const fmt = (v, i) => typeof v !== 'number' ? v : i.step >= 1 ? String(Math.round(v)) : v.toFixed(i.step < .01 ? 3 : 2)
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b)
export function drawAdjust() {
  const box = $('#adjust'), open = new Set($$('#adjust details').filter(d => d.open).map(d => d.dataset.g)), first = !$$('#adjust details').length, top = box.scrollTop
  const typing = document.activeElement && document.activeElement.id === 'adjFind'
  box.replaceChildren()
  if (S.st.lightcraft) box.append(el('p', { className: 'dim warn', textContent: S.st.lightcraft }))
  if (!S.L) {
    const go = el('button', { className: 'btn', textContent: '不过胶片，直接调整', disabled: !!S.st.lightcraft }); go.onclick = () => setFilm(null)
    return box.append(el('p', { className: 'dim', textContent: '这张还没有效果。可以直接显影再调整，也可以先到“风格”里选一个起点或一种胶片。' }), go)
  }
  const f = S.L.film && film(S.L.film), q = find.trim().toLowerCase()
  const search = el('input', { type: 'search', id: 'adjFind', placeholder: '找一个调整，例如 阴影、蓝', value: find, ariaLabel: '搜索调整项' }); search.oninput = () => { find = search.value; drawAdjust() }
  const changed = el('input', { type: 'checkbox', checked: only, id: 'adjOnly' }); changed.onchange = () => { only = changed.checked; drawAdjust() }
  box.append(el('div', { className: 'adjbar' }, search, el('label', {}, changed, ' 只看改过的')))
  const head = el('details', { open: true }); head.dataset.g = '流程'
  head.append(el('summary', { textContent: '流程' }))
  const pick = el('select', { ariaLabel: '胶片' }, el('option', { value: '', textContent: '无（只显影）', selected: !f, disabled: !!S.st.lightcraft }),
    ...['负片', '电影卷', '反转片'].map(g => el('optgroup', { label: g }, ...S.st.films.filter(x => x.group === g).map(x => el('option', { value: x.id, textContent: x.name, selected: x.id === S.L.film })))))
  pick.onchange = () => setFilm(pick.value || null)
  head.append(el('div', { className: 'knob' }, el('label', { textContent: '胶片' }), pick))
  if (f && !f.positive) head.append(knobRow({ label: '不印相，直接扫描底片', kind: 'bool' }, S.L.scan, v => edit(() => { S.L.scan = v; if (v) { S.L.scanner = S.L.scanner || 'drum'; delete S.L.print } else { S.L.print = f.paper; delete S.L.scanner } }, true)))
  if (f && S.L.scan) head.append(knobRow({ label: '扫描仪', kind: 'choice', options: Object.entries(S.st.scanners) }, S.L.scanner, v => edit(() => S.L.scanner = v, true)))
  else if (f) head.append(knobRow({ label: '相纸', kind: 'choice', options: S.st.papers.map(p => [p.id, p.name]) }, S.L.print, v => edit(() => S.L.print = v, true)))
  if (S.L.v !== 2) { const up = el('button', { className: 'btn', textContent: '换到新引擎', disabled: !!S.st.lightcraft }); up.onclick = upgrade
    head.append(el('p', { className: 'dim', textContent: '这是旧版效果，只有胶片和“成片微调”。换到新引擎后有曲线、HSL、颜色分级这些工具；胶片和它的参数保留，“成片微调”里的数值会去掉。' }), up) }
  box.append(head)
  for (const g of S.st.schema) {
    const rows = []
    for (const i of g.items) {
      const own = i.path === 'ev' || i.path === 'mm', val = own ? S.L[i.path] : (i.path in S.L.p ? S.L.p[i.path] : S.defs[i.path]), def = S.defs[i.path]
      if (!shows(i, S.L) || val == null || q && !(i.label + ' ' + g.group).toLowerCase().includes(q) || only && eq(val, def)) continue
      const set = v => edit(() => { if (own) S.L[i.path] = v; else if (eq(v, def)) delete S.L.p[i.path]; else S.L.p[i.path] = v })
      rows.push({ i, val, def, set, node: i.kind === 'curve' ? null : i.row ? cell(i, val, set, def) : knobRow(i, val, set, def), changed: !eq(val, def) })
    }
    if (!rows.length) continue
    const d = el('details', { open: q || only ? true : first ? ['光影', '曲线', '颜色'].includes(g.group) || S.L.v !== 2 && g.group !== '扫描与锐化' : open.has(g.group) }); d.dataset.g = g.group
    d.append(el('summary', { textContent: g.group + (rows.some(r => r.changed) ? ' •' : '') }))
    const curves = rows.filter(r => r.i.kind === 'curve'); if (curves.length) d.append(curveEditor(curves))
    const cells = rows.filter(r => r.i.row)
    if (cells.length) {                                       // a grid: one line per row name, one column per col name
      const cols = [...new Set(cells.map(r => r.i.col))], t = el('div', { className: 'cells' }); t.style.gridTemplateColumns = `34px repeat(${cols.length}, 1fr)`
      t.append(el('span'), ...cols.map(c => el('span', { className: 'dim', textContent: c })))
      for (const name of new Set(cells.map(r => r.i.row))) t.append(el('span', { textContent: name }), ...cols.map(c => (cells.find(r => r.i.row === name && r.i.col === c) || { node: el('span') }).node))
      d.append(t)
    }
    for (const r of rows) if (r.node) { if (r.changed) r.node.classList.add('set'); if (!r.i.row) d.append(r.node) }
    box.append(d)
  }
  box.append(el('p', { className: 'dim', style: 'margin:12px 2px 0', textContent: '橙色 = 改过。双击名字（或格子）回到默认值。' }))
  box.scrollTop = top
  if (typing) { const s = $('#adjFind'); s.focus(); s.setSelectionRange(s.value.length, s.value.length) }
}
function knobRow(i, val, set, def) {
  const row = el('div', { className: 'knob' + (i.kind === 'bool' ? ' bool' : '') }), lab = el('label', { textContent: i.label })
  if (def !== undefined) { lab.title = '双击恢复默认'; lab.ondblclick = () => { set(def); drawAdjust() } }
  if (i.kind === 'bool') { const c = el('input', { type: 'checkbox', checked: !!val, ariaLabel: i.label }); c.onchange = () => { set(c.checked); row.classList.toggle('set', def !== undefined && c.checked !== def) }; row.append(lab, c) }
  else if (i.kind === 'choice') { const s = el('select', { ariaLabel: i.label }, ...i.options.map(o => el('option', { value: o[0], textContent: o[1], selected: String(o[0]) === String(val) })))
    s.onchange = () => { set(typeof i.options[0][0] === 'number' ? +s.value : s.value); row.classList.toggle('set', def !== undefined && String(s.value) !== String(def)) }; row.append(lab, s) }
  else { const out = el('output', { textContent: fmt(val, i) }), r = el('input', { type: 'range', min: i.min, max: i.max, step: i.step, value: val, ariaLabel: i.label })
    r.oninput = () => { out.textContent = fmt(+r.value, i); row.classList.toggle('set', +r.value !== def); set(+r.value) }; row.append(lab, out, r) }
  return row
}
// one cell of a grid: a short slider with its number under it
function cell(i, val, set, def) {
  const out = el('output', { textContent: fmt(val, i) }), r = el('input', { type: 'range', min: i.min, max: i.max, step: i.step, value: val, ariaLabel: i.label, title: i.label + '（双击恢复默认）' }), c = el('div', { className: 'cell1' }, r, out)
  r.oninput = () => { out.textContent = fmt(+r.value, i); c.classList.toggle('set', +r.value !== def); set(+r.value) }
  c.ondblclick = () => { set(def); drawAdjust() }
  return c
}
// the point curves of a group in one editor, a tab per channel. Drag a point; click an empty place for a new one; double-click a point, or drag it
// out of the box, to take it out. x and y run 0...1, y upwards. The line is the monotone cubic LightCraft draws through the points.
const NS = 'http://www.w3.org/2000/svg', svgEl = (t, a = {}) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); return e }
function spline(P) {
  const n = P.length, d = [], m = []
  for (let i = 0; i < n - 1; i++) d.push((P[i + 1][1] - P[i][1]) / Math.max(P[i + 1][0] - P[i][0], 1e-6))
  for (let i = 0; i < n; i++) m.push(i === 0 ? d[0] : i === n - 1 ? d[n - 2] : d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2)
  for (let i = 0; i < n - 1; i++) { if (!d[i]) { m[i] = m[i + 1] = 0; continue } const a = m[i] / d[i], b = m[i + 1] / d[i], q = a * a + b * b; if (q > 9) { m[i] = 3 / Math.sqrt(q) * a * d[i]; m[i + 1] = 3 / Math.sqrt(q) * b * d[i] } }
  return x => { let i = 0; while (i < n - 2 && x > P[i + 1][0]) i++; const h = P[i + 1][0] - P[i][0], t = Math.min(Math.max((x - P[i][0]) / Math.max(h, 1e-6), 0), 1), t2 = t * t, t3 = t2 * t
    return Math.min(Math.max((2 * t3 - 3 * t2 + 1) * P[i][1] + (t3 - 2 * t2 + t) * h * m[i] + (3 * t2 - 2 * t3) * P[i + 1][1] + (t3 - t2) * h * m[i + 1], 0), 1) }
}
let channel = 0                               // the open tab of the curve editor
function curveEditor(rows) {                  // rows: [{ i, val, set, def }], one per channel
  const tabs = el('div', { className: 'seg' }, ...rows.map((r, n) => Object.assign(el('button', { textContent: r.i.ch || r.i.label, title: r.i.label }), { onclick: () => pick(n) })))
  const reset = el('button', { className: 'btn', textContent: '重置', title: '这个通道回到直线' }), svg = svgEl('svg', { viewBox: '0 0 100 100', role: 'img' })
  const box = el('div', { className: 'curve' }, el('div', { className: 'row' }, tabs, reset), svg, el('p', { className: 'dim', textContent: '点空白处加点，拖动；双击或拖出框外去掉。背后是这个通道的直方图。' }))
  let r, P, t
  const at = e => { const b = svg.getBoundingClientRect(); return [(e.clientX - b.left) / b.width, 1 - (e.clientY - b.top) / b.height] }, unit = v => Math.min(Math.max(v, 0), 1)
  const marks = () => { rows.forEach((x, n) => { tabs.children[n].classList.toggle('on', x === r); tabs.children[n].classList.toggle('set', !eq(x.val, x.def)) }); reset.disabled = eq(r.val, r.def) }
  const push = () => { clearTimeout(t); t = setTimeout(() => { r.val = P.some(p => p[0] !== p[1]) ? P.map(p => [+p[0].toFixed(3), +p[1].toFixed(3)]) : []; r.set(r.val); marks() }, 60) }      // each step is a new render
  function pick(n) { channel = n; r = rows[n]; P = (r.val && r.val.length ? r.val : [[0, 0], [1, 1]]).map(p => [...p]); svg.setAttribute('aria-label', r.i.label); draw(); marks() }
  function draw() {
    const f = spline(P); let d = ''; for (let x = 0; x <= 100; x++) d += `${x ? 'L' : 'M'}${x} ${(100 - f(x / 100) * 100).toFixed(2)}`
    svg.replaceChildren(Object.assign(svgEl('path', { class: 'hist', d: histPath(r.i.hist ?? 3) }), { }), ...[25, 50, 75].flatMap(k => [svgEl('path', { class: 'grid', d: `M${k} 0V100` }), svgEl('path', { class: 'grid', d: `M0 ${k}H100` })]),
      svgEl('path', { class: 'grid', d: 'M0 100L100 0' }), svgEl('path', { class: 'line', d, stroke: r.i.ink || 'currentColor' }), ...P.map((p, n) => svgEl('circle', { cx: p[0] * 100, cy: 100 - p[1] * 100, r: 2.6, 'data-n': n })))
    svg.firstChild.dataset.k = r.i.hist ?? 3
  }
  function grab(e, n) {
    const end = n === 0 || n === P.length - 1, lo = end ? 0 : P[n - 1][0] + .02, hi = end ? 1 : P[n + 1][0] - .02; let out = false
    drag(e, ev => { const [x, y] = at(ev); out = !end && (x < -.12 || x > 1.12 || y < -.12 || y > 1.12)
      P[n] = [n === 0 ? 0 : n === P.length - 1 ? 1 : Math.min(Math.max(x, lo), hi), unit(y)]; draw(); svg.querySelector(`[data-n="${n}"]`).classList.toggle('out', out); if (!out) push() },
      () => { if (out) { P.splice(n, 1); draw(); push() } })
  }
  svg.onpointerdown = e => {
    if (e.target.dataset.n) return grab(e, +e.target.dataset.n)
    const [x, y] = at(e), n = P.findIndex(p => p[0] > x); if (n < 1 || P.length >= 16 || x - P[n - 1][0] < .03 || P[n][0] - x < .03) return
    P.splice(n, 0, [x, unit(y)]); draw(); push(); grab(e, n)
  }
  svg.ondblclick = e => { const n = +e.target.dataset.n; if (n > 0 && n < P.length - 1) { P.splice(n, 1); draw(); push() } }
  reset.onclick = () => { clearTimeout(t); r.val = r.def; r.set(r.def); pick(channel) }
  pick(Math.min(channel, rows.length - 1)); return box
}
