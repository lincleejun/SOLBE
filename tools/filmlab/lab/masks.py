"""Masks: local adjustments. A mask in a look is a recipe, never a bitmap: its kind, where it is (a pick point, a
gradient's two ends, an ellipse, a brightness range), how its edge is treated, and the adjustments made through it.

subject, person, background and sky are found in the photo by `filmlab-matte` (Apple Vision; the sky is a heuristic).
The matte is a cache file under FILMLAB_CACHE/mattes, named by everything that decides it: the file (path, size,
mtime), kind, pick or all, choke, the algorithm, the macOS build (an update can change Vision's model) and the matte
tool's own build. resolved() turns those recipes into the engine's `object` masks just before a render.

Frames. A recipe's coordinates are fractions of the photo as filmlab shows it uncropped and unstraightened: the decoded
frame, less the rim cut from a DxO DNG (looks.trim_of). filmlab-matte knows nothing of that rim, so every point going
to it and every box or rectangle coming back passes through decoded() or shown(). The engine turns masks with the
straighten angle itself; turned() is that same turn for a box the checks use on the straightened picture."""
import hashlib, json, math, os, re, subprocess, threading
from pathlib import Path

from .schema import MASK_ADJUST, MASK_KINDS
from .store import BIN, CACHE, busy, gpu, lock

MATTE = Path(os.environ.get('FILMLAB_MATTE', BIN.parent / 'filmlab-matte'))
PATCH = 1024                    # side of the matte the tool writes round what it found; LightCraft's largest segmentation grid
SURE = .8                       # a sky is applied unseen only at this confidence or more, and without a warning
KINDS = {k['kind']: k for k in MASK_KINDS}
FOUND = {k for k, v in KINDS.items() if v.get('tool')}          # the kinds filmlab-matte finds
BUILD = []


def macos_build():
    if not BUILD: BUILD.append(subprocess.run(['sysctl', '-n', 'kern.osversion'], capture_output=True, text=True).stdout.strip())
    return BUILD[0]


def mask_of(m):
    """a canonical mask recipe from anything a client sends: unknown keys dropped, numbers clamped, the kind's defaults filled in"""
    try:
        k = m.get('kind'); num = lambda v, lo, hi: round(min(max(float(v), lo), hi), 4); pt = lambda q, lo=-1, hi=2: [num(q[0], lo, hi), num(q[1], lo, hi)]
        if k not in KINDS: raise ValueError(f'蒙版类型只能是 {"、".join(KINDS)}，不是 {k}')
        out = dict(kind=k, invert=bool(m.get('invert')), feather=num(m.get('feather', dict(radial=50, luminance=10).get(k, 0)), -100 if k in FOUND or k == 'object' else 0, 100))
        if m.get('on') is False: out['on'] = False
        if k in FOUND:
            out.update(choke=num(m.get('choke', KINDS[k]['choke']), -.02, .02), algo=str(m.get('algo') or KINDS[k]['algo'])[:40])
            if k != 'sky' and m.get('pick'): out['pick'] = pt(m['pick'], 0, 1)
            elif k != 'sky' and m.get('all', k == 'background'): out['all'] = True          # the background is what no subject covers
            if k == 'sky' and m.get('confirmed'): out['confirmed'] = True                   # the photographer looked at this sky on this photo
            if k != 'sky' and m.get('twigs'): out['twigs'] = True                           # leave out branches that cross in front (lab/twigs.py)
        elif k == 'linear': out.update(start=pt(m['start']), end=pt(m['end']))
        elif k == 'radial': out.update(center=pt(m['center']), rx=num(m['rx'], .005, 3), ry=num(m['ry'], .005, 3), angle=num(m.get('angle', 0), -180, 180))
        elif k == 'luminance': out.update(lo=num(min(m['lo'], m['hi']), 0, 1), hi=num(max(m['lo'], m['hi']), 0, 1))
        else:
            out.update(matte=str(m['matte']), choke=num(m.get('choke', 0), -100, 100))
            if m.get('rect'): out['rect'] = [round(float(v), 5) for v in m['rect'][:4]]
        if m.get('name'): out['name'] = str(m['name'])[:40]
        out['adjust'] = {a: num(v, *MASK_ADJUST[a]) for a, v in sorted((m.get('adjust') or {}).items()) if a in MASK_ADJUST and v}
        return out
    except (KeyError, IndexError, TypeError, AttributeError) as e: raise ValueError(f'蒙版 {m.get("kind") if isinstance(m, dict) else m} 缺少参数：{e}')


