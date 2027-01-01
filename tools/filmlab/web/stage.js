// The picture in 修图: layout, zoom and pan, the compare line, loading renders, the caption bar, the histogram.
import { $, $$, api, byId, call, el, film, img, lookName, orig, S, stars, toast, V, viewBox } from './core.js'
import { carry, edit } from './develop.js'
import { cropDown } from './crop.js'
import { drawChecks } from './checks.js'
import { drawDn } from './denoise.js'
import { drawHandles, maskDown, showQ } from './tab-masks.js'
import { drawSpotLayer, spotDown } from './spots.js'
import { drawNote } from './deliver.js'

export function layout() {
  const full = $('#stage').getBoundingClientRect(), side = V.side && !S.cropping, s = { width: side ? full.width / 2 : full.width, height: full.height }          // side by side: each picture has half the stage
  const c = S.cropping ? null : S.L && S.L.crop, ar = V.ar * (c ? c[2] / c[3] : 1), pad = side ? 14 : 28
  let w = s.width - pad * 2, h = w / ar; if (h > s.height - pad * 2) { h = s.height - pad * 2; w = h * ar }
  V.fw = w; V.fh = h
  const zw = w * V.z, zh = h * V.z, mx = Math.max(0, (zw - s.width) / 2 + 60), my = Math.max(0, (zh - s.height) / 2 + 60)
  V.x = Math.min(Math.max(V.x, -mx), mx); V.y = Math.min(Math.max(V.y, -my), my)
  const box = { width: zw + 'px', height: zh + 'px', left: (s.width - zw) / 2 + V.x + 'px', top: (s.height - zh) / 2 + V.y + 'px' }
  Object.assign($('#frameB').style, box); Object.assign($('#frame').style, box, { left: (side ? s.width : 0) + (s.width - zw) / 2 + V.x + 'px' }); $('#paneB').hidden = !side
  const vb = viewBox(c); $('#after').style.objectViewBox = vb; $('#before').style.objectViewBox = vb; $('#beforeB').style.objectViewBox = vb; if (side) V.split = 0
  $('#before').style.clipPath = `inset(0 ${100 - V.split * 100}% 0 0)`; $('#clipov').style.objectViewBox = vb; $('#clipov').style.clipPath = `inset(0 0 0 ${V.split * 100}%)`
  $('#bar').style.left = V.split * 100 + '%'; $('#bar').hidden = S.cropping || V.split <= 0 || V.split >= 1
  $('#tagL').hidden = S.cropping || V.split < .12; $('#tagR').hidden = S.cropping || V.split > .88 || !S.L
  $('#z100').textContent = Math.round(scale() * 100) + '%'
  if (!S.cropping && V.z > 1.25 && zw * devicePixelRatio / (c ? c[2] : 1) > 1800 * 1.15) wantFull()      // zoomed in past what the 1800 px preview holds
  drawHandles()
}
// screen pixels per photo pixel; the photo's width comes from the full render when we have it, else EXIF
const fullW = () => $('#after').dataset.full ? $('#after').naturalWidth : (byId(S.cur).meta.w || 6000)
const scale = () => V.fw * V.z * devicePixelRatio / (fullW() * (!S.cropping && S.L && S.L.crop ? S.L.crop[2] : 1))
function wantFull() { clearTimeout(S.fullT); const id = S.cur; S.fullT = setTimeout(() => { const a = $('#after'), b = $('#before'); if (!a.dataset.want || id !== S.cur || V.z <= 1.25) return
  if ((V.split > 0 || V.side) && !b.src.includes('size=full')) b.src = $('#beforeB').src = orig(S.cur, 'full', S.L)
  if (!a.dataset.full) load(a, a.dataset.want.replace('size=lg', 'size=full'), true) }, 500) }
