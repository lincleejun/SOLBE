"""交付裁切: one photo reframed for delivery in several shapes at once (3:2, 16:9, 4:5, 1:1), each round the subject and each
checked for a cut subject. The crops are kept beside the edit (asset.crops = {name: [x, y, w, h]}), not in it: a named
crop is geometry only, so every later change to the edit goes out in all of them. The export sends one file per crop.

Where the crop goes is lab/auto.py's rule (understand, crop_for), called as it is. The check here is its own."""
import json, math, re

from . import auto
from .masks import turned
from .schema import ANGLE
from .store import asset, db

SHAPES = ('3:2', '16:9', '4:5', '1:1')


def shape(name):
    """'16:9' -> (name, w / h). A wide shape follows the photo (a vertical photo gets 9:16, as in 一键出图); a tall one (4:5, 9:16) is meant as written."""
    m = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*[:：xX/]\s*(\d+(?:\.\d+)?)\s*', str(name))
    if not m or not float(m.group(1)) or not float(m.group(2)): raise ValueError(f'比例写成 3:2、16:9、4:5 这样，不是 {name}')
    return f'{m.group(1)}:{m.group(2)}', float(m.group(1)) / float(m.group(2))


def cut(c, main, others, tol=.003):
    """what a crop cuts: the subject (or the group framed together) must lie inside it; any other subject inside it or wholly outside"""
    x0, y0, x1, y1 = c[0] - tol, c[1] - tol, c[0] + c[2] + tol, c[1] + c[3] + tol
    inside = lambda b: b[0] >= x0 and b[1] >= y0 and b[2] <= x1 and b[3] <= y1; apart = lambda b: b[2] <= c[0] or b[0] >= c[0] + c[2] or b[3] <= c[1] or b[1] >= c[1] + c[3]
    if main and not inside(main): return '切到了主体'
    if any(not inside(b) and not apart(b) for b in others): return '切到了旁边的另一个主体'
    return ''


def verdict(u, c, angle=0):
    """one crop of one photo checked: {state: ok | cut, crop, px: [w, h] of the export at full size, why}. c and the boxes of u are in the straightened picture."""
    W, H = u['w'] - 2 * u['trim'], u['h'] - 2 * u['trim']; r = math.radians(abs(angle)); k = math.cos(r) + math.sin(r) * max(W / H, H / W)
    px = [round(c[2] * W / k), round(c[3] * H / k)]; why = cut(c, u.get('frame') or u['box'], u.get('all') or [])
    notes = [w for w in ('主体在原片里就贴着画面边缘' if u.get('touches') else '', f'长边只有 {max(px)} 像素' if max(px) < auto.RULES['min_px'] else '') if w]
    return dict(state='cut' if why else 'ok', crop=[round(v, 5) for v in c], px=px, why='；'.join([why] * bool(why) + notes))


def seen(a):
    """auto.understand of the photo, in the picture its crops are fractions of: trimmed, and straightened like its edit"""
    from .looks import auto as of_file
    u = auto.understand(a); angle = ((json.loads(a['edit'] or 'null') or {}).get('p') or {}).get(ANGLE) or 0; ar = u['w'] / u['h']; t = lambda b: b and turned(b, angle, ar)
    return dict(u, box=t(u['box']), frame=t(u.get('frame')), all=[t(b) for b in u.get('all') or []], trim=of_file(a).get('trim') or 0), angle


def plan(a, shapes=SHAPES):
    """{name: {state: ok | cut | none, crop, px, why}} for each shape, nothing saved. none: no crop of that shape holds the subject."""
    u, angle = seen(a); out = {}
    for name, r in map(shape, shapes):
        c, word = auto.crop_for(u, r if r >= 1 or u['w'] >= u['h'] else 1 / r)          # crop_for turns its ratio over for a vertical photo: a tall shape is turned back
        if c is None and '没有裁切' in word: out[name] = dict(state='none', crop=None, px=None, why=word); continue
        out[name] = v = verdict(u, c or [0, 0, 1, 1], angle)
        if not u['box']: v['why'] = '；'.join(w for w in ('没有可以围着裁的主体（没认出来，或者它占满、出了画面），按画面正中裁，没有查切边', v['why']) if w)
    return out


def run(ids, shapes=SHAPES):
    """reframe each photo and keep the crops that hold the subject; returns {id: {name, shapes}}, with error when a photo could not be read"""
    from .looks import parallel
    out = {}; [shape(n) for n in shapes]                  # a shape that is not one is refused before any photo is touched
    def one(i):
        a = asset(i)
        try: p = plan(a, shapes)
        except Exception as e: out[str(i)] = dict(name=a['name'], shapes={}, error=str(e)); return
        now = {**json.loads(a['crops'] or '{}'), **{n: v['crop'] if v['state'] == 'ok' else None for n, v in p.items()}}          # a shape that cuts the subject is not kept
        save(i, {n: c for n, c in now.items() if c}); out[str(i)] = dict(name=a['name'], shapes=p)
    parallel(one, list(dict.fromkeys(int(i) for i in ids))); return out


def save(i, crops): db().execute('UPDATE asset SET crops=? WHERE id=?', (json.dumps(crops, ensure_ascii=False) if crops else None, int(i))); db().commit()


def keep(i, name):
    """the edit's crop as it is now under this name (the whole frame when it has none), checked like the others"""
    a = asset(i); name = str(name).strip()[:20]; c = (json.loads(a['edit'] or 'null') or {}).get('crop') or [0, 0, 1, 1]
    if not name: raise ValueError('给这个裁切起个名字，例如 4:5')
    u, angle = seen(a); save(i, {**json.loads(a['crops'] or '{}'), name: c}); return {name: verdict(u, c, angle)}


def drop(i, name): save(i, {n: c for n, c in json.loads(asset(i)['crops'] or '{}').items() if n != name})


def crop_named(a, name):
    c = json.loads(a['crops'] or '{}').get(name)
    if not c: raise ValueError(f'{a["name"]} 没有叫 {name} 的裁切')
    return None if c == [0, 0, 1, 1] else c
