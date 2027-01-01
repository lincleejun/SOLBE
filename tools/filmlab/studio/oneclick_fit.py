"""一键出图 against the owner's 24 accepted finals (fast-24c), read only: for each photo what lab/auto.py would do,
how far its picture is from the accepted final inside the accepted crop (mean CIE76 dE and dL on a 96 x 54 grid, as
studio/research/pipeline.md measures), the same for the default develop, and how much the two crops overlap.
usage: python3 tools/filmlab/studio/oneclick_fit.py URL [--ratio 16:9] [--model haiku [--every]] [--also bw] [--no-second] [--sweep] [--sheets DIR] [--json FILE]
URL is a filmlab daemon that has /Volumes/Media/fineart-jobs/_input/verify-24 imported (never the owner's: start one
with FILMLAB_HOME and FILMLAB_CACHE set). --sweep also finds the exposure that would match each final's lightness."""
import io, json, sys, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.check import lab
J = Path('/Volumes/Media/fineart-jobs/fast-24c'); URL = sys.argv[1].rstrip('/'); arg = lambda k, d=None: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d
V = {v['name']: v for v in json.loads((J / 'versions.json').read_text())}; M = {m['id']: m for m in json.loads((J / 'manifest.json').read_text())}
A = {a['name']: a for a in json.load(urllib.request.urlopen(URL + '/api/state'))['assets']}; NEUTRAL = dict(v=2, film=None, p={})
get = lambda path: urllib.request.urlopen(URL + path, timeout=600).read()
def img(id, look): L = {k: v for k, v in look.items() if k != 'crop'}; return Image.open(io.BytesIO(get(f'/img?id={id}&size=lg&look=' + urllib.parse.quote(json.dumps(L))))).convert('RGB')
def cut(im, c): return im.crop((round(c[0] * im.width), round(c[1] * im.height), round(c[2] * im.width), round(c[3] * im.height)))
def grid(im): return np.stack(lab(np.asarray(im.resize((96, 54), Image.BOX), float), np)[1:], -1)
def dist(a, b): d = grid(a) - grid(b); return float(np.sqrt((d ** 2).sum(-1)).mean()), float(d[..., 0].mean())
def iou(a, b):
    i = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1])); return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i)
def one(f):
    v = V[f[:-4]]; m = M[v['photo']]; a = A[Path(m['file']).name]; s = v['settings']; c = [s['CropLeft'], s['CropTop'], s['CropRight'], s['CropBottom']]
    q = urllib.parse.urlencode({k: x for k, x in dict(id=a['id'], ratio=arg('--ratio', '16:9'), model=arg('--model'), every='--every' in sys.argv and 1, second='--no-second' in sys.argv and '0', also=arg('--also')).items() if x})
    r = json.loads(get('/api/auto/plan?' + q)); L = r['look']; fin = Image.open(J / 'finals' / f).convert('RGB'); mine = img(a['id'], L)
    o = dict(name=f[9:-4], group=m['group'], kind=r['u']['kind'], style=v['style'], state=r['state'], why=r['why'], tries={k: v for k, v in r['tries'].items() if k != 'first'}, n=r['u']['n'], result=r['result'], line=r['line'], seconds=r['seconds'], calls=r.get('calls', 0),
             ev=L['p'].get('light.exposure', 0), lr_ev=s['Exposure2012'], angle=L['p'].get('finish.angle', 0), lr_angle=s.get('CropAngle', 0))
    if fin.height > fin.width:          # a vertical photo: Lightroom's crop is in the sensor's frame; of the two ways to turn it, the one that lines up
        neutral = img(a['id'], NEUTRAL); c = min(([1 - c[3], c[0], 1 - c[1], c[2]], [c[1], 1 - c[2], c[3], 1 - c[0]]), key=lambda k: dist(cut(neutral, k), fin)[0])
    o['also'] = [(v['name'], dist(cut(img(a['id'], v['look']), c), fin)[0], cut(img(a['id'], v['look']), [k[0], k[1], k[0] + k[2], k[1] + k[3]] if (k := v['look'].get('crop')) else [0, 0, 1, 1])) for v in r.get('also', [])]          # another direction it offers: its distance to the accepted final, and its picture
    o['dE'], o['dL'] = dist(cut(mine, c), fin); o['dE0'], o['dL0'] = dist(cut(img(a['id'], NEUTRAL), c), fin)
    k = L.get('crop') or [0, 0, 1, 1]; o['crop'] = [k[0], k[1], k[0] + k[2], k[1] + k[3]]; o['lr_crop'] = [round(x, 3) for x in c]; o['iou'] = iou(o['crop'], c)
    if '--sweep' in sys.argv:           # the exposure whose lightness matches the final, by bisection
        lo, hi = -1.5, 2.5
        for _ in range(6):
            e = (lo + hi) / 2; dl = dist(cut(img(a['id'], dict(L, p=dict(L['p'], **{'light.exposure': e}))), c), fin)[1]; lo, hi = (e, hi) if dl < 0 else (lo, e)
        o['ev_fit'] = round((lo + hi) / 2, 2)
    o['pair'] = (fin, cut(mine, o['crop'])); return o