function load(a, url, full) {
  a.dataset.pending = url; $('#busy').hidden = false; $('#busy').textContent = full ? '载入原尺寸…' : '显影中…'
  const big = new Image()
  big.onload = () => { const now = a.dataset.pending          // the 1800 px render is still worth showing while the full-size one of the same look is on its way
    if (now !== url && now !== url.replace('size=lg', 'size=full')) return
    a.src = url; if (full) a.dataset.full = 1; else delete a.dataset.full
    if (now === url) $('#busy').hidden = true
    if (!full) { V.ar = big.naturalWidth / big.naturalHeight; } layout() }
  big.onerror = () => { if (a.dataset.pending === url) { $('#busy').hidden = true; api(url).catch(e => toast(e.message)) } }
  big.src = url
}
export function drawStage() {
  const a = byId(S.cur), after = $('#after'), url = img(S.cur, S.L, 'lg') + showQ()
  if (after.dataset.want !== url) {
    if (after.dataset.photo !== String(S.cur)) { after.removeAttribute('src'); after.src = img(S.cur, a.edit); delete after.dataset.full }
    after.dataset.photo = S.cur; after.dataset.want = url; load(after, url)
  }
  const b = orig(S.cur, 'lg', S.L); if ($('#before').dataset.want !== b) { $('#before').dataset.want = b; $('#before').removeAttribute('src'); $('#before').src = $('#beforeB').src = b }
  $('#refSel').hidden = !a.raw || !!S.st.lightcraft; $('#refSel').value = S.flat ? 'flat' : 'def'
  $('#tagL').textContent = $('#tagB').textContent = S.st.lightcraft || S.flat ? (a.raw ? 'RAW 解码' : '原片') : '默认显影'; $('#tagR').textContent = !S.L ? '' : S.L.film ? film(S.L.film).name : '不过胶片'
  layout(); drawChecks(); drawSpotLayer()
}
export function drawFoot() {
  const a = byId(S.cur), m = a.meta
  $('#cap b').textContent = lookName(S.L)
  $('#cap span').textContent = [a.name, m.camera, m.mm && m.mm + 'mm', m.f && 'f/' + m.f, m.iso && 'ISO ' + m.iso, S.L && S.L.crop && '已裁切', S.L && S.L.spots && `去除：脏点 ${S.L.spots.length} 处`].filter(Boolean).join(' · ')
  $('#rate').replaceChildren(...stars(a, n => call('/api/rate', { ids: [a.id], rating: n }).then(() => { carry(); drawFoot() })).childNodes)
  $('#undo').disabled = !S.undo.length; $('#paste').disabled = !S.clip; $('#reset').disabled = !S.L; $('#cropBtn').disabled = !S.L; $('#copy').disabled = !S.L
  $('#split').classList.toggle('on', V.split > 0 && V.split < 1); $('#side').classList.toggle('on', !!V.side)
  $('#normal').hidden = !!S.cropping; $('#cropbar').hidden = !S.cropping; drawDn(); drawNote()
  $('#wbBtn').disabled = !a.raw || !S.L && !!S.st.lightcraft; $('#wbBtn').classList.toggle('on', S.picking); $('#stage').classList.toggle('pick', S.picking)
}

/* stage: wheel zooms at the pointer, drag pans, the round knob moves the compare line */
$('#stage').addEventListener('wheel', e => { e.preventDefault(); if (S.cropping) return
  const s = $('#stage').getBoundingClientRect(), k = Math.exp(-e.deltaY * (e.ctrlKey ? .01 : .0015)), z = Math.min(Math.max(V.z * k, 1), 40), f = z / V.z
  const dx = e.clientX - (midX(s, e.clientX) + V.x), dy = e.clientY - (s.top + s.height / 2 + V.y)
  V.x -= dx * (f - 1); V.y -= dy * (f - 1); V.z = z; if (z === 1) V.x = V.y = 0; layout() }, { passive: false })
// the centre line of the picture under x: the stage's, or in side by side that of the half x is in
const midX = (s, x) => !V.side ? s.left + s.width / 2 : s.left + s.width * (x < s.left + s.width / 2 ? .25 : .75)
export function drag(e, move, done) { e.preventDefault(); const mv = ev => move(ev), up = ev => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up); done && done(ev) }; addEventListener('pointermove', mv); addEventListener('pointerup', up) }
$('#stage').addEventListener('pointerdown', e => {
  if (e.target.closest('#knob')) { const r = () => $('#frame').getBoundingClientRect(); return drag(e, ev => { V.split = Math.min(Math.max((ev.clientX - r().left) / r().width, .001), .999); layout() }) }
  if (S.cropping) return cropDown(e)
  if (maskDown(e)) return                 // a mask is being picked or placed on the picture
  if (spotDown(e)) return                 // 去脏点: a spot is being resized, a candidate ticked, a region framed
  if (S.picking) return wbPick(e)
  const x0 = e.clientX - V.x, y0 = e.clientY - V.y; $('#stage').classList.add('pan')
  drag(e, ev => { V.x = ev.clientX - x0; V.y = ev.clientY - y0; layout() }, () => $('#stage').classList.remove('pan'))
})
$('#stage').ondblclick = e => { if (S.cropping || e.target.closest('#knob')) return; scale() > .97 ? fit() : to100(e) }
function fit() { V.z = 1; V.x = V.y = 0; layout() }
function to100(e) { const s = $('#stage').getBoundingClientRect(), z = Math.max(1, V.z / scale()), f = z / V.z
  const cx = e ? e.clientX : midX(s, s.left + s.width), cy = e ? e.clientY : s.top + s.height / 2
  V.x -= (cx - (midX(s, cx) + V.x)) * (f - 1); V.y -= (cy - (s.top + s.height / 2 + V.y)) * (f - 1); V.z = z; layout() }
