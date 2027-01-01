"""一键出图: for each photo, with no questions asked: understand it (mattes, statistics of the default develop), set a
small number of develop tools from the measurements, crop round the subject at the batch's ratio, level when a horizon
is found reliably, run the checks, try once more when one fires, and say which photos need a look (JOB['auto']).

No model is needed. The rules and every number in RULES come from the owner's accepted work (fast-24c: versions.json,
recipes.json, preference.md, decisions.md of fineart-retouch) and were fitted on its 24 photos by studio/oneclick_fit.py.
The optional small-model pass (pick) only chooses between two finished candidates of a photo the rules were unsure about.

Hooks for the other builders' pieces, each working today in a simple form:
  matte()    the subject, person and sky mattes, from lab/masks.py
  denoise()  "denoise if it helps": LightCraft's noise reduction by ISO, and a word when DxO (lab/dxo.py) would do better; the report offers to queue those"""
import hashlib, json, math, re, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .check import check, lab
from .export import export
from . import dxo
from .looks import look_of, preview, set_edit, trim_of, version
from .masks import SURE, raw_matte, shown_box
from .schema import BUILTINS
from .store import CACHE, JOB, asset, bump, db, kv

NEUTRAL = dict(v=2, film=None, p={})
KINDS = dict(animal='鸟兽', person='人物', landscape='风光')
C = lambda *v: [[round(v[i] / 255, 4), round(v[i + 1] / 255, 4)] for i in range(0, len(v), 2)]
# (fit) the tone curve that takes filmlab's default develop to Lightroom's neutral frame, which every recipe and every accepted number was made on:
# luma quantiles of the two matched on the 24 photos (within 2 of 255 afterwards). The default develop is flatter: its darks 16 higher, its brights 20 lower.
LR_TONE = [(0, 0), (40, 24), (72, 64), (104, 105), (136, 150), (168, 190), (200, 218), (232, 237), (255, 255)]


def over(curve):
    """a recipe's point curve (made on Lightroom's neutral) as one curve on filmlab's default develop: LR_TONE first, then the recipe's"""
    xs, ys = zip(*(curve or [[0, 0], [1, 1]])); out = []
    for x, y in LR_TONE:
        y /= 255; i = max(k for k in range(len(xs) - 1) if xs[k] <= y); out.append([round(x / 255, 3), round(ys[i] + (ys[i + 1] - ys[i]) * (y - xs[i]) / (xs[i + 1] - xs[i]), 3)])
    return out


LRN = dict(v=2, film=None, p={'curve.master': over(None), 'color.saturation': -15})        # filmlab's stand-in for Lightroom's neutral frame: what a photo is measured on
hsl = lambda **c: {f'mixer.{k}.{n}': v for k, t in c.items() for n, v in zip(('hue', 'sat', 'lum'), t) if v}

