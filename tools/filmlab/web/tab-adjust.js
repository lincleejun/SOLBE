// 调整: every control, built from the schema the daemon sends (lab/schema.py). Nothing here names a parameter:
// a slider, a switch, a choice, the point curves of a group in one editor (kind 'curve') or a cell of a grid (items with row and col).
import { $, $$, el, film, S, shows } from './core.js'
import { edit, setFilm, upgrade } from './develop.js'
import { drag, histPath } from './stage.js'

let find = '', only = false, shownFor = null   // the search box, "只看改过的", and the photo the groups were last opened for
const view = {}                              // group -> the column a grid shows ('' = all of them)
const fmt = (v, i) => typeof v !== 'number' ? v : i.step >= 1 ? String(Math.round(v)) : String(+v.toFixed(i.step < .01 ? 3 : 2))
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b)
// one value into the look being edited (call it inside edit()): a value at its default is not stored
const apply = (i, v) => { if (i.path === 'ev' || i.path === 'mm') S.L[i.path] = v; else if (eq(v, S.defs[i.path])) delete S.L.p[i.path]; else S.L.p[i.path] = v }
export function drawAdjust() {
  const box = $('#adjust'), open = new Set($$('#adjust details').filter(d => d.open).map(d => d.dataset.g)), fresh = shownFor !== S.cur || !$$('#adjust details').length, top = fresh ? 0 : box.scrollTop
  const typing = document.activeElement && document.activeElement.id === 'adjFind'
  box.replaceChildren()
  if (S.st.lightcraft) box.append(el('p', { className: 'dim warn', textContent: S.st.lightcraft }))
  if (!S.L) {
    const go = el('button', { className: 'btn', textContent: '不过胶片，直接调整', disabled: !!S.st.lightcraft }); go.onclick = () => setFilm(null)
    return box.append(el('p', { className: 'dim', textContent: '这张还没有效果，现在看到的是默认显影。可以直接在它上面调整，也可以先到“风格”里选一个起点或一种胶片。' }), go)
  }
  shownFor = S.cur
  const f = S.L.film && film(S.L.film), q = find.trim().toLowerCase()
  const search = el('input', { type: 'search', id: 'adjFind', placeholder: '找一个调整，例如 阴影、蓝', value: find, ariaLabel: '搜索调整项' }); search.oninput = () => { find = search.value; drawAdjust() }
  const changed = el('input', { type: 'checkbox', checked: only, id: 'adjOnly' }); changed.onchange = () => { only = changed.checked; drawAdjust() }
  box.append(el('div', { className: 'adjbar' }, search, el('label', {}, changed, ' 只看改过的')))
  const head = el('details', { open: true }); head.dataset.g = '流程'
  head.append(el('summary', { textContent: '流程' }))
  const pick = el('select', { ariaLabel: '胶片' }, el('option', { value: '', textContent: '无（只显影）', selected: !f, disabled: !!S.st.lightcraft }),
    ...['富士模拟', '负片', '电影卷', '反转片'].filter(g => S.st.films.some(x => x.group === g)).map(g => el('optgroup', { label: g }, ...S.st.films.filter(x => x.group === g).map(x => el('option', { value: x.id, textContent: x.name, selected: x.id === S.L.film })))))
  pick.onchange = () => setFilm(pick.value || null)
  head.append(el('div', { className: 'knob' }, el('label', { textContent: '胶片' }), pick))
  if (f && !f.positive && !f.sim) head.append(knobRow({ label: '不印相，直接扫描底片', kind: 'bool' }, S.L.scan, v => edit(() => { S.L.scan = v; if (v) { S.L.scanner = S.L.scanner || 'drum'; delete S.L.print } else { S.L.print = f.paper; delete S.L.scanner } }, true)))
  if (f && f.sim) head.append(el('p', { className: 'dim', textContent: '富士官方的 Film Simulation LUT：没有相纸、扫描仪和颗粒，只有曝光。' }))
  else if (f && S.L.scan) head.append(knobRow({ label: '扫描仪', kind: 'choice', options: Object.entries(S.st.scanners) }, S.L.scanner, v => edit(() => S.L.scanner = v, true)))
  else if (f) head.append(knobRow({ label: '相纸', kind: 'choice', options: S.st.papers.map(p => [p.id, p.name]) }, S.L.print, v => edit(() => S.L.print = v, true)))
  if (S.L.v !== 2) { const up = el('button', { className: 'btn', textContent: '换到新引擎', disabled: !!S.st.lightcraft }); up.onclick = upgrade
    head.append(el('p', { className: 'dim', textContent: '这是旧版效果，只有胶片和“成片微调”。换到新引擎后有曲线、HSL、颜色分级这些工具；胶片和它的参数保留，“成片微调”里的数值会去掉。' }), up) }
  box.append(head)
  const groups = S.st.schema.map(g => ({ g, rows: g.items.map(i => {
    const val = i.path === 'ev' || i.path === 'mm' ? S.L[i.path] : (i.path in S.L.p ? S.L.p[i.path] : S.defs[i.path]), def = S.defs[i.path]
    return { i, val, def, changed: !eq(val, def), set: v => edit(() => apply(i, v)), keep: shows(i, S.L) && val != null && (!q || (i.label + ' ' + g.group).toLowerCase().includes(q)) && (!only || !eq(val, def)) }
  }).filter(r => r.keep) })).filter(x => x.rows.length), used = groups.some(x => x.rows.some(r => r.changed))
  const start = Math.max(0, groups.findIndex(x => x.rows.some(r => r.i.when === 'v2')))          // nothing in use yet: the first group of develop tools
  for (const [n, { g, rows }] of groups.entries()) {
    // a photo opened: the groups in use are open, the rest closed (the first develop group when nothing is in use); afterwards as the photographer left them
    const d = el('details', { open: q || only ? true : fresh ? (used ? rows.some(r => r.changed) : n === start) : open.has(g.group) }); d.dataset.g = g.group
    d.append(el('summary', { textContent: g.group + (rows.some(r => r.changed) ? ' •' : '') }))
    const curves = rows.filter(r => r.i.kind === 'curve'), cells = rows.filter(r => r.i.row), zones = cells.filter(r => r.i.wheel)
    if (curves.length) d.append(curveEditor(curves))
    if (zones.length) d.append(wheels(zones))
    if (cells.length > zones.length) d.append(grid(cells.filter(r => !r.i.wheel), g.group, q || only))
    for (const r of rows) if (r.i.kind !== 'curve' && !r.i.row) d.append(knobRow(r.i, r.val, r.set, r.def))
    box.append(d)
  }
  box.append(el('p', { className: 'dim', style: 'margin:12px 2px 0', textContent: '橙色 = 改过。双击名字或滑块回到默认值；数字可以直接输入；点一下滑块后用方向键微调（按住 Shift 一次十格），按住 Shift 拖动更细。' }))
  box.scrollTop = top
  if (typing) { const s = $('#adjFind'); s.focus(); s.setSelectionRange(s.value.length, s.value.length) }
}
// a slider and its number field, kept in step. mark(changed) is called with every move. Arrow keys nudge the focused slider one step (ten with
// shift); a shift-drag moves a fifth as fast; a double-click goes back to the default; the field takes any value inside the range.
function slider(i, val, set, def, mark) {
  const r = el('input', { type: 'range', min: i.min, max: i.max, step: i.step, value: val, ariaLabel: i.label, title: '双击恢复默认' }), n = el('input', { type: 'number', className: 'num', min: i.min, max: i.max, step: i.step, value: fmt(val, i), ariaLabel: i.label + '：数值' })
  const put = (v, from) => { v = +Math.min(Math.max(v, i.min), i.max).toFixed(4); if (from !== r) r.value = v; if (from !== n) n.value = fmt(v, i); mark(v !== def); set(v) }
  r.oninput = () => put(+r.value, r)
  n.onchange = () => { const v = parseFloat(n.value); if (isNaN(v)) n.value = fmt(+r.value, i); else put(v) }
  n.onkeydown = e => { if (e.key === 'Enter') n.blur() }
  r.onkeydown = e => { if (e.shiftKey && e.key.startsWith('Arrow')) { e.preventDefault(); put(+r.value + (/Right|Up/.test(e.key) ? 10 : -10) * i.step) } }
  r.onmousedown = e => { if (e.shiftKey) e.preventDefault() }                     // the browser's own drag would jump to the pointer
  r.onpointerdown = e => { if (!e.shiftKey) return; const v0 = +r.value, x0 = e.clientX, w = r.getBoundingClientRect().width; r.focus()
    drag(e, ev => put(Math.round((v0 + (ev.clientX - x0) / w * (i.max - i.min) / 5) / i.step) * i.step)) }
  r.ondblclick = () => put(def)
  if (i.deg != null) { r.className = 'tint'; r.style.setProperty('--track', `linear-gradient(90deg, ${i.axis === 'hue' ? `hsl(${i.deg - 30} 80% 55%), hsl(${i.deg} 80% 55%), hsl(${i.deg + 30} 80% 55%)` : i.axis === 'sat' ? `hsl(${i.deg} 0% 50%), hsl(${i.deg} 90% 55%)` : `hsl(${i.deg} 70% 18%), hsl(${i.deg} 75% 78%)`})`) }
  return { r, n, put }
}
function knobRow(i, val, set, def, name) {
  const row = el('div', { className: 'knob' + (i.kind === 'bool' ? ' bool' : '') + (val !== def && def !== undefined && !eq(val, def) ? ' set' : '') }), lab = el('label', {}, i.deg != null ? chip(i) : null, name || i.label)
  if (i.kind === 'bool') { const c = el('input', { type: 'checkbox', checked: !!val, ariaLabel: i.label }); c.onchange = () => { set(c.checked); row.classList.toggle('set', def !== undefined && c.checked !== def) }; row.append(lab, c) }
  else if (i.kind === 'choice') { const s = el('select', { ariaLabel: i.label }, ...i.options.map(o => el('option', { value: o[0], textContent: o[1], selected: String(o[0]) === String(val) })))
    s.onchange = () => { set(typeof i.options[0][0] === 'number' ? +s.value : s.value); row.classList.toggle('set', def !== undefined && String(s.value) !== String(def)) }; row.append(lab, s) }
  else { const s = slider(i, val, set, def, on => row.classList.toggle('set', on)); row.append(lab, s.n, s.r); if (def !== undefined) { lab.title = '双击恢复默认'; lab.ondblclick = () => s.put(def) } }
  if (def !== undefined && i.kind) { lab.title = '双击恢复默认'; lab.ondblclick = () => { set(def); drawAdjust() } }
  return row
}
const chip = i => Object.assign(el('i', { className: 'chip' }), { style: `background:hsl(${i.deg} 80% 55%)` })
// items with row and col: one line per row name, and a switch between all the columns at once (short sliders) and one column (full ones)
function grid(cells, key, filtered) {
  const cols = [...new Set(cells.map(r => r.i.col))], names = [...new Set(cells.map(r => r.i.row))], box = el('div'), col = cols.includes(view[key]) ? view[key] : ''
  if (cols.length > 1 && !filtered) box.append(el('div', { className: 'seg cols' }, ...['', ...cols].map(c => Object.assign(el('button', { textContent: c || '全部', className: c === col ? 'on' : '' }), { onclick: () => { view[key] = c; drawAdjust() } }))))
  if (filtered) { for (const r of cells) box.append(knobRow(r.i, r.val, r.set, r.def)); return box }          // what a search or 只看改过的 left: every one of them, by its full name
  if (col || cols.length === 1) { for (const r of cells.filter(r => !col || r.i.col === col)) box.append(knobRow(r.i, r.val, r.set, r.def, r.i.row)); return box }
  const t = el('div', { className: 'cells' }); t.style.gridTemplateColumns = `auto repeat(${cols.length}, 1fr)`
  t.append(el('span'), ...cols.map(c => el('span', { className: 'dim', textContent: c })))
  for (const name of names) { const line = cols.map(c => cells.find(r => r.i.row === name && r.i.col === c))
    t.append(el('span', {}, line.find(r => r && r.i.deg != null) ? chip(line.find(r => r && r.i.deg != null).i) : null, name), ...line.map(r => { if (!r) return el('span')
      const c = el('div', { className: 'cell1' + (r.changed ? ' set' : '') }), s = slider(r.i, r.val, r.set, r.def, on => c.classList.toggle('set', on)); c.append(s.r, s.n); return c })) }
  box.append(t); return box
}
// colour grading: per zone a wheel (angle = hue, distance from the centre = saturation; red is at the right and hue runs anticlockwise), the two numbers, and the other
// values of the zone as short sliders. Dragging sets hue and saturation in one edit; shift keeps the hue; a double-click on the wheel clears the zone's colour.
function wheels(cells) {
  const box = el('div', { className: 'wheels' })
  for (const name of new Set(cells.map(r => r.i.row))) {
    const mine = cells.filter(r => r.i.row === name), h = mine.find(r => r.i.axis === 'hue'), s = mine.find(r => r.i.axis === 'sat'), zone = el('div', { className: 'zone' }), title = el('b', { textContent: name })
    if (!h || !s) { for (const r of mine) box.append(knobRow(r.i, r.val, r.set, r.def)); continue }              // a search left only part of the zone
    const dot = el('i'), w = el('div', { className: 'wheel', title: '拖动：方向是色相，离中心多远是饱和度。按住 Shift 只改饱和度。双击清掉这个区的颜色。', role: 'img', ariaLabel: name + ' 色轮' }, dot)
    const hn = el('input', { type: 'number', className: 'num', min: h.i.min, max: h.i.max, step: 1, ariaLabel: h.i.label, title: h.i.label }), sn = el('input', { type: 'number', className: 'num', min: s.i.min, max: s.i.max, step: 1, ariaLabel: s.i.label, title: s.i.label })
    const show = () => { const a = h.val * Math.PI / 180, r = s.val / s.i.max * 50; dot.style.left = 50 + r * Math.cos(a) + '%'; dot.style.top = 50 - r * Math.sin(a) + '%'; dot.style.background = `hsl(${h.val} 85% 55%)`
      hn.value = fmt(h.val, h.i); sn.value = fmt(s.val, s.i); mine.forEach(r => r.changed = !eq(r.val, r.def)); zone.classList.toggle('set', mine.some(r => r.changed)) }
    const put = (hv, sv) => { h.val = Math.round(Math.min(Math.max(hv, h.i.min), h.i.max)); s.val = Math.round(Math.min(Math.max(sv, s.i.min), s.i.max)); edit(() => { apply(h.i, h.val); apply(s.i, s.val) }); show() }
    const at = e => { const b = w.getBoundingClientRect(), x = (e.clientX - b.left) / b.width * 2 - 1, y = 1 - (e.clientY - b.top) / b.height * 2
      put(e.shiftKey ? h.val : (Math.atan2(y, x) * 180 / Math.PI + 360) % 360, Math.min(Math.hypot(x, y), 1) * s.i.max) }
    w.onpointerdown = e => { at(e); drag(e, at) }; w.ondblclick = () => put(h.def, s.def)
    hn.onchange = () => put(parseFloat(hn.value) || 0, s.val); sn.onchange = () => put(h.val, parseFloat(sn.value) || 0)
    hn.onkeydown = sn.onkeydown = e => { if (e.key === 'Enter') e.target.blur() }
    zone.append(title, w, el('div', { className: 'hs' }, el('label', {}, 'H ', hn), el('label', {}, 'S ', sn)))
    for (const r of mine) if (r !== h && r !== s) { const x = slider(r.i, r.val, v => { r.val = v; r.set(v) }, r.def, show); zone.append(el('div', { className: 'cell1' }, el('span', { className: 'dim', textContent: r.i.col }), x.r, x.n)) }
    show(); box.append(zone)
  }
  return box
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