def travels(m):
    """whether a mask goes along with a pasted effect or a preset: one that finds its own place on each photo does;
    a pick point, a gradient or an ellipse placed by hand and a matte file belong to the photo they were made on"""
    return m['kind'] in FOUND and not m.get('pick') or m['kind'] == 'luminance'


def portable(masks):
    """the masks of a look that may go to another photo; a sky has to earn its confidence again there"""
    return [{k: v for k, v in m.items() if k != 'confirmed'} for m in masks if travels(m)]


# ---- the two frames -------------------------------------------------------------------------------

def shown(v, n, trim): return (v * n - trim) / (n - 2 * trim)            # a fraction of the decoded frame (n pixels) -> of the frame filmlab shows
def decoded(v, n, trim): return (v * (n - 2 * trim) + trim) / n          # and back


def shown_box(b, w, h, trim): return [round(shown(b[0], w, trim), 5), round(shown(b[1], h, trim), 5), round(shown(b[2], w, trim), 5), round(shown(b[3], h, trim), 5)]


def turned(box, angle, ar):
    """a box of the unstraightened frame as the box round it in the straightened picture (ar = width / height).
    Straightening turns the photo about its centre and keeps the largest frame of the same shape without an empty corner."""
    if not angle: return box
    t = math.radians(-angle); z = math.cos(abs(t)) + math.sin(abs(t)) * max(ar, 1 / ar); xs, ys = [], []
    for x, y in ((box[0], box[1]), (box[2], box[1]), (box[0], box[3]), (box[2], box[3])):
        px, py = (x - .5) * ar, y - .5                                      # in units of the height, y down
        xs.append((px * math.cos(t) - py * math.sin(t)) * z / ar + .5); ys.append((px * math.sin(t) + py * math.cos(t)) * z + .5)
    return [min(max(min(xs), 0), 1), min(max(min(ys), 0), 1), min(max(max(xs), 0), 1), min(max(max(ys), 0), 1)]


# ---- mattes ---------------------------------------------------------------------------------------

SAY = [  # filmlab-matte's warnings in plain words; one it does not know is shown as it came
    (r'no (subject|person) under --pick', lambda m: '点的位置上没有识别到' + ('人物' if m.group(1) == 'person' else '主体') + '，换个位置点'),
    (r'no subject found', '没有识别到主体'), (r'no person found', '没有识别到人物'),
    (r'(\d+) instances found', lambda m: f'识别到 {m.group(1)} 个主体，用的是最显眼的一个；要换就在画面上点选，或选“全部”'),
    (r'covers only ([\d.]+)% of the frame', lambda m: f'这个“人物”只占画面的 {m.group(1)}%，可能认错了，打开“显示蒙版”看一下'),
    (r'(person|subject) \d+ touches the frame edge', lambda m: ('人物' if m.group(1) == 'person' else '主体') + '贴着画面边缘，被画面切掉的一边没有轮廓'),
    (r'pass 2 found nothing', '只得到粗的轮廓，边缘不准，放大看一下'),
    (r'differs from pass 1', '两遍识别出的轮廓差得多，打开“显示蒙版”看一下'),
    (r'pass 2 kept (\d+)%', lambda m: f'细轮廓只留下粗轮廓的 {m.group(1)}%：可能是去掉了栖木，也可能漏了暗处的尾巴或脚，放大看一下边缘'),
    (r'nothing smooth reaches the top edge', '没有找到天空：画面顶上没有一片平滑的区域'),
    (r'the whole frame is smooth', '没有找到天空：整幅都很平滑（虚化的背景或很平的画面），找不到天际线'),
    (r'joined on through a soft change of tone', '有一部分是顺着渐变连进来的，中间没有明确的边：远山的雾、水面或虚化的背景可能被算成天空'),
    (r'lower boundary has little contrast', '天空下沿不清楚：雾、水面可能被算进来，云下面的天空可能被漏掉'),
    (r'reaches only (\d+)% of the top edge', lambda m: f'只占到画面顶边的 {m.group(1)}%：树枝后面、云下面的天空没有算进来'),
    (r'of the frame is smooth; this is probably', '平滑区域占了大半个画面，多半是虚化的背景，不是天空'),
    (r'darker than the rest of the frame', '这一片比画面其他地方暗，多半是暗背景而不是天空（夜空也会这样提示）'),
    (r'empty after --choke', '收边太多，蒙版里什么都不剩了'),
    (r'twigs need numpy', '去掉前面的枝条要用 numpy 和 Pillow（pip3 install numpy pillow），这次没有去'),
    (r'no saliency from Vision', None),
]