# Every number the rules use, with where it came from. (r) = recipes.json, (v) = the 24 accepted versions.json, (d) = decisions.md,
# (p) = preference.md, (fit) = fitted on the 24 accepted finals by studio/oneclick_fit.py.
RULES = dict(
    # the part all 22 accepted colour versions share (v); it is also the built-in 成片基调 without its grading.
    # blue hue: (fit) the default develop's blue sky sits 4 to 7 a* toward magenta of the accepted finals (DSC5380, DSC09857); -30 brings it within 2. It belongs in the engine's baseline.
    # saturation: (fit) with LR_TONE on, the default develop carries 1.15 times the colour of Lightroom's neutral frame; -15 makes it 1.0 (dE to that frame 4.8 -> 1.8)
    base={'light.contrast': 6, 'light.shadows': 14, 'light.whites': 10, 'light.blacks': -10, 'color.vibrance': 4, 'color.saturation': -15, 'mixer.blue.hue': -30},
    animal=dict(p={'curve.master': C(0, 0, 50, 42, 128, 126, 204, 206, 255, 250), **hsl(green=(-10, -25, -6), yellow=(-6, -8, -2))},     # (r) bird-even
                subject=dict(exposure=.15, shadows=8, texture=15), surround=-.3),       # (v) the accepted animals' subject masks: exposure 0.15, shadows 8, texture 15 at the median
    dark=dict(subject=dict(exposure=.25, shadows=14, texture=15)),                      # (r) bird-busy, (v) DSC9128: a subject darker than what surrounds it
    # (r) bird-busy "主体周围有比它更亮或更鲜艳的东西", (v) DSC9128: greens and yellows held back, the background quieter. (fit, one photo) what surrounds the
    # subject is colourful (chroma over 20) and uneven (10% to 90% of its lightness over 40 apart): the night heron in the willow is 22.6 / 53.6, the next of the accepted ten 18.3 / 1.7
    busy=dict(at=(20, 40, 15), p=hsl(green=(-8, -40, -18), yellow=(-6, -25, -10)), background=dict(exposure=-.12, saturation=-18, clarity=-12)),
    backlit=dict(subject=dict(exposure=1.2, shadows=60, texture=18, clarity=8, highlights=-30)),      # (r) bird-backlit "提亮主要靠主体的阴影": a black shape, only on a denoised source; (d 30) the checks stop a lift that shows
    white=dict(p={'light.whites': 4, 'curve.master': C(0, 0, 52, 42, 126, 122, 202, 208, 255, 251)},                                       # (r) bird-white
               subject=dict(shadows=4, texture=16, clarity=5, highlights=-10), surround=0),
    landscape=dict(p={'effects.clarity': 9, 'effects.dehaze': 5, 'curve.master': C(0, 0, 54, 46, 128, 130, 202, 212, 255, 252), 'vignette.amount': -8,   # (r) land-mountain-clear
                      **hsl(blue=(0, -26, -2), aqua=(6, -15, -4), orange=(-4, 8, 3))}, sky=-.12),
    person=dict(p={'light.contrast': 2, **hsl(orange=(0, -4, 5), red=(2, -4, 0), green=(-8, -20, -6)),                                     # (r) person-soft
                   'grading.shadows.hue': 215, 'grading.shadows.sat': 4, 'grading.highlights.hue': 42, 'grading.highlights.sat': 4},
                subject=dict(exposure=.1, shadows=8), surround=-.15),
    hi=((65, 0), (75, -10), (85, -25), (97, -30), (101, -60)),   # (d 9) no highlights, no recovery: brightest 5% under 65 / 75 / 85 -> 0 / -10 / -25, else the recipes' -30; (v) DSC5416, a clipped sky: -75
    # exposure. (fit) with the recipe on and exposure 0 the accepted finals are matched within 0.3 stops on 13 of 24. What moved the others:
    # All of it is measured inside the crop, on the default develop under LR_TONE (the frame the owner's numbers were written on).
    floor=dict(animal=42, person=75),                     # (d 29, fit) a dim frame (brightest 5% under 42) is raised until they reach this; accepted: 40 and 42 for dark birds on a dusk sky, 66-92 for people
    floor_subject=45,                                     # (d 15, 29, v DSC09195) ... but when the bright end is the subject itself (a bird in front of a dark wood), until the subject's median is here: accepted 49, and 40 to 63 is where accepted birds sit
    bright=(46, 44, -.6),                                 # (fit, p 6a) a frame whose median is above 46 comes down to 44: the eight accepted finals that started there sit at 40 to 45
    short=(66, 68, .4, 50),                               # (fit) a bright end under 66 goes up to 68, by at most 0.4 stops (d 31), unless the frame started under 50 (a dusk stays a dusk: DSC8809): accepted 67 to 76 for DSC01121, DSC2801, DSC7179, DSC9128
    grey=(50, 9, 75, 1.0),                                # (r) bird-grey-sky "环境色接近中性，反差低 ... 背景到 75-90": a ground brighter than 50, chroma under 9, behind a darker subject is raised to 75, by at most a stop (v DSC05487: 74)
    ev=dict(animal=(-.6, 1.8), person=(-.6, 1), landscape=(-.6, .4)),    # (v) accepted Exposure2012 runs -0.4 ... +1.9; (d 29) 1.8 at most; a dusk landscape is never raised (dim frames are only raised for animals)
    white_top=90,                                         # (r) bird-white "白羽最亮处不超过 97"; (d 15) feathers go white above it
    bright_subject=45,                                    # (d 15) a subject already brighter than this gets at most +0.1 through its mask
    dark_gap=12,                                          # (fit) a subject this many L under its surroundings gets the stronger mask
    radial=(.66, .90, 3),                                 # (v) 四周收光: an ellipse of this share of the frame, or 3x the subject, centred on it
    size=(.38, .56), min_px=2000,                         # (fit) crop height = 0.38 + 0.56 x the subject's size: within 0.04 on 8 of the 10 accepted animal crops; (v) never under 2000 px
    even=(10, .40),                                       # (fit) ... but on open water or an empty sky (spread() under 10) the subject fills 0.40 of the crop: accepted 0.27 for the puffin where the rule above says 0.44, 0.37 for the pair of ibis (0.46);
                                                          # the hummingbird with its arc of drops (19) and the bird on a twig (36) keep the rule above. It only bites under a size of 0.2: of 81 unseen frames 3 come closer, by 0.02 to 0.05
    # another direction, kept as a second version and never instead of the natural one. Black and white (p 9: "完整的黑、灰、白"; not chosen: flat grey, too dark, colour is the point):
    # a landscape whose colour carries little (mean chroma under 10), with a full range (2% to 98% of its lightness 60 apart) that is not mostly dark (under 40% below L 15).
    # (fit) fast-24c: offered on two of nine landscapes, the two accepted as black and white (DSC06277 8.8 / 73 / 27%, R0010329 3.3 / 66 / 4%). scale-93, 22 landscapes the rule
    # never saw: offered on all three accepted as black and white (DSC03615, DSC05463, R0010329) and on four accepted in colour (DSC05123, DSC04065, _DSC7047, and R0010020,
    # whose final is golden). So it finds the ones he took and is right about half the time: an offer. A limit of 9 would drop three of the four at 16:9 but loses
    # DSC03615 and DSC06277 at 3:2 (the number moves by 0.5 with the crop), so it stays 10. DSC06277 was accepted natural in one batch and black and white in the other.
    bw=dict(at=(10, 60, 40), p={'treatment': 'bw', 'light.contrast': 22, 'light.whites': 24, 'light.blacks': -22, 'effects.clarity': 8, 'curve.master': C(0, 0, 50, 32, 122, 118, 198, 220, 255, 255)}),     # (r) bw-shape
    headroom=.13,                                         # (v) the three accepted people: crop top sits 0.13 of the frame above the person's box
    nr_iso=1600,                                          # (v) every accepted high-ISO animal was denoised first
    animal_sure=.05,                                      # (fit) see kind_of
    black_subject=12,                                     # (fit) DSC00176, DSC05487, DSC05946 (0 to 7; every other accepted subject is 27 or more): a subject under this L is a black shape; said, not hidden
)


# ---- 1. understand ---------------------------------------------------------------------------------

def matte(a, kind):
    """filmlab-matte's answer for this photo (None when it found nothing), through lab/masks.py so that it is the matte
    the renders use: boxes in the frame filmlab shows, 'file' (the patch round what was found) and 'rect' (where it lies).
    Vision can lose a subject in the denoised DNG that it sees in the original (DSC05487: nothing found in the DNG): then
    the original's matte is used, moved to the DNG's frame, and 'moved' says so."""
    t = trim_of(a['path'], json.loads(a['meta'] or '{}')); j, f = raw_matte(a['path'], kind); move = None
    if not f and kind == 'subject' and a['path'] != a['orig']:
        j, f = raw_matte(a['orig'], kind); d = json.loads(a['dxo']); (W0, H0), (W1, H1), (sx, tx, sy, ty) = d['size0'], d['size1'], d['map']; t = 0
        move = lambda b: [round(v, 5) for v in ((sx * b[0] * W0 + tx) / W1, (sy * b[1] * H0 + ty) / H1, (sx * b[2] * W0 + tx) / W1, (sy * b[3] * H0 + ty) / H1)]
    if not f: return None
    w, h = j['input']['width'], j['input']['height']; fit = lambda b: (move or (lambda x: x))(shown_box(b, w, h, t))
    return dict(j, file=str(f), rect=fit(j['output']['rect']), box=fit(j['box']) if j.get('box') else None, instances=[dict(i, box=fit(i['box'])) for i in j.get('instances', [])], moved=bool(move))