$('#refSel').onchange = e => { S.flat = e.target.value === 'flat'; drawStage() }
$('#zFit').onclick = fit; $('#z100').onclick = () => to100()
$('#split').onclick = () => { V.side = false; V.split = V.split > 0 && V.split < 1 ? 0 : .5; layout(); drawFoot() }
$('#side').onclick = () => { V.side = !V.side; V.split = 0; V.z = 1; V.x = V.y = 0; drawStage(); drawFoot() }
new ResizeObserver(() => S.view === 'dev' && S.cur != null && layout()).observe($('#stage'))
$('#after').onload = e => { const i = e.target; if (i.naturalWidth && !S.cropping) { V.ar = i.naturalWidth / i.naturalHeight; layout() } histogram() }   // previews are never cropped, so any of them gives the photo's shape

function histogram() {
  const im = $('#after'), cv = $('#hist'), g = cv.getContext('2d'), c = !S.cropping && S.L && S.L.crop || [0, 0, 1, 1]
  if (!im.naturalWidth) return
  const w = 240, h = Math.max(1, Math.round(w * (im.naturalHeight * c[3]) / (im.naturalWidth * c[2]))), t = Object.assign(document.createElement('canvas'), { width: w, height: h }).getContext('2d', { willReadFrequently: true })
  t.drawImage(im, c[0] * im.naturalWidth, c[1] * im.naturalHeight, c[2] * im.naturalWidth, c[3] * im.naturalHeight, 0, 0, w, h)
  const d = t.getImageData(0, 0, w, h).data, H = [0, 1, 2, 3].map(() => new Uint32Array(256)), n = w * h
  for (let i = 0; i < d.length; i += 4) { H[0][d[i]]++; H[1][d[i + 1]]++; H[2][d[i + 2]]++; H[3][Math.round(.2126 * d[i] + .7152 * d[i + 1] + .0722 * d[i + 2])]++ }
  V.hist = H; for (const p of $$('#adjust path.hist')) p.setAttribute('d', histPath(+p.dataset.k))          // the curve editor draws it behind the curve
  let top = 1; for (let v = 4; v < 252; v++) top = Math.max(top, H[3][v])                       // the ends are left out so one spike does not flatten the rest
  const W = cv.width, Ht = cv.height, y = v => Ht - Math.min(1, v / top) * (Ht - 6)
  g.clearRect(0, 0, W, Ht); g.fillStyle = '#6d685f'; g.beginPath(); g.moveTo(0, Ht)
  for (let v = 0; v < 256; v++) g.lineTo(v / 255 * W, y(H[3][v])); g.lineTo(W, Ht); g.fill()
  ;['#e0605a', '#62c46f', '#5a8fe6'].forEach((col, k) => { g.strokeStyle = col; g.lineWidth = 2; g.globalAlpha = .8; g.beginPath(); for (let v = 0; v < 256; v++) g[v ? 'lineTo' : 'moveTo'](v / 255 * W, y(H[k][v])); g.stroke() }); g.globalAlpha = 1
  // where this picture's tones end, as lab/check.py ends(): a print's black sits near 14 and its white near 216, so "0 and 255" would never fire
  const E = V.ends = ends(H[3], n, !!(S.L && S.L.film)); let lo = 0, hi = 0; for (let v = 0; v <= E[0]; v++) lo += H[3][v]; for (let v = E[1]; v < 256; v++) hi += H[3][v]; lo *= 100 / n; hi *= 100 / n
  g.fillStyle = '#5a8fe6'; g.fillRect(E[0] / 255 * W, 0, 2, Ht); g.fillStyle = '#e0605a'; g.fillRect(E[1] / 255 * W - 2, 0, 2, Ht)
  $('#clip').textContent = (lo > .5 ? `暗部堵死 ${lo.toFixed(1)}%` : '暗部有层次') + ' · ' + (hi > .5 ? `高光没层次 ${hi.toFixed(1)}%` : '高光有层次')
  $('#clip').title = `画面里挤在最暗一档（亮度 ≤ ${E[0]}）和最亮一档（≥ ${E[1]}）的比例，那里看不出层次。这张最暗到 ${E[2]}、最亮到 ${E[3]}。过了胶片，黑不会到 0、白不会到 255，所以有胶片时这两档跟着画面自己的最暗、最亮走。直方图上的蓝线、红线是这两档的位置。`
  $('#clip').style.color = lo > 5 || hi > 2 ? 'var(--amber)' : ''; overlay()
}
// the histogram of channel k (0, 1, 2 = red, green, blue; 3 = brightness) as an SVG path in a 100 x 100 box
export function histPath(k) { const h = V.hist && V.hist[k]; if (!h) return ''; let top = 1; for (let v = 4; v < 252; v++) top = Math.max(top, h[v])
  let d = 'M0 100'; for (let v = 0; v < 256; v += 2) d += `L${(v / 2.55).toFixed(1)} ${(100 - Math.min(1, (h[v] + h[v + 1]) / 2 / top) * 92).toFixed(1)}`; return d + 'L100 100Z' }
