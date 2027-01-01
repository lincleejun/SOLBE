"""高质量降噪: DxO PureRAW as a background job (JOB['denoise']), and the switch of a photo's source to its denoised DNG.

One worker takes the queued photos one at a time: the RAW is copied into FILMLAB_HOME/dxo/<asset id>/, PureRAW is started on
that copy exactly as the owner's earlier pipeline starts it (the command line of its Lightroom plug-in, "process with the
last settings"), and the DNG it writes there becomes the photo's source: store.asset() hands every render the DNG's path
and EXIF, so previews, the before picture, exports, checks and mattes all follow. The original stays the photo's identity
(name, export names) and the photographer can switch back.

The DxO frame is lens-corrected and not the frame Apple's decoder gives for the RAW, and 48 px are trimmed from it. When a
DNG arrives the two decodes are registered (frame_map) and the mapping is kept with the asset; every switch moves the
edit's crop and the places of its masks through it (remap), so they keep meaning the same picture area.

FILMLAB_DXO_CMD replaces PureRAW with any command that gets the batch file as its last argument (the selftest's stand-in);
FILMLAB_DXO_LIMIT is the seconds of silence after which a file is given up."""
import json, math, os, plistlib, re, shlex, shutil, subprocess, threading, time
from pathlib import Path

from .schema import ANGLE
from .store import BIN, CACHE, HOME, JOB, bump, crops_moved, db, lock

APP = 'com.dxo-labs.PureRAWv6.standalone'
OPEN = 'DxO PureRAW 6.app/Contents/MacOS/PureRAWv6$|MacOS/PureRAWv6 '          # the application itself; its Finder extension is always there
LIGHTROOM = Path('/Applications/Adobe Lightroom Classic/Adobe Lightroom Classic.app/Contents/Info.plist')
TAKES = {'.arw', '.nef', '.cr2', '.cr3', '.raf', '.orf', '.rw2', '.pef'}         # camera RAWs; a DNG, JPEG or HEIF is left as it is, as in the owner's pipeline
ISO = 800                                                                        # the default selection: RAW from here up
LIMIT = float(os.environ.get('FILMLAB_DXO_LIMIT', 70))                           # DxO sometimes hangs on a file without a word
CMD = os.environ.get('FILMLAB_DXO_CMD')
DIR = HOME / 'dxo'


def record(r): return json.loads(r['dxo'] or 'null') if 'dxo' in r.keys() else None


def wants(a):
    """would this photo gain from DxO: a camera RAW from ISO 800 that has no denoised DNG yet. a is an asset row or what
    the state gives. The owner's own rule (every animal RAW, the rest from ISO 1600) needs a subject group filmlab does not have."""
    a = dict(a); m = a['meta'] if isinstance(a['meta'], dict) else json.loads(a['meta'] or '{}')
    try: iso = float(m.get('iso') or 0)
    except (TypeError, ValueError): iso = 0
    return Path(a.get('orig') or a['path']).suffix.lower() in TAKES and iso >= ISO and not a.get('dxo')


def seen(a, r):
    """what the state says about a photo's denoise: dxo = {on} when it has a denoised DNG, wants = it would gain from one"""
    d = record(r); a['dxo'] = dict(on=bool(d['on'])) if d and Path(d['path']).is_file() else None
    a['wants'] = wants(a)
    if a['dxo'] and a['dxo']['on']: a['key'] += 'x'                  # image URLs carry the key: another source is another picture
    return a


# ---- the two frames -----------------------------------------------------------------------------

def size(path):
    """width and height of the frame Apple's decoder gives for this file (for a Sony ARW not what EXIF calls the image size)"""
    out = subprocess.run(['sips', '-g', 'pixelWidth', '-g', 'pixelHeight', str(path)], capture_output=True, text=True).stdout
    w, h = re.search(r'pixelWidth: (\d+)', out), re.search(r'pixelHeight: (\d+)', out)
    if not w or not h: raise ValueError(f'读不出画面尺寸：{path}')
    return int(w.group(1)), int(h.group(1))


