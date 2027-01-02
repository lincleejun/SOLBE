// 修图: opening a photo, the film strip, and how an edit is made, saved and undone.
import { $, api, byId, el, film, img, lookName, pending, portable, S, strip, tidy, toast, V, v2, viewBox } from './core.js'
import { drawHead, drawLib, shown } from './library.js'
import { drawFoot, drawStage } from './stage.js'
import { endCrop } from './crop.js'
import { drawTab } from './tabs.js'
import { chatNode } from './tab-ai.js'
import { sync } from './auto.js'

export function setView(v) {
  if (v === 'dev' && S.cur == null) { const l = shown(); if (!l.length) return toast('没有可修的照片'); S.cur = l[0].id }
  S.view = v; $('#lib').hidden = v !== 'lib'; $('#dev').hidden = v !== 'dev'
  if (v === 'lib' && !$('#libAI').hidden) $('#libAI').append(chatNode)
  if (v === 'lib') { flush(); drawLib(); const c = $(`.cell[data-id="${S.cur}"]`); if (c) c.scrollIntoView({ block: 'nearest' }) } else open(S.cur)
}
export function open(id) {
  flush(); endCrop(false); S.cur = id; S.sel = new Set([id]); S.anchor = id
  if (S.view !== 'dev') { S.view = 'dev'; $('#lib').hidden = true; $('#dev').hidden = false }
  const a = byId(id); S.L = a.edit ? structuredClone(a.edit) : null; S.undo = []; V.z = 1; V.x = V.y = 0; clearTimeout(S.fullT)
  const auto = S.st.auto[id]            // 一键出图 is one undo step: ⌘Z here brings back what the photo had before it
  if (auto && JSON.stringify(auto.look) === JSON.stringify(a.edit)) S.undo = [auto.prev ? JSON.stringify(auto.prev) : null]
  drawHead(); drawStrip(); drawStage(); drawFoot(); loadDefs().then(() => S.cur === id && drawDev())      // the picture first; the sliders need the stock's defaults
}
export async function loadDefs() { if (!S.L) { S.defs = {}; return } try { S.defs = await api('/api/defaults?id=' + S.cur + '&look=' + encodeURIComponent(JSON.stringify(strip(S.L)))) } catch (e) { toast(e.message) } }
export function drawStrip() {
  $('#strip').replaceChildren(...shown().map(a => {
    const im = el('img', { src: img(a.id, a.edit), loading: 'lazy', alt: a.name }); im.style.objectViewBox = viewBox(a.edit && a.edit.crop)
    const b = el('button', { className: 'thumb' + (a.id === S.cur ? ' on' : ''), title: a.name }, im, a.edit ? el('i') : null); b.onclick = () => open(a.id); b.dataset.id = a.id; pending(b, im); return b
  }))
  const on = $('.thumb.on'); if (on) on.scrollIntoView({ block: 'nearest' })
}
export function drawDev() { drawStage(); drawFoot(); drawTab() }
// what is on screen is saved a moment later; flush() does it now
function changed(structural) {
  const a = byId(S.cur); a.edit = S.L ? structuredClone(S.L) : null
  clearTimeout(S.saveT); S.saveT = setTimeout(flush, 500)
  clearTimeout(S.drawT)
  if (structural) loadDefs().then(drawDev); else { drawStage(); drawFoot(); S.drawT = setTimeout(() => { if (S.tab === 'films') drawTab() }, 500) }
}
export function flush() {
  if (S.saveT == null) return; clearTimeout(S.saveT); S.saveT = null
  const a = byId(S.cur); if (!a) return
  return api('/api/edit', { ids: [a.id], look: a.edit, k: a.key }).then(s => { const n = s.assets.find(x => x.id === a.id)
    // the photo's source changed while this edit was on its way (its denoised DNG arrived): the daemon moved the crop and masks to the new frame, take its version
    if (n && n.key !== a.key) { S.st = s; if (S.cur === a.id && S.view === 'dev') { S.L = n.edit ? structuredClone(n.edit) : null; S.undo = []; loadDefs().then(drawDev) } return }
    S.st.rev = s.rev; const t = $(`.thumb[data-id="${a.id}"]`); if (t) { t.querySelector('img').src = img(a.id, a.edit); t.querySelector('img').style.objectViewBox = viewBox(a.edit && a.edit.crop) } }).catch(e => toast(e.message))
}
// a slider sends a value for every step of a drag: steps less than 0.7 s apart are one undo entry (structural changes always get their own)
// ponytail: two different sliders moved within 0.7 s also share an entry; key the entry by the control if that ever matters
let lastEdit = 0
export function edit(fn, structural) { const now = performance.now()
  if (structural || now - lastEdit > 700 || !S.undo.length) { S.undo.push(S.L ? JSON.stringify(S.L) : null); if (S.undo.length > 60) S.undo.shift() }
  lastEdit = structural ? 0 : now; fn(); changed(structural) }
// another stock, or none (id null: only version 2 can do without); the adjustments, masks and crop stay
export function setFilm(id) { edit(() => { const L = S.L || { p: {} }, f = id && film(id), was = L.film && film(L.film), rest = { p: L.p, ...(L.masks ? { masks: L.masks } : {}), ...(L.crop ? { crop: L.crop } : {}), ...(L.spots ? { spots: L.spots } : {}) }
  if (!f) { S.L = tidy({ v: 2, film: null, ...rest }); return }
  if (f.sim) { S.L = tidy({ ...(v2(S.L) ? { v: 2 } : {}), film: id, sim: true, ev: L.ev || 0, ...rest }); return }
  S.L = { ...(v2(S.L) ? { v: 2 } : {}), film: id, scan: f.positive || !!(L.scan && was && !was.positive), ev: L.ev || 0, mm: L.mm || 35, ...rest }
  if (S.L.scan) S.L.scanner = 'drum'; else S.L.print = f.paper }, true) }
// an edit from before LightCraft, moved to it: the film and its parameters stay, the old finishing controls go
export function upgrade() { edit(() => { S.L = tidy({ v: 2, ...S.L }) }, true) }
// a state reload must not drop the edit that is still waiting to be saved
export function carry() { const a = byId(S.cur); if (a) a.edit = S.L ? structuredClone(S.L) : null }

$('#undo').onclick = () => { if (!S.undo.length) return; lastEdit = 0; const s = S.undo.pop(); S.L = s ? JSON.parse(s) : null; changed(true) }
$('#copy').onclick = () => { if (S.L) { S.clip = portable(S.L); toast('已复制效果：' + lookName(S.L)); drawFoot() } }
$('#paste').onclick = () => S.clip && edit(() => { S.L = { ...structuredClone(S.clip), ...(S.L && S.L.crop ? { crop: S.L.crop } : {}), ...(S.L && S.L.spots && S.clip.v === 2 ? { spots: S.L.spots } : {}) } }, true)
$('#syncBtn').onclick = async () => { if (!S.L) return toast('这张还没有效果'); await flush(); sync(S.cur, []) }
$('#reset').onclick = () => edit(() => { S.L = null }, true)
$('#vLib').onclick = () => setView('lib'); $('#vDev').onclick = () => setView('dev')
