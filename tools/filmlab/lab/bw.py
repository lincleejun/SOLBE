"""黑白: a black-and-white set for a photo, kept as three versions beside its edit (黑白, 黑白 高调, 黑白 低调), and a word
on whether the frame holds as black and white at all. Everything is LightCraft's own settings: treatment, bw_mix, light,
curve and masks. For each photo:

  mix     the eight bw_mix bands are tried both ways on the render and kept where they pull the subject's grey away from
          the ground round it (the way lab/match.py fits its knobs); never more than LIMIT, and never through zero
  tone    the owner's bw-shape recipe for 黑白; 高调 raises the ground to L 90 and leaves the subject dark (his bw-highkey);
          低调 bends the curve until the frame's median is L 20, its ends pinned, and keeps light on the subject (my own numbers, to be judged by eye)
  range   each version is measured and its whites and blacks moved until the darkest and brightest half percent are
          black and white; a version that cannot get there says so

The hint (strong, fair, weak) is the lightness gap between subject and ground in the grey render, and the report is in
that order. It says whether the subject stands off its ground without colour and nothing more: on ten verdicts of the
owner (six black-and-white versions he accepted, four he passed over) it does not tell the two apart. The ones he passed
over read 81, 53, 26 and 16, the accepted ones 37, 34, 17 and 12, two have no subject: he turned versions down for their
tone (flat grey, too dark, nearly white), not for the frame's shapes. Runs as JOB['auto'], with 一键出图's report panel; `use` also makes one version the edit, with its undo."""
import json, threading, time
from concurrent.futures import ThreadPoolExecutor

from . import auto
from .check import lab
from .looks import look_of, parallel, preview, set_edit
from .schema import ANGLE, COLOURS
from .store import JOB, asset, bump, db, kv

C = auto.C
# (r) = fineart-retouch recipes.json, copied here: nothing is read from the skill at run time
RULES = dict(
    p={'treatment': 'bw', 'light.contrast': 22, 'light.whites': 24, 'light.blacks': -22, 'light.highlights': -10, 'effects.clarity': 8,         # (r) bw-shape
       'curve.master': auto.over(C(0, 0, 50, 32, 122, 118, 198, 220, 255, 255))},
    subject=dict(exposure=.25, shadows=16, texture=15, clarity=8),                                                                            # (r) bw-shape: subject_ev 0.25, sh 16, tex 15, cla 8
    high=dict(ground=90, ev=(0, 1.8), light=75),       # (r) bw-highkey "+0.8 到 +1.8。背景到 90 以上，主体保持黑": no lift through the subject mask; mine: a subject lighter than its ground is not high-key material, the frame's median goes to 75 and the version says so
    low=dict(median=20, subject=dict(exposure=.4, shadows=16, texture=15)),       # mine: the frame's median down to L 20 with the curve, ends pinned; the subject keeps its light
    hold=6,                                     # ... while the median stays within this of where the tone put it (mine)
    black=4, white=95,                          # "有真正的黑和白" (r bw-shape): the darkest and the brightest half percent inside the crop
    limit=60,                                   # a band is never pushed further: past it skies band and noise shows (mine)
    strong=30, weak=10,                         # the hint: lightness gap subject to ground in the grey render. Not fitted: see the module's first lines
)
NAMES = dict(bw=auto.ALSO['bw'], high='黑白 高调', low='黑白 低调')          # 黑白 is also what 一键出图 calls the version it offers: one name, one version, the later one replaces
ZH = {c: zh for c, zh, _ in COLOURS}


def ends(jpg, crop=None):
    """lightness (CIE L) of the darkest and the brightest half percent of a picture inside its crop, and its median"""
    import numpy as np
    from PIL import Image
    im = Image.open(jpg).convert('RGB'); im.thumbnail((600, 600)); _, L, _, _ = lab(np.asarray(im, float), np); H, W = L.shape; c = crop or [0, 0, 1, 1]
    F = L[round(c[1] * H):round((c[1] + c[3]) * H), round(c[0] * W):round((c[0] + c[2]) * W)]
    return [round(float(v), 1) for v in np.percentile(F, [.5, 99.5, 50])]