// [darkest tone that still counts as blocked, brightest that counts as blown, the picture's own darkest and brightest tone (0.1% from each end)]
export function ends(H, n, film) { let lo = 0, hi = 255; for (let c = H[0]; c < n * .001 && lo < 255;) c += H[++lo]; for (let c = H[255]; c < n * .001 && hi > 0;) c += H[--hi]
  return [film && lo <= 20 ? Math.max(8, lo + 4) : 8, film && hi >= 200 ? Math.min(247, hi - 4) : 247, lo, hi] }
// J: paint blocked shadows blue and blown highlights red on the picture, with the limits the numbers under the histogram use
function overlay() { const ov = $('#clipov'), im = $('#after'); $('#clipBtn').classList.toggle('on', !!S.clipOn)
  if (!S.clipOn || !im.naturalWidth || !V.ends) return ov.hidden = true
  const w = Math.min(900, im.naturalWidth), h = Math.round(w * im.naturalHeight / im.naturalWidth), cv = el('canvas', { width: w, height: h }), g = cv.getContext('2d', { willReadFrequently: true })
  g.drawImage(im, 0, 0, w, h); const d = g.getImageData(0, 0, w, h), p = d.data
  for (let i = 0; i < p.length; i += 4) { const y = Math.round(.2126 * p[i] + .7152 * p[i + 1] + .0722 * p[i + 2])
    if (y <= V.ends[0]) { p[i] = 40; p[i + 1] = 110; p[i + 2] = 255 } else if (y >= V.ends[1]) { p[i] = 255; p[i + 1] = 40; p[i + 2] = 40 } else p[i + 3] = 0 }
  g.putImageData(d, 0, 0); ov.src = cv.toDataURL(); ov.hidden = false }
// W: the next click on the picture names a spot that should be neutral; Apple's decoder says which white balance makes it so (RAW only)
export function togglePick(on = !S.picking) { S.picking = on && !$('#wbBtn').disabled; drawFoot() }
async function wbPick(e) { const r = $('#frame').getBoundingClientRect(), c = S.L && S.L.crop || [0, 0, 1, 1], fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height, id = S.cur
  if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return togglePick(false)
  $('#busy').hidden = false; $('#busy').textContent = '量白平衡…'
  try { const w = await api(`/api/wbpick?id=${id}&x=${c[0] + fx * c[2]}&y=${c[1] + fy * c[3]}&angle=${S.L && S.L.p['finish.angle'] || 0}`); if (id !== S.cur) return
    edit(() => { S.L = S.L || { v: 2, film: null, p: {} }; for (const k in w) if (w[k]) S.L.p[k] = w[k]; else delete S.L.p[k] }, true); toast(`白平衡：色温偏移 ${w['wb.temp']}，色调偏移 ${w['wb.tint']}`) }
  catch (err) { toast(err.message) } finally { $('#busy').hidden = true; togglePick(false) } }
$('#wbBtn').onclick = () => togglePick()
export function toggleClip() { S.clipOn = !S.clipOn; overlay() }
$('#clipBtn').onclick = toggleClip
