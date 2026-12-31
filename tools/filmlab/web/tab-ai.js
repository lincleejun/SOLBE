// AI: stock recommendations for one photo, and the conversation (also shown beside the library).
import { $, api, byId, call, el, film, S, toast } from './core.js'
import { drawHead, drawLib, targets } from './library.js'
import { carry, drawDev, drawStrip, flush, loadDefs, open, setFilm, setView } from './develop.js'
import { drawTab } from './tabs.js'
import { pollExport } from './dialogs.js'

export function drawAI() {
  const a = byId(S.cur), box = $('#ai'); box.replaceChildren()
  const go = el('button', { className: 'btn', textContent: a.ai ? '重新推荐胶片' : '这张适合什么胶片？', style: 'width:100%' })
  go.onclick = async () => { const id = S.cur; go.disabled = true; go.textContent = 'AI 在看 18 张小样，约半分钟…'; flush()
    try { await call('/api/ai/recommend', { id }); carry() } finally { if (id === S.cur && S.tab === 'ai') drawAI() } }
  const out = el('div', { id: 'aiout' })
  if (a.ai) out.append(el('ol', {}, ...a.ai.picks.map(p => { const li = el('li', {}, el('b', { textContent: (film(p.film) || {}).name || p.film }), '：' + p.why); li.onclick = () => setFilm(p.film); return li })),
    el('p', { className: 'dim', style: 'margin:4px 0', textContent: a.ai.avoid ? '不建议 ' + a.ai.avoid : '' }))
  box.append(el('div', { style: 'margin:10px 0 4px' }, go), out, chatNode); drawChat()
}
/* the conversation: one thread per project, kept by the daemon; it lives in the AI tab here and in a side panel in the library */
export const chatNode = el('div', { id: 'chat' }, el('div', { id: 'chatLog' }),
  el('textarea', { id: 'chatIn', spellcheck: false, ariaLabel: '对 AI 说', placeholder: '说说想怎么改，回车发送（Shift+回车换行）' }),
  el('div', { id: 'chatMeta', className: 'dim' }, el('span', { id: 'chatScope' }), el('button', { className: 'btn', id: 'chatClear', textContent: '清空对话', style: 'padding:2px 8px;font-size:12px' })))
export const chatVisible = () => S.view === 'dev' ? S.tab === 'ai' : !$('#libAI').hidden
const waiting = j => j.kind === 'auto' ? `AI 定片中 ${j.done}/${j.total}…` : j.kind === 'match' ? `追色中 ${j.done}/${j.total}…` : '在看照片、想怎么改…（通常半分钟到两分钟）'
export function drawChat() {
  if (!chatNode.isConnected) return
  const log = chatNode.querySelector('#chatLog'), j = S.st.job.ai, busy = j && j.running, n = S.sel.size
  log.replaceChildren(...S.st.chat.map(m => el('div', { className: 'msg ' + (m.role === 'user' ? 'user' : 'ai'), textContent: m.text })))
  if (!S.st.chat.length && !busy) log.append(el('p', { className: 'dim', style: 'margin:4px 2px', textContent: S.view === 'dev'
    ? '直接说想要的感觉，它会看这张照片再动手，可以一句一句接着改。例：“太闷了，提亮一点，天空别发紫” → “再暖一点” → “裁成 16:9 试试不行，那就换黑白”。'
    : '对选中的照片（没选就是整个项目）下指令。例：“把有鸟的标成留用” · “给最好的 5 张打 5 星并选中” · “逆光的几张用 Portra 160，提亮半档” · “把留用的导出”。' }))
  if (busy) log.append(el('div', { className: 'msg ai wait', textContent: waiting(j) }))
  log.scrollTop = log.scrollHeight
  chatNode.querySelector('#chatIn').disabled = !!busy
  chatNode.querySelector('#chatScope').textContent = '对象：' + (S.view === 'dev' ? '当前这张' : n ? `选中的 ${n} 张` : '整个项目')
}
chatNode.querySelector('#chatIn').onkeydown = async e => {
  if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return; e.preventDefault()
  const text = e.target.value.trim(); if (!text) return; flush()
  await call('/api/ai/command', { text, ids: S.view === 'dev' ? [S.cur] : targets() }); carry(); e.target.value = ''; drawChat(); pollAI()
}
chatNode.querySelector('#chatClear').onclick = async () => { await call('/api/ai/clear', {}); carry(); drawChat() }
$('#aiToggle').onclick = () => {
  if (S.view === 'dev') { S.tab = 'ai'; drawTab() } else { const p = $('#libAI'); p.hidden = !p.hidden; if (!p.hidden) p.append(chatNode) }
  drawHead(); if (chatVisible()) chatNode.querySelector('#chatIn').focus()
}

export async function pollAI() {
  const s = await api('/api/state'), j = s.job.ai
  S.st.job = s.job; S.st.chat = s.chat; drawChat()
  if (j.running) return setTimeout(pollAI, 1200)
  const was = S.cur; S.st = s; if (j.select) { S.sel = new Set(j.select); S.cur = j.select[0] }
  if (S.view !== 'dev') drawLib()
  else if (S.cur !== was || !byId(S.cur)) byId(S.cur) ? open(S.cur) : setView('lib')
  else {                                                            // same photo: take the AI's edit as one undoable step, keep the zoom
    const e = byId(S.cur).edit
    if (JSON.stringify(e) !== JSON.stringify(S.L)) { S.undo.push(S.L ? JSON.stringify(S.L) : null); S.L = e ? structuredClone(e) : null }
    drawStrip(); loadDefs().then(drawDev)
  }
  if (!chatVisible()) toast(j.say)                                  // the answer is in the conversation; say it here when that is not on screen
  if (j.kind === 'command' && s.job.export && s.job.export.running) pollExport()
}