def measure(a, L, u, size='sm'): return auto.stats(preview(a, look_of(L), size), u['matte'], u['box'], L.get('crop'), u['rect'])


def mix(a, L, u):
    """the bw_mix values that take the subject's grey furthest from the ground round it, found on the render: (values, gap before, gap after).
    The gap keeps its sign: a subject lighter than its ground is made lighter still, never turned dark."""
    s = measure(a, L, u)
    if 'sub' not in s: return {}, None, None
    g0 = s['sub'] - s['out']; sign = 1 if g0 >= 0 else -1; cur = abs(g0); m = {}
    def gap(q): s = measure(a, {**L, 'p': {**L['p'], **{f'bw_mix.{b}': v for b, v in q.items() if v}}}, u); return sign * (s['sub'] - s['out'])
    for step in (40, 20):                          # every band both ways, keep what helps, then half the step: 60 at most
        tries = [(b, d) for b in ZH for d in (step, -step)]; got = [None] * len(tries)
        def one(k): b, d = tries[k]; got[k] = gap({**m, b: m.get(b, 0) + d})
        parallel(one, range(len(tries))); good = {}
        for (b, d), g in zip(tries, got):
            if g > cur + 1 and g > good.get(b, (0, cur))[1]: good[b] = (d, g)
        if not good: continue
        both = {**m, **{b: m.get(b, 0) + d for b, (d, _) in good.items()}}; gb = gap(both); b1, (d1, g1) = max(good.items(), key=lambda x: x[1][1])
        m, cur = (both, gb) if gb >= g1 else ({**m, b1: m.get(b1, 0) + d1}, g1)
    return {b: v for b, v in m.items() if v}, round(g0, 1), round(sign * cur, 1)


def toned(a, L, u, now, want, lim):
    """light.exposure moved, inside lim, until now(stats) reads want; at most four renders"""
    ev = 0.0
    for _ in range(4):
        L['p']['light.exposure'] = round(ev, 2); d = min(max(ev + auto.stops(now(measure(a, L, u, 'lg')), want) * .85, lim[0]), lim[1]) - ev
        if abs(d) < .06: break
        ev += d
    if not L['p']['light.exposure']: L['p'].pop('light.exposure')


def deepened(a, L, u, want):
    """低调: the middle of the picture taken down to `want` with the curve, both ends pinned, so the white the picture has stays white.
    The recipe's curve is bent by a power found on the render (five renders). Returns what is missing, in words: a light scene does not go that deep."""
    base = L['p']['curve.master']; lo, hi = 1.0, 4.0
    for _ in range(5):
        g = (lo + hi) / 2; L['p']['curve.master'] = [[x, round(y ** 6 * y + (1 - y ** 6) * y ** g, 3)] for x, y in base]          # the power fades out toward the top: light tones keep most of their light
        med = measure(a, L, u, 'lg')['med']
        if med > want: lo = g
        else: hi = g
    return f'画面本来就亮，中间调只压到 {med:.0f}，算不上低调' if med > want + 25 else ''


def ranged(a, L):
    """whites, then blacks, moved until the picture has a real white and a real black, as long as its middle stays where it is: a flat frame
    (a grey sky, open water) is not stretched into a white one. A step that moves the middle is taken back and tried at half the size.
    Returns what the picture still lacks, in words ('' when it has both)."""
    R, p = RULES, L['p']; read = lambda: ends(preview(a, look_of(L), 'lg'), L.get('crop')); lo, hi, mid = read()
    for key, sign in (('light.whites', 1), ('light.blacks', -1)):
        step = 24.0
        for _ in range(6):
            short = R['white'] - hi if sign > 0 else lo - R['black']; was = p.get(key, 0)
            if short <= 0 or abs(was) >= 100 or step < 3: break
            p[key] = max(-100, min(100, was + sign * min(step, max(6, short * 3)))); l2, h2, m2 = read()
            if abs(m2 - mid) > R['hold']: p[key] = was; step /= 2
            else: lo, hi = l2, h2
    return '、'.join(w for w in (f'最暗处只到 {lo:.0f}，没有真正的黑' if lo > R['black'] + 2 else '', f'最亮处只到 {hi:.0f}，没有真正的白' if hi < R['white'] - 2 else '') if w)


