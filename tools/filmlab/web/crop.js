// Crop and straighten. The box is in fractions of the whole photo.
import { $, angleOf, S, V } from './core.js'
import { edit } from './develop.js'
import { drag, drawFoot, layout } from './stage.js'

export function startCrop() { if (!S.L) return; S.cropping = { box: S.L.crop ? [...S.L.crop] : [0, 0, 1, 1] }; $('#angle').value = angleOf(S.L); $('#angleOut').textContent = angleOf(S.L).toFixed(1) + '°'; V.z = 1; V.x = V.y = 0; V.split = 0; $('#ratio').value = 'free'; $('#cropbox').hidden = false; layout(); drawCrop(); drawFoot() }
export function endCrop(apply) { if (!S.cropping) return; const b = S.cropping.box; S.cropping = null; $('#cropbox').hidden = true
  if (apply) edit(() => { if (b[2] > .995 && b[3] > .995) delete S.L.crop; else S.L.crop = b.map(v => +v.toFixed(5)) }); else if (S.cur != null && S.view === 'dev') { layout(); drawFoot() } }
function drawCrop() { const b = S.cropping.box; Object.assign($('#cropbox').style, { left: b[0] * 100 + '%', top: b[1] * 100 + '%', width: b[2] * 100 + '%', height: b[3] * 100 + '%' }) }
const ratio = () => { const v = $('#ratio').value; return v === 'free' ? 0 : v === 'orig' ? V.ar : +v }
function fitRatio(b, r, h = 'se') {          // make box b have pixel ratio r, keeping the corner opposite handle h
  if (!r) return b
  let [x, y, w, hh] = b; const k = V.ar / r                                   // h = w * k in fractions
  if (h === 'n' || h === 's') w = hh / k; else hh = w * k
  if (w > 1) { w = 1; hh = k } if (hh > 1) { hh = 1; w = 1 / k }
  if (h.includes('w')) x = b[0] + b[2] - w
  if (h.includes('n')) y = b[1] + b[3] - hh
  x = Math.min(Math.max(x, 0), 1 - w); y = Math.min(Math.max(y, 0), 1 - hh); return [x, y, w, hh]
}
export function cropDown(e) {
  const h = e.target.dataset.h, inside = e.target.id === 'cropbox', r = $('#frame').getBoundingClientRect(), b0 = [...S.cropping.box]
  if (!h && !inside) return
  const p0 = [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]
  drag(e, ev => {
    const dx = (ev.clientX - r.left) / r.width - p0[0], dy = (ev.clientY - r.top) / r.height - p0[1]; let [x, y, w, hh] = b0
    if (inside) { x = Math.min(Math.max(x + dx, 0), 1 - w); y = Math.min(Math.max(y + dy, 0), 1 - hh); S.cropping.box = [x, y, w, hh] }
    else {
      let x1 = x + w, y1 = y + hh
      if (h.includes('w')) x = Math.min(Math.max(x + dx, 0), x1 - .04); if (h.includes('e')) x1 = Math.max(Math.min(x1 + dx, 1), x + .04)
      if (h.includes('n')) y = Math.min(Math.max(y + dy, 0), y1 - .04); if (h.includes('s')) y1 = Math.max(Math.min(y1 + dy, 1), y + .04)
      S.cropping.box = fitRatio([x, y, x1 - x, y1 - y], ratio(), h)
    }
    drawCrop()
  })
}
$('#angle').oninput = e => { const v = +e.target.value; $('#angleOut').textContent = v.toFixed(1) + '°'; clearTimeout($('#angle')._t)
  $('#angle')._t = setTimeout(() => edit(() => { if (v) S.L.p['finish.angle'] = v; else delete S.L.p['finish.angle'] }), 250) }       // each step is a new render
$('#cropBtn').onclick = startCrop; $('#cropOk').onclick = () => endCrop(true); $('#cropCancel').onclick = () => endCrop(false)
$('#cropFull').onclick = () => { S.cropping.box = [0, 0, 1, 1]; $('#ratio').value = 'free'; drawCrop() }
$('#ratio').onchange = () => { const b = S.cropping.box, c = [b[0] + b[2] / 2, b[1] + b[3] / 2], n = fitRatio(b, ratio()); n[0] = Math.min(Math.max(c[0] - n[2] / 2, 0), 1 - n[2]); n[1] = Math.min(Math.max(c[1] - n[3] / 2, 0), 1 - n[3]); S.cropping.box = n; drawCrop() }
