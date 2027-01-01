// Culling in 图库: bursts as stacks, the open burst with its frames, score bars, the counts, the job's progress, and the keys.
// Flags and stars set here show at once and go to the daemon behind the page's back (a state answer for thousands of photos is a megabyte).
import { $, api, call, el, S, toast } from './core.js'
import { cell, drawLib, drawSel, shown } from './library.js'
import { cmpKey, openCompare } from './compare.js'

// lookups that live as long as one state answer
export const assetOf = id => (S.st.assets.byId ||= new Map(S.st.assets.map(a => [a.id, a]))).get(id)
export const burstOf = id => (S.st.bursts.byId ||= new Map(S.st.bursts.flatMap(b => b.ids.map(i => [i, b])))).get(id)
const flags = b => b.ids.map(i => assetOf(i).flag)
export const decided = b => { const f = flags(b); return f.includes(1) || f.every(v => v === -1) }       // a frame is kept, or all are rejected
export const undecided = a => { const b = burstOf(a.id); return !b || !decided(b) }
export const clock = t => new Date(t * 1000).toLocaleTimeString('zh-CN', { hour12: false })
const WORDS = { none: '没找到主体', cut: '主体切边', soft: '偏虚' }
// the frame a burst is shown by: the one kept, else the best proposal that is on screen
export const face = (b, ids = b.ids) => b.ids.find(i => assetOf(i).flag === 1 && ids.includes(i)) || b.best.find(i => ids.includes(i))

export function countText() {
  const A = S.st.assets, B = S.st.bursts; if (!A.length) return ''
  const k = A.filter(a => a.flag === 1).length, x = A.filter(a => a.flag === -1).length
  return ` · 留用 ${k} · 淘汰 ${x} · 未定 ${A.length - k - x}` + (B.length ? ` · 未定连拍 ${B.filter(b => !decided(b)).length}/${B.length}` : '')
}
// the bar under a picture: this frame's detail on the subject against the best of its burst
export function scoreBar(a) {
  const c = a.cull, b = burstOf(a.id); if (!c || c.rel == null || !b || !b.scored) return null
  const best = b.best[0] === a.id, bar = el('div', { className: 'score' + (best ? ' best' : '') + (c.flags.length ? ' weak' : ''), title: `清晰度：本组最好的 ${Math.round(c.rel * 100)}%` + (best ? '（建议留这张）' : '') }, el('i'))
  bar.firstChild.style.width = Math.max(c.rel * 100, 3) + '%'
  bar.append(el('span', { textContent: [best && '建议', ...c.flags.map(f => WORDS[f])].filter(Boolean).join(' · ') }))
  return bar
}

export function drawBursts(list, g) {
  const on = new Set(list.map(a => a.id)), B = S.st.bursts
  if (!B.length) return g.append(el('div', { id: 'empty' }, el('p', { textContent: '还在读拍摄时间，稍等几秒…' })))
  for (const b of B) {
    const ids = b.ids.filter(i => on.has(i)); if (!ids.length) continue
    const f = flags(b), k = f.filter(v => v === 1).length, x = f.filter(v => v === -1).length
    const twin = B.some(o => o !== b && o.group === b.group)        // neighbouring bursts of the same subject in the same pose share a group
    const info = `${clock(b.t0)} · ${(b.t1 - b.t0).toFixed(1)} 秒 · ${b.ids.length} 张` + (k ? ` · 留 ${k}` : '') + (x ? ` · 汰 ${x}` : '') + (b.soft ? ' · 整组偏虚' : '') + (twin ? ` · 同姿态组 ${b.group}` : '')
    if (!S.open.has(b.n) && !b.ids.includes(S.cur)) {                 // a stack: the burst by its best frame
      const a = assetOf(face(b, ids)), c = cell(a, list); c.classList.add('stack'); c.classList.toggle('done', decided(b))
      c.querySelector('.meta').replaceChildren(el('span', { className: 'name', textContent: `${b.n} · ${info}` }))
      c.append(el('span', { className: 'n', textContent: b.ids.length }))
      c.onclick = () => { S.cur = a.id; S.sel = new Set([a.id]); S.anchor = a.id; drawLib(); look() }
      c.ondblclick = null; g.append(c); continue
    }
    const act = (text, title, fn) => Object.assign(el('button', { className: 'btn', textContent: text, title }), { onclick: fn })
    g.append(el('div', { className: 'burst' + (decided(b) ? ' done' : '') },
      el('div', { className: 'bhead' }, el('b', { textContent: `连拍 ${b.n}` }), el('span', { className: 'dim', textContent: info + (b.scored ? '' : ' · 还没评分') }), el('span', { style: 'flex:1' }),
        act('对比 C', '并排放大看这一组（C）', () => openCompare()), act('只留这张 K', '留用选中的这张，这一组其余的都淘汰，然后去下一组（K）。想留两张：两张都按 P，再按 N', () => keepOnly()), act('整组淘汰 ⇧X', '这一组一张都不要，然后去下一组（Shift+X）', () => keepOnly(true)),
        act('下一组 N', '下一组连拍（N 或 ↓；Shift+N 或 ↑ 回上一组）', () => goBurst(1)), act('收起', '', () => { S.open.delete(b.n); if (b.ids.includes(S.cur)) { S.cur = null; S.sel.clear() } drawLib() })),
      el('div', { className: 'bframes' }, ...ids.map(i => cell(assetOf(i), list)))))
  }
}
const look = () => { const c = $(`.cell[data-id="${S.cur}"]`), p = c && c.closest('.burst'); (p || c) && (p || c).scrollIntoView({ block: 'nearest' }); c && c.scrollIntoView({ block: 'nearest', inline: 'nearest' }) }
function pickOne(id, redraw) { S.cur = id; S.sel = new Set([id]); S.anchor = id; if (redraw) drawLib(); else drawSel(); look() }

