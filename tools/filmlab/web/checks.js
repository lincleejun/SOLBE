// 检查: the daemon's verdicts (/api/check). In 修图 a line under the histogram; in 图库 a mark on cells with a problem.
import { $, api, byId, el, S } from './core.js'

const key = (a, L) => a.key + '|' + JSON.stringify(L)
const keep = (a, L, c) => S.checks[key(a, L)] = { level: c.level, why: c.say || (c.rules || []).filter(r => r.level === 'bad').map(r => r.name + '：' + r.text).join('\n') }
const why = lv => a => { const c = a.edit && S.checks[key(a, a.edit)]; return c && c.level === lv ? c.why || lv : '' }
export const problem = why('bad'), unchecked = why('err')          // the reason, or '' when this photo's saved edit has no problem / was checked

// verdicts for these photos' saved edits, eight at a time, one request after another; hit() is called when a batch finds a problem
let chain = Promise.resolve()
export const ensure = (list, hit) => chain = chain.then(async () => {
  for (;;) {
    const todo = list.filter(a => a.edit && !(key(a, a.edit) in S.checks)).slice(0, 8); if (!todo.length) return
    let r; try { r = (await api('/api/check?ids=' + todo.map(a => a.id).join(','))).checks } catch (e) { return }
    for (const a of todo) keep(a, a.edit, r.find(c => c.id === a.id) || { level: 'err' })
    if (hit && todo.some(problem)) hit()
  }
})

let turn = 0, timer, drawn
export function drawChecks() {              // the look on screen, saved or not, a moment after it stops moving
  const id = S.cur, L = S.L, box = $('#checks'), k = id + '|' + JSON.stringify(L); if (k === drawn) return
  drawn = k; clearTimeout(timer); const t = ++turn
  if (!L) return box.replaceChildren()
  timer = setTimeout(async () => {
    let c, note = ''; try { const r = await api(`/api/check?id=${id}&look=${encodeURIComponent(JSON.stringify(L))}`); c = r.checks[0]; note = r.note } catch (e) { c = { level: 'err', say: e.message } }
    if (t !== turn) return
    const a = byId(id), rules = c.rules || [], chip = (cls, name, text) => el('details', { className: 'ck ' + cls }, el('summary', { textContent: name }), el('p', { textContent: text }))
    if (a) keep(a, L, c)
    const na = rules.filter(r => r.level === 'na')
    box.replaceChildren(...[...['bad', 'warn'].flatMap(lv => rules.filter(r => r.level === lv).map(r => chip(lv, r.name, r.text))),
      c.level === 'err' ? el('span', { className: 'dim', textContent: c.say }) : c.level === 'ok' ? el('span', { className: 'dim', textContent: '检查：没发现明显问题' }) : null,
      na.length ? chip('na', `${na.length} 项没查`, na.map(r => r.name + '：' + r.text).join('\n')) : null].filter(Boolean))
    box.title = note
  }, 400)
}
