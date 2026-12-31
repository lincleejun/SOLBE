// The compare view: two to four frames of a burst (or of the selection) side by side at 100%, all showing the same spot of the
// subject and moving together. The current frame is on the left, the burst's best other frames beside it.
import { $, el, emb, S, toast } from './core.js'
import { drawLib } from './library.js'
import { open } from './develop.js'
import { assetOf, burstOf, clock, countText, goBurst, keepOnly, rateNow, scoreBar } from './cull.js'

const median = v => v.sort((a, b) => a - b)[v.length >> 1]
// where a frame's subject is: its box from the daemon, or a box of the usual size round the point the camera focused on
function boxOf(a, size) { const c = a.cull || {}; if (c.box) return c.box; const p = c.c || [.5, .5]; return [p[0] - size[0] / 2, p[1] - size[1] / 2, p[0] + size[0] / 2, p[1] + size[1] / 2] }

export function openCompare() {
  const sel = [...S.sel], b = burstOf(S.cur), fixed = sel.length >= 2 && sel.length <= 4          // a selection of two to four is compared as it is
  if (!fixed && !b) return toast('这张还没有分到连拍里')
  S.cmp = { fixed: fixed ? sel : null, n: S.cmpN || 2, fit: false, z: 1 / devicePixelRatio, uv: null, of: null }
  $('#cmp').hidden = false; drawCompare()
}
export function closeCompare() { S.cmp = null; $('#cmp').hidden = true; drawLib(); const c = $(`.cell[data-id="${S.cur}"]`); c && c.scrollIntoView({ block: 'nearest' }) }

// the frames to walk through, and the ones on screen: the current one, then the best of the rest
function frames() { const C = S.cmp, b = burstOf(S.cur); return C.fixed || (b ? b.ids : [S.cur]) }
function panes() { const C = S.cmp, b = burstOf(S.cur); if (C.fixed) return C.fixed; return [S.cur, ...(b ? b.best : []).filter(i => i !== S.cur).slice(0, C.n - 1)] }

export function drawCompare() {
  const C = S.cmp; if (!C) return
  if (!assetOf(S.cur) || (C.fixed && !C.fixed.every(assetOf))) return closeCompare()             // another client removed a photo
  const b = burstOf(S.cur), ids = frames(), key = C.fixed ? 'sel' : b && b.n
  if (C.of !== key) {                                       // a new burst: look where the camera focused in most of its frames, as a place inside the subject box
    const on = ids.map(assetOf).filter(a => a.cull && a.cull.on).map(a => a.cull), rel = k => median(on.map(c => (c.c[k] - c.box[k]) / (c.box[k + 2] - c.box[k])))
    const boxes = ids.map(assetOf).filter(a => a.cull && a.cull.box).map(a => a.cull.box)
    C.of = key; C.uv = on.length ? [rel(0), rel(1)] : [.5, .4]; C.size = boxes.length ? [median(boxes.map(x => x[2] - x[0])), median(boxes.map(x => x[3] - x[1]))] : [.2, .2]
  }
  const f = b ? b.ids.map(i => assetOf(i).flag) : []
  $('#cmpTitle').textContent = C.fixed ? `对比选中的 ${C.fixed.length} 张` : `连拍 ${b.n} / ${S.st.bursts.length}`
  $('#cmpInfo').textContent = (b ? `${clock(b.t0)} · ${(b.t1 - b.t0).toFixed(1)} 秒 · ${b.ids.length} 张 · 留 ${f.filter(v => v === 1).length} 汰 ${f.filter(v => v === -1).length}` : '') + countText()
  for (const x of $('#cmpN').children) { x.className = +x.dataset.n === C.n ? 'on' : ''; x.disabled = !!C.fixed }
  // panes: keep the element of a frame that stays, so its picture does not blink
  const old = new Map([...$('#cmpPanes').children].map(p => [+p.dataset.id, p]))
  $('#cmpPanes').replaceChildren(...panes().map(id => old.get(id) || pane(id)))
  for (const p of $('#cmpPanes').children) label(p)
  $('#cmpStrip').replaceChildren(...ids.map(id => { const a = assetOf(id), t = el('button', { className: 'thumb' + (id === S.cur ? ' on' : '') + (a.flag === -1 ? ' rej' : ''), title: a.name }, el('img', { src: emb(a, 'sm'), loading: 'lazy', alt: a.name }), scoreBar(a), a.flag === 1 ? el('i') : null)        // el() drops the nulls
    t.onclick = () => { S.cur = id; drawCompare() }; return t }))
  const on = $('#cmpStrip .on'); on && on.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  for (const d of [1, -1, 2]) { const a = assetOf(ids[ids.indexOf(S.cur) + d]); if (a) new Image().src = emb(a, 'full') }       // the neighbours' full-size pictures, ahead of the keys
  place()
}
function pane(id) {
  const a = assetOf(id), im = el('img', { src: emb(a, 'lg'), alt: a.name, draggable: false }), p = el('div', { className: 'cpane' }, im, el('div', { className: 'ctag' }), el('div', { className: 'csrc', textContent: '预览图，原尺寸载入中…' }))
  p.dataset.id = id; im.onload = place
  const big = new Image(); big.onload = () => { im.src = big.src; p.dataset.full = 1; p.querySelector('.csrc').textContent = `原尺寸 ${big.naturalWidth}×${big.naturalHeight}` }
  big.onerror = () => { p.querySelector('.csrc').textContent = '只有预览图（原尺寸读不出来）' }; big.src = emb(a, 'full')
  p.onclick = () => { if (S.cur !== id && !p.dragged) { S.cur = id; drawCompare() } }
  return p
}
function label(p) {
  const a = assetOf(+p.dataset.id), b = burstOf(a.id), cur = a.id === S.cur
  p.classList.toggle('cur', cur); p.classList.toggle('rej', a.flag === -1)
  p.querySelector('.ctag').replaceChildren(...[el('b', { textContent: a.name }), a.flag ? el('span', { className: a.flag > 0 ? 'p' : 'x', textContent: a.flag > 0 ? '留用' : '淘汰' }) : null,
    a.rating ? el('span', { className: 'p', textContent: '★'.repeat(a.rating) }) : null, b && b.ids.length > 1 ? el('span', { textContent: `第 ${b.ids.indexOf(a.id) + 1}/${b.ids.length} 张` }) : null, scoreBar(a)].filter(Boolean))
}
// every pane shows the same place of its own frame's subject box at the same scale
function place() {
  const C = S.cmp; if (!C) return
  for (const p of $('#cmpPanes').children) {
    const a = assetOf(+p.dataset.id), im = p.querySelector('img'), r = p.getBoundingClientRect(); if (!a) continue
    const ar = im.naturalWidth ? im.naturalWidth / im.naturalHeight : (a.meta.w || 3) / (a.meta.h || 2), W = p.dataset.full ? im.naturalWidth : a.meta.w || 6000, H = W / ar
    const z = C.fit ? Math.min(r.width / W, r.height / H) : C.z, bx = boxOf(a, C.size), x = C.fit ? .5 : bx[0] + C.uv[0] * (bx[2] - bx[0]), y = C.fit ? .5 : bx[1] + C.uv[1] * (bx[3] - bx[1])
    const fill = (pos, size, room) => size <= room ? (room - size) / 2 : Math.min(Math.max(pos, room - size), 0)       // no empty band beside a picture larger than its pane
    Object.assign(im.style, { width: W * z + 'px', height: H * z + 'px', left: fill(r.width / 2 - x * W * z, W * z, r.width) + 'px', top: fill(r.height / 2 - y * H * z, H * z, r.height) + 'px' })
    p.geo = { W, H, z, bx }
  }
  $('#cmp100').textContent = C.fit ? '适合' : Math.round(C.z * devicePixelRatio * 100) + '%'
}
function step(d) { const ids = frames(), i = ids.indexOf(S.cur); S.cur = ids[Math.min(Math.max(i + d, 0), ids.length - 1)]; drawCompare() }
function nextBurst(d) { if (S.cmp.fixed) return; goBurst(d); drawCompare() }

