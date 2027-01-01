"""Culling: the camera's own pictures instead of developed thumbnails, bursts, a focus score on the subject, proposals.

After an import a background job goes through the new photos in three passes and reports itself as JOB['cull']:
  读取   exiftool, several at once: capture time to the millisecond, orientation, where the embedded JPEGs are, the AF point
  预览   the 440 px thumbnail and a 24x16 grey signature of each frame; bursts exist after this pass
  评分   filmlab-matte on the embedded preview finds the subject and where the eye is drawn on it (the head, when the face
         shows); then the detail inside its box, and round the AF point, is measured on the full-size embedded JPEG
Nothing here rejects a photo: it scores, flags and proposes.
"""
import hashlib, io, json, os, subprocess, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from .looks import preview, trim_of
from .store import BIN, CACHE, JOB, RAW, bump, db, kv, lock, rate

try:
    import numpy as np
    from PIL import Image
except ImportError: np = Image = None                    # without them: thumbnails as the camera wrote them, bursts by time only, no scores

MATTE = Path(os.environ.get('FILMLAB_MATTE', BIN.parent / 'filmlab-matte'))
TAGS = ['-Orientation', '-DateTimeOriginal', '-SubSecTimeOriginal', '-PreviewImageStart', '-PreviewImageLength', '-JpgFromRawStart', '-JpgFromRawLength', '-FocusLocation', '-DefaultCropSize']
EDGE = dict(sm=440, lg=1616)
GAP, SCENE = 2.0, .25                                   # a new burst: a gap this long (s), or the picture changed this much (a re-framing; a bird hopping stays under it)
SOFT = .6                                               # a frame with less than this share of the upper quartile of its burst's scores is flagged soft
NONE, CUT = .5, .7                                      # a frame where no subject was found (it is measured round the AF point), or whose subject is cut by
                                                        # the frame edge, counts with this share of its score: it must be that much sharper to be proposed
HEAD, POSE, POSE_Q = .7, 4, .6                          # the proposal of a burst: this share of the ranking is the detail round the AF point when it lies on the subject (the rest is
                                                        # the detail of the whole subject), times (attention peak / the burst's upper quartile of it, at least POSE_Q) to the power POSE:
                                                        # a frame whose head is turned away or hidden draws the eye less and drops. Chosen on 35 hand-judged bursts
ALL_SOFT = .3                                           # a burst is soft throughout when even its crispest frame has less fine detail than this share of its coarse detail. Conservative:
                                                        # it catches the plainly out-of-focus burst; no measure here told "slightly soft everywhere" from sharp on the judged bursts
NEAR, SAME, ALIKE = 30.0, .12, .5                       # neighbouring bursts are one group (one subject, one pose): this close in time (s), the picture changed this little, and the
                                                        # subject's box at the end of one and the start of the next overlap this much. A guide for the eye; proposals stay one per burst
VERSION = 2                                             # of the 评分 pass: a photo scored by an older one is scored again
WORKERS = 8
AGAIN = [False]
JOB.setdefault('cull', None)
# EXIF orientation -> what PIL must do to show the stored pixels upright, and where a point of the stored frame lands
TURN = {2: 0, 3: 3, 4: 1, 5: 5, 6: 4, 7: 6, 8: 2}        # Image.Transpose numbers
POINT = {1: lambda x, y: (x, y), 2: lambda x, y: (1 - x, y), 3: lambda x, y: (1 - x, 1 - y), 4: lambda x, y: (x, 1 - y),
         5: lambda x, y: (y, x), 6: lambda x, y: (1 - y, x), 7: lambda x, y: (1 - y, 1 - x), 8: lambda x, y: (y, 1 - x)}


def src_of(path):
    st = Path(path).stat(); return f'{path}|{st.st_mtime_ns}|{st.st_size}'


def row(i):
    r = db().execute('SELECT src, data FROM cull WHERE asset_id=?', (i,)).fetchone()
    return (r['src'], json.loads(r['data'])) if r else (None, None)


def record(a):
    """what the job knows about this photo; a picture asked for before the job got to it waits for the first pass"""
    for _ in range(600):
        src, d = row(a['id'])
        if d is not None and src == src_of(a['path']): return d
        start(); time.sleep(.1)
    return {}


# ---- the camera's own picture -------------------------------------------------------------------

def blob(path, where):
    """an embedded JPEG read straight from the file"""
    if not where: return None
    with open(path, 'rb') as f: f.seek(where[0]); b = f.read(where[1])
    return b if b[:2] == b'\xff\xd8' else None