def plain(w):
    for pat, say in SAY:
        m = re.search(pat, w)
        if m: return say(m) if callable(say) else say
    return w


def raw_matte(path, kind, pick=None, all_=False, choke=None, twigs=False):
    """filmlab-matte's JSON for one matte of the file at `path`, and the PGM it wrote (None when nothing was found), both cached.
    pick is in the decoded frame. twigs: branches that cross in front of the subject are taken out of the matte (lab/twigs.py;
    the JSON then says which share under "twigs", or why not under "warnings")."""
    if twigs:
        try: from . import twigs as tw
        except ImportError: tw = None                       # no numpy or Pillow: the matte as Vision made it, and a warning
    if not MATTE.is_file(): raise ValueError(f'没有找到 filmlab-matte：{MATTE}。先编译：cd {BIN.parents[2]} && DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer swift build -c release')
    src = Path(path); st = src.stat(); choke = KINDS[kind]['choke'] if choke is None else choke
    key = [str(src), st.st_size, st.st_mtime_ns, kind, [round(v, 4) for v in pick] if pick else 'all' if all_ else None, choke, PATCH, KINDS[kind]['algo'], macos_build(), MATTE.stat().st_mtime_ns] + ([tw.VERSION if tw else 'twigs/none'] if twigs else [])
    f = CACHE / 'mattes' / (hashlib.sha1(json.dumps(key).encode()).hexdigest()[:20] + '.pgm'); js = f.with_suffix('.json')
    with lock: one = busy.setdefault(f, threading.Lock())
    with one:
        if not js.exists():
            f.parent.mkdir(parents=True, exist_ok=True); tmp = f.with_suffix('.tmp.pgm')
            c = [str(MATTE), kind, str(src), '-o', str(tmp), '--patch', str(PATCH), '--choke', str(choke)] + (['--pick', f'{pick[0]:.4f},{pick[1]:.4f}'] if pick else ['--all'] if all_ else [])
            pic = f.with_suffix('.tmp.ppm')
            with gpu: r = subprocess.run(c + (['--picture', str(pic)] if twigs and tw else []), capture_output=True, text=True)
            if r.returncode not in (0, 2): raise RuntimeError((r.stderr or r.stdout).strip() or 'filmlab-matte 失败')
            out = r.stdout
            if twigs:
                j = json.loads(out)
                if not tw: j.setdefault('warnings', []).append('twigs need numpy and Pillow')
                elif r.returncode == 0: j['twigs'] = tw.leave_out(tmp, pic)
                pic.unlink(missing_ok=True); out = json.dumps(j)
            if r.returncode == 0: tmp.replace(f)
            js.write_text(out)
    with lock: busy.pop(f, None)
    j = json.loads(js.read_text())
    return j, (f if j.get('output') and f.exists() else None)


