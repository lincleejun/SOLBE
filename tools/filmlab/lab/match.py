"""追色: fit stock (or no film) and the develop tools to a reference picture, as a background job (JOB['ai'])."""
import hashlib, json
from pathlib import Path

from .looks import command, look_of, parallel, preview, run, set_edit
from .schema import ITEMS
from .store import CACHE, FILMS, JOB, RAW, asset, bump, chat


def lab_stats(jpg):
    """brightness and colour of a picture as nine numbers: Lab means, spreads, and three lightness percentiles"""
    try:
        import numpy as np
        from PIL import Image
    except ImportError: raise ValueError('追色需要 numpy 和 Pillow：pip3 install numpy pillow')
    im = Image.open(jpg).convert('RGB'); im.thumbnail((256, 256))
    a = np.asarray(im, dtype=np.float64) / 255
    lin = np.where(a <= .04045, a / 12.92, ((a + .055) / 1.055) ** 2.4)
    xyz = lin @ np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]]).T / np.array([.9505, 1, 1.089])
    f = np.where(xyz > .008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    L, A, B = 116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])
    return np.array([L.mean(), A.mean(), B.mean(), L.std(), A.std(), B.std(), *np.percentile(L, [5, 50, 95])])


def match(ids, ref):
    """pick the stock and settings whose result is closest to a reference picture in overall brightness and colour.
    Fitted on the first photo, applied to all of them. It compares statistics, not places in the frame."""
    job = JOB['ai'] = dict(kind='match', total=5, done=0, failed=[], running=True, say='')
    try:
        ref = Path(ref).expanduser()
        if not ref.is_file(): raise ValueError(f'找不到参考图：{ref}')
        a = asset(ids[0]); jpg = CACHE / 'refs' / (hashlib.sha1(f'{ref}|{ref.stat().st_mtime_ns}'.encode()).hexdigest()[:16] + '.jpg')
        if not jpg.exists(): jpg.parent.mkdir(parents=True, exist_ok=True); run(command(ref, jpg, None, 440))
        target = lab_stats(jpg); weight = [1, 2, 2, 1, 1.5, 1.5, .5, .5, .5]
        def score(q): return float((((lab_stats(preview(a, look_of(q), 'sm')) - target) * weight) ** 2).sum() ** .5)
        def scores(qs):
            out = [None] * len(qs)
            def one(i): out[i] = score(qs[i])
            parallel(one, range(len(qs))); return out
        before = float((((lab_stats(preview(a, json.loads(a['edit'] or 'null'), 'sm')) - target) * weight) ** 2).sum() ** .5)
        films = [dict(v=2, film=None, p={})] + [dict(v=2, film=f['id'], p={}) for f in FILMS if 'push' not in f['id']]        # no film is a candidate too
        fs = scores(films); best = min(range(len(films)), key=fs.__getitem__); q, cur = films[best], fs[best]; job['done'] = 1; bump()
        knobs = [('light.exposure', .5), ('color.saturation', 25), ('light.contrast', 20), ('light.shadows', 30), ('light.highlights', 30)]
        if Path(a['path']).suffix.lower() in RAW: knobs += [('wb.temp', 600), ('wb.tint', 15)]
        def moved(q, k, d):
            i = ITEMS[k]; return dict(q, p={**q['p'], k: min(max(q['p'].get(k, i['default']) + d, i['min']), i['max'])})
        for rnd in range(4):                                        # try every knob both ways, keep what helps, then halve the steps
            tries = [(k, sgn * step / 2 ** rnd) for k, step in knobs for sgn in (1, -1)]
            got = scores([moved(q, k, d) for k, d in tries]); good = {}
            for (k, d), sc in zip(tries, got):
                if sc < cur - .05 and sc < good.get(k, (None, cur))[1]: good[k] = (d, sc)
            if good:
                both = q
                for k, (d, _) in good.items(): both = moved(both, k, d)
                one_k, (one_d, one_sc) = min(good.items(), key=lambda kv_: kv_[1][1]); sc = score(both)
                q, cur = (both, sc) if sc < one_sc else (moved(q, one_k, one_d), one_sc)
            job['done'] = 2 + rnd; bump()
        for i in ids:               # the fit replaces the edit, so the distance below is that of the picture it leaves; only the crop stays
            crop = (json.loads(asset(i)['edit'] or 'null') or {}).get('crop'); set_edit([i], look={**q, **({'crop': crop} if crop else {})})
        job['say'] = (f'最接近参考图的是 {next((f["name"] for f in FILMS if f["id"] == q["film"]), "不过胶片")}。和参考图的差距从 {before:.1f} 降到 {cur:.1f}'
                      f'（越小越像；只比整体的亮度和色调，不比画面里的具体位置）。已用到 {len(ids)} 张上，原来的调整和蒙版换掉了，裁切保留；可以存成预设。')
    except Exception as e: job['failed'].append(str(e)); job['say'] = f'追色没做成：{e}'
    chat(asset(ids[0])['project_id'], 'ai', job['say'])
    job['done'] = job['total']; job['running'] = False; bump()
