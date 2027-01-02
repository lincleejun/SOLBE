import { $, byId, call, el, film, img, pending, S, strip, toast, v2, viewBox } from './core.js'
import { carry, edit, flush, setFilm } from './develop.js'
import { browse } from './dialogs.js'
import { bw } from './auto.js'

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
  // versions of this photo: directions kept side by side, each a snapshot. Clicking one makes it the edit (one undo step); the edit is what 图库 shows and what is checked and exported
  const vName = el('input', { type: 'text', placeholder: S.L ? '版本名，例如 自然、低调、黑白' : '先做出一个效果', style: 'flex:1;min-width:0', disabled: !S.L, ariaLabel: '版本名' }), keep = el('button', { className: 'btn', textContent: '存为版本', disabled: !S.L, title: '把现在的效果留一份在这张照片上。名字和已有的版本一样，就更新那个版本' })
  // after a save the edit is taken as the daemon stored it (its canonical form), so the new version reads as the one in use
  const vdo = async body => { await flush(); await call('/api/version', { id: S.cur, ...body }); if ('save' in body) S.L = structuredClone(byId(S.cur).edit); else carry(); drawFilms() }
  keep.onclick = () => vdo({ save: vName.value }); vName.onkeydown = e => { if (e.key === 'Enter') keep.click() }
  const mono = el('button', { className: 'btn', textContent: '出黑白三版', title: '给这张做三个黑白版本：黑白、黑白 高调、黑白 低调。通道混合会把主体和背景的灰度拉开，黑白两端拉到位；裁切、拉直和白平衡用这张自己的。现在的效果不动，点版本才换' })
  mono.onclick = async () => { mono.disabled = true; mono.textContent = '在做黑白…'; await flush(); const id = S.cur, s = await bw([id]); if (!s || S.cur !== id) return; carry(); const x = (s.job.auto.items || []).find(x => x.id === id); if (x) toast([x.line, ...(x.why || [])].join('；')); drawFilms() }
  box.append(el('h2', { textContent: '这张的版本' }), el('div', { style: 'display:flex;gap:6px;margin:0 0 6px' }, vName, keep, mono))
  if (a.versions.length) {
    const grid = el('div', { className: 'grid2' }), canon = o => JSON.stringify(o, (k, v) => v && typeof v === 'object' && !Array.isArray(v) ? Object.fromEntries(Object.entries(v).sort()) : v), now = v => !!S.L && canon(v.look) === canon(S.L)
    a.versions.forEach((v, n) => {
      const del = el('button', { className: 'x', textContent: '×', title: '删除这个版本', ariaLabel: '删除版本 ' + v.name }); del.onclick = e => { e.stopPropagation(); vdo({ delete: n }) }
      const c = card(v.look, v.name, now(v) ? '现在用的就是它' : stock(v.look), now(v), () => now(v) || edit(() => { S.L = structuredClone(v.look) }, true), del); c.firstChild.style.objectViewBox = viewBox(v.look.crop); grid.append(c)
    })
    box.append(grid, el('p', { className: 'dim', style: 'margin:6px 2px 0;font-size:12px', textContent: (a.versions.some(now) ? '' : '现在的效果还没存成版本。') + '点一个版本就换成它（⌘Z 撤回）；图库、检查和导出用的始终是现在的效果。版本存下后不会自己变，要更新就用同一个名字再存一次。' }))
  } else box.append(el('p', { className: 'dim', style: 'margin:0 2px;font-size:12px', textContent: '同一张照片可以留几个方向（自然、低调、黑白），随时切换；图库、检查和导出用的是切到的那个。' }))
  // 交付裁切: named crops kept beside the edit (asset.crops), one per delivery shape; clicking one makes it the edit's crop, the export can send one file per crop
  const said = r => Object.entries(r.shapes).map(([n, v]) => `${n} ${v.state === 'ok' ? `${v.px[0]}×${v.px[1]}` : '不行'}${v.why ? '（' + v.why + '）' : ''}`).join('；')
  const reframe = async body => { await flush(); const s = await call('/api/reframe', body); carry(); if (s.reframe) toast(s.reframe[S.cur].error || said(s.reframe[S.cur])); drawFilms() }
  const four = el('button', { className: 'btn', textContent: '出四种比例', title: '围着主体裁出 3:2、16:9、4:5、1:1 四个交付裁切，每个都查过有没有切到主体；装不下主体的比例不留，会告诉你。它们存在这张照片上，不改现在的裁切' }); four.onclick = () => reframe({ ids: [S.cur] })
  const cName = el('input', { type: 'text', placeholder: '名字，例如 4:5', style: 'flex:1;min-width:0', ariaLabel: '裁切名' }), cKeep = el('button', { className: 'btn', textContent: '存现在的裁切', title: '把现在的裁切用这个名字存成交付裁切；同名的会被换掉。先点一个交付裁切、用裁切工具改好，再用同一个名字存回去' })
  cKeep.onclick = () => cName.value.trim() ? reframe({ id: S.cur, save: cName.value }) : toast('先写一个名字，例如 4:5'); cName.onkeydown = e => { if (e.key === 'Enter') cKeep.click() }
  box.append(el('h2', { textContent: '交付裁切' }), el('div', { style: 'display:flex;gap:6px;margin:0 0 6px' }, four, cName, cKeep))
  if (Object.keys(a.crops).length) {
    const grid = el('div', { className: 'grid2' }), full = c => c.every((v, i) => v === [0, 0, 1, 1][i]), now = c => JSON.stringify(S.L && S.L.crop || [0, 0, 1, 1]) === JSON.stringify(c)
    for (const [n, c] of Object.entries(a.crops)) {
      const del = el('button', { className: 'x', textContent: '×', title: '不要这个裁切', ariaLabel: '删除裁切 ' + n }); del.onclick = e => { e.stopPropagation(); reframe({ id: S.cur, drop: n }) }
      const k = card(S.L, n, now(c) ? '现在用的就是它' : '点一下用它', now(c), () => edit(() => { S.L = S.L || { v: 2, film: null, p: {} }; if (full(c)) delete S.L.crop; else S.L.crop = [...c] }, true), del); k.firstChild.style.objectViewBox = viewBox(c); grid.append(k)
    }
    box.append(grid, el('p', { className: 'dim', style: 'margin:6px 2px 0;font-size:12px', textContent: '交付裁切只记位置，效果始终是现在的效果。导出时勾“每个交付裁切各导出一张”，一张照片就出这几个比例。拉直改过以后重新出一次。' }))
  }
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
  for (const g of ['富士模拟', '负片', '电影卷', '反转片']) {
    const grid = el('div', { className: 'grid2' })
    for (const f of S.st.films.filter(f => f.group === g)) {
      const look = f.sim ? { ...ver, film: f.id, sim: true, ev: S.L && S.L.ev || 0, ...mine } : { ...ver, film: f.id, ev: S.L && S.L.ev || 0, mm: S.L && S.L.mm || 35, ...mine, scan: f.positive }
      grid.append(card(look, f.name, f.note, S.L && f.id === S.L.film, () => setFilm(f.id), rank(f.id) ? el('span', { className: 'rank', textContent: 'AI ' + rank(f.id) }) : null))
    }
    if (grid.children.length) box.append(el('h2', { textContent: g === '富士模拟' ? '富士 Film Simulation（官方 LUT）' : '胶片 · ' + g }), grid)          // the simulations are there only when their LUT files are
  }
  box.scrollTop = top
}