// flags and stars: on the page now, to the daemon one after another
let chain = Promise.resolve()
export function rateNow(ids, patch) {
  for (const id of ids) Object.assign(assetOf(id), patch)
  S.posting++; chain = chain.then(() => api('/api/rate', { ids, ...patch, brief: true })).then(r => { S.st.rev = Math.max(S.st.rev, r.rev) }, e => toast('没存上：' + e.message)).finally(() => S.posting--)
  drawLib()
}
// bursts that have a frame on screen, and the one the current photo is in
const visible = () => { const on = new Set(shown().map(a => a.id)); return S.st.bursts.filter(b => b.ids.some(i => on.has(i))) }
export function goBurst(d) {
  const B = visible(), cur = burstOf(S.cur); if (!B.length) return
  const i = B.indexOf(cur), n = B[i < 0 ? 0 : Math.min(Math.max(i + d, 0), B.length - 1)]
  if (n === cur) return toast(d > 0 ? '已经是最后一组' : '已经是第一组')
  const on = new Set(shown().map(a => a.id)); pickOne(face(n, n.ids.filter(i => on.has(i))), true)
}
// K: keep the current frame and reject the rest of its burst; with none (Shift+X) the whole burst is rejected. Then on to the next burst.
export function keepOnly(none) {
  const b = burstOf(S.cur); if (!b) return
  const B = visible(), next = B[B.indexOf(b) + 1], rest = b.ids.filter(i => none === true || i !== S.cur)
  for (const i of rest) assetOf(i).flag = -1                           // one request for the rest, one for the keeper
  S.posting++; chain = chain.then(() => api('/api/rate', { ids: rest, flag: -1, brief: true })).then(r => { S.st.rev = Math.max(S.st.rev, r.rev) }, e => toast('没存上：' + e.message)).finally(() => S.posting--)
  if (none === true) drawLib(); else rateNow([S.cur], { flag: 1 })
  if (next) { const on = new Set(shown().map(a => a.id)), ids = next.ids.filter(i => on.has(i)); pickOne(face(next, ids.length ? ids : next.ids), true) } else toast('最后一组也定了')
}
function moveIn(d) {
  const b = burstOf(S.cur), on = new Set(shown().map(a => a.id)), ids = b.ids.filter(i => on.has(i)), i = ids.indexOf(S.cur)
  pickOne(ids[Math.min(Math.max(i + d, 0), ids.length - 1)])
}
// keys of 图库 that belong to culling; true when the key was taken
export function cullKey(e) {
  const k = e.key.length === 1 ? e.key.toLowerCase() : e.key
  if (S.view !== 'lib') return false
  if (e.metaKey || e.ctrlKey || e.altKey) return !!S.cmp          // no shortcut reaches the photo under the compare view
  if (S.cmp) return cmpKey(e, k)
  const ids = [...S.sel]
  if (/^[0-5]$/.test(k) && ids.length) return rateNow(ids, { rating: +k }), true
  if (k === 'x' && e.shiftKey && burstOf(S.cur)) return keepOnly(true), true
  if ('pxu'.includes(k) && ids.length) return rateNow(ids, { flag: { p: 1, x: -1, u: 0 }[k] }), true
  if (S.cur == null || !burstOf(S.cur)) return false
  if (k === 'c') return openCompare(), true
  if (k === 'k') return keepOnly(), true
  if (k === 'n' || k === 'Tab') return e.preventDefault(), goBurst(e.shiftKey ? -1 : 1), true
  if (!S.byBurst) return false
  if (k === 'ArrowLeft' || k === 'ArrowRight') return e.preventDefault(), moveIn(k === 'ArrowRight' ? 1 : -1), true
  if (k === 'ArrowUp' || k === 'ArrowDown') return e.preventDefault(), goBurst(k === 'ArrowDown' ? 1 : -1), true
  return false
}

// "预览 812/2248" beside the filters while the job runs; the state is reloaded by the event stream when the job says so
export function drawJob(j) {
  const s = $('#cullJob'); s.hidden = !(j && j.running)
  if (j && j.running) s.textContent = `${{ 读取: '读拍摄信息', 预览: '预览', 评分: '找主体、评清晰度' }[j.stage] || j.stage} ${j.done}/${j.total}`
}
// handlers of the burst controls; called once from main.js
export function wireCull() {
  $('#byBurst').onclick = () => { if (!S.st) return; S.byBurst = !S.byBurst; $('#byBurst').classList.toggle('on', S.byBurst); $('#gapBox').hidden = !S.byBurst; $('#gap').value = S.st.cull_gap; drawLib(); look() }
  $('#gap').onchange = async e => { await call('/api/cull', { gap: Math.max(+e.target.value || 2, .02) }); drawLib() }
}
