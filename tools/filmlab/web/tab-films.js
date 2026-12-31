import { $, byId, call, el, film, img, pending, S, strip, v2 } from './core.js'
import { carry, edit, flush, setFilm } from './develop.js'
import { browse } from './dialogs.js'

// 风格: your presets, the built-in starting points and the bare stocks, all as the same kind of card on this photo
function card(look, title, note, on, pick, extra) {
  const c = el('div', { className: 'card' + (on ? ' on' : ''), title: title + (note ? '：' + note : ''), role: 'button', tabIndex: 0 },
    el('img', { src: img(S.cur, look), loading: 'lazy', alt: title }), el('span', { className: 't' }, el('b', { textContent: title }), el('span', { textContent: note || ' ' })))
  pending(c, c.firstChild); c.style.cursor = 'pointer'; c.onclick = pick; c.onkeydown = e => { if (e.key === 'Enter') pick() }
  if (extra) c.append(extra); return c
}
const same = (a, b) => JSON.stringify(strip(a)) === JSON.stringify(strip(b))
const stock = l => l.film ? film(l.film).name : '不过胶片'
const usePreset = p => edit(() => { S.L = { ...structuredClone(p.look), ...(S.L && S.L.crop ? { crop: S.L.crop } : {}) } }, true)
export function drawFilms() {
  const a = byId(S.cur), rank = id => a.ai ? a.ai.picks.findIndex(p => p.film === id) + 1 : 0, box = $('#films'), top = box.scrollTop; box.replaceChildren()
  const name = el('input', { type: 'text', placeholder: S.L ? '给现在的效果起个名字' : '先选一个风格', style: 'flex:1;min-width:0', disabled: !S.L }), save = el('button', { className: 'btn', textContent: '存为预设', disabled: !S.L })
  save.onclick = async () => { flush(); await call('/api/preset', { name: name.value, look: S.L }); carry(); drawFilms() }
  name.onkeydown = e => { if (e.key === 'Enter') save.click() }
  const ref = el('button', { className: 'btn', textContent: '追色…', title: '选一张参考图，自动挑胶片（或不过胶片）并调曝光、色温、对比、饱和去贴近它的整体色调' }); ref.onclick = () => browse('ref')
  box.append(el('div', { style: 'display:flex;gap:6px;margin:10px 0 2px' }, name, save, ref))
  if (S.st.lightcraft) box.append(el('p', { className: 'dim warn', textContent: S.st.lightcraft }))
  if (S.st.presets.length) {
    const grid = el('div', { className: 'grid2' })
    for (const p of S.st.presets) {
      const del = el('button', { className: 'x', textContent: '×', title: '删除这个预设', ariaLabel: '删除预设 ' + p.name })
      del.onclick = async e => { e.stopPropagation(); await call('/api/preset', { id: p.id, delete: true }); carry(); drawFilms() }
      grid.append(card(p.look, p.name, stock(p.look), S.L && same(p.look, S.L), () => usePreset(p), del))
    }
    box.append(el('h2', { textContent: '我的预设' }), grid)
  }
  const starts = el('div', { className: 'grid2' })
  for (const p of S.st.builtins) starts.append(card(p.look, p.name, stock(p.look), S.L && same(p.look, S.L), () => usePreset(p)))
  if (!S.st.lightcraft) box.append(el('h2', { textContent: '内置起点' }), starts)
  const mine = S.L ? { p: S.L.p, ...(S.L.masks ? { masks: S.L.masks } : {}) } : { p: {} }, ver = v2(S.L) ? { v: 2 } : {}        // each stock below with your current adjustments
  if (!S.st.lightcraft) box.append(el('h2', { textContent: '不过胶片' }), el('div', { className: 'grid2' }, card({ v: 2, film: null, ...mine }, '不过胶片', '只显影，保留现在的调整', S.L && S.L.v === 2 && !S.L.film, () => setFilm(null))))
  for (const g of ['负片', '电影卷', '反转片']) {
    const grid = el('div', { className: 'grid2' })
    for (const f of S.st.films.filter(f => f.group === g)) {
      const look = { ...ver, film: f.id, ev: S.L && S.L.ev || 0, mm: S.L && S.L.mm || 35, ...mine, scan: f.positive }
      grid.append(card(look, f.name, f.note, S.L && f.id === S.L.film, () => setFilm(f.id), rank(f.id) ? el('span', { className: 'rank', textContent: 'AI ' + rank(f.id) }) : null))
    }
    box.append(el('h2', { textContent: '胶片 · ' + g }), grid)
  }
  box.scrollTop = top
}
