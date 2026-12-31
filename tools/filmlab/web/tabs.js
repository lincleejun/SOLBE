// The right-hand tabs of 修图. A new tab is a button and a pane in index.html and one entry here.
import { $, $$, S } from './core.js'
import { drawFilms } from './tab-films.js'
import { drawAdjust } from './tab-adjust.js'
import { drawAI } from './tab-ai.js'

export function drawTab() {
  for (const b of $$('#tabs button')) b.className = b.dataset.t === S.tab ? 'on' : ''
  for (const p of $$('.pane')) p.hidden = p.id !== S.tab
  ;({ films: drawFilms, adjust: drawAdjust, ai: drawAI })[S.tab]()
}
$('#tabs').onclick = e => { if (e.target.dataset.t) { S.tab = e.target.dataset.t; drawTab() } }