def matte(path, kind, pick=None, all_=False, choke=None, trim=0, twigs=False):
    """one matte, in the frame filmlab shows: {found, file, rect, box, instances (each with a point that picks it), chosen, coverage, confidence, sure, warnings, seconds,
    twigs (the share of the matte that branches in front took, when asked for)}.
    kind is subject, person or sky (a background is the subject's matte, inverted by the engine); pick is in the shown frame."""
    kind = KINDS[kind]['tool']
    if pick and trim:                                   # the tool wants the point in its own frame, whose size only its answer tells
        size = raw_matte(path, kind)[0]['input']; pick = [decoded(pick[0], size['width'], trim), decoded(pick[1], size['height'], trim)]
    j, f = raw_matte(path, kind, pick, all_, choke, twigs and kind != 'sky'); w, h = j['input']['width'], j['input']['height']; box = lambda b: shown_box(b, w, h, trim)
    warn = [s for s in map(plain, j.get('warnings', [])) if s]; conf = j.get('confidence')
    return dict(kind=kind, found=f is not None, file=str(f) if f else None, rect=box(j['output']['rect']) if f else None, box=box(j['box']) if f else None,
                instances=[dict(index=i['index'], box=box(i['box']), point=[round(shown(i['point'][0], w, trim), 4), round(shown(i['point'][1], h, trim), 4)], area=i['area'], score=i['score']) for i in j.get('instances', [])], chosen=j.get('chosen', []),
                coverage=j.get('coverage'), confidence=conf, sure=f is not None and (kind != 'sky' or (conf or 0) >= SURE and not warn), warnings=warn,
                algorithm=j.get('algorithm'), seconds=j.get('seconds'), **({'twigs': j.get('twigs', 0)} if twigs else {}))


def of_mask(path, m, trim=0): return matte(path, m['kind'], m.get('pick'), bool(m.get('all')), m.get('choke'), trim, bool(m.get('twigs')))


def applies(m, info):
    """a found mask is used when there is a matte; a sky only when the tool is sure of it or the photographer confirmed it on this photo"""
    return info['found'] and (m['kind'] != 'sky' or info['sure'] or bool(m.get('confirmed')))


def resolved(path, L, trim=0, show=None):
    """the look as the engine takes it: masks that are switched off are left out, and subject, person, background and sky
    become object masks on their cached mattes (left out when nothing was found, or when a sky is not sure and not confirmed).
    show = the index of one mask to paint over the picture instead of applying it, whatever its state."""
    if not L or not L.get('masks'): return L
    out = []
    for n, m in enumerate(L['masks']):
        if n != show and m.get('on') is False: continue
        if m['kind'] in FOUND:
            info = of_mask(path, m, trim)
            if not (applies(m, info) or n == show and info['found']): continue
            m = dict(kind='object', matte=info['file'], rect=info['rect'], invert=m['invert'] != (m['kind'] == 'background'), feather=m['feather'], choke=0, adjust=m['adjust'], **({'name': m['name']} if m.get('name') else {}))
        out.append({**{k: v for k, v in m.items() if k != 'on'}, 'show': True} if n == show else m)
    return {**L, 'masks': out}


def subject_box(path, L, trim=0):
    """where the subject is, for the checks: the box of the look's own subject, person or background mask, else of what
    filmlab-matte finds by itself; None when nothing is found or the tool is not built. In the shown, unstraightened frame."""
    try:
        own = next((m for m in (L or {}).get('masks', []) if m['kind'] in ('subject', 'person', 'background')), None)
        info = of_mask(path, own, trim) if own else None
        if not info or not info['found']: info = matte(path, 'subject', trim=trim)          # no mask of its own, or one whose pick found nothing
        return info['box'] if info['found'] else None
    except (ValueError, RuntimeError, OSError): return None
