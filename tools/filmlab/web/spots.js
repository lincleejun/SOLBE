// 去脏点: sensor dust and insects in a clear sky. The look keeps what was removed as S.L.spots = [[x, y, r], ...] (lab/spots.py):
// x, y fractions of the uncropped, unstraightened photo, r of its long edge. The daemon finds candidates; LightCraft removes.
import { $, angleOf, api, el, S, toast, V } from './core.js'
import { edit, flush, setFilm } from './develop.js'
import { drag, drawStage } from './stage.js'
import { at } from './tab-masks.js'

const R0 = .003                     // the radius of a spot added by a click
let cand = null                     // what 找脏点 found: { id, spots, off: Set of unticked indexes, sheet, tile, cols, say }
let hide = false, sel = -1, framing = false, busy = false, addT = null
const spots = () => S.L && S.L.spots || []
const active = () => S.view === 'dev' && S.tab === 'spots' && !S.cropping
const mine = () => cand && cand.id === S.cur ? cand : null

// a point of the photo as a fraction of the picture on screen, and how much straightening enlarged it (the other way is at() in tab-masks.js)
function where(x, y) {
  const a = angleOf(S.L), c = S.L && S.L.crop || [0, 0, 1, 1], ar = V.ar; let X = x, Y = y, z = 1
  if (a) { const t = -a * Math.PI / 180, px = (x - .5) * ar, py = y - .5; z = Math.cos(Math.abs(t)) + Math.sin(Math.abs(t)) * Math.max(ar, 1 / ar)
    X = (px * Math.cos(t) - py * Math.sin(t)) * z / ar + .5; Y = (px * Math.sin(t) + py * Math.cos(t)) * z + .5 }
  return [(X - c[0]) / c[2], (Y - c[1]) / c[3], z / c[2] * Math.max(1, 1 / ar)]
}
// distance between two points of the photo, as a share of its long edge
const far = (p, q) => Math.hypot((p[0] - q[0]) * Math.min(V.ar, 1), (p[1] - q[1]) / Math.max(V.ar, 1))

// the circles on the picture: what is removed (solid) and the candidates (dashed, numbered); only on this tab
export function drawSpotLayer() {
  const box = $('#spotLayer'); box.replaceChildren(); box.hidden = !active() || hide; $('#stage').classList.toggle('aim', active() && framing)
  if (box.hidden) return
  const ring = (s, cls, n, label) => { const [x, y, k] = where(s[0], s[1]), d = el('i', { className: cls }); d.dataset.n = n
    Object.assign(d.style, { left: x * 100 + '%', top: y * 100 + '%', width: Math.max(2 * s[2] * k * 100, .6) + '%' }); if (label) d.append(el('b', { textContent: label })); box.append(d) }
  spots().forEach((s, n) => ring(s, 'spot' + (n === sel ? ' on' : ''), n))
  const c = mine(); if (c) c.spots.forEach((s, n) => ring([s.x, s.y, s.r], 'cand' + (c.off.has(n) ? ' off' : ''), n, n + 1))
}

// the stage hands every pointerdown here first; true = it was for a spot
export function spotDown(e) {
  if (!active() || e.button || e.target.closest('#knob')) return false
  const p0 = at(e), hit = e.target.closest('#spotLayer i')
  if (framing) {                                 // drag a box: look for spots only there
    const g = $('#maskGuide'), f = $('#frame').getBoundingClientRect(), x0 = e.clientX - f.left, y0 = e.clientY - f.top; g.hidden = false; g.className = ''
    drag(e, ev => Object.assign(g.style, { left: Math.min(x0, ev.clientX - f.left) + 'px', top: Math.min(y0, ev.clientY - f.top) + 'px', width: Math.abs(ev.clientX - f.left - x0) + 'px', height: Math.abs(ev.clientY - f.top - y0) + 'px', transform: 'none' }),
      ev => { g.hidden = true; framing = false; const p1 = at(ev); if (far(p0, p1) < .01) { drawSpotLayer(); drawSpots(); return toast('框得太小了，再拖一次') }
        find([Math.min(p0[0], p1[0]), Math.min(p0[1], p1[1]), Math.max(p0[0], p1[0]), Math.max(p0[1], p1[1])].map(v => Math.min(Math.max(v, 0), 1).toFixed(4))) })
    return true
  }
  if (hit && hit.classList.contains('cand')) { e.preventDefault(); const c = mine(), n = +hit.dataset.n; c.off.has(n) ? c.off.delete(n) : c.off.add(n); drawSpotLayer(); drawSpots(); return true }
  if (hit) {                                     // a removed spot: drag to resize, click to select (Delete takes it out)
    const n = +hit.dataset.n, c = spots()[n].slice(0, 2); let moved = false; sel = n
    drag(e, ev => { if (Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < 4) return; moved = true; hit.style.width = Math.max(2 * far(c, at(ev)) * where(c[0], c[1])[2] * 100, .6) + '%' },
      ev => { if (moved) edit(() => { S.L.spots[n][2] = +Math.min(Math.max(far(c, at(ev)), .0004), .05).toFixed(5) }); else drawSpotLayer(); drawSpots() })
    return true
  }
  // empty picture: a drag pans as always; a single click adds a spot (a double click is the zoom toggle, so wait a moment for it)
  if (addT) { clearTimeout(addT); addT = null; return false }
  const id = S.cur; addEventListener('pointerup', ev => { if (Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) > 4 || p0.some(v => v < 0 || v > 1)) return
    addT = setTimeout(() => { addT = null; if (id === S.cur && active()) add([[+p0[0].toFixed(5), +p0[1].toFixed(5), R0]]) }, 260) }, { once: true })
  return false
}
function add(list) {
  if (S.L && S.L.v !== 2) return toast('旧版效果不能去脏点：先到“调整”里换到新引擎')
  if (!S.L) setFilm(null)
  edit(() => { S.L.spots = [...spots(), ...list] }); sel = spots().length - 1; drawSpots()
}
function drop(n) { edit(() => { S.L.spots.splice(n, 1); if (!S.L.spots.length) delete S.L.spots }); sel = -1; drawSpots() }
// H hides the circles to judge the result; Delete takes the selected spot out
export function spotKey(e) {
  if (!active()) return false
  if (e.key.toLowerCase() === 'h') { hide = !hide; drawSpotLayer(); drawSpots(); return true }
  if ((e.key === 'Delete' || e.key === 'Backspace') && spots()[sel]) { drop(sel); return true }
  if (e.key === 'Escape' && framing) { framing = false; drawSpotLayer(); drawSpots(); return true }
  return false
}
async function find(region) {
  const id = S.cur; busy = true; drawSpots()
  try { await flush(); const r = await api(`/api/spots?id=${id}` + (region ? '&region=' + region.join(',') : ''))
    // what is already removed is not offered again
    r.spots = r.spots.filter(s => !spots().some(q => far(q, [s.x, s.y]) < q[2])); cand = { id, off: new Set(), ...r }; hide = false }
  catch (e) { toast(e.message) } finally { busy = false; if (id === S.cur) { drawSpotLayer(); drawSpots() } }
}