def source(a, d, size):
    """a picture the camera made, as bytes, or None: a RAW's embedded preview (about 1600 px) or its full-size JPEG; any other file PIL reads is its own"""
    p = Path(a['path']); ext = p.suffix.lower()
    if trim_of(p, json.loads(a['meta'] or '{}')): return None                                        # the frame is cut after decode, an embedded picture is not
    def fits(b, whole):
        """the embedded picture shows the frame the RAW decodes to: same shape (Lightroom writes its crop into a DNG's preview), and big enough to be called full size"""
        if not b or not Image or not d.get('size'): return b
        w, h = Image.open(io.BytesIO(b)).size; W, H = max(d['size']), min(d['size'])
        return b if abs(max(w, h) / min(w, h) - W / H) < .02 * W / H and (not whole or max(w, h) > .9 * W) else None
    if ext in RAW: return fits(blob(p, d.get('full')), True) if size == 'full' else fits(blob(p, d.get('pv')), False) or fits(blob(p, d.get('full')), False)
    return p.read_bytes() if ext in ('.jpg', '.jpeg', '.png', '.tif', '.tiff') else None


def upright(b, ori):
    im = Image.open(io.BytesIO(b))
    if im.mode not in ('RGB', 'L', 'RGBA', 'P', 'CMYK'): raise ValueError('16 位')
    return im, (lambda i: i.transpose(TURN[ori]) if ori in TURN else i)


def picture(a, size):
    """JPEG bytes for an unedited photo in 图库 and the compare view: sm (440 px), lg (the embedded preview), full (the full-size embedded JPEG).
    Whatever has no such picture (HIF, a DNG without one, 16-bit files, a trimmed DxO frame, no Pillow) gets the plain decode instead."""
    d = record(a); p = Path(a['path']); ori = d.get('ori', 1)
    key = hashlib.sha1(src_of(p).encode()).hexdigest()[:20]; out = CACHE / 'cull' / key[:2] / f'{key}-{size}.jpg'
    if out.exists(): return out.read_bytes()
    b = source(a, d, size)
    if b and b[:2] == b'\xff\xd8' and ori == 1 and (size == 'full' or not Image or (size == 'lg' and p.suffix.lower() in RAW)): return b       # as the camera wrote it
    try:
        if not b or not Image: raise ValueError
        im, turn = upright(b, ori)
        if size != 'full': im.draft('RGB', (EDGE[size] * 2,) * 2); im.thumbnail((EDGE[size],) * 2)
        buf = io.BytesIO(); turn(im.convert('RGB')).save(buf, 'JPEG', quality=82 if size == 'sm' else 90); b = buf.getvalue()
    except Exception: return preview(a, None, size).read_bytes()
    out.parent.mkdir(parents=True, exist_ok=True); tmp = out.with_suffix(f'.{threading.get_ident()}.tmp'); tmp.write_bytes(b); tmp.replace(out)
    return b


# ---- the three passes ---------------------------------------------------------------------------

def exif(paths, tick):
    def one(chunk):
        r = subprocess.run(['exiftool', '-n', '-j', *TAGS, *chunk], capture_output=True, text=True); tick(len(chunk))
        try: return json.loads(r.stdout or '[]')
        except ValueError: return []
    try:
        with ThreadPoolExecutor(WORKERS) as ex: return {d['SourceFile']: d for part in ex.map(one, [paths[i:i + 60] for i in range(0, len(paths), 60)]) for d in part}
    except FileNotFoundError: return {}                  # no exiftool: time from the file, no embedded pictures


def facts(path, e):
    """one photo's record from its EXIF"""
    d = dict(ori=e.get('Orientation') if e.get('Orientation') in POINT else 1)
    try: d['t'] = datetime.strptime(str(e['DateTimeOriginal'])[:19], '%Y:%m:%d %H:%M:%S').timestamp() + float('0.' + str(e.get('SubSecTimeOriginal') or 0))
    except (KeyError, ValueError): d['t'] = Path(path).stat().st_mtime
    for k, tag in (('pv', 'PreviewImage'), ('full', 'JpgFromRaw')):
        if e.get(tag + 'Start') and e.get(tag + 'Length'): d[k] = [e[tag + 'Start'], e[tag + 'Length']]
    try: d['size'] = [float(v) for v in str(e['DefaultCropSize']).split()[:2]]         # the frame a RAW decodes to, as stored
    except (KeyError, ValueError): pass
    try:
        w, h, x, y = (float(v) for v in str(e['FocusLocation']).split()[:4])
        if w and h and (x or y): d['af'] = [round(v, 4) for v in POINT[d['ori']](x / w, y / h)]      # where the camera focused, in the upright frame
    except (KeyError, ValueError): pass
    return d


