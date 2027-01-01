"""Checks: numbers on the rendered result against the reference, and a verdict per rule. The reference is the photo's
default develop (no film, no adjustments: looks.reference), which is what the owner's rules were written against (his
"neutral frame"); without LightCraft it is the plain decode.

The light, cast, colour density and subject rules and their limits are the owner's, ported from fineart-retouch
(measure.py, preference.md 一 to 三). The ones marked "ours" below have no owner feedback behind them and only ever warn.
studio/calibrate_checks.py replays all of them on his fast-24c job: 0 of 24 accepted versions flagged, 10 of 23 dropped ones
(the accepted ones add up to 7.8 points of blocked shadow, so black_warn is 9).
They catch clear failures and miss taste: a pass does not mean the picture is good.
Skin (ours): with a person mask in the look, the skin-coloured part of the subject's box is watched for a channel that hits the top: a lift
through the mask blows the red channel of light skin long before the frame's highlights say so (_DSC5416: 35% of the face at +1 stop).
Not here: horizon tilt (no line detector we trust; a wrong warning is worse than none)."""
import hashlib, json
from pathlib import Path

from . import engine
from .looks import preview, reference, trim_of
from .masks import subject_box, turned
from .store import CACHE, RAW, asset

VERSION = 10                                   # part of the cache key: raise it when a rule or a limit changes
NOTE = '机器只能拦明显的问题，判断不了好不好看；全部通过不等于这张好。'
ORDER = dict(bad=0, err=1, warn=2, ok=3)       # worst first
# owner's limits (preference.md 一.1, 二.4, 三.8; measure.py LIMITS and judge)
LIMITS = dict(light_fail=.35, light_warn=.50, cast_fail=7, cast_warn=5, dense_warn=1.9, blue_warn=.20, sep_look=1.5, cut_sep=2.4, cut_light=.45, cut_fail=2.8, sub_hot=66,
              # ours, warnings only: points of the frame newly crushed, blown, or blocked near black; noise in 8-bit levels; detail kept; stops the subject lost
              black_warn=9, white_warn=2, lost_warn=2, noise_warn=4.5, noise_x=2, soft_warn=.5, sub_dark=-1,
              skin_warn=.03)                   # ours: this share of the subject's skin newly at the top of a channel


def lab(a, np):
    a = a / 255.; l = np.where(a <= .04045, a / 12.92, ((a + .055) / 1.055) ** 2.4)
    x = l @ np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]]).T
    Y = x[..., 1]; x = x / np.array([.9505, 1, 1.089]); f = np.where(x > .008856, np.cbrt(x), 7.787 * x + 16 / 116)
    return Y, 116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])


def ends(y, np, film=False):
    """the darkest tone of a picture that still counts as blocked and the brightest that counts as blown (web/stage.js ends is the same rule):
    luma 8 and 247, below and above which a screen shows no texture. A film never reaches those: paper black sits near luma 14 and paper
    white near 216, so with a film the limits follow the picture's own ends (0.1% from each side) when those are dark or bright enough
    to be the medium's. ponytail: the ends are read off the picture; render black and white through the look if a bright, textured
    sky is ever taken for paper white."""
    if not film: return 8, 247
    h = np.bincount(y.astype(int).ravel(), minlength=256); n = y.size
    lo = int(np.argmax(np.cumsum(h) >= n * .001)); hi = 255 - int(np.argmax(np.cumsum(h[::-1]) >= n * .001))
    return max(8, lo + 4) if lo <= 20 else 8, min(247, hi - 4) if hi >= 200 else 247