def register(A, B):
    """A and B: two pictures of the same scene at the same pixel pitch (2-D float arrays, B's frame a little different).
    Returns sx, tx, sy, ty and the spread of the fit in pixels: a point at x in A is at sx * x + tx in B. None when
    there is too little texture to tell."""
    import numpy as np
    n = 256; win = np.outer(np.hanning(n), np.hanning(n)); f2 = np.fft.fftfreq(n)[:, None] ** 2 + np.fft.rfftfreq(n)[None, :] ** 2
    band = np.exp(-f2 / .02) * (1 - np.exp(-f2 / .0002))                      # structures of about 3 to 30 px: not the noise, not the lighting
    ox, oy = (A.shape[1] - B.shape[1]) // 2, (A.shape[0] - B.shape[0]) // 2
    P = np.zeros_like(A); h, w = min(A.shape[0], B.shape[0]), min(A.shape[1], B.shape[1])                # B laid over A, centre on centre
    P[max(oy, 0):max(oy, 0) + h, max(ox, 0):max(ox, 0) + w] = B[max(-oy, 0):max(-oy, 0) + h, max(-ox, 0):max(-ox, 0) + w]
    T = []
    for y in range(0, A.shape[0] - n + 1, n // 2):
        for x in range(0, A.shape[1] - n + 1, n // 2):
            a, b = A[y:y + n, x:x + n], P[y:y + n, x:x + n]
            if a.std() < 1e-6 or b.std() < 1e-6: continue
            c = np.fft.irfft2(np.conj(np.fft.rfft2((a - a.mean()) * win)) * np.fft.rfft2((b - b.mean()) * win) * band, s=(n, n))
            py, px = np.unravel_index(np.argmax(c), c.shape); q = c[py, px] / (c.std() + 1e-12)
            sub = lambda m, z, p: (m - p) / (2 * (m - 2 * z + p)) if m - 2 * z + p else 0                  # the peak between samples
            dx = px + sub(c[py, px - 1], c[py, px], c[py, (px + 1) % n]); dy = py + sub(c[py - 1, px], c[py, px], c[(py + 1) % n, px])
            T.append((x + n / 2, y + n / 2, dx - n if dx > n / 2 else dx, dy - n if dy > n / 2 else dy, q))
    if len(T) < 8: return None
    T = np.array(T); T = T[T[:, 4] >= np.median(T[:, 4])]                    # flat tiles (sky, blur) say nothing: the clearer half

    def line(u, d):
        keep = np.ones(len(u), bool)
        for _ in range(4):
            p, q = np.polyfit(u[keep], d[keep], 1); r = np.abs(d - (p * u + q)); keep = r <= max(3 * np.median(r[keep]), .5)
            if keep.sum() < 6: return None
        return p, q, float(np.sqrt(np.mean((d - (p * u + q))[keep] ** 2)))
    X, Y = line(T[:, 0], T[:, 2]), line(T[:, 1], T[:, 3])
    if not X or not Y: return None
    return 1 + X[0], X[1] - ox, 1 + Y[0], Y[1] - oy, max(X[2], Y[2])


def decoded(path, edge):
    """a plain decode as log brightness, for register()"""
    from PIL import Image; import numpy as np
    from .looks import run
    f = CACHE / 'dxo' / f'{os.getpid()}-{threading.get_ident()}.png'; f.parent.mkdir(parents=True, exist_ok=True)
    try:
        run([str(BIN), str(path), '-o', str(f), '--no-film', '--no-auto-exposure', '--long-edge', str(edge)])
        return np.log(np.asarray(Image.open(f).convert('RGB'), dtype=np.float32).sum(axis=2) + 8)
    finally: f.unlink(missing_ok=True)


def frame_map(orig, dng, trim):
    """how the original's frame lies in the DNG's trimmed frame, in full-size pixels: {map: [sx, tx, sy, ty], size0, size1, fit}.
    Measured on the two pictures; without numpy and Pillow, or on a picture with nothing to hold on to, the DNG's frame
    is taken as centred in the original's at the same pixel pitch (fit: None)."""
    (W0, H0), (W1, H1) = size(orig), size(dng); got = None
    try:
        from PIL import Image
        A, B = decoded(orig, max(W0, H0) // 4), decoded(dng, max(W1, H1) // 4)
        if (A.shape[1] > A.shape[0]) != (W0 > H0): W0, H0, W1, H1 = H0, W0, H1, W1                             # sips gives the sensor's size; the decode is upright
        k = A.shape[1] / W0                                                                                    # both at the original's pixel pitch
        if B.shape != (round(H1 * k), round(W1 * k)): B = __import__('numpy').asarray(Image.fromarray(B).resize((round(W1 * k), round(H1 * k)), Image.BICUBIC))
        got = register(A, B)
    except ImportError: pass
    out = dict(size0=[W0, H0], size1=[W1 - 2 * trim, H1 - 2 * trim])
    if got and abs(got[0] - 1) < .05 and abs(got[2] - 1) < .05 and got[4] < 3: sx, tx, sy, ty, fit = map(float, got); return dict(out, map=[round(v, 5) for v in (sx, tx / k - trim, sy, ty / k - trim)], fit=round(fit / k, 2))
    return dict(out, map=[1, (W1 - W0) / 2 - trim, 1, (H1 - H0) / 2 - trim], fit=None)


def remap(edit, m, back=False):
    """the edit (JSON text) with its crop and its masks' places moved from the original's frame to the DNG's
    trimmed frame, or back, so they frame the same picture area. A crop that reaches past the other frame is cut at its edge."""
    L = json.loads(edit or 'null')
    if not L or not (L.get('crop') or L.get('masks') or L.get('spots')): return edit
    (W0, H0), (W1, H1) = m['size0'], m['size1']; sx, tx, sy, ty = m['map']
    if back: sx, tx, sy, ty, W0, H0, W1, H1 = 1 / sx, -tx / sx, 1 / sy, -ty / sy, W1, H1, W0, H0
    c = L.get('crop')
    if c:                   # a fraction of the straightened frame: the frame turned about its centre and enlarged until no corner is empty
        t = math.radians(L['p'].get(ANGLE) or 0); cs, sn = math.cos(t), math.sin(t); z = lambda W, H: cs + abs(sn) * max(W / H, H / W); z0, z1 = z(W0, H0), z(W1, H1)
        X, Y = (c[0] + c[2] / 2 - .5) * W0 / z0, (c[1] + c[3] / 2 - .5) * H0 / z0               # the crop's centre from the frame's, along the turned axes
        qx, qy = sx * (W0 / 2 + X * cs - Y * sn) + tx - W1 / 2, sy * (H0 / 2 + X * sn + Y * cs) + ty - H1 / 2
        w, h = c[2] * W0 / z0 * sx * z1 / W1, c[3] * H0 / z0 * sy * z1 / H1
        x, y = .5 + (qx * cs + qy * sn) * z1 / W1 - w / 2, .5 + (qy * cs - qx * sn) * z1 / H1 - h / 2
        x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, 1), min(y + h, 1)
        if x1 - x0 < .02 or y1 - y0 < .02 or (x0, y0, x1, y1) == (0, 0, 1, 1): L.pop('crop')
        else: L['crop'] = [round(v, 5) for v in (x0, y0, x1 - x0, y1 - y0)]
    pt = lambda p, n=4: [round((sx * p[0] * W0 + tx) / W1, n), round((sy * p[1] * H0 + ty) / H1, n)]
    if L.get('spots'): L['spots'] = [pt(s, 5) + [round(s[2] * sx * max(W0, H0) / max(W1, H1), 5)] for s in L['spots']]          # removed spots: the centre moves, the radius is a share of the long edge
    for k in L.get('masks') or []:
        if k['kind'] == 'linear': k.update(start=pt(k['start']), end=pt(k['end']))
        elif k['kind'] == 'radial': k.update(center=pt(k['center']), rx=round(k['rx'] * sx * W0 / W1, 4), ry=round(k['ry'] * sy * H0 / H1, 4))
        elif k.get('pick'): k['pick'] = [min(max(v, 0), 1) for v in pt(k['pick'])]            # a subject or person picked by a point: the matte itself is made again from the source in use (lab/masks.py)
        elif k['kind'] == 'object':                                                             # a matte file stays the file it is; the part of the frame it lies over moves
            r = k.get('rect') or [0, 0, 1, 1]; r = pt(r[:2], 5) + pt(r[2:], 5); k.pop('rect', None)
            if any(abs(a - b) > 2e-4 for a, b in zip(r, (0, 0, 1, 1))): k['rect'] = r
    return json.dumps(L)


def current(i, look, k):
    """a look a client made while it knew the photo by key k, in the frame of the source in use now"""
    r = db().execute('SELECT * FROM asset WHERE id=?', (int(i),)).fetchone(); d = r and record(r)
    if not d or k.endswith('x') == bool(d['on']): return look                  # the key ends in x while the DNG is in use (seen)
    return json.loads(remap(json.dumps(look), d, back=k.endswith('x')))


def use(ids, on=True):
    """switch photos between the denoised DNG and the original; the edit is moved to the other frame"""
    c = db()
    for i in ids:
        r = c.execute('SELECT * FROM asset WHERE id=?', (int(i),)).fetchone(); d = r and record(r)
        if not d: raise ValueError(f'{r["name"] if r else i} 还没有降噪后的 DNG')
        if bool(d['on']) == bool(on): continue
        if on and not Path(d['path']).is_file(): raise ValueError(f'{r["name"]} 降噪后的 DNG 不见了：{d["path"]}')
        vs = [dict(v, look=json.loads(remap(json.dumps(v['look']), d, back=not on))) for v in json.loads(r['versions'] or '[]')]          # the photo's kept versions move with its edit
        d['on'] = bool(on); c.execute('UPDATE asset SET dxo=?, edit=?, versions=?, crops=? WHERE id=?', (json.dumps(d), remap(r['edit'], d, back=not on), json.dumps(vs, ensure_ascii=False) if vs else None,
                                                                                    crops_moved(r['crops'], r['edit'], lambda e: remap(e, d, back=not on)), r['id']))          # and its named crops
    c.commit()


# ---- the job ------------------------------------------------------------------------------------

def output(src):
    """the DNG PureRAW wrote for this RAW: named after it, beside it or one folder down, as its last-used settings say"""
    alone = re.compile(r'(^|[-_ ])' + re.escape(src.stem) + r'([-_ .])', re.I)
    found = [f for f in [*src.parent.glob('*.dng'), *src.parent.glob('*/*.dng')] if alone.search(f.name)]
    return max(found, key=lambda f: f.stat().st_mtime) if found else None


def pureraw(batch):
    """run PureRAW on the files listed in `batch` and wait; None, or why it did not get through"""
    if CMD: p = subprocess.Popen(shlex.split(CMD) + [str(batch)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        if subprocess.run(['pgrep', '-f', OPEN], capture_output=True).returncode == 0:
            return 'DxO PureRAW 已经开着（可能停在某个对话框上）：先退出它再来；新开的实例会被它挡住，什么都不处理'
        try: lr = plistlib.loads(LIGHTROOM.read_bytes())['CFBundleShortVersionString']
        except (OSError, KeyError): lr = '0'
        p = subprocess.Popen(['open', '-W', '-n', '-b', APP, '--args', '--as-lightroom-last-settings-plugin', '--lr-version=' + lr, '--batch-file=' + str(batch)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    last, n = time.time(), -1
    while p.poll() is None:
        time.sleep(.5); m = sum(f.stat().st_size for f in [*batch.parent.glob('*.dng'), *batch.parent.glob('*/*.dng')])
        if m != n: n, last = m, time.time()
        elif time.time() - last > LIMIT:                          # close the instance we started, never the photographer's own
            if not CMD: subprocess.run(['pkill', '-f', f'MacOS/PureRAWv6 .*{re.escape(str(batch))}'])
            p.kill(); p.wait(); return f'DxO {LIMIT:g} 秒没有动静，放弃这张'
    return None if p.returncode == 0 else f'DxO PureRAW 没能启动（退出码 {p.returncode}）'


def one(i):
    """denoise one photo: {name, state: done | skipped | failed, why, seconds}"""
    # ponytail: PureRAW is started once per photo (measured 16 s for 14 MP, 22 s for 33 MP, against the owner's 10.5 to 12.5 s inside a batch);
    # give it the whole queue in one batch file and watch the DNGs appear if those 5 to 10 s per photo matter
    from .library import exif
    from .looks import trim_of
    r = db().execute('SELECT * FROM asset WHERE id=?', (int(i),)).fetchone()
    if not r: return dict(name=str(i), state='failed', why='没有这张照片')
    src = Path(r['path']); out = lambda state, why='', **kw: dict(name=r['name'], state=state, why=why, **kw); d = record(r)
    if d and Path(d['path']).is_file(): return out('skipped', '已经降噪过' + ('' if d['on'] else '（现在用的是原片）'))
    if src.suffix.lower() not in TAKES: return out('skipped', '不是相机 RAW（DxO 只处理相机的 RAW，DNG、JPEG、HEIF 不处理）')
    if not src.is_file(): return out('failed', f'找不到原片：{src}')
    t = time.time(); job = DIR / str(r['id']); raw = job / src.name; batch = job / 'dxo-batch.txt'
    try:
        shutil.rmtree(job, ignore_errors=True); job.mkdir(parents=True)             # what an earlier, failed try left
        shutil.copy2(src, raw); batch.write_text(str(raw))                          # a copy: the DNG must never land beside the original
        why = pureraw(batch); dng = output(raw)
        if why or not dng or dng.stat().st_size < 1000: return out('failed', why or 'DxO 没有输出：检查授权，或看 ~/Library/DxO_Labs/DxO PureRAW 6/Logs')
        meta = exif([dng]).get(str(dng), {}); d = dict(path=str(dng), meta=meta, on=False, **frame_map(src, dng, trim_of(dng, meta)))
        c = db(); c.execute('UPDATE asset SET dxo=? WHERE id=?', (json.dumps(d), r['id'])); c.commit(); use([r['id']], True)
        return out('done', seconds=round(time.time() - t, 1))
    except Exception as e: return out('failed', str(e))
    finally: raw.unlink(missing_ok=True); batch.unlink(missing_ok=True)


def queue(ids):
    """add photos to the denoise job; it is started when it is not running"""
    with lock:
        j = JOB['denoise']
        if not j or not j['running']:
            j = JOB['denoise'] = dict(total=0, done=0, running=True, current=None, todo=[], results={}, failed=[])
            threading.Thread(target=work, args=(j,), daemon=True).start()
        for i in dict.fromkeys(int(i) for i in ids):
            if i not in j['todo'] and j['current'] != i: j['todo'].append(i); j['total'] += 1


def work(j):
    while True:
        with lock:
            if not j['todo']: j['running'], j['current'] = False, None; bump(); return
            i = j['current'] = j['todo'].pop(0)
        bump(); r = one(i)
        j['results'][str(i)] = r; j['done'] += 1
        if r['state'] == 'failed': j['failed'].append(f'{r["name"]}: {r["why"]}')
