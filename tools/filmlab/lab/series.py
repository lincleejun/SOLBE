"""同步: one look across a series. The reference photo's edit goes to every other frame of the series; each frame keeps
its own crop and straighten, finds its own subject for the masks, and gets its own exposure nudge, measured on its
render, so the set matches. Runs as JOB['auto'] and keeps each frame's earlier edit in the 一键出图 report, so the
report panel, ⌘Z and `filmlab auto PHOTOS --undo` bring it back."""
import json, threading, time
from concurrent.futures import ThreadPoolExecutor

from . import auto, cull
from .looks import look_of, preview, set_edit
from .schema import ANGLE, SCHEMA
from .store import JOB, asset, bump, db, kv

GAP = 180            # seconds between two frames of one series; a change of scene also ends it (cull.bursts)
SAME = cull.SCENE    # two frames show the same view: cull.differ of their signatures, brought to one brightness, stays under the burst rule's own limit
                     # (the eagle series: .01 to .11 inside a burst, .19 across a 1.7 s pause in which the photographer re-framed)
CAP = 1.0            # stops: the most a frame's exposure is moved to match the reference
GROUP = {i['path']: g for g, items in SCHEMA for i in items}
GROUPS = list(dict.fromkeys(GROUP.values())) + ['蒙版']          # what `only` may name; 胶片 also carries the stock, its paper or scanner, ev and format
STOCK = ('film', 'scan', 'print', 'scanner', 'ev', 'mm')


def level(sig):
    """a frame's grey signature (lab/cull.py) at one mean brightness: a series is what needs its exposures matched, so a darker frame of the same view must not read as another scene"""
    import numpy as np
    s = np.frombuffer(sig, np.uint8).astype(np.float32); return np.clip(s * (110 / max(float(s.mean()), 1)), 0, 255).astype(np.uint8).tobytes()


def series(i, gap=None):
    """the frames shot with this one, in time order: outward from it while the next frame is at most `gap` seconds away and
    shows the same view (cull.differ under SAME on the levelled signatures). Needs the culling job's pass over the project."""
    a = asset(i); gap = gap or GAP
    # found by the lead on 1,570 eagles: asked right after an import, half the frames had no time or signature yet, every one of them read as "the same view" and 516 frames were synced
    if JOB.get('cull') and JOB['cull']['running']: raise ValueError('导入后的连拍分析还没跑完，现在还分不出哪些是同一组：等它跑完，或者直接点名要同步的照片')
    F = sorted((json.loads(r['data']).get('t', 0), r['name'], r['id'], r['sig']) for r in db().execute('SELECT a.id, a.name, c.data, c.sig FROM asset a JOIN cull c ON c.asset_id=a.id WHERE a.project_id=?', (a['project_id'],)))
    k = next((n for n, f in enumerate(F) if f[2] == int(i)), None)
    if k is None: return [int(i)]
    same = lambda p, q: q[0] - p[0] <= gap and bool(p[3] and q[3]) and cull.differ(level(p[3]), level(q[3])) <= SAME          # a frame without a signature is not known to be the same view
    lo = hi = k
    while lo > 0 and same(F[lo - 1], F[lo]): lo -= 1
    while hi < len(F) - 1 and same(F[hi], F[hi + 1]): hi += 1
    return [f[2] for f in F[lo:hi + 1]]


def place(m, br, bt):
    """one mask of the reference on another frame, or None for a matte file, which belongs to its photo. A found mask finds
    its own place; a radial goes along with the subject (br, bt: its box in the reference and here); a gradient stays on the frame."""
    if m['kind'] == 'object': return None
    m = {k: v for k, v in m.items() if k not in ('confirmed', 'pick')}          # ponytail: a picked subject becomes the most prominent one here; pick per frame if a series ever has two
    if m['kind'] == 'radial' and br and bt: m['center'] = [round(c + (bt[j] + bt[j + 2] - br[j] - br[j + 2]) / 2, 4) for j, c in enumerate(m['center'])]
    return m


def carried(R, T, only, br, bt):
    """the reference look R on a frame whose own edit is T: R's values (all of them, or the groups in `only`), T's crop, angle and removed spots"""
    T = T or dict(v=2, film=None, p={}); take = lambda g: only is None or g in only
    p = {k: v for k, v in T['p'].items() if k == ANGLE or not take(GROUP.get(k))} | {k: v for k, v in R['p'].items() if k != ANGLE and take(GROUP.get(k))}
    q = dict(v=2, **{k: v for k, v in (R if take('胶片') else T).items() if k in STOCK}, p=p)
    q['masks'] = [m for m in (place(m, br, bt) for m in R.get('masks', [])) if m] if take('蒙版') else T.get('masks')
    for k in ('crop', 'spots'):                 # what was removed from a photo is that photo's: the reference's spots stay behind, the frame's own stay
        if T.get(k): q[k] = T[k]
    return look_of(q)


