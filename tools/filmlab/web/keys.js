// Keyboard.
import { $, call, S, V } from './core.js'
import { drawLib, drawSel, shown, targets } from './library.js'
import { carry, open, setView } from './develop.js'
import { drawFoot, layout, toggleClip, togglePick } from './stage.js'
import { endCrop, startCrop } from './crop.js'
import { cullKey } from './cull.js'
import { cancelMask } from './tab-masks.js'
import { spotKey } from './spots.js'

function step(d) { const l = shown(), i = l.findIndex(a => a.id === S.cur); if (!l.length) return; const n = l[(Math.max(i, 0) + d + l.length) % l.length].id
  if (S.view === 'dev') open(n); else { S.cur = n; S.sel = new Set([n]); S.anchor = n; drawSel(); const c = $(`.cell[data-id="${n}"]`); if (c) c.scrollIntoView({ block: 'nearest' }) } }
// a key typed into a field is text, not a shortcut: every field that takes text, and anything an IME is still composing (keyCode 229)
const typing = e => e.isComposing || e.keyCode === 229 || e.target.isContentEditable || e.target.matches && e.target.matches('textarea,select,input:not([type=checkbox]):not([type=range])')
addEventListener('keydown', async e => {
  if (typing(e) || document.querySelector('dialog[open]')) return
  const k = e.key, mod = e.metaKey || e.ctrlKey, ids = S.view === 'dev' ? [S.cur] : targets()
  if (S.cropping) { if (k === 'Enter') endCrop(true); if (k === 'Escape') endCrop(false); return }
  if (cullKey(e)) return                      // 图库: culling keys, and every key while the compare view is up
  if (['ArrowDown', 'ArrowRight', 'ArrowUp', 'ArrowLeft'].includes(k)) { if (e.target.matches && e.target.matches('input[type=range]')) return          // a focused slider takes the arrows: they nudge it
    e.preventDefault(); return step(k === 'ArrowDown' || k === 'ArrowRight' ? 1 : -1) }
  if (mod && k === 'a' && S.view === 'lib') { e.preventDefault(); S.sel = new Set(shown().map(a => a.id)); return drawSel() }
  if (mod && k === 'z' && S.view === 'dev') { e.preventDefault(); return $('#undo').click() }
  if (mod && k === 'c' && S.view === 'dev') { e.preventDefault(); return $('#copy').click() }
  if (mod && k === 'v') { e.preventDefault(); return S.view === 'dev' ? $('#paste').click() : $('[data-act=paste]').click() }
  if (mod) return
  if (/^[0-5]$/.test(k) && ids.length) { await call('/api/rate', { ids, rating: +k }); carry(); return S.view === 'dev' ? drawFoot() : drawLib() }
  if ('pxu'.includes(k.toLowerCase()) && k.length === 1 && ids.length) { await call('/api/rate', { ids, flag: { p: 1, x: -1, u: 0 }[k.toLowerCase()] }); carry(); return S.view === 'dev' ? drawFoot() : drawLib() }
  if (k === 'Enter' && S.view === 'lib' && S.cur != null) return open(S.cur)
  if (S.view === 'dev' && spotKey(e)) return                // 去脏点: H hides the circles, Delete takes the selected spot out
  if (k === 'Escape' && cancelMask()) return                // a pick or a placement that was waiting for the picture
  if (k === 'Escape' && S.picking) return togglePick(false)
  if (k === 'Escape' || k.toLowerCase() === 'g') { if (S.view === 'dev') setView('lib'); else { S.sel.clear(); drawSel() } return }
  if (S.view !== 'dev') return
  if (k.toLowerCase() === 'c') return startCrop()
  if (k.toLowerCase() === 'j') return toggleClip()
  if (k.toLowerCase() === 'w') return togglePick()
  if (k === ' ' && !e.repeat) { e.preventDefault(); const was = V.split; V.split = 1; layout(); addEventListener('keyup', function up(ev) { if (ev.key === ' ') { V.split = was; layout(); removeEventListener('keyup', up) } }) }
})
