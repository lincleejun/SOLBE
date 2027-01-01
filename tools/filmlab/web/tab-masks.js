// 蒙版: local adjustments. The kinds and the sliders come from the daemon's table (S.st.masks, lab/schema.py);
// a mask is a recipe in S.L.masks, the daemon finds subjects, people and skies and renders (lab/masks.py).
import { $, angleOf, api, byId, el, S, toast, V } from './core.js'
import { edit, setFilm } from './develop.js'
import { drag, drawStage } from './stage.js'
import { grips, moved, outline, toPhoto, toShown } from './maskgeo.js'

const COMMON = ['exposure', 'shadows', 'highlights', 'saturation', 'clarity', 'texture', 'sharpness']        // what the accepted work used; the rest sits under 更多
let show = null             // { id, n }: the mask painted red over the picture ("显示蒙版")
let mode = null             // { n, what: 'pick' | 'place' }: what the next click or drag on the picture does
const infos = new Map()     // what filmlab-matte found, by photo and recipe: a promise of /api/matte's answer
const more = new Set()      // masks whose 更多 is open, by index
let openN = 0               // the one mask whose sliders are unfolded: the list stays short

const kindOf = m => S.st.masks.kinds.find(k => k.kind === m.kind)
const fmt = (v, step) => step >= 1 ? String(Math.round(v)) : (v > 0 ? '+' : '') + v.toFixed(2)
const masks = () => S.L && S.L.masks || []
// the query of /img that paints the shown mask; only while this tab is open and for the photo it was asked on
export const showQ = () => show && S.tab === 'masks' && show.id === S.cur && masks()[show.n] ? '&show=' + show.n : ''
export function cancelMask() { if (!mode) return false; mode = null; aim(); drawMasks(); return true }
const aim = () => { $('#stage').classList.toggle('aim', !!mode); drawHandles() }

