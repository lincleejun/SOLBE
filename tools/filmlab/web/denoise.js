// 高质量降噪 (DxO PureRAW): the buttons in 图库 and 修图, the job's progress, and the switch between the denoised DNG and the original.
import { $, api, byId, call, S, toast } from './core.js'
import { drawLib, targets } from './library.js'
import { drawDev, loadDefs } from './develop.js'

let was = false
// labels follow the job and the current photo; called with every event of the daemon and after every state load
export function drawDn(j) {
  if (j !== undefined) S.st.job.denoise = j; else j = S.st.job.denoise           // an event of the daemon brings the job; everything else reads the state
  const run = !!(j && j.running), want = S.st.assets.filter(a => a.wants).length, a = byId(S.cur), b = $('#dnBtn')
  $('#dnAuto').textContent = run ? `降噪中 ${j.done}/${j.total}` : `降噪 ISO 800 以上（${want}）`; $('#dnAuto').disabled = !want
  $('#dnSel').textContent = run ? `DxO 降噪中 ${j.done}/${j.total}` : 'DxO 降噪'
  if (was && !run && j) { const r = Object.values(j.results), n = s => r.filter(x => x.state === s), skip = n('skipped'), bad = n('failed')
    toast(`降噪完成 ${n('done').length} 张` + (skip.length ? `，跳过 ${skip.length} 张（${skip[0].why}）` : '') + (bad.length ? `，失败 ${bad.length} 张：${bad[0].name} ${bad[0].why}` : '')) }
  was = run
  if (!a) return
  const busy = run && (j.current === a.id || j.todo.includes(a.id))
  b.textContent = busy ? '降噪中…' : !a.dxo ? 'DxO 降噪' : a.dxo.on ? 'DxO ✓' : '原片（有 DxO）'; b.disabled = busy; b.classList.toggle('on', !!(a.dxo && a.dxo.on))
  b.title = busy ? 'DxO PureRAW 正在处理，好了自动换成降噪后的' : !a.dxo ? '高质量降噪：用 DxO PureRAW 在后台处理这张，十几秒，好了自动换成降噪后的 DNG' : a.dxo.on ? '现在用的是 DxO 降噪后的 DNG。点一下换回原片，裁切和蒙版会跟着换' : '有降噪后的 DNG，现在用的是原片。点一下换回去'
}
const queue = async ids => { if (!ids.length) return; await call('/api/denoise', { ids }); toast(`已排队 ${ids.length} 张：DxO 一次处理一张，每张十几秒，好一张换一张`); drawDn() }
$('#dnAuto').onclick = () => queue(S.st.assets.filter(a => a.wants).map(a => a.id))
$('#dnSel').onclick = () => queue(targets())
$('#dnBtn').onclick = async () => { const a = byId(S.cur)
  if (!a.dxo) return queue([a.id])
  if (S.saveT != null) { clearTimeout(S.saveT); S.saveT = null; await api('/api/edit', { ids: [a.id], look: a.edit }) }       // the edit on its way first: its crop is in the frame we are leaving
  await call('/api/denoise', { ids: [a.id], use: !a.dxo.on }); const e = byId(a.id).edit
  S.L = e ? structuredClone(e) : null; S.undo = []; loadDefs().then(drawDev); drawDn() }           // earlier looks are in the other frame: no undo across the switch