export function cmpKey(e, k) {
  const cur = [S.cur]
  if (k === 'Escape' || k === 'g') closeCompare()
  else if (k === 'ArrowLeft' || k === 'ArrowRight') step(k === 'ArrowRight' ? 1 : -1)
  else if (k === 'ArrowUp' || k === 'ArrowDown') nextBurst(k === 'ArrowDown' ? 1 : -1)
  else if (k === 'n' || k === 'Tab') nextBurst(e.shiftKey ? -1 : 1)
  else if (/^[0-5]$/.test(k)) rateNow(cur, { rating: +k })
  else if (k === 'x' && e.shiftKey && !S.cmp.fixed) keepOnly(true)
  else if ('pxu'.includes(k)) rateNow(cur, { flag: { p: 1, x: -1, u: 0 }[k] })
  else if (k === 'k') { if (S.cmp.fixed) rateNow(cur, { flag: 1 }); else keepOnly() }
  else if (k === 'z') { S.cmp.fit = !S.cmp.fit; place() }
  else if (k === 'Enter') { const id = S.cur; closeCompare(); open(id) }
  else return true                                           // nothing under the compare view reacts to a key
  e.preventDefault(); return true
}
// handlers of the compare view; called once from main.js
export function wireCompare() {
  const P = $('#cmpPanes')
  $('#cmpClose').onclick = closeCompare
  $('#cmpN').onclick = e => { if (e.target.dataset.n) { S.cmp.n = S.cmpN = +e.target.dataset.n; drawCompare() } }
  $('#cmp100').onclick = () => { S.cmp.fit = !S.cmp.fit; place() }
  P.addEventListener('wheel', e => { e.preventDefault(); const C = S.cmp, p = e.target.closest('.cpane'); if (!p || !p.geo) return
    if (C.fit) { C.fit = false; C.z = p.geo.z }
    C.z = Math.min(Math.max(C.z * Math.exp(-e.deltaY * (e.ctrlKey ? .01 : .0015)), .05), 8); place() }, { passive: false })
  P.addEventListener('pointerdown', e => { const C = S.cmp, p = e.target.closest('.cpane'); if (!p || !p.geo || C.fit) return
    e.preventDefault(); const g = p.geo, x0 = e.clientX, y0 = e.clientY, u0 = C.uv[0], v0 = C.uv[1]; p.dragged = false
    const mv = ev => { if (Math.abs(ev.clientX - x0) + Math.abs(ev.clientY - y0) > 3) p.dragged = true
      C.uv = [u0 - (ev.clientX - x0) / (g.z * g.W * (g.bx[2] - g.bx[0])), v0 - (ev.clientY - y0) / (g.z * g.H * (g.bx[3] - g.bx[1]))]; place() }
    const up = () => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up) }
    addEventListener('pointermove', mv); addEventListener('pointerup', up) })
  P.ondblclick = () => { S.cmp.fit = !S.cmp.fit; place() }
  new ResizeObserver(() => S.cmp && place()).observe(P)
}
