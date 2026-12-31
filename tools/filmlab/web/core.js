// Shared by every module: DOM helpers, the page state S, the stage view V, URLs of previews, the API.
export const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)]
export const el = (t, a = {}, ...kids) => { const e = Object.assign(document.createElement(t), a); e.append(...kids.filter(k => k != null)); return e }
// What the page knows right now. Other modules read and write these through S (an imported binding cannot be assigned).
export const S = {
  st: null,                                   // the daemon's state: projects, assets, presets, films, schema, jobs, chat
  view: 'lib', sel: new Set(), cur: null, anchor: null,      // library or develop; selected ids; the current photo; where a shift-click run starts
  clip: null, tab: 'films',                   // the copied look; the open right-hand tab
  L: null, defs: {}, undo: [],                // develop: the look being edited, that stock's defaults, earlier looks as JSON
  saveT: null, drawT: null, fullT: null,      // timers: save, redraw of the 风格 cards, loading the full-size render
  cropping: null,                             // { box } while the crop tool is open
  checks: {},                                 // photo key + look -> { level, why }: verdicts of /api/check seen so far
  byBurst: false, open: new Set(), cmp: null, // 图库 grouped by burst; bursts opened by hand (their n); the compare view while it is up
  cmpN: 2,                                    // frames side by side in the compare view
  posting: 0,                                 // culling flags on their way to the daemon: the page already shows them
}
export const V = { z: 1, x: 0, y: 0, split: 0, ar: 1.5 }

export const film = id => S.st.films.find(f => f.id === id), byId = id => S.st.assets.find(a => a.id === id)
export const strip = l => { if (!l) return null; const { crop, ...r } = l; return r }                      // previews are rendered uncropped
// k names the photo itself: the browser caches by URL, and an id can come to mean another photo after a removal
// a thumbnail of a photo without an edit is the camera's own picture (look=emb), not a develop: thousands of them must be there at once
export const img = (id, look, size = 'sm') => `/img?id=${id}&k=${byId(id).key}&size=${size}&look=${look ? encodeURIComponent(JSON.stringify(strip(look))) : size === 'sm' ? 'emb' : 'orig'}`
export const emb = (a, size) => `/img?id=${a.id}&k=${a.key}&size=${size}&look=emb`
// a preview is rendered on first request (seconds for a RAW, more when its disk was asleep): until it arrives its box says so, and says when it cannot be made
export const pending = (box, im) => { if (im.complete && im.naturalWidth) return; box.classList.add('rendering'); im.onload = () => box.classList.remove('rendering', 'failed'); im.onerror = () => box.classList.replace('rendering', 'failed') }
export const angleOf = l => l && l.p['finish.angle'] || 0
export const orig = (id, size, l) => img(id, null, size) + (angleOf(l) ? '&angle=' + angleOf(l) : '')      // turned like the edit, so the two line up
export const viewBox = c => c ? `inset(${c[1] * 100}% ${(1 - c[0] - c[2]) * 100}% ${(1 - c[1] - c[3]) * 100}% ${c[0] * 100}%)` : 'none'
export const lookName = l => { if (!l) return '没有效果'; const f = film(l.film); return f.name + (l.scan ? ' · ' + S.st.scanners[l.scanner] : ' → ' + (S.st.papers.find(p => p.id === l.print) || {}).name) }
export const toast = m => { const t = $('#toast'); t.textContent = m; t.hidden = false; clearTimeout(t._t); t._t = setTimeout(() => t.hidden = true, 6000) }
export async function api(path, body) {
  const r = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {})
  const j = await r.json(); if (!r.ok) throw new Error(j.error || r.statusText); return j
}
export const call = (path, body) => api(path, body).then(s => { S.st = s; return s }).catch(e => { toast(e.message); throw e })
export const stars = (a, on) => { const s = el('span', { className: 'stars' }); for (let i = 1; i <= 5; i++) { const x = el(i <= a.rating ? 'b' : 'span', { textContent: '★' }); x.style.cursor = 'pointer'; x.onclick = e => { e.stopPropagation(); on(a.rating === i ? 0 : i) }; s.append(x) } return s }
