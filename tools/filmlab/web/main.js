// Start: load the state, then follow the daemon's event stream.
import { api, byId, call, S } from './core.js'
import { drawHead, drawLib } from './library.js'
import { drawDev, drawStrip, flush, loadDefs, setView } from './develop.js'
import { drawFoot } from './stage.js'
import { drawChat, pollAI } from './tab-ai.js'
import { pollExport } from './dialogs.js'
import { drawDn } from './denoise.js'
import './crop.js'
import './tabs.js'
import './tab-films.js'
import './tab-adjust.js'
import './tab-masks.js'
import './spots.js'
import './deliver.js'
import './keys.js'
import './auto.js'
import { drawJob, wireCull } from './cull.js'
import { wireCompare } from './compare.js'

wireCull(); wireCompare()

call('/api/state').then(() => { setView('lib'); drawDn(); if (S.st.job.export && S.st.job.export.running) pollExport(); if (S.st.job.ai && S.st.job.ai.running) pollAI() })
addEventListener('beforeunload', flush)
/* another client changed something (the command line, an AI, a second window): reload, unless an edit of ours is still on its way */
let syncT
new EventSource('/api/events').onmessage = e => { const m = JSON.parse(e.data); drawJob(m.job.cull); if (!S.st) return; drawDn(m.job.denoise); if (m.rev <= S.st.rev) return; clearTimeout(syncT); syncT = setTimeout(sync, 300) }
async function sync() {
  if (S.posting) return void (syncT = setTimeout(sync, 500))      // culling flags of ours are on their way: reload once they have landed
  if (S.saveT != null || S.cropping || document.querySelector('dialog[open]') || (S.st.job.ai && S.st.job.ai.running)) return
  let s; try { s = await api('/api/state') } catch (e) { return }
  if (S.saveT != null) return
  const k = byId(S.cur) && byId(S.cur).key; S.st = s; drawDn(); S.sel = new Set([...S.sel].filter(id => byId(id)))
  drawChat()
  if (S.view === 'lib' || !byId(S.cur)) { if (!byId(S.cur)) S.cur = null; return S.view === 'lib' ? drawLib() : setView('lib') }
  const e = byId(S.cur).edit; drawHead(); drawStrip()
  if (JSON.stringify(e) !== JSON.stringify(S.L) || byId(S.cur).key !== k) { S.L = e ? structuredClone(e) : null; loadDefs().then(drawDev) } else drawFoot()
}