def nudge(a, L, want):
    """light.exposure moved until the frame's median lightness inside its crop is `want`, measured on the render like auto.solve.
    Returns (stops moved, stops still missing when the cap stopped it)."""
    base, d, step = L['p'].get('light.exposure', 0), 0.0, 0.0
    for _ in range(5):
        L['p']['light.exposure'] = round(base + d, 2); step = auto.stops(auto.stats(preview(a, look_of(L), 'lg'), crop=L.get('crop'))['med'], want)
        if abs(step) < .05: step = 0; break
        if abs(d) >= CAP and step * d > 0: break
        d = min(max(d + step * .85, -CAP), CAP)
    else: L['p']['light.exposure'] = round(base + d, 2); step = 0
    if not L['p']['light.exposure']: L['p'].pop('light.exposure')
    return round(d, 2), round(step, 2)


def check(ref, only):
    a = asset(ref); R = json.loads(a['edit'] or 'null')
    if not R: raise ValueError(f'{a["name"]} 还没有效果，没有可同步的')
    if R.get('v') != 2: raise ValueError(f'{a["name"]} 是旧版效果，不能同步；先在页面上“换到新引擎”')
    bad = [g for g in only or [] if g not in GROUPS]
    if bad: raise ValueError(f'没有这一组：{"、".join(bad)}。可以同步的组：{"、".join(GROUPS)}')
    return a, R


def run(ref, ids, only=None, match=True):
    """the batch; ids without the reference itself"""
    ra, R = check(ref, only); ids = [i for i in dict.fromkeys(int(i) for i in ids) if i != int(ref)]; t0 = time.time(); project = ra['project_id']
    job = JOB['auto'] = dict(title='同步', total=len(ids), done=0, running=True, items=[], look=0, failed=0, calls=0, seconds=0, say='')
    br = auto.understand(ra)['box'] if any(m['kind'] == 'radial' for m in R.get('masks', [])) else None
    # like is compared with like: a frame with a crop of its own against the reference inside its crop, a frame without one against the whole reference
    want = [auto.stats(preview(ra, R, 'lg'), crop=c)['med'] for c in (None, R.get('crop'))] if match else None; lock = threading.Lock(); kept = {}
    lost = sum(m['kind'] == 'object' for m in R.get('masks', [])) if only is None or '蒙版' in only else 0
    def one(i):
        a = asset(i); item = dict(id=i, name=a['name'], state='done', why=[])
        try:
            prev = json.loads(a['edit'] or 'null'); L = carried(R, prev, only, br, br and auto.understand(a)['box']); say = [f'同步自 {ra["name"]}']
            if match:
                d, left = nudge(a, L, want[bool(L.get('crop'))])
                if d: say.append(f'曝光 {d:+.2f} 档，跟参考张对齐')
                if left: item['state'] = 'look'; item['why'].append(f'和参考张的明暗差得多：曝光已经调了 {d:+.1f} 档（上限），还差 {left:+.1f} 档')
            if L.get('crop'): say.append('裁切是它自己的')
            if lost: say.append(f'{lost} 个外部蒙版只属于参考张，没有带过来')
            set_edit([i], look=L); item['line'] = ' · '.join(say)
            kept[str(i)] = dict(item, prev=prev, look=json.loads(asset(i)['edit']), path=a['orig'], at=time.time())
        except Exception as e: item.update(state='failed', why=[str(e)], line='没做成')
        with lock: job['items'].append(item); job['done'] += 1; job['look'] += item['state'] == 'look'; job['failed'] += item['state'] == 'failed'; job['seconds'] = round(time.time() - t0, 1)
        bump()
    with ThreadPoolExecutor(4) as pool: list(pool.map(one, ids))
    kv(f'auto:{project}', {**(kv(f'auto:{project}') or {}), **kept})
    job['items'].sort(key=lambda x: (dict(failed=0, look=1, done=2)[x['state']], x['name']))
    job['say'] = (f'{ra["name"]} 的效果同步到了 {len(ids) - job["failed"]} 张' + ('（只同步：' + '、'.join(only) + '）' if only else '') + '，每张保留自己的裁切和拉直'
                  + ('，曝光各自微调过' if match else '') + (f'；{job["look"]} 张需要你看一眼' if job['look'] else '') + (f'；{job["failed"]} 张没做成' if job['failed'] else '') + f'。用时 {job["seconds"]:.0f} 秒。可以全部撤销。')
    job['running'] = False; bump()