def hint(g):
    """strong | fair | weak, and the sentence, from the lightness gap subject to ground in the grey render (None: no subject found)"""
    if g is None: return 'fair', '没有认出主体：黑白靠的是整幅的明暗，自己看'
    g = abs(g)
    if g >= RULES['strong']: return 'strong', f'去掉颜色后形状立得住（主体和背景差 {g:.0f}）'
    if g < RULES['weak']: return 'weak', f'去掉颜色后主体和背景的明暗几乎一样（只差 {g:.0f}）：形状得靠别的撑住，先看一眼'
    return 'fair', f'去掉颜色后主体还认得出（主体和背景差 {g:.0f}）'


def plan(a, rank=False):
    """the set for one photo, nothing saved: {hint, say, gap: [before the mix, after], mix, looks: {黑白, 黑白 高调, 黑白 低调}, lacks: {name: words}}.
    The photo's own crop, removed spots, straighten, white balance and (but for 高调) exposure stay. rank: only the hint, from the unmixed grey render (two small renders)."""
    R = RULES; u = auto.understand(a); E = json.loads(a['edit'] or 'null') or {}; kind = u['kind']
    own = {k: v for k, v in (E.get('p') or {}).items() if k in (ANGLE, 'light.exposure') or k.startswith('wb.')}          # the exposure of the edit is a judgement about the frame, not its colour: 黑白 and 低调 keep it, 高调 sets its own
    def look(adj, **p):
        m = [dict(kind='object', matte=u['matte'], rect=u['rect'], name='主体', adjust=adj) if u['moved'] else dict(kind='person' if kind == 'person' else 'subject', name='主体', adjust=adj)] if adj and u['matte'] else []
        return dict(v=2, film=None, p={**own, **R['p'], **p}, masks=m, **{k: E[k] for k in ('crop', 'spots') if E.get(k)})          # what was removed from the photo stays removed
    B = look(R['subject'])
    if rank: s = measure(a, B, u); g = round(s['sub'] - s['out'], 1) if 'sub' in s else None; h, say = hint(g); return dict(hint=h, say=say, gap=[g, g], mix={}, looks={}, lacks={})
    m, g0, g1 = mix(a, B, u); mixed = {f'bw_mix.{b}': v for b, v in m.items()}; h, say = hint(g1); looks, lacks = {}, {}
    dark = g1 is not None and g1 < 0                 # the subject is the dark part
    for key in NAMES:
        note = ''
        if key == 'bw': L = look(R['subject'], **mixed)
        elif key == 'high':                           # the ground goes up; a dark subject stays dark, a light one needs no lift
            L = look(None, **mixed); up = dark or g1 is None; toned(a, L, u, (lambda s: s.get('out', s['med'])) if up else (lambda s: s['med']), R['high']['ground' if up else 'light'], R['high']['ev'])
        else: L = look(R['low']['subject'], **mixed); note = deepened(a, L, u, R['low']['median'])
        lacks[NAMES[key]] = '；'.join(w for w in ('主体比背景亮，不是高调的料，只把整体提亮了' if key == 'high' and not up else '', note, ranged(a, L)) if w); looks[NAMES[key]] = look_of(L)
    return dict(hint=h, say=say, gap=[g0, g1], mix=m, looks=looks, lacks={k: v for k, v in lacks.items() if v})


