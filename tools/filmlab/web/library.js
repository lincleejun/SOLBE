// 图库: the grid, filters, selection, the bar for the selection, and the header.
import { $, $$, call, el, film, img, pending, S, stars, toast, viewBox } from './core.js'
import { drawStrip, open } from './develop.js'
import { chatVisible, drawChat, pollAI } from './tab-ai.js'
import { browse } from './dialogs.js'
import { ensure, problem } from './checks.js'
import { bw, drawAuto, oneclick, sync } from './auto.js'
import { countText, drawBursts, rateNow, scoreBar, undecided } from './cull.js'
import { drawCompare } from './compare.js'

export function shown() {
  const r = +$('#fRating').value, f = $('#fFlag').value, e = $('#fEdit').value, q = $('#fText').value.trim().toLowerCase(), s = $('#fSort').value
  const list = S.st.assets.filter(a => a.rating >= r && (f === 'all' || (f === 'pick' && a.flag === 1) || (f === 'none' && a.flag === 0) || (f === 'keep' && a.flag >= 0) || (f === 'rej' && a.flag === -1) || (f === 'open' && undecided(a)))
    && (e === 'all' || (e === 'bad' ? !!problem(a) : (e === 'yes') === !!a.edit)) && (!q || [a.name, a.meta.camera, a.meta.lens, a.edit && a.edit.film].join(' ').toLowerCase().includes(q)))
  if (s === 'date') list.sort((a, b) => (a.meta.date || '').localeCompare(b.meta.date || '') || a.name.localeCompare(b.name))
  if (s === 'rating') list.sort((a, b) => b.rating - a.rating || a.name.localeCompare(b.name))
  return list
}
export const targets = () => S.sel.size ? [...S.sel] : []
export function drawLib() {
  const list = shown(), g = $('#grid'); g.replaceChildren()
  if (!S.st.assets.length) g.append(el('div', { id: 'empty' }, el('h1', { textContent: S.st.projects.length ? '这个项目还是空的' : '先导入一些照片' }),
    el('p', { textContent: '原片留在原地，不会被改动。' }), Object.assign(el('button', { className: 'btn primary', textContent: '导入照片…' }), { onclick: () => $('#importBtn').click() })))
  if (S.byBurst && S.st.assets.length) drawBursts(list, g); else for (const a of list) g.append(cell(a, list))
  const bad = S.st.assets.filter(problem).length
  $('#count').textContent = `${list.length} / ${S.st.assets.length} 张 · 已修 ${S.st.assets.filter(a => a.edit).length}` + (bad ? ` · 有问题 ${bad}` : '') + countText()
  drawSel(); drawAuto(); drawCompare(); ensure(S.st.assets, () => S.view === 'lib' && drawLib())
}
// one photo of the grid; list is what a shift-click run goes through
export function cell(a, list) {
  const c = el('div', { className: 'cell' + (S.sel.has(a.id) ? ' sel' : '') + (a.flag === -1 ? ' rej' : ''), title: [a.name, a.meta.camera, a.meta.lens, a.meta.mm && a.meta.mm + 'mm', a.meta.iso && 'ISO ' + a.meta.iso, a.meta.date].filter(Boolean).join('\n') })
  const pic = el('img', { className: 'pic', src: img(a.id, a.edit), loading: 'lazy', alt: a.name, draggable: false }); pic.style.objectViewBox = viewBox(a.edit && a.edit.crop); pending(c, pic)
  c.append(...[pic, scoreBar(a)].filter(Boolean), el('div', { className: 'meta' }, el('span', { className: 'name', textContent: a.name }), stars(a, n => rateNow([a.id], { rating: n })),
    el('span', { className: 'film', textContent: !a.edit ? '未修' : a.edit.film ? film(a.edit.film).name : '不过胶片' })))
  if (a.flag) c.append(el('span', { className: 'flag ' + (a.flag > 0 ? 'p' : 'x'), textContent: a.flag > 0 ? '留用' : '淘汰' }))
  if (a.dxo && a.dxo.on) c.append(el('span', { className: 'flag dn', textContent: 'DxO', title: '用的是 DxO 降噪后的 DNG' }))
  if (problem(a)) c.append(el('span', { className: 'flag x prob', textContent: '有问题', title: problem(a) }))
  c.onclick = e => {
    if (e.shiftKey && S.anchor != null) { const ids = list.map(x => x.id), i = ids.indexOf(S.anchor), j = ids.indexOf(a.id); for (const id of ids.slice(Math.min(i, j), Math.max(i, j) + 1)) S.sel.add(id) }
    else if (e.metaKey || e.ctrlKey) { S.sel.has(a.id) ? S.sel.delete(a.id) : S.sel.add(a.id); S.anchor = a.id }
    else { S.sel = new Set([a.id]); S.anchor = a.id }
    S.cur = a.id; drawSel()
  }
  c.ondblclick = () => open(a.id)
  c.dataset.id = a.id; return c
}
export function drawSel() {
  for (const c of $$('.cell')) c.classList.toggle('sel', S.sel.has(+c.dataset.id))
  $('#selbar').hidden = !S.sel.size; $('#selN').textContent = `已选 ${S.sel.size} 张`
  $('#selPreset').replaceChildren(el('option', { value: '', textContent: S.st.presets.length ? '套用预设…' : '还没有预设' }), ...S.st.presets.map(p => el('option', { value: p.id, textContent: p.name })), ...S.st.builtins.map((p, i) => el('option', { value: 'b' + i, textContent: p.name + '（内置）' })))
  $('#selPreset').options[0].textContent = '套用预设…'
  drawHead()
}
export function drawHead() {
  $('#project').replaceChildren(...S.st.projects.map(p => el('option', { value: p.id, textContent: `${p.name}（${p.count}）`, selected: p.id === S.st.project })), el('option', { value: 'new', textContent: '＋ 导入到新项目…' }), S.st.project ? el('option', { value: 'manage', textContent: '管理当前项目…' }) : null)
  $('#vLib').className = S.view === 'lib' ? 'on' : ''; $('#vDev').className = S.view === 'dev' ? 'on' : ''
  const x = S.st.job.export, n = S.sel.size
  $('#exportBtn').textContent = x && x.running ? `导出中 ${x.done}/${x.total}` : n ? `导出（${n}）` : '导出'
  $('#exportBtn').disabled = !!(x && x.running) || !S.st.assets.length
  $('#aiToggle').classList.toggle('on', chatVisible()); drawChat()
}
$('#selbar').onclick = async e => {
  const act = e.target.dataset.act, ids = targets(); if (!act) return
  if (act === 'none') { S.sel.clear(); return drawSel() }
  if (act === 'paste') { if (!S.clip) return toast('先在修图里复制一个效果（⌘C）'); await call('/api/edit', { ids, patch: { v: 1, ...S.clip } }) }
  if (act === 'clear') await call('/api/edit', { ids, look: null })
  if (act === 'pick' || act === 'rej') return rateNow(ids, { flag: act === 'pick' ? 1 : -1 })
  if (act === 'remove') { await call('/api/remove', { ids }); S.sel.clear() }
  if (act === 'oneclick') return oneclick(ids)
  if (act === 'bw') return bw(ids)
  if (act === 'sync') return sync(S.sel.has(S.cur) ? S.cur : ids[0], ids)
  if (act === 'auto') { await call('/api/ai/auto', { ids }); return pollAI() }
  if (act === 'match') return browse('ref')
  drawLib()
}
$('#selPreset').onchange = async e => { const v = e.target.value, p = v[0] === 'b' ? S.st.builtins[+v.slice(1)] : S.st.presets.find(p => p.id === +v); if (!p) return; await call('/api/edit', { ids: targets(), patch: { v: 1, ...p.look } }); drawLib() }      // a whole look: the result has its version
for (const id of ['fRating', 'fFlag', 'fEdit', 'fSort']) $('#' + id).onchange = () => S.view === 'lib' ? drawLib() : drawStrip()
$('#fText').oninput = () => S.view === 'lib' ? drawLib() : drawStrip()
