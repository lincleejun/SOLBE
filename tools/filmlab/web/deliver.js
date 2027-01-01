// 投稿 (the export dialog's competition mode), 生成交付页, and the title and note of a photo. The daemon's side is lab/entry.py and lab/page.py.
import { $, api, byId, el, S, toast } from './core.js'
import { drawHead, shown } from './library.js'
import { carry, flush } from './develop.js'

/* title and note: typed in 修图, shown on the delivery page */
export function drawNote() { const a = byId(S.cur); if (!a) return; $('#nTitle').value = a.title || ''; $('#nNote').value = a.note || '' }
for (const k of ['nTitle', 'nNote']) $('#' + k).onchange = async e => { const id = S.cur, key = k === 'nTitle' ? 'title' : 'note'
  try { await api('/api/note', { id, [key]: e.target.value, brief: true }); byId(id)[key] = e.target.value.trim() } catch (err) { toast(err.message) } }

/* 投稿: a rule set in the export dialog. The long edge, quality and file name fields then belong to the rule set; the rest is fixed */
const xList = () => { const sc = $('#xScope').value; return sc === 'sel' ? S.st.assets.filter(a => S.sel.has(a.id)) : sc === 'edited' ? S.st.assets.filter(a => a.edit) : shown() }
const rule = () => ({ id: $('#xUse').value, label: (S.st.entry.find(r => r.id === $('#xUse').value) || {}).label, spots: $('#eSpots').checked, masks: $('#eMasks').checked, film: $('#eFilm').checked,
  crop_keep: +$('#eCrop').value / 100, long_edge: +$('#xEdge').value, quality: +$('#xQuality').value, name: $('#xName').value.trim() || '{name}' })
let turn = 0
async function verdict() {
  const on = !!$('#xUse').value, list = xList(), box = $('#eSay'), t = ++turn; $('#xEntry').hidden = !on
  for (const k of ['xFormat', 'xP3', 'xBorder', 'xSharpen']) $('#' + k).disabled = on
  if (!on) return
  $('#xFormat').value = 'jpg'; $('#xQ').hidden = false; $('#xP3').checked = false; $('#xBorder').value = 0; $('#xSharpen').value = ''
  if (!list.length) return box.replaceChildren()
  try { const v = await api(`/api/entry?ids=${list.map(a => a.id).join(',')}&rules=${encodeURIComponent(JSON.stringify(rule()))}`); if (t !== turn) return
    const bad = v.photos.filter(p => p.breaks.length)
    box.replaceChildren(el('p', { className: bad.length ? 'warn' : 'dim', textContent: bad.length ? `${list.length} 张里有 ${bad.length} 张不符合这套规则，不会导出：` : `${list.length} 张都符合这套规则。每张旁边会写一份 .txt 记录：原片名、校验值、拍摄数据、全部调整。` }),
      ...bad.slice(0, 8).map(p => el('p', { className: 'warn', textContent: `${p.name}：${p.breaks.join('；')}` })), ...(bad.length > 8 ? [el('p', { className: 'warn', textContent: `……还有 ${bad.length - 8} 张` })] : []))
    $('#eForceBox').hidden = !bad.length } catch (e) { box.replaceChildren(el('p', { className: 'warn', textContent: e.message })) }
}
function pickRule() { const r = S.st.entry.find(x => x.id === $('#xUse').value)
  if (r) { $('#eSpots').checked = r.spots; $('#eMasks').checked = r.masks; $('#eFilm').checked = r.film; $('#eCrop').value = Math.round(r.crop_keep * 100); $('#xEdge').value = r.long_edge; $('#xQuality').value = r.quality; $('#xName').value = r.name; $('#xName').dispatchEvent(new Event('input')); $('#eName').value = ['strict', 'loose'].includes(r.id) ? '' : r.id }
  $('#eForce').checked = false; verdict() }
const uses = () => $('#xUse').replaceChildren(el('option', { value: '', textContent: '普通导出' }), ...S.st.entry.map(r => el('option', { value: r.id, textContent: '投稿 · ' + r.label })))
$('#exportBtn').addEventListener('click', () => { uses(); verdict() })
$('#xUse').onchange = pickRule
for (const k of ['eSpots', 'eMasks', 'eFilm', 'eCrop', 'xScope', 'xEdge', 'xQuality']) $('#' + k).addEventListener('change', verdict)
$('#eSave').onclick = async () => { const name = $('#eName').value.trim(); if (!name) return toast('给这套规则起个名字')
  try { await api('/api/entry', { save: { ...rule(), id: name, label: name }, brief: true }); S.st.entry = (await api('/api/state')).entry; uses(); $('#xUse').value = name; toast('已存为投稿规则：' + name) } catch (e) { toast(e.message) } }
// the export button in competition mode; false = an ordinary export, dialogs.js goes on
export function entryGo(ids) {
  if (!$('#xUse').value) return false
  api('/api/entry', { ids, rules: rule(), out: $('#xOut').value, force: $('#eForce').checked, brief: true }).then(() => { carry(); $('#exportDlg').close(); poll('export', x =>
    toast(`投稿导出：${x.files.length} 张和各自的记录在 ${x.out}` + (x.refused.length ? `；${x.refused.length} 张不符合规则没有导出：${x.refused.slice(0, 3).map(r => r.name).join('、')}` : '') + (x.failed.length ? `；失败：${x.failed[0]}` : ''),
      x.files.length ? ['在访达中显示', () => api('/api/reveal', { path: x.files[0] }).catch(e => toast(e.message))] : null)) }).catch(e => toast(e.message))
  return true
}
async function poll(kind, done) { const x = (await api('/api/job'))[kind]; if (x && x.running) return setTimeout(() => poll(kind, done), 700); S.st.job[kind] = x; drawHead(); if (x) done(x) }

/* 生成交付页 */
const pList = () => $('#pScope').value === 'sel' ? S.st.assets.filter(a => S.sel.has(a.id)) : S.st.assets.filter(a => a.edit)
$('#pageBtn').onclick = () => { flush(); const n = S.sel.size, e = S.st.assets.filter(a => a.edit).length
  $('#pScope').replaceChildren(...[n && ['sel', `选中的 ${n} 张`], ['edited', `全部已修的 ${e} 张`]].filter(Boolean).map(o => el('option', { value: o[0], textContent: o[1] })))
  if (!$('#pOut').value) $('#pOut').value = S.st.export.out.replace(/\/$/, '') + '/交付页'
  if (!$('#pTitle').value) $('#pTitle').value = (S.st.projects.find(p => p.id === S.st.project) || {}).name || ''; $('#pageDlg').showModal() }
$('#pGo').onclick = async () => { const ids = pList().map(a => a.id); if (!ids.length) return toast('没有可放进交付页的照片')
  try { await api('/api/page', { ids, out: $('#pOut').value, title: $('#pTitle').value, brief: true }) } catch (e) { return toast(e.message) }
  $('#pageDlg').close(); toast(`正在生成交付页：${ids.length} 张，每张几秒…`)
  poll('page', x => toast(`交付页好了：${x.total - x.failed.length} 张，在 ${x.out}` + (x.failed.length ? `；失败 ${x.failed.length} 张：${x.failed[0]}` : ''), ['打开', () => api('/api/page', { open: x.index, brief: true }).catch(e => toast(e.message))])) }