def keep(i, looks):
    """the looks as versions of the photo, replacing versions of the same names"""
    r = asset(i); vs = [v for v in json.loads(r['versions'] or '[]') if v['name'] not in looks] + [dict(name=n, look=L) for n, L in looks.items()]
    if len(vs) > 12: raise ValueError('一张照片最多存 12 个版本，先删掉几个')
    db().execute('UPDATE asset SET versions=? WHERE id=?', (json.dumps(vs, ensure_ascii=False), r['id'])); db().commit()


def run(ids, use=None, rank=False):
    """the batch. use: 黑白 | 黑白 高调 | 黑白 低调 also makes that version the edit (undone like 一键出图). rank: only the hint, nothing saved.
    The report lists the frames with the strongest shapes first."""
    ids = list(dict.fromkeys(int(i) for i in ids)); t0 = time.time(); project = asset(ids[0])['project_id']
    job = JOB['auto'] = dict(title='黑白', total=len(ids), done=0, running=True, items=[], look=0, failed=0, calls=0, seconds=0, say='')
    lock = threading.Lock(); kept = {}; kept_by_me = []
    def one(i):
        a = asset(i); item = dict(id=i, name=a['name'], why=[], gap=-1)
        try:
            r = plan(a, rank); item.update(state='look' if r['hint'] == 'weak' else 'done', hint=r['hint'], gap=abs(r['gap'][1] or 0), kind='bw')
            say = [r['say']]
            if r['mix']: say.append(f'通道混合把差距从 {abs(r["gap"][0]):.0f} 拉到 {abs(r["gap"][1]):.0f}：' + '、'.join(f'{ZH[b]} {v:+.0f}' for b, v in r['mix'].items()))
            elif not rank and r['gap'][0] is not None: say.append('通道混合帮不上：主体和背景颜色太近')
            if r['hint'] == 'weak': item['why'].append(r['say'])
            item['why'] += [f'{n}：{w}' for n, w in r['lacks'].items()]
            if not rank:
                keep(i, r['looks']); kept_by_me.append(str(i)); say.append('存了 3 个版本：' + '、'.join(r['looks']))
                if use:
                    prev = json.loads(a['edit'] or 'null'); set_edit([i], look=r['looks'][use]); say.append(f'现在用的是 {use}')
                    kept[str(i)] = dict(item, line=' · '.join(say), prev=prev, look=json.loads(asset(i)['edit']), path=a['orig'], at=time.time())
            item['line'] = ' · '.join(say)
        except Exception as e: item.update(state='failed', why=[str(e)], line='没做成')
        with lock: job['items'].append(item); job['done'] += 1; job['look'] += item['state'] == 'look'; job['failed'] += item['state'] == 'failed'; job['seconds'] = round(time.time() - t0, 1)
        bump()
    with ThreadPoolExecutor(2) as pool: list(pool.map(one, ids))          # two photos at a time: each one already renders sixteen trials at once
    rep = kv(f'auto:{project}') or {}
    for i in kept_by_me:                                 # a 黑白 that 一键出图 had offered is now this one: its undo must leave it
        if rep.get(i, {}).get('also'): rep[i]['also'] = [n for n in rep[i]['also'] if n not in NAMES.values()]
    kv(f'auto:{project}', {**rep, **kept})
    job['items'].sort(key=lambda x: (x['state'] != 'failed', -x['gap'], x['name'])); n = len(ids); strong = sum(x.get('hint') == 'strong' for x in job['items'])
    job['say'] = (f'{n} 张：{strong} 张形状立得住，{job["look"]} 张主体和背景的明暗几乎一样' + (f'，{job["failed"]} 张没做成' if job['failed'] else '') + '；立得住的排在前面。'
                  + ('只看了适不适合，什么都没存。' if rank else '每张存了 黑白、黑白 高调、黑白 低调 三个版本，在修图的“风格”里切换' + (f'；现在用的是 {use}，可以全部撤销。' if use else '；现在的效果没有动。')) + f'用时 {job["seconds"]:.0f} 秒。')
    job['running'] = False; bump()