def measure(O, R, box=None, film=False, person=False):
    """O: the reference (the default develop), R: the result (film: it went through a film), two PIL images of the same part of the frame (the crop already applied);
    box: the subject as [left, top, right, bottom] in fractions of that part, or None.
    black, white = percent of the picture piled up at its darkest and brightest tone (ends), as the page's histogram counts them (0 is the reference's)
    lost  = percent of the frame that is near black in the result (luma under 30) and kept under 40% of the texture the reference has there:
            what black misses: shadows that are dark but not at the very end
    film  = 1 when the result went through a film (its white is the paper's, so the tone rule does not ask for a white sun)
    stops = result against reference at the median, in stops; light = how bright the brightest 5% outside the subject stays (1 = unchanged)
    cast  = colour added outside the subject, in Lab units: how far the mean colour moved, less of the same hue not counted (measure.py)
    dense = colour density against the reference; blue = share of the frame that turned blue
    noise = luma spread (8-bit levels) in the reference's flattest 5% of blocks; sharp = edge strength in its busiest 5%, result / reference
    sub_* and sep (stops the subject gained over its surroundings) only with a box
    skin0, skin = with person and a box: the share of the subject's skin (told by its colour in the reference) where a channel is at the top, before and after"""
    import numpy as np
    from PIL import Image
    O, R = O.convert('RGB'), R.convert('RGB'); m = dict(film=float(bool(film)))
    # 1. clipping, on a 240 px wide copy like the page's histogram
    for k, im in (('0', O), ('', R)):
        d = np.asarray(im.resize((240, max(1, round(240 * im.height / im.width))), Image.BILINEAR), float)
        y = np.floor(d @ [.2126, .7152, .0722] + .5); lo, hi = ends(y, np, film and not k); m['black' + k], m['white' + k] = (y <= lo).mean() * 100, (y >= hi).mean() * 100
    # 2. noise and detail, at the pixels of the smaller of the two
    z = (min(O.width, R.width), min(O.height, R.height)); n = 24; H, W = z[1] // n * n, z[0] // n * n
    if H >= 4 * n and W >= 4 * n:
        Lo, Lr = (np.asarray(i if i.size == z else i.resize(z, Image.LANCZOS), float)[:H, :W] @ [.2126, .7152, .0722] for i in (O, R))
        blocks = lambda L: L.reshape(H // n, n, W // n, n).swapaxes(1, 2).reshape(-1, n * n)
        edges = lambda L: blocks(np.abs(np.diff(L, axis=1, append=L[:, -1:])) + np.abs(np.diff(L, axis=0, append=L[-1:]))).mean(1)
        bo, br = blocks(Lo), blocks(Lr); so = bo.std(1); mid = np.where((bo.mean(1) > 16) & (bo.mean(1) < 240))[0]      # clipped blocks have no noise to read
        if len(mid) >= 20:
            flat = mid[np.argsort(so[mid])[:max(len(mid) // 20, 4)]]; busy = np.argsort(so)[-max(len(so) // 20, 4):]
            m |= dict(noise0=np.median(so[flat]), noise=np.median(br.std(1)[flat]), lost=((br.mean(1) < 30) & (so > 1.5) & (br.std(1) < .4 * so)).mean() * 100, sharp=edges(Lr)[busy].mean() / max(edges(Lo)[busy].mean(), .1))
    # 3. light and colour, on 600 px copies (measure.py)
    s = 600 / max(O.size); z = (max(1, round(O.width * s)), max(1, round(O.height * s)))
    O, R = (np.asarray(i.resize(z, Image.BOX), float) for i in (O, R))
    Yo, Lo, ao, bo = lab(O, np); Yr, Lr, ar, br = lab(R, np); H, W = Yo.shape; yy, xx = np.mgrid[:H, :W]; B = np.ones((H, W), bool)
    g = lambda Y, M: np.log2(np.median(Y[M]) + .002)
    if box:
        l, t, r, b = box[0] * W, box[1] * H, box[2] * W, box[3] * H; cx, cy, rx, ry = (l + r) / 2, (t + b) / 2, (r - l) / 2, (b - t) / 2
        S = ((xx - cx) / (rx * .7)) ** 2 + ((yy - cy) / (ry * .7)) ** 2 < 1; Q = (abs(xx - cx) > rx * 1.08) | (abs(yy - cy) > ry * 1.08)
        if S.sum() > 30 and Q.sum() > 300:
            B = Q; wo, wr = O[S].min(1) > 250, R[S].min(1) > 250
            m |= dict(sub_L0=np.median(Lo[S]), sub_L=np.median(Lr[S]), sub_up=g(Yr, S) - g(Yo, S), sub_clip=wr.mean() - wo.mean(), sep=(g(Yr, S) - g(Yo, S)) - (g(Yr, B) - g(Yo, B)))
            # ponytail: skin is told by colour inside the box's ellipse (warm, between red and yellow, not dark), so a tan coat counts too; use the person matte if that ever misleads
            K = S & (Lo > 35) & (ao > 4) & (bo > 4) & (bo < 3 * ao + 6) & (np.hypot(ao, bo) < 45)
            if person and K.sum() > 30: m |= dict(person=1, skin0=(O[K].max(1) >= 249).mean(), skin=(R[K].max(1) >= 249).mean())
    Co, Cr = np.hypot(ao, bo), np.hypot(ar, br); p0 = np.percentile(Lo[B], 95)
    p, q = np.array([ao[B].mean(), bo[B].mean()]), np.array([ar[B].mean(), br[B].mean()]); k = min(max(p @ q / max(p @ p, 1e-6), 0), 1)
    d = lambda C, L: np.average(C / np.maximum(L, 12)); blue = lambda a, b, C: ((a < 8) & (b < -14) & (C > 16)).mean()
    m |= dict(med0=np.median(Lo), med=np.median(Lr), sun0=np.percentile(Lo, 99.9), sun=np.percentile(Lr, 99.9), p95_0=p0, light=np.percentile(Lr[B], 95) / max(p0, 1),
              stops=g(Yr, np.ones((H, W), bool)) - g(Yo, np.ones((H, W), bool)), cast=np.hypot(*(q - k * p)), dense=d(Cr, Lr) / max(d(Co, Lo), .12), blue=blue(ar, br, Cr) - blue(ao, bo, Co))
    return {k: round(float(v), 3) for k, v in m.items()}


def judge(m, ref='默认显影'):
    """-> [{id, name, level: ok | warn | bad | na, text}]; text says what is wrong and what to try; ref names the reference"""
    L = LIMITS; o = []; lv = lambda bad, warn: 'bad' if bad else 'warn' if warn else 'ok'
    add = lambda id, name, level, text: o.append(dict(id=id, name=name, level=level, text=text))
    lost = m.get('lost', 0); blocked = m['black'] - m['black0'] > L['black_warn'] or lost > L['lost_warn']
    add('black', '暗部', lv(0, blocked), f"暗部堵死占画面 {m['black']:.1f}%（{ref} {m['black0']:.1f}%）" + (f"，另有 {lost:.1f}% 压到接近全黑、{ref}在那里有的纹理没了" if lost >= .5 else '')
        + ('：暗部堵住了。把“阴影”往右提，或把对比、胶片反差降一点' if blocked else ''))
    d = m['white'] - m['white0']
    add('white', '高光', lv(0, d > L['white_warn']), f"高光没层次的部分占画面 {m['white']:.1f}%（{ref} {m['white0']:.1f}%）" + ('：亮部没层次了。把“高光”往左拉，或把曝光降一点' if d > L['white_warn'] else ''))
    # a film's white is the paper's or the scanner's (L 82 to 90 here), under the owner's 91: with a film a greyed sun cannot be told from that, so it is not asked
    dim = m['med0'] > 8 and m['med'] < .45 * m['med0']; grey = not m.get('film') and m['sun0'] > 97 and m['sun'] < 91
    add('tone', '整体亮度', lv(0, dim or grey), f"比{ref}{'亮' if m['stops'] >= 0 else '暗'}了 {abs(m['stops']):.1f} 档"
        + ('：暗了很多。不是有意做低调，就把曝光加上去' if dim else '') + ('；最亮处变灰了（太阳、反光应该是白的），把“高光”往回收' if grey else ''))
    if m['p95_0'] <= 25: add('light', '周围有光', 'na', f'{ref}本身几乎全黑（夜景、极暗光），这条不适用，请看图判断')
    else: add('light', '周围有光', lv(m['light'] < L['light_fail'], m['light'] < L['light_warn']), f"{'主体以外' if 'sep' in m else '画面'}的亮部剩{ref}的 {m['light']:.0%}"
              + (f"（低于 {L['light_warn']:.0%} 提醒，低于 {L['light_fail']:.0%} 算问题）：可以暗，但不能整片塌黑。加曝光，或把印相曝光、暗角往回收" if m['light'] < L['light_warn'] else ''))
    add('cast', '偏色', lv(m['cast'] > L['cast_fail'], m['cast'] > L['cast_warn']), f"环境色偏移 {m['cast']:.1f}"
        + (f"（超过 {L['cast_warn']} 提醒，超过 {L['cast_fail']} 算问题）：颜色离{ref}太远，不像真的。换一种胶片，或把色温、滤色调回来" if m['cast'] > L['cast_warn'] else ''))
    hot = [t for t, b in ((f"颜色浓度是{ref}的 {m['dense']:.1f} 倍", m['dense'] > L['dense_warn']), (f"新增 {m['blue']:.0%} 的画面变成蓝色", m['blue'] > L['blue_warn'])) if b]
    add('dense', '颜色浓度', lv(0, hot), '；'.join(hot) + '：太浓了。把饱和度、耦合剂降一点' if hot else f"颜色浓度是{ref}的 {m['dense']:.1f} 倍")
    if 'noise' in m:
        bad = m['noise'] > L['noise_warn'] and m['noise'] > L['noise_x'] * m['noise0']
        add('noise', '噪点和颗粒', lv(0, bad), f"最平的地方亮度起伏 {m['noise']:.1f} 级（{ref} {m['noise0']:.1f} 级）" + ('：天空、纯色背景上能看出颗粒。把颗粒调小、关掉，或换大片幅' if bad else ''))
        add('sharp', '细节', lv(0, m['sharp'] < L['soft_warn']), f"细节最多的地方，边缘强度是{ref}的 {m['sharp']:.0%}（相对值，不判断有没有对上焦）" + (f'：比{ref}软了不少。关掉柔焦、镜头柔化，或开一点锐化' if m['sharp'] < L['soft_warn'] else ''))
    if 'sep' not in m:
        add('subject', '主体亮度', 'na', '没有识别到主体（或者它太小、太贴边），也没有给主体框：查不了主体是不是太亮或太暗')
        add('cutout', '抠图感', 'na', '没有识别到主体（或者它太小、太贴边），也没有给主体框：查不了主体是不是像贴上去的')
    else:
        hot = m['sub_L'] > L['sub_hot'] and m['sub_L'] > m['sub_L0'] + 4 or m['sub_clip'] > .02; dark = m['sub_up'] < L['sub_dark'] and m['sub_L'] < 30
        add('subject', '主体亮度', lv(0, hot or dark), f"主体亮度 {m['sub_L0']:.0f} 变成 {m['sub_L']:.0f}"
            + (('：太亮了，再亮皮肤和浅色衣服会发白。把曝光降一点' if m.get('person') else '：太亮了，接受过的鸟兽多在 40–63，再亮羽毛会发白。把曝光降一点') if hot else f'：主体比{ref}暗了一档以上，看不清了。加曝光，或提“阴影”' if dark else ''))
        cut = m['p95_0'] > 25 and (m['sep'] > L['cut_fail'] or m['sep'] > L['cut_sep'] and m['light'] < L['cut_light'])
        add('cutout', '抠图感', lv(cut, m['sep'] > L['sep_look']), f"主体比周围多亮了 {m['sep']:.1f} 档"
            + ('：主体像贴上去的。少提主体、少压背景' if cut else f"：超过 {L['sep_look']} 档要看图，轮廓有没有亮边、光的方向对不对；数值小也不代表没有抠图感" if m['sep'] > L['sep_look'] else ''))
    if 'skin' in m:
        blown = m['skin'] - m['skin0'] > L['skin_warn']
        add('skin', '皮肤', lv(0, blown), f"皮肤有 {m['skin']:.0%} 亮到了头（{ref} {m['skin0']:.0%}）" + ('：那里发白、没有纹理了。把人物蒙版的“白色”往左拉（−60 上下），或少提一点曝光' if blown else ''))
    return o


def worst(rules): return min((r['level'] for r in rules if r['level'] in ORDER), key=ORDER.get, default='ok')


def check(i, L='edit', box=None):
    """one photo: its edit (or the look given) measured inside its crop; cached like previews. Never raises: a failure is level err."""
    out = dict(id=i)
    try:
        a = asset(i); out = dict(id=a['id'], name=a['name'])
        if L == 'edit': L = json.loads(a['edit'] or 'null')
        if not L: return dict(out, level='ok', rules=[], say='还没有效果，没有可比的')
        ren = preview(a, L, 'lg'); org = reference(a, L, 'lg'); c = L.get('crop') or [0, 0, 1, 1]
        ref = '默认显影' if engine.available() else 'RAW 解码' if Path(a['path']).suffix.lower() in RAW else '原片'
        if not box:                                 # no box given: the look's own subject mask, or what filmlab-matte finds, as it lies in the straightened picture
            meta = json.loads(a['meta'] or '{}'); t = trim_of(a['path'], meta); box = subject_box(a['path'], L, t)
            if box: box = [round(v, 4) for v in turned(box, L['p'].get('finish.angle') or 0, ((meta.get('w') or 3) - 2 * t) / ((meta.get('h') or 2) - 2 * t))]
            if box and not (max(box[0], c[0]) < min(box[2], c[0] + c[2]) and max(box[1], c[1]) < min(box[3], c[1] + c[3])): box = None        # the crop left the subject out
        f = CACHE / 'checks' / (hashlib.sha1(f'{VERSION}|{ren.name}|{org.name}|{c}|{box}'.encode()).hexdigest()[:20] + '.json')
        if f.exists(): return dict(out, **json.loads(f.read_text()))
        try: from PIL import Image; import numpy
        except ImportError: raise ValueError('检查用不了：需要 numpy 和 Pillow（pip3 install numpy pillow）')
        cut = lambda p: (lambda im: im.crop((round(c[0] * im.width), round(c[1] * im.height), round((c[0] + c[2]) * im.width), round((c[1] + c[3]) * im.height))))(Image.open(p))
        m = measure(cut(org), cut(ren), [(box[k] - c[k % 2]) / c[2 + k % 2] for k in range(4)] if box else None, bool(L['film']), any(k['kind'] == 'person' and k.get('on') is not False for k in L.get('masks') or [])); rules = judge(m, ref)
        r = dict(level=worst(rules), rules=rules, m=m, box=box); f.parent.mkdir(parents=True, exist_ok=True); f.write_text(json.dumps(r, ensure_ascii=False))
        return dict(out, **r)
    except Exception as e: return dict(out, level='err', rules=[], say=str(e))
