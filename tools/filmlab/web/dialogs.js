// Projects, the folder browser (import, reference picture, export folder) and the export dialog.
import { $, $$, api, call, el, S, toast } from './core.js'
import { drawHead, shown, targets } from './library.js'
import { carry, flush, setView } from './develop.js'
import { pollAI } from './tab-ai.js'
import { ensure, problem, unchecked } from './checks.js'
import { entryGo } from './deliver.js'

$('#project').onchange = async e => { flush(); const v = e.target.value
  if (v === 'new') { drawHead(); return browse('import', true) }
  if (v === 'manage') { drawHead(); $('#projName').value = S.st.projects.find(p => p.id === S.st.project).name; return $('#projDlg').showModal() }
  await call('/api/project', { id: +v }); S.sel.clear(); S.cur = null; setView('lib') }
$('#importBtn').onclick = () => browse('import', !S.st.project)
/* folder browser: a web page cannot open the system's folder dialog and get a path back, so the server lists folders for it */
let bMode, bSel = new Set(), bFolder = ''
function bLabel() { const n = bSel.size, imp = bMode === 'import'
  $('#bGo').textContent = bMode === 'ref' ? '用这张做参考' : !imp ? '用这个文件夹' : n ? `导入选中的 ${n} 张` : '导入这个文件夹'
  $('#bGo').disabled = bMode === 'ref' && !n
  $('#bInfo').textContent = bMode === 'ref' ? (n ? [...bSel][0].split('/').pop() : '点一张照片作为参考。') : !imp ? '' : n ? `已选 ${n} 张照片；再点一次取消，按住 Shift 点可以连选。` : bFolder }
export async function browse(mode, fresh, start) {
  bMode = mode; $('#bTitle').textContent = mode === 'import' ? '导入照片：选一个文件夹' : mode === 'ref' ? '追色：选一张参考图' : '导出到哪个文件夹'
  $('#bOpts').hidden = mode !== 'import'; $('#bGo').textContent = mode === 'import' ? '导入这个文件夹' : '用这个文件夹'
  if (mode === 'import') document.querySelector(`[name=dest][value=${fresh || !S.st.project ? 'new' : 'cur'}]`).checked = true
  if (!$('#browse').open) $('#browse').showModal(); await go(start)
}
async function go(path) {
  // a sleeping disk can take seconds to list: say so, and keep the old list from being clicked meanwhile
  const turn = go.turn = (go.turn || 0) + 1, list = $('#bList'); $('#bInfo').textContent = '读取中…（硬盘在休眠的话要等几秒）'; list.style.pointerEvents = 'none'; list.style.opacity = .45
  let d; try { d = await api('/api/ls' + (path ? '?path=' + encodeURIComponent(path) : '')) } catch (e) { toast(e.message) }
  if (turn !== go.turn) return
  list.style.pointerEvents = ''; list.style.opacity = ''
  if (!d) { $('#bInfo').textContent = ''; return }
  $('#bPath').value = d.path; $('#bUp').disabled = !d.parent; $('#bUp').onclick = () => go(d.parent)
  $('#bPlaces').replaceChildren(...d.places.map(p => Object.assign(el('button', { className: 'btn', textContent: p.name }), { onclick: () => go(p.path) })))
  const base = d.path.replace(/\/$/, '') + '/'; bSel = new Set(); let last = -1
  $('#bList').replaceChildren(...d.dirs.map(n => Object.assign(el('button', { textContent: '📁  ' + n }), { onclick: () => go(base + n) })))
  if (bMode !== 'export') d.files.forEach((n, i) => { const b = el('button', { className: 'file', textContent: '　  ' + n })      // click a photo to pick it, shift-click for a run
    b.onclick = e => { if (bMode === 'ref') { bSel = new Set([base + n]); $$('#bList .file').forEach((x, k) => x.classList.toggle('on', k === i)); return bLabel() }
      const on = !bSel.has(base + n), from = e.shiftKey && last >= 0 ? Math.min(last, i) : i, to = e.shiftKey && last >= 0 ? Math.max(last, i) : i
      for (let k = from; k <= to; k++) { on ? bSel.add(base + d.files[k]) : bSel.delete(base + d.files[k]); $$('#bList .file')[k].classList.toggle('on', on) } last = i; bLabel() }
    $('#bList').append(b) })
  if (!$('#bList').children.length) $('#bList').append(el('p', { className: 'dim', style: 'padding:12px;margin:0', textContent: '这里是空的。' }))
  bFolder = (d.photos ? `这个文件夹里直接有 ${d.photos} 张照片` : '这个文件夹里没有直接放照片') + (d.dirs.length ? `，另有 ${d.dirs.length} 个子文件夹。` : '。') + (d.photos ? '点照片可以只选其中几张。' : '')
  $('#recursive').checked = !d.photos && d.dirs.length > 0          // subfolders only where the folder has no photos of its own: a parent of dated shoots is 20,000 frames
  bLabel()
  $('#bList').scrollTop = 0
}
$('#bPath').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); go(e.target.value.trim()) } }
$('#bGo').onclick = async () => { const path = $('#bPath').value.trim(), b = $('#bGo')
  if (bMode === 'export') { $('#xOut').value = path; return $('#browse').close() }
  if (bMode === 'ref') { flush(); $('#browse').close(); await call('/api/match', { ids: S.view === 'dev' ? [S.cur] : targets(), ref: [...bSel][0] }); carry(); return pollAI() }
  b.disabled = true; b.textContent = '正在读取照片信息…'
  try { const s = await call('/api/import', { paths: bSel.size ? [...bSel] : [path], recursive: $('#recursive').checked, new: document.querySelector('[name=dest]:checked').value === 'new' })
    toast(`找到 ${s.found} 张，新加入 ${s.imported} 张`); $('#browse').close(); S.sel.clear(); S.cur = null; setView('lib') } finally { b.disabled = false; bLabel() } }