export function drawSpots() {
  const box = $('#spots'); box.replaceChildren()
  if (S.st.lightcraft) return box.append(el('p', { className: 'dim warn', textContent: S.st.lightcraft }))
  const btn = (text, title, fn, on) => { const b = el('button', { className: 'btn' + (on ? ' on' : ''), textContent: text, title }); b.onclick = fn; return b }
  box.append(el('p', { className: 'dim', textContent: '只去天空里的传感器脏点和飞虫，用周围的像素补上，不加任何东西。去掉了什么会记在这张照片上，投稿导出时会查。' }),
    el('div', { className: 'maskbar' }, btn(busy ? '正在找…' : '找脏点', '在原尺寸上找：天空里（认得出天空时），否则在平滑的地方', () => busy || find()),
      btn('框一块找', '在画面上拖一个框，只在框里找', () => { framing = !framing; drawSpotLayer(); drawSpots() }, framing),
      btn(hide ? '显示圆圈 H' : '隐藏圆圈 H', '隐藏圆圈看效果（H）', () => { hide = !hide; drawSpotLayer(); drawSpots() }, hide)))
  if (framing) box.append(el('p', { className: 'maskhint', textContent: '在画面上拖一个框：只框干净的天空或水面。' }))
  const c = mine()
  if (c) {
    const on = c.spots.map((s, n) => n).filter(n => !c.off.has(n)); box.append(el('p', { className: c.where === 'all' && c.spots.length ? 'warn' : 'dim', textContent: c.say }))
    if (c.spots.length) {
      const k = 64 / c.tile, grid = el('div', { className: 'spotgrid' }, ...c.spots.map((s, n) => { const t = el('button', { className: 'tile' + (c.off.has(n) ? ' off' : ''), title: `${s.kind}，比周围${s.depth < 0 ? '暗' : '亮'} ${Math.abs(s.depth)} 级。点一下${c.off.has(n) ? '勾选' : '取消'}` }, el('b', { textContent: n + 1 }))
        Object.assign(t.style, { backgroundImage: `url(/api/spots/sheet?k=${c.sheet})`, backgroundSize: c.cols * 64 + 'px auto', backgroundPosition: `-${n % c.cols * c.tile * k}px -${Math.floor(n / c.cols) * c.tile * k}px` })
        t.onclick = () => { c.off.has(n) ? c.off.delete(n) : c.off.add(n); drawSpotLayer(); drawSpots() }; return t }))
      box.append(grid, el('div', { className: 'maskbar' },
        btn(`去除勾选的 ${on.length} 处`, '星星、远处的鸟、云的纹理不要去', () => { if (!on.length) return; const list = on.map(n => [c.spots[n].x, c.spots[n].y, c.spots[n].r]); cand = null; add(list) }),
        btn('全选', '', () => { c.off.clear(); drawSpotLayer(); drawSpots() }), btn('全不选', '', () => { c.off = new Set(c.spots.map((s, n) => n)); drawSpotLayer(); drawSpots() }),
        btn('不用了', '放弃这些候选', () => { cand = null; drawSpotLayer(); drawSpots() })))
    }
  }
  const n = spots().length
  box.append(el('p', { className: n ? 'warn' : 'dim', textContent: n ? `去除：脏点 ${n} 处。` : '这张没有去除过东西。在画面上点一下可以手动加一处；拖圆圈改大小，选中后按 Delete 去掉。' }))
  if (n) box.append(el('div', { className: 'maskbar' }, ...spots().map((s, k) => btn(`${k + 1} ×`, `位置 ${s[0].toFixed(3)}, ${s[1].toFixed(3)}，半径 ${(s[2] * 100).toFixed(2)}%。点一下恢复这一处`, () => drop(k), k === sel)),
    btn('全部恢复', '一处都不去除', () => { edit(() => { delete S.L.spots }); sel = -1; drawSpots() })))
}
