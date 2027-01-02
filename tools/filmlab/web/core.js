// Shared by every module: DOM helpers, the page state S, the stage view V, URLs of previews, the API.
export const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)]
export const el = (t, a = {}, ...kids) => { const e = Object.assign(document.createElement(t), a); e.append(...kids.filter(k => k != null)); return e }
// What the page knows right now. Other modules read and write these through S (an imported binding cannot be assigned).
export const S = {
  st: null,                                   // the daemon's state: projects, assets, presets, films, schema, jobs, chat
  view: 'lib', sel: new Set(), cur: null, anchor: null,      // library or develop; selected ids; the current photo; where a shift-click run starts
  clip: null, tab: 'films',                   // the copied look; the open right-hand tab
  L: null, defs: {}, undo: [],                // develop: the look being edited (v: 2 = developed by LightCraft, film or not), its defaults, earlier looks as JSON
  saveT: null, drawT: null, fullT: null,      // timers: save, redraw of the 风格 cards, loading the full-size render
  clipOn: false,                              // J: blocked shadows and blown highlights painted on the picture
  flat: false,                                // compare against the plain decode, not the default develop
  picking: false,                             // the white-balance picker is waiting for a click on the picture
  cropping: null,                             // { box } while the crop tool is open
  checks: {},                                 // photo key + look -> { level, why }: verdicts of /api/check seen so far
  byBurst: false, open: new Set(), cmp: null, // 图库 grouped by burst; bursts opened by hand (their n); the compare view while it is up
  cmpN: 2,                                    // frames side by side in the compare view
  posting: 0,                                 // culling flags on their way to the daemon: the page already shows them
}
export const V = { z: 1, x: 0, y: 0, split: 0, side: false, ar: 1.5 }          // zoom, pan, where the compare line is (0 = off), side by side, the photo's shape

// a look may name a Film Simulation whose LUT file is gone: it keeps its name, and the daemon says so when it is rendered
export const film = id => S.st.films.find(f => f.id === id) || { id, name: id, note: '', sim: true }, byId = id => S.st.assets.find(a => a.id === id)
export const strip = l => { if (!l) return null; const { crop, ...r } = l; return r }                      // previews are rendered uncropped
// what goes from one photo to another: not the crop, and only the masks that find their own place on each photo (the same rule as travels() in lab/masks.py):
// a pick point, a gradient or an ellipse placed by hand and a matte file stay; a sky must earn its confidence again
export const portable = l => { const r = strip(l), tool = m => S.st.masks.kinds.find(k => k.kind === m.kind).tool
  delete r.spots              // what was removed belongs to its photo, like the crop
  if (r.masks) { r.masks = r.masks.filter(m => tool(m) && !m.pick || m.kind === 'luminance').map(({ confirmed, ...m }) => m); if (!r.masks.length) delete r.masks } return r }
// k names the photo itself: the browser caches by URL, and an id can come to mean another photo after a removal
// what a preview is rendered from: the look without its crop, unless a vignette sits on that crop (lab/engine.py vignetted)
const pic = l => l.v === 2 && l.crop && l.p['vignette.amount'] ? l : strip(l)
// a photo without an edit: its thumbnail is the camera's own picture (look=emb), not a develop, because thousands of them must be there at once;
// anything larger is its default develop, which is what 修图 shows, what the compare view takes as "before" and what the checks measure against
export const img = (id, look, size = 'sm') => `/img?id=${id}&k=${byId(id).key}&size=${size}&look=${look ? encodeURIComponent(JSON.stringify(pic(look))) : size === 'sm' ? 'emb' : 'default'}`
export const emb = (a, size) => `/img?id=${a.id}&k=${a.key}&size=${size}&look=emb`
// a preview is rendered on first request (seconds for a RAW, more when its disk was asleep): until it arrives its box says so, and says when it cannot be made
export const pending = (box, im) => { if (im.complete && im.naturalWidth) return; box.classList.add('rendering'); im.onload = () => box.classList.remove('rendering', 'failed'); im.onerror = () => box.classList.replace('rendering', 'failed') }
export const angleOf = l => l && l.p['finish.angle'] || 0
// the "before" picture, turned like the edit so the two line up: the default develop without a film (what the checks measure against), or the plain decode when S.flat
export const orig = (id, size, l) => img(id, null, size).replace(/default$/, S.flat ? 'orig' : 'default') + (angleOf(l) ? '&angle=' + angleOf(l) : '')
// a look's version: new edits are version 2 unless LightCraft is not there (S.st.lightcraft then says what is missing)
export const v2 = l => l ? l.v === 2 : !S.st.lightcraft
export const items = () => S.st.schema.flatMap(g => g.items)
// schema "when": which looks an item is shown for, and (keeps) which values a look may hold: the same rule as the daemon's look_of
// a Film Simulation (l.sim, one of Fujifilm's LUTs) is chosen like a film but has none of a film's controls, only its exposure
export const shows = (i, l) => i.when === 'v1' ? l.v !== 2 : i.when === 'v2' ? l.v === 2 : !i.when || (l.sim ? i.path === 'ev' : !!l.film && (i.when === 'film' || (i.when === 'scan') === !!l.scan))
export const tidy = l => { for (const i of items()) if (i.path in l.p && !(i.when === 'v1' ? l.v !== 2 : i.when === 'v2' ? l.v === 2 : !i.when || !!l.film && !l.sim)) delete l.p[i.path]; return l }
export const viewBox = c => c ? `inset(${c[1] * 100}% ${(1 - c[0] - c[2]) * 100}% ${(1 - c[1] - c[3]) * 100}% ${c[0] * 100}%)` : 'none'
export const lookName = l => { if (!l) return '没有效果'; if (!l.film) return '不过胶片'; const f = film(l.film); if (l.sim) return f.name; return f.name + (l.scan ? ' · ' + S.st.scanners[l.scanner] : ' → ' + (S.st.papers.find(p => p.id === l.print) || {}).name) }
// a line at the bottom for a few seconds; act = [label, fn] adds a button and keeps it up longer
export const toast = (m, act) => { const t = $('#toast'); t.textContent = m; if (act) t.append(Object.assign(el('button', { className: 'btn', textContent: act[0], style: 'margin-left:10px;padding:2px 10px' }), { onclick: act[1] })); t.hidden = false; clearTimeout(t._t); t._t = setTimeout(() => t.hidden = true, act ? 20000 : 6000) }
export async function api(path, body) {
  const r = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {})
  const j = await r.json(); if (!r.ok) throw new Error(j.error || r.statusText); return j
}
export const call = (path, body) => api(path, body).then(s => { S.st = s; return s }).catch(e => { toast(e.message); throw e })
export const stars = (a, on) => { const s = el('span', { className: 'stars' }); for (let i = 1; i <= 5; i++) { const x = el(i <= a.rating ? 'b' : 'span', { textContent: '★' }); x.style.cursor = 'pointer'; x.onclick = e => { e.stopPropagation(); on(a.rating === i ? 0 : i) }; s.append(x) } return s }