def kind_of(s, p):
    """animal (or a thing), person, landscape, from the subject and person mattes. On the 24 accepted photos: 24 right.
    The person matte alone is not believed: on a day of birds it found "people" in 24 of 150 frames (standing owls, rocks).
    A person is one the subject matte also sees in the same place."""
    def iou(a, b): i = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1])); return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i)
    sure = bool(s) and s.get('animal', 0) >= RULES['animal_sure']          # ponytail: a person with a dog is read as an animal; ask the classifier for "people" too if that ever matters
    if p and p['coverage'] >= .02 and (not s or iou(p['box'], s['box']) >= .5) and not sure: return 'person'
    if not s: return 'landscape'
    i = next((i for i in s['instances'] if i['index'] in s['chosen']), s['instances'][0])
    # a "subject" that fills the frame or runs off it is the scene itself, unless Vision's classifier sees an animal in it (filmlab-matte's "animal"):
    # (fit) 0.000 to 0.002 for the three such accepted landscapes (a sequoia, Half Dome, a facade), 0.11 to 0.79 for seven such birds of 2026-12-12 (owls, a gull, grackles)
    return 'landscape' if (i['area'] > .6 or i['touches_edge'] and i['area'] >= .2) and not sure else 'animal'


def stats(jpg, m=None, box=None, crop=None, rect=None):
    """lightness (CIE L) of a picture inside its crop: median, 5%, 95%; with a matte the subject's median and 95%, and the median of what surrounds it"""
    import numpy as np
    from PIL import Image
    im = Image.open(jpg).convert('RGB'); im.thumbnail((600, 600)); _, L, A_, B_ = lab(np.asarray(im, float), np); H, W = L.shape; c = crop or [0, 0, 1, 1]
    F = L[round(c[1] * H):round((c[1] + c[3]) * H), round(c[0] * W):round((c[0] + c[2]) * W)]
    y, x = slice(round(c[1] * H), round((c[1] + c[3]) * H)), slice(round(c[0] * W), round((c[0] + c[2]) * W))
    o = dict(med=np.median(F), p5=np.percentile(F, 5), p95=np.percentile(F, 95), p2=np.percentile(F, 2), p98=np.percentile(F, 98), dark=(F < 15).mean() * 100, c=np.hypot(A_[y, x], B_[y, x]).mean())
    if m:
        r = rect or [0, 0, 1, 1]; x0, y0 = round(r[0] * W), round(r[1] * H); full = Image.new('L', (W, H))           # the matte is a patch laid over rect
        full.paste(Image.open(m).convert('L').resize((max(1, round(r[2] * W) - x0), max(1, round(r[3] * H) - y0))), (x0, y0)); S = np.asarray(full) > 127
        if S.sum() >= 12:
            bw, bh = box[2] - box[0], box[3] - box[1]; x0, x1, y0, y1 = (max(0, int(v)) for v in ((box[0] - bw) * W, (box[2] + bw) * W, (box[1] - bh) * H, (box[3] + bh) * H))
            near = np.zeros((H, W), bool); near[y0:y1 + 1, x0:x1 + 1] = True; near &= ~S
            O = near if near.sum() > 50 else ~S
            o |= dict(sub=np.median(L[S]), sub95=np.percentile(L[S], 95), out=np.median(L[O]), out_c=np.median(np.hypot(A_[O], B_[O])), out_w=np.percentile(L[O], 90) - np.percentile(L[O], 10),
                      out_mix=100 * min((B_[O] > 8).mean(), (B_[O] < -8).mean()))           # how much of the surroundings is on the lesser side of warm (greens, yellows) against cold (sky, water), in percent
    return {k: round(float(v), 1) for k, v in o.items()}


def spread(jpg, box):
    """how uneven the frame is away from the subject: the 10% to 90% spread of the median lightness of the blocks of a 12 x 8 grid
    that do not touch the subject's box. Open water or an empty sky is under 10; a perch, a shore or points of light are well over."""
    import numpy as np
    from PIL import Image
    L = lab(np.asarray(Image.open(jpg).convert('RGB').resize((240, 160)), float), np)[1]
    v = [np.median(L[y * 20:y * 20 + 20, x * 20:x * 20 + 20]) for y in range(8) for x in range(12) if not ((x + 1) / 12 > box[0] - .02 and x / 12 < box[2] + .02 and (y + 1) / 8 > box[1] - .02 and y / 8 < box[3] + .02)]
    return round(float(np.percentile(v, 90) - np.percentile(v, 10)), 1) if len(v) >= 12 else 99