$('#projRename').onclick = async () => { await call('/api/project', { id: S.st.project, name: $('#projName').value }); drawHead() }
$('#projDelete').onclick = async e => { if (e.target.dataset.sure) { e.target.dataset.sure = ''; e.target.textContent = '移除项目'; await call('/api/project', { id: S.st.project, delete: true }); $('#projDlg').close(); S.sel.clear(); S.cur = null; setView('lib') }
  else { e.target.dataset.sure = 1; e.target.textContent = '再点一次确认' } }
for (const b of $$('[data-close]')) b.onclick = () => b.closest('dialog').close()

$('#exportBtn').onclick = () => { flush(); const x = S.st.export, n = S.sel.size, edited = S.st.assets.filter(a => a.edit).length, s = shown().length
  $('#xScope').replaceChildren(...[n && ['sel', `选中的 ${n} 张`], ['edited', `全部已修的 ${edited} 张`], ['shown', `当前筛选出的 ${s} 张`]].filter(Boolean).map(o => el('option', { value: o[0], textContent: o[1] })))
  $('#xFormat').value = x.format; $('#xSharpen').value = x.sharpen || ''; $('#xName').value = x.name || ''; xForm(); $('#xQuality').value = x.quality; $('#xEdge').value = x.long_edge; $('#xP3').checked = x.p3; $('#xBorder').value = x.border || 0; $('#xOut').value = x.out; $('#exportDlg').showModal(); xCheck() }
$('#xChoose').onclick = () => browse('export', false, $('#xOut').value)
const xList = () => { const sc = $('#xScope').value; return sc === 'sel' ? S.st.assets.filter(a => S.sel.has(a.id)) : sc === 'edited' ? S.st.assets.filter(a => a.edit) : shown() }
// how many of the chosen photos have a problem; it says so and never stops the export
async function xCheck() { const list = xList(), p = $('#xCheck'), go = $('#xGo'); p.hidden = false; p.textContent = '正在检查选中的照片…'; go.textContent = '导出'
  await ensure(list); if (!$('#exportDlg').open || list.length !== xList().length || list.some((a, i) => a !== xList()[i])) return
  const bad = list.filter(problem), err = list.filter(unchecked); p.hidden = !bad.length && !err.length; go.textContent = bad.length ? '仍然导出' : '导出'
  p.textContent = (bad.length ? `${list.length} 张里有 ${bad.length} 张检查出问题：${bad.slice(0, 6).map(a => a.name).join('、')}${bad.length > 6 ? ' 等' : ''}。可以照样导出，也可以先在图库里筛“有问题”看看原因。` : '')
    + (err.length ? `${err.length} 张没查成（${unchecked(err[0])}），导出不受影响。` : '') }
$('#xScope').onchange = () => { xCheck(); xForm() }
// what depends on the other fields: quality only means something for JPEG and HEIC; an example of the file name
const xStyle = a => !a.edit ? (a.raw && !S.st.lightcraft ? 'develop' : 'original') : !a.edit.film ? 'develop' : (a.edit.sim ? a.edit.film : a.edit.film + '-' + (a.edit.scan ? a.edit.scanner : a.edit.print)).replaceAll('_', '-')
function xForm() { const f = $('#xFormat').value, a = xList()[0]; $('#xQ').hidden = f === 'png' || f === 'tiff'
  const fill = { name: a ? a.name.replace(/\.[^.]+$/, '') : 'DSC0001', style: a ? xStyle(a) : 'develop', date: a && a.meta.date ? String(a.meta.date).replace(/\D/g, '').slice(0, 8) : '20260101', seq: '001' }
  const bad = [...($('#xName').value || '').matchAll(/\{(\w*)\}/g)].map(m => m[1]).filter(k => !(k in fill))
  $('#xSample').textContent = bad.length ? `不认识 {${bad[0]}}。` : `例如 ${($('#xName').value.trim() || '{name}__{style}').replace(/\{(\w+)\}/g, (_, k) => fill[k])}.${f}。`; $('#xSample').style.color = bad.length ? 'var(--bad)' : '' }
$('#xFormat').onchange = xForm; $('#xName').oninput = xForm
$('#xGo').onclick = async () => { const ids = xList().map(a => a.id); if ($('#xUse').value && $('#xCrops').checked) return toast('投稿一张原片只出一个文件，用的是现在的裁切。先去掉“每个交付裁切各导出一张”'); if (entryGo(ids)) return          // 投稿: the rule set's export
  await call('/api/export', { ids, format: $('#xFormat').value, quality: +$('#xQuality').value, long_edge: +$('#xEdge').value, p3: $('#xP3').checked, border: +$('#xBorder').value, out: $('#xOut').value, sharpen: $('#xSharpen').value, name: $('#xName').value, crops: $('#xCrops').checked }); carry(); $('#exportDlg').close(); pollExport() }
export async function pollExport() { S.st.job = (await api('/api/state')).job; drawHead(); const x = S.st.job.export; if (x && x.running) return setTimeout(pollExport, 700)
  if (!x) return; const names = x.files.map(f => f.split('/').pop())
  toast(`导出完成：${x.files.length} 张在 ${x.out}` + (names.length ? `：${names.slice(0, 3).join('、')}${names.length > 3 ? ' 等' : ''}` : '') + (x.failed.length ? `；失败 ${x.failed.length} 张：${x.failed[0]}` : ''),
    x.files.length ? ['在访达中显示', () => api('/api/reveal', { path: x.files[0] }).catch(e => toast(e.message))] : null) }