def first(a):
    """thumbnail into the cache, and the signature that tells one scene from the next"""
    picture(a, 'sm')
    if not Image: return None
    return Image.open(io.BytesIO(picture(a, 'sm'))).convert('L').resize((24, 16)).tobytes()


def subject(a):
    """filmlab-matte on the preview: (box, cut by the frame edge) of the instance under the AF point, else the most salient one; None when it sees no subject"""
    if not MATTE.exists(): return None
    with tempfile.NamedTemporaryFile(suffix='.jpg', dir=CACHE / 'cull') as f:
        f.write(picture(a, 'lg')); f.flush()
        r = subprocess.run([str(MATTE), 'subject', f.name], capture_output=True, text=True)
    try: return json.loads(r.stdout).get('instances') or None
    except ValueError: return None


def inside(p, b, m=.03): return p and b[0] - m <= p[0] <= b[2] + m and b[1] - m <= p[1] <= b[3] + m


def detail(g, n=32, top=8):
    """how fine the finest detail in a grey patch is: Laplacian energy in n px blocks, the mean of the best 1/top of them, as an amplitude.
    Blocks, so a small sharp subject in a soft surrounding still counts; it is a relative number, only comparable between frames of one burst."""
    g = np.asarray(g, dtype=np.float32)
    if min(g.shape) < n + 8: return 0.0
    l = 4 * g[1:-1, 1:-1] - g[1:-1, 2:] - g[1:-1, :-2] - g[2:, 1:-1] - g[:-2, 1:-1]; h, w = l.shape[0] // n, l.shape[1] // n
    e = np.sort((l[:h * n, :w * n].reshape(h, n, w, n) ** 2).mean((1, 3)).ravel())
    return round(float(np.sqrt(e[-max(len(e) // top, 1):].mean())), 3)


def second(a, d):
    """subject box, the point to look at, the focus score (score: the whole subject; sa: round the point to look at), how much the subject's
    most eye-catching spot draws the eye (pk), and how crisp the subject is in absolute terms (crisp: fine detail over coarse detail)"""
    out = dict(score=None, v=VERSION); ins = subject(a); af = d.get('af')
    if ins:
        i = next((i for i in ins if inside(af, i['box'])), None) or max(ins, key=lambda i: i.get('score') or 0); b = i['box']
        if i.get('look'): out['pk'] = i['look'][2]
        out.update(box=b, cut=bool(i.get('touches_edge')), c=af if inside(af, b, 0) else [round((b[0] + b[2]) / 2, 4), round((b[1] + b[3]) / 2, 4)])
    else: out.update(none=True, c=af or [.5, .5])
    if not Image: return out
    try:
        full = source(a, d, 'full'); im, turn = upright(full or picture(a, 'lg'), d.get('ori', 1) if full else 1); im = turn(im.convert('L')); w, h = im.size
        b = out.get('box') or [out['c'][0] - .08, out['c'][1] - .08 * w / h, out['c'][0] + .08, out['c'][1] + .08 * w / h]      # no subject: round the AF point, or the middle
        px = (lambda lo, hi, size: (lambda m: (max(int(lo * size - m), 0), min(int(hi * size + m) + 1, size)))(max(0, (160 - (hi - lo) * size) / 2)))       # a tiny subject still gets a few blocks
        (x0, x1), (y0, y1) = px(b[0], b[2], w), px(b[1], b[3], h); sub = im.crop((x0, y0, x1, y1)); out['score'] = detail(sub)
        coarse = detail(sub.reduce(4), 8); out['crisp'] = round(out['score'] / coarse, 3) if coarse else None
        x, y = int(out['c'][0] * w), int(out['c'][1] * h); out['sa'] = detail(im.crop((x - 96, y - 96, x + 96, y + 96)), top=2)
    except Exception as e: out['err'] = str(e)[:80]
    return out


def start():
    """run the job, or tell a running one to look again when it is done"""
    with lock:
        if JOB['cull'] and JOB['cull']['running']: AGAIN[0] = True; return
        JOB['cull'] = dict(running=True, stage='读取', done=0, total=0, took=None)
    threading.Thread(target=work, daemon=True).start()


def work():
    t = time.time()
    try:
        while True:
            AGAIN[0] = False; n = run()
            if not AGAIN[0] or not n: break
    except Exception as e: JOB['cull']['error'] = repr(e)
    finally: JOB['cull'].update(running=False, took=round(time.time() - t, 1)); bump()


def run():
    """one round over every photo that still lacks something; returns how many it worked on"""
    c = db(); j = JOB['cull']; (CACHE / 'cull').mkdir(parents=True, exist_ok=True)
    def stage(name, n): j.update(stage=name, done=0, total=n)
    def tick(n=1):
        with lock: j['done'] += n
    def save(a, d, sig=None):
        c.execute('UPDATE cull SET data=?, sig=COALESCE(?, sig) WHERE asset_id=?', (json.dumps(d), sig, a['id']))
    c.execute('DELETE FROM cull WHERE asset_id NOT IN (SELECT id FROM asset)'); c.commit()
    todo = []
    for a in c.execute('SELECT a.*, c.src FROM asset a LEFT JOIN cull c ON c.asset_id=a.id').fetchall():
        try:
            if a['src'] != src_of(a['path']): todo.append(a)
        except OSError: pass                                 # the file is gone or its disk is not mounted: nothing to do now
    if todo:
        stage('读取', len(todo)); meta = exif([a['path'] for a in todo], tick)
        c.executemany('INSERT OR REPLACE INTO cull(asset_id, src, data) VALUES(?,?,?)', [(a['id'], src_of(a['path']), json.dumps(facts(a['path'], meta.get(a['path'], {})))) for a in todo]); c.commit()
    rows = [(a, json.loads(a['data'])) for a in c.execute('SELECT a.*, c.data FROM asset a JOIN cull c ON c.asset_id=a.id ORDER BY a.name').fetchall()]
    def each(name, key, fn, keep):
        part = [(a, d) for a, d in rows if key not in d and Path(a['path']).exists()]
        if not part: return 0
        stage(name, len(part))
        def one(ad):
            try: r = fn(*ad)
            except Exception as e: r = e
            tick(); return r
        with ThreadPoolExecutor(WORKERS) as ex:
            for k, ((a, d), r) in enumerate(zip(part, ex.map(one, part))):
                keep(a, d, r)
                if (k + 1) % max(400, len(part) // 6) == 0: c.commit(); bump()       # the page fills in as the job goes: a few reloads, however long the shoot
        c.commit(); bump(); return len(part)
    def kept1(a, d, r): d['p1'] = 1; save(a, d, None if isinstance(r, Exception) else r)
    def kept2(a, d, r): d.update(dict(score=None, v=VERSION, err=repr(r)[:80]) if isinstance(r, Exception) else r); save(a, d)
    for a, d in rows:
        if d.get('v') != VERSION: d.pop('v', None)
    return len(todo) + each('预览', 'p1', lambda a, d: first(a), kept1) + each('评分', 'v', second, kept2)


# ---- bursts and proposals -----------------------------------------------------------------------

def differ(a, b):
    """how much the picture changed between two signatures: mean absolute difference over mean brightness"""
    if not a or not b or not np: return 0
    a, b = np.frombuffer(a, np.uint8).astype(np.float32), np.frombuffer(b, np.uint8).astype(np.float32)
    return float(np.abs(a - b).mean() / max((a.mean() + b.mean()) / 2, 1))


def overlap(a, b):
    """how much two subject boxes are one box: intersection over union; 0 when either frame has no subject"""
    if not a or not b: return 0
    i = max(min(a[2], b[2]) - max(a[0], b[0]), 0) * max(min(a[3], b[3]) - max(a[1], b[1]), 0)
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i or 1)


def bursts(project=None, gap=None):
    """the project's frames in time order, cut into bursts; each frame carries its score relative to the best of its burst and its flags,
    each burst its frames from the best proposal down, whether it is soft throughout, and the group it forms with its neighbours"""
    project = project or kv('project'); gap = float(gap or kv('cull_gap') or GAP)
    F = sorted(({**json.loads(r['data']), 'id': r['id'], 'name': r['name'], 'flag': r['flag'], 'sig': r['sig']} for r in db().execute(
        'SELECT a.id, a.name, a.flag, c.data, c.sig FROM asset a JOIN cull c ON c.asset_id=a.id WHERE a.project_id=?', (project,))), key=lambda f: (f['t'], f['name']))
    out = []
    for prev, f in zip([None] + F, F):
        dt = f['t'] - prev['t'] if prev else 0; ch = differ(prev['sig'], f['sig']) if prev and dt <= gap else 0
        if not prev or dt > gap or ch > SCENE: out.append([])
        out[-1].append(f)
    res = []; group = 0
    for n, b in enumerate(out, 1):
        last = out[n - 2][-1] if n > 1 else None
        if not last or b[0]['t'] - last['t'] > NEAR or differ(last['sig'], b[0]['sig']) > SAME or overlap(last.get('box'), b[0].get('box')) < ALIKE: group += 1
        scored = all('score' in f for f in b)
        for f in b: f['pen'] = NONE if f.get('none') else CUT if f.get('cut') else 1; f['eff'] = (f.get('score') or 0) * f['pen']
        top = max(f['eff'] for f in b); upper = sorted(f['eff'] for f in b)[min(int(len(b) * .75), len(b) - 1)]      # the upper quartile: one frame with more
                                                                                                                  # contrasty plumage in view must not make the rest look soft
        for f in b:
            f['rel'] = round(f['eff'] / top, 3) if top else None
            f['on'] = 1 if f.get('box') and inside(f.get('af'), f['box'], 0) else None       # c is the AF point and it lies on the subject
            f['flags'] = [k for k, on in (('none', f.get('none')), ('cut', f.get('cut')), ('soft', scored and f['eff'] < SOFT * upper)) if on]
        # the ranking: sharp where the camera focused, and the head showing; with no AF point on the subject and no attention peak it is the order of eff
        sa = max((f.get('sa') or 0 for f in b if f['on']), default=0); whole = max(f.get('score') or 0 for f in b)
        pk = sorted(f['pk'] for f in b if f.get('pk') is not None); q = max(pk[min(int(len(pk) * .75), len(pk) - 1)], POSE_Q) if pk else 1
        for f in b:
            f['key'] = (HEAD * (f.get('sa') or 0) / sa if f['on'] and sa else 0) + (1 - HEAD) * ((f.get('score') or 0) / whole if whole else 0)
            f['key'] *= f['pen'] * (min(f['pk'] / q, 1) ** POSE if f.get('pk') is not None else 1)
        order = sorted(b, key=lambda f: (-f['key'], f['t'])) if scored else b      # the proposals, best first
        crisp = [f['crisp'] for f in b if f.get('crisp')]
        res.append(dict(n=n, group=group, soft=bool(scored and crisp and max(crisp) < ALL_SOFT), ids=[f['id'] for f in b], names=[f['name'] for f in b], t0=b[0]['t'], t1=b[-1]['t'], count=len(b), scored=scored and top > 0,
                        best=[f['id'] for f in order], kept=sum(f['flag'] == 1 for f in b), rejected=sum(f['flag'] == -1 for f in b),
                        frames=[{k: f[k] for k in ('id', 't', 'rel', 'flags', 'box', 'c', 'on', 'flag') if f.get(k) is not None} for f in b]))
        res[-1]['decided'] = res[-1]['kept'] > 0 or res[-1]['rejected'] == len(b)
    return res


def view(project=None):
    """what the state carries: bursts without the per-frame details, and those details by asset id"""
    B = bursts(project); per = {f['id']: {k: v for k, v in f.items() if k not in ('id', 'flag')} for b in B for f in b['frames']}
    return [{k: b[k] for k in ('n', 'group', 'soft', 'ids', 'best', 't0', 't1', 'scored')} for b in B], per


def counts(project=None, B=None):
    B = bursts(project) if B is None else B; n = sum(b['count'] for b in B); k = sum(b['kept'] for b in B); x = sum(b['rejected'] for b in B)
    return dict(photos=n, kept=k, rejected=x, undecided=n - k - x, bursts=len(B), bursts_undecided=sum(not b['decided'] for b in B))


def proposals(project=None, keep=1):
    """for every burst without a kept frame: the frames to keep (the best `keep`; past the first only frames without a flag) and the rest.
    A frame the photographer rejected is never proposed."""
    out = []
    for b in bursts(project):
        if b['kept']: continue
        F = {f['id']: f for f in b['frames']}; name = dict(zip(b['ids'], b['names']))
        cand = [i for i in b['best'] if F[i]['flag'] != -1]; k = cand[:1] + [i for i in cand[1:] if not F[i]['flags']][:max(int(keep), 1) - 1]
        if k: out.append(dict(burst=b['n'], group=b['group'], soft=b['soft'], count=b['count'], scored=b['scored'], keep=k, keep_names=[name[i] for i in k], flags=F[k[0]]['flags'], rest=[i for i in b['ids'] if i not in k]))
    return out


def apply(project=None, keep=1, reject_rest=False):
    """flag the proposed frames as kept; the others of those bursts are rejected only when asked"""
    P = proposals(project, keep)
    rate([i for p in P for i in p['keep']], flag=1)
    if reject_rest: rate([i for p in P for i in p['rest']], flag=-1)
    return P