def foreground(jpg):
    """a dark band along the bottom of a landscape (a shadowed rock, a black slope): (its height as a fraction of the frame, whether it ends
    in a hard step), or None. Rows count while their median lightness is under 12 and under a quarter of the frame's; 5% to 30% is a band."""
    import numpy as np
    from PIL import Image
    im = Image.open(jpg).convert('RGB'); im.thumbnail((300, 300)); L = lab(np.asarray(im, float), np)[1]; rows = np.median(L, 1)[::-1]; H = len(rows); lim = min(12, .25 * np.median(L))
    n = next((k for k, v in enumerate(rows) if v >= lim), H)
    return (round(n / H, 3), bool(rows[min(n + H // 33, H - 1)] - rows[max(n - 1, 0)] > 40)) if .05 * H <= n <= .3 * H else None


def horizon(sky):
    """the angle (degrees, as finish.angle) that levels the photo, from the lower edge of the sky matte, or None.
    Only a long, straight edge counts: a ridge or a tree line bends and is refused. Gated on the 24 accepted photos."""
    import numpy as np
    from PIL import Image
    if not sky or sky.get('confidence', 0) < .9 or sky.get('warnings'): return None
    m = Image.open(sky['file']).convert('L'); r = sky['input']['height'] / sky['input']['width']          # the patch is square: back to the photo's shape
    m = np.asarray(m.resize((512, round(512 * r)) if r <= 1 else (round(512 / r), 512))) > 127; H, W = m.shape
    cols = [x for x in range(W) if m[0, x] and not m[:, x].all()]
    if len(cols) < .8 * W: return None
    y = np.array([np.argmin(m[:, x]) for x in cols], float); x = np.array(cols, float); k, b = np.polyfit(x, y, 1); res = np.abs(y - (k * x + b))
    deg = math.degrees(math.atan(k))
    # (fit) of the five accepted photos that were levelled this finds one (a sea horizon, -0.9 against the accepted -0.88) and refuses a headland at 3.3 degrees
    return round(deg, 1) if np.percentile(res, 90) < .0025 * max(W, H) and .3 <= abs(deg) <= 2.5 else None       # ponytail: a straight sky edge only; a line detector on the photo if this refuses too often


def denoise(a, u):
    """hook "denoise if it helps": the p values that clean this photo, and a word for the report. A photo already on its
    DxO DNG needs nothing. Otherwise LightCraft's own noise reduction from ISO 1600 on top of Apple's at decode, and when
    DxO would do better (dxo.wants) the word says so: DxO takes 16 to 22 s a photo and is never started from here; the
    report offers to queue those photos, and the edit follows the photo to its DNG when that arrives."""
    if a['path'] != a['orig']: return {}, '用的是 DxO 降噪后的 DNG'
    try: iso = float(json.loads(a['meta'] or '{}').get('iso') or 0)
    except (TypeError, ValueError): iso = 0
    nr = {'detail.nr_luminance': 20, 'detail.nr_color': 25} if iso >= RULES['nr_iso'] else {}
    return nr, (f'ISO {iso:.0f}，' + ('先用了轻度降噪；' if nr else '') + 'DxO 降噪会更干净（报告里可以排队）') if dxo.wants(a) else f'ISO {iso:.0f}，用了轻度降噪' if nr else ''


def understand(a):
    """what the photo is, cheaply: kind, subject box and mattes, lightness of the default develop inside and outside the subject"""
    got = {}
    def one(k):
        try: got[k] = matte(a, k)
        except Exception as e: got[k] = None; got['err'] = str(e)
    ts = [threading.Thread(target=one, args=(k,)) for k in ('subject', 'person', 'sky')]; [t.start() for t in ts]; [t.join() for t in ts]
    s, p, sky = got['subject'], got['person'], got['sky']; kind = kind_of(s, p); m = json.loads(a['meta'] or '{}')
    w, h = m.get('w') or (s or p or sky or {}).get('input', {}).get('width') or 3, m.get('h') or (s or p or sky or {}).get('input', {}).get('height') or 2
    sub = p if kind == 'person' else s if kind == 'animal' else None
    inst = sub and next((i for i in sub['instances'] if i['index'] in sub['chosen']), sub['instances'][0])
    near = [i['box'] for i in sub['instances'] if i['area'] >= .3 * inst['area']] if sub else []         # two birds flying together are framed together
    u = dict(kind=kind, w=w, h=h, iso=m.get('iso'), box=sub and sub['box'], matte=sub and sub['file'], rect=sub and sub.get('rect'), moved=bool(sub and sub.get('moved')), sky=sky, err=got.get('err'),
             frame=[min(b[0] for b in near), min(b[1] for b in near), max(b[2] for b in near), max(b[3] for b in near)] if len(near) > 1 else None,
             touches=bool(inst and inst['touches_edge']), score=inst and inst.get('score'), others=len(sub['instances']) - 1 if sub else 0, all=[i['box'] for i in sub['instances'] if i is not inst] if sub else [])
    if kind == 'animal': u['even'] = spread(preview(a, LRN, 'lg'), u['frame'] or u['box'])
    if kind == 'landscape': u['fore'] = foreground(preview(a, LRN, 'lg'))
    return u


# ---- 2. tone ------------------------------------------------------------------------------------------

def tone(a, u):
    """the look for this photo before exposure is solved: the accepted base, the recipe of its situation, highlights from
    the histogram, a subject mask and quieter surroundings. Returns (look, words for the report)."""
    R, n, kind = RULES, u['n'], u['kind']; say = []
    white = kind == 'animal' and n.get('sub', 0) > 68 and n['sub95'] > 85; u['white'] = white; g = R['grey']
    u['grey'] = kind == 'animal' and not white and 'sub' in n and n['out'] > g[0] and n['out_c'] < g[1] and n['sub'] < n['out'] - R['dark_gap']
    r = dict(R['white' if white else kind]); p = {**R['base'], **(R[kind]['p'] if white else {}), **r['p']}; masks = []
    busy = kind == 'animal' and not white and n.get('out_c', 0) > R['busy']['at'][0] and n['out_w'] > R['busy']['at'][1] and n['out_mix'] > R['busy']['at'][2]
    if busy: p.update(R['busy']['p']); say.append('背景杂乱：压住绿和黄，背景收一点')
    if white: say.append('白色主体：保住高光')
    if u['grey']: say.append('灰白的天或水衬着暗的主体：整体提亮，不让它发闷')
    elif kind == 'animal' and n.get('sub', 99) < R['black_subject'] and a['path'] != a['orig']: r['subject'] = R['backlit']['subject']; say.append('主体是黑的，源文件降过噪：用蒙版把暗部提出来')
    elif kind == 'animal' and 'sub' in n and n['out'] - n['sub'] > R['dark_gap'] and n['sub95'] < R['white_top']: r['subject'] = R['dark']['subject']; say.append('主体比周围暗：多提一点')       # 75 was set on the flat decode; under LR_TONE the night heron's pale belly reads 88 and the rule fitted on it (DSC9128) stopped firing
    hi = next(v for lim, v in R['hi'] if n['p95'] < lim)
    if hi: p['light.highlights'] = hi; say.append(f'高光 {hi}')
    if u['matte'] and r.get('subject'):
        adj = dict(r['subject'])
        if n.get('sub', 0) > R['bright_subject'] and adj.get('exposure', 0) > .1: adj['exposure'] = .1
        # a found mask, so the render makes the matte lab/masks.py's way (edge pulled inside the outline: no bright rim) and finds it again when the source changes
        masks.append(dict(kind='object', matte=u['matte'], rect=u['rect'], name='主体', adjust=adj) if u['moved'] else dict(kind='person' if kind == 'person' else 'subject', name='主体', adjust=adj))
    if busy and masks and not u['moved']: masks.append(dict(kind='background', name='背景收敛', adjust=dict(R['busy']['background'])))
    if u['box'] and r.get('surround'):
        b = u['box']; rw, rh, k = R['radial']
        masks.append(dict(kind='radial', center=[(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], rx=max(rw, k * (b[2] - b[0])) / 2, ry=max(rh, k * (b[3] - b[1])) / 2, feather=100, invert=True,
                          name='四周收光', adjust=dict(exposure=r['surround'])))
        say.append('四周收光')
    sky = u['sky']
    if r.get('sky') and sky and sky.get('confidence', 0) >= SURE and not sky.get('warnings') and .05 < sky['coverage'] < .7:
        masks.append(dict(kind='sky', feather=30, name='天空', adjust=dict(exposure=r['sky']))); say.append('天空收一点')
    p['curve.master'] = over(p.get('curve.master'))
    nr, word = denoise(a, u); p.update(nr)
    if word: say.append(word)
    return dict(v=2, film=None, p=p, masks=masks), say


def target(u, s, ev):
    """how many stops the exposure should still move, from the measured result s (inside the crop). The frame is judged by
    its ends and its middle; the subject is never chased with the exposure (d 15, 23: that is what blew the feathers).
    White feathers stay under white_top; a dim frame is raised by its bright end; a bright frame comes down to where the
    accepted ones sit; a bright end that fell short is brought up a little."""
    R = RULES; kind = u['kind']; lo, hi = R['ev'][kind]; n = u['n']; d = 0; (over_, to, down), (under, up_to, up, gate) = R['bright'], R['short']
    if n['p95'] < R['floor'].get(kind, 0):
        now, want = (s['sub'], R['floor_subject']) if kind == 'animal' and n.get('sub', 0) > n.get('out', 99) else (s['p95'], R['floor'][kind])
        if now < want or ev > 0 and now > want + 2: d = max(stops(now, want), -ev)                # both ways: the first step can overshoot
    elif u.get('grey'): d = stops(s['out'], R['grey'][2]) if s['out'] < R['grey'][2] - 2 else 0
    # (unseen 2026-12-12) not when the subject is darker than what surrounds it: an owl in front of bright water was buried, and the second try then put the exposure back
    elif (s['med'] > over_ or ev < 0 and s['med'] > to + 1) and n.get('out', 0) - n.get('sub', 99) <= R['dark_gap']: d = max(stops(s['med'], to), min(down - ev, 0))
    elif kind != 'person' and s['p95'] < under and n['p95'] >= gate: d = max(min(stops(s['p95'], up_to), up - ev, stops(s['med'], over_)), 0)
    if u.get('white') and s.get('sub95', 0) > R['white_top']: d = min(d, max((R['white_top'] - s['sub95']) / 12, min(-.3 - ev, 0)))        # (r) bird-white: -0.6 to -0.1; the accepted puffin keeps a specular 99
    return min(max(ev + d, lo), hi) - ev


def stops(now, want): return math.log2((max(want, 1) / 100) ** 2.4 / (max(now, 1) / 100) ** 2.4) if now != want else 0       # ponytail: L as a 2.4 gamma, good to a few tenths; the loop measures again


def solve(a, u, L):
    """set light.exposure by measuring the render, at most three rounds (about 30 ms each)"""
    ev = 0.0
    for _ in range(4):
        L['p']['light.exposure'] = round(ev, 2); d = target(u, stats(preview(a, look_of(L), 'lg'), u['matte'], u['box'], u.get('crop'), u['rect']), ev)
        if abs(d) < .08: break
        ev += d * .85
    if not L['p']['light.exposure']: L['p'].pop('light.exposure')


# ---- 3. crop and level --------------------------------------------------------------------------------

def crop_for(u, ratio):
    """[x, y, w, h] as fractions of the frame at this ratio (w:h of a horizontal photo; a vertical one gets the inverse),
    or None for no crop, and a word for the report. The subject is centred (35-65%) and never cut, nor is any other
    subject in the frame; people keep their headroom."""
    R, W, H, b, kind = RULES, u['w'], u['h'], u.get('frame') or u['box'], u['kind']
    if not ratio: return None, ''
    ar = ratio if W >= H else 1 / ratio; fw, fh = min(1, ar * H / W), min(1, W / (ar * H))       # the largest crop of this shape, in frame fractions
    k = fw / fh; said = f'裁成 {name(ratio, W, H)}'                                                  # k: w / h of any crop of this shape, in frame fractions
    place = lambda c, size: min(max(c - size / 2, 0), 1 - size)
    if not b or kind == 'landscape':
        band, hard = u.get('fore') or (0, False)
        # a dark foreground that ends in a hard step, where the crop spans the frame's height (a vertical 9:16): the crop ends at the step. Moving a wider crop
        # up off a soft dark slope was tried and dropped: it took DSC01121 further from its accepted crop (0.92 to 0.87)
        if band and hard and fh > 1 - band and min_side(u, k) <= 1 - band: h = 1 - band; return [round(v, 4) for v in (place(.5, h * k), 0, h * k, h)], said + '，去掉底下的暗前景'
        return (None, '') if fw > .995 and fh > .995 else ([place(.5, fw), place(.5, fh), fw, fh], said)
    low = min_side(u, k)
    for _ in range(4):
        bw, bh, cx, cy = b[2] - b[0], b[3] - b[1], (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if bw > fw + .002 or bh > fh + .002:
            if kind == 'person' and bw <= fw and b[3] > .97:        # a person who already leaves the frame at the bottom: keep the head and the headroom
                return [round(place(cx, fw), 4), round(min(max(b[1] - R['headroom'], 0), 1 - fh), 4), fw, fh], said + '，人在下沿出画（原片也是）'
            return None, f'{name(ratio, W, H)} 装不下主体，没有裁切'
        size = max(bh, bw / k); loose = R['size'][0] + R['size'][1] * size
        if u.get('even', 99) < R['even'][0]: loose = min(loose, size / R['even'][1])                 # nothing else in the frame to keep: closer
        h = fh if kind == 'person' else min(max(loose, bh * 1.12, bw / k * 1.12, low), fh); w = h * k
        x = place(cx, w); y = min(max(b[1] - R['headroom'], 0), 1 - h) if kind == 'person' else place(cy, h)
        if kind == 'person' and y + h < b[3]: y = min(b[3] - h, b[1])                          # the feet matter more than the headroom
        cut = [i for i in u.get('all') or [] if min(i[2], x + w) > max(i[0], x) and min(i[3], y + h) > max(i[1], y) and (i[0] < x - .002 or i[1] < y - .002 or i[2] > x + w + .002 or i[3] > y + h + .002)]
        if not cut: break
        b = [min(b[0], *(i[0] for i in cut)), min(b[1], *(i[1] for i in cut)), max(b[2], *(i[2] for i in cut)), max(b[3], *(i[3] for i in cut))]      # another bird on the crop's edge comes in whole
    else: return None, '裁切会切到别的主体，没有裁切'
    if x > b[0] + .002 or y > b[1] + .002 or x + w < b[2] - .002 or y + h < b[3] - .002: return None, '裁切会切到主体，没有裁切'
    if w > .995 and h > .995: return None, ''
    return [round(v, 4) for v in (x, y, w, h)], said + ('（主体小，裁到 2000 像素为止）' if kind == 'animal' and h == low else '')


def min_side(u, k):
    """the crop height (frame fraction) whose long edge is RULES['min_px'] pixels"""
    W, H = u['w'], u['h']; return RULES['min_px'] / (W * k) if W * k >= H else RULES['min_px'] / H


def name(ratio, W, H):
    r = ratio if W >= H else 1 / ratio
    return next((n for n, v in (('16:9', 16 / 9), ('3:2', 1.5), ('4:3', 4 / 3), ('1:1', 1), ('4:5', .8), ('3:4', .75), ('2:3', 2 / 3), ('9:16', 9 / 16)) if abs(v - r) < .01), f'{r:.2f}:1')


def ratio_of(s):
    """'3:2', '16:9', '1.5' -> a number; '', 'none', '原比例' -> None (no crop)"""
    if s in (None, '', 'none', '原比例', 0): return None
    m = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(?:[:：/xX]\s*(\d+(?:\.\d+)?))?\s*', str(s))
    if not m or not float(m.group(1)) or m.group(2) and not float(m.group(2)): raise ValueError(f'比例写成 3:2、16:9 这样，不是 {s}')
    r = float(m.group(1)) / float(m.group(2) or 1); return max(r, 1 / r)


# ---- 4. check and decide ------------------------------------------------------------------------------

LOOK_AT = ('subject', 'white', 'black', 'light', 'cutout', 'cast', 'dense', 'tone')      # a warning of these means "需要你看一眼"; noise and detail are not flagged


def found(a, L, u):
    """the rules of lab/check.py that fired on this look: [(id, level, name, text)]"""
    c = check(a['id'], look_of(L), u['box'])
    if c['level'] == 'err': return [('err', 'bad', '检查', c.get('say') or '没查成')]
    return [(r['id'], r['level'], r['name'], r['text']) for r in c['rules'] if r['level'] in ('bad', 'warn') and (r['level'] == 'bad' or r['id'] in LOOK_AT)]


def second_try(L, fired):
    """pull back whatever caused the warning; returns what was done, in words ('' when there is nothing to pull)"""
    p, masks, did = L['p'], L.get('masks', []), []
    sub = next((m for m in masks if m.get('name') == '主体'), None); ids = {f[0] for f in fired}
    def move(k, d, lo, hi): p[k] = min(max(p.get(k, 0) + d, lo), hi)
    if 'white' in ids: move('light.highlights', -30, -90, 0); p['light.whites'] = 0; did.append('高光再压 30、白色回 0')
    if 'black' in ids: move('light.shadows', 16, 0, 50); p['light.blacks'] = 0; did.append('阴影再提、黑色回 0')
    if 'subject' in ids:
        hot = '太亮' in next(f[3] for f in fired if f[0] == 'subject')
        if hot and p.get('light.exposure', 0) < .3 and sub and sub['adjust'].get('exposure'): sub['adjust'].pop('exposure'); did.append('去掉主体提亮')
        else: move('light.exposure', -.3 if hot else .4, -1, 2); did.append('曝光 −0.3' if hot else '曝光 +0.4')
    if ids & {'light', 'tone'}:
        L['masks'] = masks = [m for m in masks if m.get('name') not in ('四周收光', '背景')]; p.pop('vignette.amount', None); move('light.exposure', .25, -1, 2); did.append('去掉四周收光、曝光 +0.25')
    if 'cutout' in ids and sub:
        sub['adjust'] = {k: round(v / 2, 2) for k, v in sub['adjust'].items()}; L['masks'] = [m for m in masks if m.get('name') != '背景']; did.append('主体提亮减半、背景不压')
    # a colour warning (not a problem) is left alone: on a blue sky it is the base's own blue (RULES base), and taking the colour work out moved DSC09857 away from its accepted final (dE 4.8 to 5.4)
    if 'dense' in ids or ('cast', 'bad') in {f[:2] for f in fired}:
        for k in [k for k in p if k.startswith(('grading.', 'mixer.'))] + ['color.vibrance']: p.pop(k, None)
        did.append('去掉调色')
    return '、'.join(did)


# ---- 5. the small model, only where the rules are unsure ----------------------------------------------

def pick(a, u, A, B, model='haiku'):
    """two finished candidates of one photo side by side; a small model says which is the better picture (the owner's
    notes: models are reliable at choosing between two renders, not at judging one). Returns the chosen look, or None
    when it could not be asked. One call, 5 to 10 s; the answer is kept, so asking again costs nothing."""
    from PIL import Image
    key = hashlib.sha1(json.dumps([a['path'], A, B, model], sort_keys=True).encode()).hexdigest(); swap = int(key, 16) % 2 == 1          # which one is on the left changes from photo to photo
    f = CACHE / 'auto' / (key[:16] + '.jpg'); ans = f.with_suffix('.txt')
    if not ans.exists():
        ims = [Image.open(preview(a, L, 'lg')).convert('RGB') for L in ((B, A) if swap else (A, B))]; c = A.get('crop')
        if c: ims = [i.crop((round(c[0] * i.width), round(c[1] * i.height), round((c[0] + c[2]) * i.width), round((c[1] + c[3]) * i.height))) for i in ims]
        for i in ims: i.thumbnail((640, 640))
        w, h = ims[0].size; sheet = Image.new('RGB', (2 * w + 12, h), 'white'); sheet.paste(ims[0], (0, 0)); sheet.paste(ims[1], (w + 12, 0))
        f.parent.mkdir(parents=True, exist_ok=True); sheet.save(f, quality=85)
        q = (f'Read {f} 。这是同一张{KINDS[u["kind"]]}照片的两个修图结果，左边是 A，右边是 B，只有明暗不同。'
             '选更好的一张：主体看得清、不发白也不发黑，画面不灰闷，高光还有层次，主体不像贴上去的，看起来自然。只回答一个字母 A 或 B。')
        try: r = subprocess.run(['claude', '-p', q, '--allowedTools', 'Read', '--model', model], capture_output=True, text=True, timeout=90)
        except (OSError, subprocess.TimeoutExpired): return None
        m = re.findall(r'(?<![A-Za-z])([AB])(?![A-Za-z])', r.stdout)
        if not m: return None
        ans.write_text(m[-1])
    return (B if swap else A) if ans.read_text() == 'A' else (A if swap else B)


def other(L, u, s, dark):
    """the second candidate for a photo the rules are unsure about: a black subject lifted through its mask (r bird-backlit),
    else the whole frame 0.4 stops brighter or darker, toward where accepted frames sit (v: median L 43)"""
    B = json.loads(json.dumps(L)); sub = next((m for m in B.get('masks', []) if m.get('name') == '主体'), None)
    if dark and sub: sub['adjust'].update(exposure=.5, shadows=34); return look_of(B), '主体多提亮'
    up = s['med'] < 43; B['p']['light.exposure'] = round(B['p'].get('light.exposure', 0) + (.4 if up else -.4), 2); return look_of(B), '亮' if up else '暗'


# ---- the batch ----------------------------------------------------------------------------------------

def unsure(a, L, u):
    """why this result needs a look: the checks that fired, and a subject that is a black shape"""
    fired = found(a, L, u); s = stats(preview(a, L, 'lg'), u['matte'], u['box'], u.get('crop'), u['rect']); dark = s.get('sub', 99) < RULES['black_subject']
    return fired, s, dark


def plan(a, ratio=1.5, model=False, style=None, every=False, second=True, also=()):
    """everything for one photo, nothing saved: {look, state: done | look, why: [...], line, u, seconds, calls}.
    model: False, or 'haiku' / 'sonnet' to let it choose between two candidates of an unsure photo (every: of every photo)"""
    t0 = time.time(); u = understand(a); crop, word = crop_for(u, ratio); u['crop'] = crop
    u['n'] = stats(preview(a, LRN, 'lg'), u['matte'], u['box'], crop, u['rect']); L, say = tone(a, u); solve(a, u, L); why = []
    ev = L['p'].get('light.exposure', 0)
    if ev: say.insert(0, f'曝光 {ev:+.2f}')
    if ev >= RULES['ev'][u['kind']][1] > 0: why.append(f'原片很暗，曝光已经加到上限 {ev:+.1f} 档')
    angle = horizon(u['sky'])
    if angle: L['p']['finish.angle'] = angle; say.append(f'拉直 {angle:+.1f}°')
    elif u['kind'] != 'animal': say.append('没找到可靠的地平线，没有拉直')
    if crop: L['crop'] = crop
    if word: say.append(word)
    if '没有裁切' in word: why.append(word)
    if u.get('err'): why.append('蒙版没做成：' + u['err'])
    if u['kind'] == 'animal' and u['touches']: why.append('主体贴着画面边缘或出了画：看一下裁切，旁边可能还有没认出来的主体')       # the one wrong crop of twenty unseen frames (DSC00490) was such a frame
    if u['kind'] == 'animal' and u['others']: say.append(f'画面里有 {u["others"] + 1} 个主体，按最显眼的那个调')
    if style:               # a preset or a film look laid over the automatic tone: its film and its values win, the masks add up
        L = {**L, **{k: style[k] for k in ('film', 'scan', 'print', 'scanner', 'ev', 'mm') if k in style}, 'p': {**L['p'], **style['p']}, 'masks': L['masks'] + style.get('masks', [])}; say.append('叠加风格')
    L = look_of(L); fired, s, dark = unsure(a, L, u); tries = dict(fired=[f[0] for f in fired], first=L)          # what the second try saw and did, for the report and for studio/oneclick_fit.py
    if fired and second:
        M = json.loads(json.dumps(L)); tried = second_try(M, fired)
        if tried:
            M = look_of(M); again = unsure(a, M, u); tries |= dict(did=tried, after=[f[0] for f in again[0]], kept=len(again[0]) < len(fired))
            if tries['kept']: L, (fired, s, dark) = M, again; say.append('检查后重做：' + tried)
    calls = 0
    if model and (every or fired or dark or why) and not style:
        B, word = other(L, u, s, dark); got = pick(a, u, L, B, model); calls = 1
        if got is None: say.append('小模型没答上来，用规则的结果')
        elif got == B:
            again = unsure(a, B, u)
            if len(again[0]) <= len(fired): L, (fired, s, dark) = B, again; say.append(f'小模型在两版里选了{word}的一版'); why.append('规则拿不准，这一版是小模型在两版里挑的')
        else: say.append('小模型在两版里选了规则的这一版')
    why += [f'{n}：{t}' for _, _, n, t in fired]
    if dark: why.append(f'主体几乎是黑的（亮度 {s["sub"]:.0f}）：' + ('是剪影就这样；要看清羽毛，得先降噪再单独提亮' if u['kind'] == 'animal' else '人在背光或阴影里，是剪影就这样；要看清脸得单独补光'))
    more = [] if style else offers(L, u, also)
    if more: say.append('另存了一个版本：' + '、'.join(v['name'] for v in more) + '（修图的“风格”里可以换过去）')
    return dict(look=L, state='look' if why else 'done', why=why, line=f'{KINDS[u["kind"]]} · ' + ' · '.join(say), u={k: u.get(k) for k in ('kind', 'box', 'touches', 'score', 'others', 'n', 'even', 'fore')}, result=s, tries=tries, also=more,
                seconds=round(time.time() - t0, 2), calls=calls)


ALSO = dict(bw='黑白')          # the directions `also` takes, and the name of the version each is kept under: the name 黑白三版 (lab/bw.py) gives its plain version, so a photo has one 黑白 whichever made it


def offers(L, u, also):
    """other directions that clearly suit this photo, each as {name, look}: the natural result L with that direction's recipe over it.
    ponytail: black and white for landscapes only; a black bird on a pale ground (p 9, bw-highkey) and low-key are the next ones to add, each with accepted photos to fit on"""
    n, (chroma, span, dark) = u['n'], RULES['bw']['at']; out = []
    if 'bw' in also and u['kind'] == 'landscape' and n['c'] < chroma and n['p98'] - n['p2'] >= span and n['dark'] < dark:
        drop = ('mixer.', 'grading.', 'color.', 'vignette.'); p = {k: v for k, v in L['p'].items() if not k.startswith(drop)}
        out.append(dict(name=ALSO['bw'], look=look_of({**L, 'p': {**p, **RULES['bw']['p'], 'curve.master': over(RULES['bw']['p']['curve.master'])}})))
    return out


def also_of(v):
    """'bw', ['bw'], None -> the directions asked for"""
    v = tuple(x for x in (v.split(',') if isinstance(v, str) else v or ()) if x)
    if set(v) - set(ALSO): raise ValueError(f'另存的方向只能是 {"、".join(ALSO)}，不是 {"、".join(set(v) - set(ALSO))}')
    return v


def style_of(name):
    """a preset or a built-in starting point by name, as the look laid over the automatic tone"""
    if not name: return None
    r = db().execute('SELECT look FROM preset WHERE name=?', (name,)).fetchone()
    L = json.loads(r['look']) if r else next((look_of(q) for n, q in BUILTINS if n == name), None)
    if not L: raise ValueError(f'没有这个预设：{name}')
    if L.get('v') != 2: raise ValueError(f'预设“{name}”是旧版效果，不能叠在一键出图上')
    return L


def report(project): return kv(f'auto:{project}') or {}


def run(ids, ratio=1.5, model=False, style=None, out=None, also=()):
    """the batch: four photos at a time; each photo's earlier edit is kept so one undo brings it back"""
    ids = list(dict.fromkeys(ids)); t0 = time.time(); project = asset(ids[0])['project_id']
    job = JOB['auto'] = dict(total=len(ids), done=0, running=True, items=[], look=0, failed=0, calls=0, seconds=0, say='', ratio=ratio, model=bool(model))
    lock = threading.Lock(); kept = {}
    def one(i):
        a = asset(i); item = dict(id=i, name=a['name'])
        try:
            r = plan(a, ratio, model, style, also=also); prev = json.loads(a['edit'] or 'null'); set_edit([i], look=r['look'])
            item |= dict(state=r['state'], why=r['why'], line=r['line'], seconds=r['seconds'], calls=r['calls'], kind=r['u']['kind'])
            kept[str(i)] = dict(item, prev=prev, look=json.loads(asset(i)['edit']), path=a['orig'], at=time.time())
            try:                                        # after the undo record: a photo that already has twelve versions keeps its new edit and says why it got no second one
                mine = (report(project).get(str(i)) or {}).get('also') or []; have = {v['name'] for v in json.loads(a['versions'] or '[]')} - set(mine); new = [v for v in r['also'] if v['name'] not in have]
                for v in new: version(i, save=v['name'], look=v['look'])
                item['also'] = kept[str(i)]['also'] = [v['name'] for v in new]
                if len(new) < len(r['also']): item['line'] += ' · 已经有“' + '、'.join(v['name'] for v in r['also'] if v['name'] in have) + '”版本（你存的，或黑白三版做的），没有覆盖'
            except ValueError as e: item['line'] += f' · 没能另存版本：{e}'
        except Exception as e: item |= dict(state='failed', why=[str(e)], line='没做成')
        with lock:
            job['items'].append(item); job['done'] += 1; job['look'] += item['state'] == 'look'; job['failed'] += item['state'] == 'failed'; job['calls'] += item.get('calls', 0)
            job['seconds'] = round(time.time() - t0, 1)
        bump()
    with ThreadPoolExecutor(4) as pool: list(pool.map(one, ids))           # four photos at a time: the GPU's share and four database connections
    kv(f'auto:{project}', {**report(project), **kept})
    job['items'].sort(key=lambda x: (dict(failed=0, look=1, done=2)[x['state']], x['name']))
    n = len(ids); job['say'] = (f'{n} 张：{n - job["look"] - job["failed"]} 张出好了，{job["look"]} 张需要你看一眼' + (f'，{job["failed"]} 张没做成' if job['failed'] else '')
                                + f'。用时 {job["seconds"]:.0f} 秒，每张 {job["seconds"] / n:.1f} 秒' + (f'，小模型看了 {job["calls"]} 次' if job['calls'] else ''))
    if out:
        good = [x['id'] for x in job['items'] if x['state'] == 'done']; look = [x['id'] for x in job['items'] if x['state'] == 'look']
        o = dict(format='jpg', quality=.94, long_edge=0, p3=False, border=0)
        if good: export(good, dict(o, out=str(out)))
        if look: export(look, dict(o, out=str(Path(out).expanduser() / '需要看一眼')))
        job['out'] = str(out); job['say'] += f'。导出又用了 {time.time() - t0 - job["seconds"]:.0f} 秒；出好的在 {out}' + ('，需要看的在它下面的“需要看一眼”' if look else '')
    job['seconds'] = round(time.time() - t0, 1); job['running'] = False; bump()


def undo(ids):
    """one step back per photo: the edit it had before 一键出图. A photo that was changed by hand since keeps what it has.
    Returns (photos put back, photos left alone because they were changed)."""
    n = kept = 0
    for i in ids:
        a = asset(i); rep = report(a['project_id']); r = rep.get(str(i))
        if not r or r.get('path') != a['orig']: continue
        if json.loads(a['edit'] or 'null') != r['look']: kept += 1; continue
        for name in r.get('also') or []:                            # the versions it added go too
            k = next((k for k, v in enumerate(json.loads(a['versions'] or '[]')) if v['name'] == name), None)
            if k is not None: version(i, delete=k)
        set_edit([i], look=r['prev']); rep.pop(str(i)); kv(f'auto:{a["project_id"]}', rep); n += 1
    return n, kept