// a point of the picture on screen as a point of the uncropped, unstraightened photo, which is where recipes live
// (the other direction is turned() in lab/masks.py)
export function at(e) { const r = $('#frame').getBoundingClientRect(); return toPhoto([(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height], S.L && S.L.crop, angleOf(S.L), V.ar) }

// Handles: the unfolded gradient or ellipse is drawn on the picture and held by its points. A gradient has its two ends (the filled one is
// where the effect is full); an ellipse its centre and the ends of its two radii. Dragging one changes the recipe as it moves, and the picture follows.
const SVG = (t, a, ...kids) => { const e = document.createElementNS('http://www.w3.org/2000/svg', t); for (const k in a) e.setAttribute(k, a[k]); e.append(...kids); return e }
const held = () => { const m = masks()[openN]; return !mode && S.tab === 'masks' && S.view === 'dev' && !S.cropping && m && m.on !== false && (m.kind === 'linear' || m.kind === 'radial') ? m : null }
export function drawHandles() {
  const g = $('#maskHandles'), m = held(); g.replaceChildren(); g.toggleAttribute('hidden', !m); if (!m) return          // an SVG element has no .hidden
  const f = $('#frame').getBoundingClientRect(), px = p => { const q = toShown(p, S.L.crop, angleOf(S.L), V.ar); return [q[0] * f.width, q[1] * f.height] }
  const lines = SVG('g', { 'clip-path': 'url(#maskClip)' }); g.append(SVG('clipPath', { id: 'maskClip' }, SVG('rect', { width: f.width, height: f.height })), lines)      // the lines end at the picture's edge; a point may lie outside it
  const path = (pts, cls) => SVG('path', { d: pts.map((p, k) => (k ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join('') + (cls === 'ring' ? 'Z' : ''), class: cls }), P = grips(m, V.ar)
  if (m.kind === 'linear') { const a = px(P.start), b = px(P.end), d = [b[0] - a[0], b[1] - a[1]], n = Math.hypot(...d) || 1, far = Math.hypot(f.width, f.height), u = [-d[1] / n * far, d[0] / n * far]
    lines.append(path([[a[0] - u[0], a[1] - u[1]], [a[0] + u[0], a[1] + u[1]]], 'edge'), path([[b[0] - u[0], b[1] - u[1]], [b[0] + u[0], b[1] + u[1]]], 'edge dash'), path([a, b], 'axis'))
  } else lines.append(path(outline(m, V.ar).map(px), 'ring'), path([px(P.center), px(P.rx)], 'axis'), path([px(P.center), px(P.ry)], 'axis'))
  const say = { start: '效果最满的一端', end: '效果到这里为零', center: '拖动移动', rx: '拖动改宽度', ry: '拖动改高度' }
  for (const k in P) { const p = px(P[k]), c = SVG('circle', { cx: p[0], cy: p[1], r: 7, class: 'grip' + (k === 'end' ? ' hollow' : '') }, SVG('title', {}, say[k])); c.dataset.grip = k; g.append(c) }
}
function gripDown(e) {
  const k = e.target.dataset.grip, n = openN, m = held(); if (!m) return false
  const f = $('#frame').getBoundingClientRect(), p = toShown(grips(m, V.ar)[k], S.L.crop, angleOf(S.L), V.ar), off = [e.clientX - f.left - p[0] * f.width, e.clientY - f.top - p[1] * f.height]      // hold the point where it was grabbed
  $('#stage').classList.add('grab')
  drag(e, ev => { const q = at({ clientX: ev.clientX - off[0], clientY: ev.clientY - off[1] }); edit(() => Object.assign(masks()[n], moved(masks()[n], k, q, V.ar))); drawHandles() },
    () => { $('#stage').classList.remove('grab'); drawMasks() })
  return true
}
const r4 = p => p.map(v => +Math.min(Math.max(v, 0), 1).toFixed(4))

// the stage hands every pointerdown here first; true = it was a pick or a placement
export function maskDown(e) {
  if (e.target.dataset && e.target.dataset.grip) return gripDown(e)
  if (!mode || S.tab !== 'masks' || !masks()[mode.n] || e.target.closest('#knob')) return false
  const n = mode.n, m = masks()[n], p0 = at(e), g = $('#maskGuide'), f = $('#frame').getBoundingClientRect(), x0 = e.clientX - f.left, y0 = e.clientY - f.top
  if (mode.what === 'pick') { e.preventDefault(); mode = null; aim(); edit(() => { const k = masks()[n]; k.pick = r4(p0); delete k.all }); show = { id: S.cur, n }; drawStage(); drawMasks(); return true }
  g.hidden = false; g.className = m.kind
  drag(e, ev => {                                   // only a guide while dragging: a line for a gradient, an ellipse for a radial; the mask is set once, on release
    const dx = ev.clientX - f.left - x0, dy = ev.clientY - f.top - y0
    if (m.kind === 'linear') Object.assign(g.style, { left: x0 + 'px', top: y0 + 'px', width: Math.hypot(dx, dy) + 'px', height: '0', transform: `rotate(${Math.atan2(dy, dx)}rad)` })
    else Object.assign(g.style, { left: x0 - Math.abs(dx) + 'px', top: y0 - Math.abs(dy) + 'px', width: 2 * Math.abs(dx) + 'px', height: 2 * Math.abs(dy) + 'px', transform: 'none' })
  }, ev => {
    g.hidden = true; const p1 = at(ev), ar = V.ar, dx = Math.abs(p1[0] - p0[0]) * Math.min(ar, 1), dy = Math.abs(p1[1] - p0[1]) / Math.max(ar, 1)        // a radial's radii are fractions of the long edge
    if (Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < 6) return toast('拖得太短了，再拖一次')
    mode = null; aim()
    edit(() => { const k = masks()[n]; if (k.kind === 'linear') { k.start = r4(p0); k.end = r4(p1) } else { k.center = r4(p0); k.rx = +Math.max(dx, .01).toFixed(4); k.ry = +Math.max(dy, .01).toFixed(4) } })
    show = { id: S.cur, n }; drawStage(); drawMasks()
  })
  return true
}

function info(m) {
  const a = byId(S.cur), q = `id=${a.id}&kind=${m.kind}` + (m.pick ? '&pick=' + m.pick.join(',') : m.all ? '&all=1' : '') + (m.choke != null ? '&choke=' + m.choke : '') + (m.twigs ? '&twigs=1' : ''), k = a.key + '|' + q
  if (!infos.has(k)) { const p = api('/api/matte?' + q).then(i => { p.got = i; return i }, e => { p.got = { found: false, warnings: [e.message], instances: [] }; return p.got }); infos.set(k, p) }
  return infos.get(k)
}
function add(kind) {
  if (S.L && S.L.v !== 2) return toast('旧版效果没有蒙版：先到“调整”里换到新引擎')
  const fresh = { subject: { adjust: { exposure: .25 } }, person: { adjust: { exposure: .25 } }, background: { adjust: { exposure: -.12 } }, sky: { adjust: { exposure: -.12 } },
    linear: { start: [.5, 0], end: [.5, .4], adjust: { exposure: -.3 } }, radial: { center: [.5, .5], rx: .4, ry: .3, feather: 60, adjust: { exposure: -.3 } }, luminance: { lo: .7, hi: 1, feather: 10, adjust: { highlights: -30 } } }[kind]
  const go = () => { edit(() => { S.L.masks = [...masks(), { kind, invert: false, feather: 0, ...structuredClone(fresh) }] }); const n = openN = masks().length - 1
    mode = kind === 'linear' || kind === 'radial' ? { n, what: 'place' } : null; if (kind === 'sky') show = { id: S.cur, n }; aim(); drawStage(); drawMasks() }
  if (S.L) return go()
  setFilm(null); go()                         // no effect yet: develop without a film, then the mask
}
const change = (n, fn, redraw = true) => { edit(() => fn(masks()[n])); if (redraw) drawMasks() }
function slider(label, val, min, max, step, set, title) {
  const out = el('output', { textContent: fmt(val, step) }), r = el('input', { type: 'range', min, max, step, value: val, ariaLabel: label }), lab = el('label', { textContent: label, title: title || '双击归零' })
  const row = el('div', { className: 'knob' + (val ? ' set' : '') }, lab, out, r)
  r.oninput = () => { out.textContent = fmt(+r.value, step); row.classList.toggle('set', +r.value !== 0); set(+r.value) }
  r.onchange = () => drawMasks()              // the header and the notes follow once the drag is over
  lab.ondblclick = () => { set(0); drawMasks() }
  return row
}
// the owner's cut-out rule, next to the exposure slider: how far the subject now stands from the background
function gap() { let d = 0; for (const m of masks()) if (m.on !== false && !m.invert) d += (m.kind === 'subject' || m.kind === 'person' ? 1 : m.kind === 'background' ? -1 : 0) * (m.adjust.exposure || 0); return d }

export function drawMasks() {
  const box = $('#masks'), top = box.scrollTop, M = S.st.masks; box.replaceChildren(); drawHandles()
  if (S.st.lightcraft) return box.append(el('p', { className: 'dim warn', textContent: S.st.lightcraft }))
  const bar = el('div', { className: 'maskbar' }, ...M.kinds.filter(k => k.kind !== 'object').map(k => { const b = el('button', { className: 'btn', textContent: k.label, title: '加一个' + k.label + '蒙版' }); b.onclick = () => add(k.kind); return b }))
  box.append(bar)
  if (mode) { const stop = el('button', { className: 'btn', textContent: '取消' }); stop.onclick = cancelMask
    box.append(el('p', { className: 'maskhint' }, mode.what === 'pick' ? '在画面上点一下要选的主体。' : masks()[mode.n].kind === 'linear' ? '在画面上拖一下：从要改的一边拖到不受影响的一边。' : '在画面上拖一下：从中心往外拖出椭圆。', stop)) }
  if (!masks().length) return box.append(el('p', { className: 'dim', textContent: '蒙版只改画面的一部分：把主体提亮一点，把背景压暗、降一点饱和，把天空收一收。点上面的按钮加一个；主体、人物、天空是自动识别的，第一次要等不到一秒。' }))
  masks().forEach((m, n) => {
    const k = kindOf(m), on = m.on !== false, shown = !!showQ() && show.n === n, set = M.adjust.filter(i => i.key in m.adjust).map(i => [i.key, m.adjust[i.key]])
    const eye = el('input', { type: 'checkbox', checked: on, title: on ? '关掉这个蒙版（数值留着）' : '打开这个蒙版', ariaLabel: '启用' }); eye.onchange = () => change(n, x => { if (eye.checked) delete x.on; else x.on = false })
    eye.onclick = e => e.stopPropagation()
    const head = el('summary', {}, eye, el('b', { textContent: (m.name || k.label) + (m.invert ? '（反相）' : '') }),
      el('span', { className: 'dim', textContent: set.map(([a, v]) => M.adjust.find(i => i.key === a).label.replace(/（.*/, '') + ' ' + fmt(v, M.adjust.find(i => i.key === a).step)).join(' · ') || '还没有调整' }))
    const d = el('details', { className: 'mask' + (on ? '' : ' off'), open: n === openN }, head); d.ontoggle = () => { if (d.open && openN !== n) { openN = n; drawMasks() } else if (!d.open && openN === n) { openN = -1; drawHandles() } }
    const btn = (text, title, fn, cls) => { const b = el('button', { className: 'btn' + (cls ? ' on' : ''), textContent: text, title }); b.onclick = fn; return b }
    const tools = el('div', { className: 'masktools' },
      btn('显示蒙版', '把这个蒙版盖住的地方涂成红色，看清它的范围和边缘', () => { show = shown ? null : { id: S.cur, n }; drawStage(); drawMasks() }, shown),
      btn('反相', '作用在蒙版以外的地方', () => change(n, x => { x.invert = !x.invert }), m.invert),
      k.tool && m.kind !== 'sky' ? btn('点选', '在画面上点要选的那一个', () => { mode = mode && mode.n === n ? null : { n, what: 'pick' }; aim(); drawMasks() }, mode && mode.n === n) : null,
      k.tool && m.kind !== 'sky' ? btn('去枝条', '把横在主体前面的树枝从蒙版里去掉：要两头都伸出主体、粗细均匀的才认得出；太虚的认不出', () => change(n, x => { if (x.twigs) delete x.twigs; else x.twigs = true }), m.twigs) : null,
      m.kind === 'linear' || m.kind === 'radial' ? btn('重新放置', '在画面上重新拖一次；展开着的渐变和径向也可以直接拖画面上的圆点来改', () => { mode = mode && mode.n === n ? null : { n, what: 'place' }; aim(); drawMasks() }, mode && mode.n === n) : null,
      btn('删除', '删除这个蒙版', () => { edit(() => { S.L.masks.splice(n, 1); if (!S.L.masks.length) delete S.L.masks }); show = mode = null; openN = Math.min(n, masks().length - 1); aim(); drawStage(); drawMasks() }))
    d.append(tools)
    if (k.tool) {                                 // found by filmlab-matte: say that it is being made, then what was found
      const note = el('div', { className: 'masknote' }), p = info(m); d.append(note)
      const say = i => {
        const line = (text, cls) => note.append(el('p', { className: cls || 'dim', textContent: text }))
        note.replaceChildren()
        if (!i.found) line('这张照片里' + (i.warnings[0] || '没有找到') + '。这个蒙版现在不起作用。', 'warn')
        else if (m.kind === 'sky') {
          line(`天空占画面 ${(i.coverage * 100).toFixed(0)}%，识别的把握 ${(i.confidence * 100).toFixed(0)}%。天空是按“顶上平滑的一片”猜的，多云、有雾时会错，用之前看一眼“显示蒙版”。`, i.sure ? 'dim' : 'warn')
          if (!i.sure && !m.confirmed) { const ok = el('button', { className: 'btn', textContent: '范围是对的，启用' }); ok.onclick = () => change(n, x => { x.confirmed = true }); note.append(el('p', { className: 'warn' }, '把握不够，还没有启用。 ', ok)) }
        } else line(`${m.kind === 'background' ? '主体' : k.label}占画面 ${(i.coverage * 100).toFixed(1)}%。` + (m.twigs ? (i.twigs ? `去掉了横在前面的枝条，占蒙版的 ${(i.twigs * 100).toFixed(0)}%；打开“显示蒙版”看一下。` : '没有找到横在前面的枝条：要两头都伸出主体、粗细均匀的才认得出。') : m.kind === 'person' ? '' : '主体前面的枝叶可能被一起选中，放大看一下边缘；横过去的树枝可以用“去枝条”去掉。'))
        for (const w of i.found ? i.warnings : i.warnings.slice(1)) line(w, 'warn')
        if (i.found && m.algo && i.algorithm && m.algo !== i.algorithm) line('识别方法更新过，轮廓可能和上次不完全一样。', 'warn')
        if (m.kind !== 'sky' && i.instances.length > 1) note.append(el('div', { className: 'maskbar' }, ...i.instances.map(x => btn('第 ' + x.index + ' 个', `占画面 ${(x.area * 100).toFixed(1)}%`, () => change(n, y => { y.pick = x.point; delete y.all }), !m.all && i.chosen.length === 1 && i.chosen[0] === x.index)),
          btn('全部', '所有识别到的主体', () => change(n, y => { y.all = true; delete y.pick }), !!m.all)))
      }
      if (p.got) say(p.got); else { note.append(el('p', { className: 'warn', textContent: '正在生成蒙版…' })); const id = S.cur; p.then(() => { if (id === S.cur && S.tab === 'masks') drawMasks() }) }
    }
    const row = i => slider(i.label, m.adjust[i.key] || 0, i.min, i.max, i.step, v => change(n, x => { if (v) x.adjust[i.key] = v; else delete x.adjust[i.key] }, false))
    const rest = el('details', { open: more.has(n) }, el('summary', { textContent: '更多' })); rest.ontoggle = () => rest.open ? more.add(n) : more.delete(n)
    for (const i of M.adjust) {
      const common = COMMON.includes(i.key) || i.key in m.adjust; (common ? d : rest).append(row(i))
      if (i.key === 'exposure' && ['subject', 'person', 'background'].includes(m.kind)) { const g = gap(), far = Math.abs(g) > M.cutout_stops
        d.append(el('p', { className: 'masknote ' + (far ? 'warn' : 'dim'), textContent: (far ? `现在主体和背景差了 ${Math.abs(g).toFixed(2)} 档，超过 ${M.cutout_stops} 档容易像贴上去的。` : '') + M.exposure_note + (m.kind === 'person' && m.adjust.exposure >= .5 && !(m.adjust.whites < 0) && !(m.adjust.highlights < 0) ? '浅色皮肤提到这么多会发白：把这个蒙版的“白色”往左拉（在“更多”里），检查会提醒。' : '') + (S.L.film ? (m.kind === 'luminance' || k.tool && m.feather ? '有胶片时，这个蒙版的曝光是在成片上加光、减光（亮度范围、动过边缘的蒙版都是），提得多颗粒会跟着变粗。' : '有胶片时曝光加在胶片之前，像拍的时候那里多给了光：颗粒不会变粗。') : '') })) }
    }
    if (rest.children.length > 1) d.append(rest)
    if (m.kind === 'luminance') d.append(slider('亮度下限', m.lo * 100, 0, 100, 1, v => change(n, x => { x.lo = Math.min(v / 100, x.hi) }, false), '0 是最暗'), slider('亮度上限', m.hi * 100, 0, 100, 1, v => change(n, x => { x.hi = Math.max(v / 100, x.lo) }, false), '100 是最亮'))
    d.append(slider(k.tool ? '边缘（+ 柔，− 硬）' : '羽化', m.feather, k.tool ? -100 : 0, 100, 1, v => change(n, x => { x.feather = v }, false)))
    box.append(d)
  })
  box.append(el('p', { className: 'dim', style: 'margin:12px 2px 0', textContent: '复制效果、存预设时，会带上不靠位置的蒙版（没有点选的主体、人物、背景，天空，亮度范围）；点选过的主体、手拖的渐变和径向只属于这一张。天空到了别的照片上要重新过把握这一关。' }))
  box.scrollTop = top
}