with ThreadPoolExecutor(4) as ex: rows = list(ex.map(one, sorted(p.name for p in (J / 'finals').iterdir() if Path(M[V[p.stem]['photo']]['file']).name in A)))          # the photos of the accepted set that the daemon's current project has
for o in rows:
    print(f"{o['name']:<13}{o['group'][:4]:<5}{o['kind'][:4]:<5}{o['style'][:8]:<9}{'LOOK' if o['state'] == 'look' else 'ok':<5} dE {o['dE']:4.1f} dL {o['dL']:+5.1f} | default dE {o['dE0']:4.1f} dL {o['dL0']:+5.1f} | ev {o['ev']:+.2f}"
          + (f" fit {o['ev_fit']:+.2f}" if 'ev_fit' in o else '') + f" (LR {o['lr_ev']:+.2f}) | crop IoU {o['iou']:.2f} | angle {o['angle']:+.1f} (LR {o['lr_angle']:+.2f}) | {o['seconds']:.1f} s")
    print(f"      {o['line']}" + ''.join('\n      ! ' + w for w in o['why']))
    for name, d, _ in o['also']: print(f"      also offered: {name}, dE {d:.1f} to the accepted final ({o['style']})")
    if o['tries'].get('did'): print(f"      second try on {'、'.join(o['tries']['fired'])}: {o['tries']['did']} -> {'、'.join(o['tries']['after']) or 'clean'} ({'kept' if o['tries']['kept'] else 'dropped'})")
G = lambda rows, k: sum(o[k] for o in rows) / max(len(rows), 1)
for name, sel in (('all', rows), ('animal', [o for o in rows if o['group'] == 'animal']), ('landscape', [o for o in rows if o['group'] == 'landscape']), ('person', [o for o in rows if o['group'] == 'person']),
                  ('natural only', [o for o in rows if o['style'] == 'natural'])):
    print(f"{name:<18} n {len(sel):>2}  dE {G(sel, 'dE'):.1f} (default develop {G(sel, 'dE0'):.1f})  |dL| {sum(abs(o['dL']) for o in sel) / max(len(sel), 1):.1f} (default {sum(abs(o['dL0']) for o in sel) / max(len(sel), 1):.1f})  crop IoU {G(sel, 'iou'):.2f}  flagged {sum(o['state'] == 'look' for o in sel)}")
print(f"kind right {sum(o['kind'] == o['group'] for o in rows)}/{len(rows)}, {sum(o['seconds'] for o in rows) / len(rows):.1f} s per photo, model calls {sum(o['calls'] for o in rows)}")
if arg('--sheets'):                     # one sheet per group: accepted final left, 一键出图 right
    out = Path(arg('--sheets')); out.mkdir(parents=True, exist_ok=True)
    for g in ('animal', 'landscape', 'person'):
        sel = [o for o in rows if o['group'] == g]
        if not sel: continue
        k = 2 + max(len(o['also']) for o in sel); cw, ch, cols = 600 // k, 400 // k, 2; n = -(-len(sel) // cols); sheet = Image.new('RGB', (cols * (k * (cw + 2) + 10), n * (ch + 16)), (24, 24, 24)); d = ImageDraw.Draw(sheet)
        for i, o in enumerate(sel):
            x, y = (i % cols) * (k * (cw + 2) + 10), (i // cols) * (ch + 16)
            for j, im in enumerate(o['pair'] + tuple(v[2] for v in o['also'])):
                t = im.copy(); t.thumbnail((cw, ch)); sheet.paste(t, (x + j * (cw + 2) + (cw - t.width) // 2, y + 14 + (ch - t.height) // 2))
            d.text((x + 2, y + 1), f"{o['name']}  dE {o['dE']:.1f}  crop {o['iou']:.2f}  {'LOOK' if o['state'] == 'look' else 'ok'}", fill=(230, 230, 230))
        sheet.save(out / f'oneclick-{g}.jpg', quality=80, optimize=True)
if arg('--json'): Path(arg('--json')).write_text(json.dumps([{**{k: v for k, v in o.items() if k != 'pair'}, 'also': [v[:2] for v in o['also']]} for o in rows], ensure_ascii=False, indent=1))
