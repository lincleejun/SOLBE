// 一键出图: the button in the selection bar, its progress, and the report panel (the photos that need a look first).
import { $, api, byId, call, el, img, S, toast, viewBox } from './core.js'
import { drawLib } from './library.js'
import { open } from './develop.js'

// the batch runs in the daemon; every finished photo moves the state's rev, so the event stream in main.js redraws the library and this panel
// also: black and white is kept as a second version of the photos it clearly suits; the edit stays the natural one
export async function oneclick(ids) {
  if (!ids.length) return
  try { await call('/api/auto', { ids, ratio: $('#autoRatio').value, also: ['bw'] }) } catch (e) { return }
  $('#autoPanel').hidden = false; drawLib()
}
// 同步: the reference's look on the other photos, or (one photo) on the frames shot with it; the same job, report and undo as 一键出图
export async function sync(ref, ids) {
  const to = ids.filter(i => i !== ref); let s
  try { s = await call('/api/sync', to.length ? { ref, ids: to } : { ref, series: true }) } catch (e) { return }
  toast(`正在把 ${byId(ref).name} 的效果同步到 ${s.syncing} 张；出图报告里有每张的情况，可以全部撤销`); $('#autoPanel').hidden = false; if (S.view === 'lib') drawLib()
}
// 黑白: three versions on each photo (黑白, 黑白 高调, 黑白 低调); the edit stays. Resolves when the batch is done, with the state loaded again
export async function bw(ids) {
  try { await call('/api/bw', { ids }) } catch (e) { return }
  if (S.view === 'lib') { $('#autoPanel').hidden = false; drawLib() }
  for (;;) { const j = (await api('/api/job')).auto; if (!j || !j.running) break; await new Promise(r => setTimeout(r, 400)) }
  return call('/api/state')
}
const rows = () => {            // the running or last batch in the order it reports (failed, to look at, done); else what the daemon kept about earlier ones
  const j = S.st.job.auto; if (j) return j.items.filter(x => byId(x.id))
  const order = { failed: 0, look: 1, done: 2 }
  return Object.entries(S.st.auto).map(([id, r]) => ({ ...r, id: +id })).filter(x => byId(x.id) && byId(x.id).path === x.path).sort((a, b) => order[a.state] - order[b.state] || a.name.localeCompare(b.name))
}
export function drawAuto() {
  const j = S.st.job.auto, busy = j && j.running, list = rows(), open_ = x => x.state !== 'done' && (busy || x.state === 'failed' || S.st.auto[x.id]), look = list.filter(open_).length, t = $('#autoToggle'), box = $('#autoPanel')
  t.hidden = !list.length && !busy; t.textContent = busy ? `${j.title || '一键出图'} ${j.done}/${j.total}…` : `出图报告${look ? `（${look} 张要看）` : ''}`
  const b = $('#selbar [data-act="oneclick"]'); b.disabled = !!busy; b.textContent = busy ? `出图中 ${j.done}/${j.total}` : '一键出图'
  if (box.hidden) return
  const undoable = list.filter(x => S.st.auto[x.id]).map(x => x.id), noisy = list.filter(x => byId(x.id).wants).map(x => x.id)
  const act = (text, fn, title) => { const k = el('button', { className: 'btn', textContent: text, title: title || '' }); k.onclick = fn; return k }
  box.replaceChildren(el('h3', { textContent: j && j.title || '一键出图' }),
    el('p', { className: 'say dim', textContent: busy ? `正在做：${j.done}/${j.total}，做完一张这里多一行` : j ? j.say : `${list.length} 张出过图，${look} 张需要你看一眼` }),
    el('div', { className: 'acts' },
      look ? act(`选中要看的 ${look} 张`, () => { S.sel = new Set(list.filter(open_).map(x => x.id)); drawLib() }) : null,
      noisy.length && !busy ? act(`DxO 降噪 ${noisy.length} 张`, () => call('/api/denoise', { ids: noisy }).then(() => { toast(`已排队 ${noisy.length} 张，一次一张；好一张换一张，裁切和蒙版会跟着换`); drawAuto() }), '这些是 ISO 800 以上、还没降噪的 RAW。DxO PureRAW 在后台一张一张做，每张十几秒') : null,
      undoable.length && !busy ? act('全部撤销', () => undo(undoable), '每张回到这之前的样子') : null,
      act('关闭', () => { box.hidden = true })),
    ...list.map(x => {
      const a = byId(x.id), kept = S.st.auto[x.id], pic = el('img', { src: img(a.id, a.edit), loading: 'lazy', alt: x.name }); pic.style.objectViewBox = viewBox(a.edit && a.edit.crop)
      const it = el('div', { className: 'it ' + x.state, title: '单击在图库里选中，双击打开修图' }, pic, el('div', {}, el('b', { textContent: x.name }),
        ...(x.why || []).map(w => el('p', { className: 'why', textContent: w })), el('p', { className: 'dim', textContent: x.line || '' }), (x.also || []).length ? el('p', { className: 'why', textContent: `另有一个版本可选：${x.also.join('、')}` }) : null,
        busy || x.state === 'failed' ? null : !kept ? el('p', { className: 'dim', textContent: '（已撤销）' }) : JSON.stringify(kept.look) !== JSON.stringify(a.edit) ? el('p', { className: 'dim', textContent: '（之后改过）' }) : null))
      it.onclick = () => { S.sel = new Set([x.id]); S.cur = S.anchor = x.id; drawLib(); const c = $(`.cell[data-id="${x.id}"]`); if (c) c.scrollIntoView({ block: 'nearest' }) }
      it.ondblclick = () => open(x.id)
      return it
    }))
}
async function undo(ids) { const s = await call('/api/auto/undo', { ids }); toast(`还原了 ${s.undone} 张` + (s.changed ? `，${s.changed} 张之后改过，没有动` : '')); drawLib() }
$('#autoToggle').onclick = () => { $('#autoPanel').hidden = !$('#autoPanel').hidden; drawAuto() }
