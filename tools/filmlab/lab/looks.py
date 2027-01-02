"""Looks: the catalogue of stocks, making a canonical look from anything a client sends, and rendering it into the
preview cache. A version 1 look (no "v") is a film through solbe-film alone, as before LightCraft. A version 2
look ("v": 2) is two stages: solbe-film decodes, through a film or not (stage1), and LightCraft develops (engine.py)."""
import hashlib, json, re, subprocess, sys, threading
from pathlib import Path

from . import engine, masks, spots
from .masks import mask_of
from .schema import ANGLE, CINE_PAPER, DXO_TRIM, ITEMS, LOOK_KEYS, NOTES, NR, SCANNERS, SIM_EV, SIMS, STILL_PAPER, SURFACE
from .store import BIN, CACHE, DEFAULTS, FILMS, HERE, LUTS, PAPERS, RAW, RENDERS, SIZES, asset, busy, db, gpu, lock


def catalog():
    if not BIN.exists():
        sys.exit(f'找不到 {BIN}\n先编译：cd {HERE.parents[1]}/ios/Packages/SpektrafilmCore && '
                 'DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer swift build -c release')
    films, papers, cur = [], [], None
    for line in subprocess.run([BIN, '--list'], capture_output=True, text=True, check=True).stdout.splitlines():
        if line.endswith(':'): cur = films if line.startswith('films') else papers; continue
        p = line.strip().split('\t')
        if cur is films:
            cine = 'vision3' in p[0] or 'verita' in p[0]
            cur.append(dict(id=p[0], name=p[1], positive=p[2] == 'positive', note=NOTES.get(p[0], ''),
                            group='反转片' if p[2] == 'positive' else '电影卷' if cine else '负片',
                            paper=None if p[2] == 'positive' else CINE_PAPER if cine else STILL_PAPER))
        else: cur.append(dict(id=p[0], name=p[1]))
    for name, note in SIMS.items():          # a Film Simulation is there when its LUT is; the finest grid when there are two
        found = sorted(LUTS.glob(f'FLog2_to_{name}_*grid*.cube'), key=lambda f: int(re.search(r'_(\d+)grid', f.name).group(1)))
        if found: films.append(dict(id='fujisim_' + re.sub(r'\W+', '_', name).strip('_').lower(), name='Fuji ' + name.replace('-', ' '), positive=False, note=note,
                                    group='富士模拟', paper=None, sim=True, lut=str(found[-1])))
    return films, papers


def clamp(item, v):
    if item.get('kind') == 'curve':                # [[x, y], ...] in 0...1 by rising x; the straight line is no curve
        pts = sorted({round(min(max(float(x), 0), 1), 3): round(min(max(float(y), 0), 1), 3) for x, y in (v or [])}.items())[:16]
        return [list(p) for p in pts] if len(pts) >= 2 and any(x != y for x, y in pts) else []
    if item.get('kind') == 'bool': return v in ('1', 'true', 'True') if isinstance(v, str) else bool(v)
    if item.get('kind') == 'choice':
        m = next((o[0] for o in item['options'] if str(o[0]) == str(v)), None)
        if m is None: raise ValueError(f'{item["label"]} 不能是 {v}')
        return m
    return round(min(max(float(v), item['min']), item['max']), 4)


def look_of(q):
    """a canonical look from anything the page or an AI sends; unknown keys are dropped, values clamped.
    Version 2 may have no film; version 1 keeps exactly the form it always had."""
    if not q: return None
    v2 = q.get('v') == 2
    if q.get('film') in (None, '', 'orig', 'none'):
        if not v2: return None
        L = dict(v=2, film=None); p = dict(q.get('p') or {})
    else:
        film = next((f for f in FILMS if f['id'] == q['film']), None)
        if not film: raise ValueError(f'没有这种胶片：{q["film"]}')
        scan_ = film['positive'] or bool(q.get('scan'))
        if film.get('sim'): L = dict(film=film['id'], sim=True, ev=clamp(ITEMS['ev'], q.get('ev', 0)))          # a Film Simulation: no paper, scanner or grain, only its exposure
        else: L = dict(film=film['id'], scan=scan_, ev=clamp(ITEMS['ev'], q.get('ev', 0)), mm=clamp(ITEMS['mm'], q.get('mm', 35)))
        if v2: L = dict(v=2, **L)
        if film.get('sim'): pass
        elif scan_: L['scanner'] = q.get('scanner') if q.get('scanner') in SCANNERS else 'drum'
        else: L['print'] = q.get('print') if any(p['id'] == q.get('print') for p in PAPERS) else film['paper']
        p = dict(q.get('p') or {}) if film.get('sim') else {SURFACE: False, **(q.get('p') or {})}        # filmlab's default; the SOLBE app has the surface on
    old = p.pop('raw.noiseReduction', None)           # the single slider of earlier versions drove both
    if old is not None: p = {**dict.fromkeys(NR, old), **p}
    def own(i):                                           # the tools of this version, and a film's only when there is one
        w = i.get('when')
        stock = bool(L['film']) and not L.get('sim')          # a film's own controls; a Film Simulation has none of them
        return w != 'v1' and (w in (None, 'v2') or stock) if v2 else w != 'v2' and (w is None or stock or w == 'v1')
    L['p'] = {k: clamp(ITEMS[k], v) for k, v in sorted(p.items()) if k in ITEMS and k not in LOOK_KEYS and v is not None and own(ITEMS[k])}
    if v2 and q.get('masks'): L['masks'] = [mask_of(m) for m in q['masks'][:12]]
    if v2 and q.get('spots'): L['spots'] = spots.canon(q['spots'])          # what was removed from this photo (lab/spots.py)
    c = q.get('crop')
    if c and len(c) == 4:
        x, y = min(max(float(c[0]), 0), .98), min(max(float(c[1]), 0), .98)
        w, h = min(max(float(c[2]), .02), 1 - x), min(max(float(c[3]), .02), 1 - y)
        if (x, y, w, h) != (0, 0, 1, 1): L['crop'] = [round(v, 5) for v in (x, y, w, h)]
    return L


def render_key(L): return json.dumps({k: v for k, v in L.items() if k != 'crop' or engine.vignetted(L)}, sort_keys=True) if L else 'orig'       # previews are uncropped; the crop only moves a vignette


def label(L):
    if not L: return '原片'
    if not L['film']: return '不过胶片'
    f = next((f for f in FILMS if f['id'] == L['film']), None)
    if L.get('sim'): return f['name'] if f else L['film']
    return f['name'] + (' · ' + SCANNERS[L['scanner']] if L['scan'] else ' → ' + next(p['name'] for p in PAPERS if p['id'] == L['print']))


def sim_lut(L):
    """the LUT file of a Film Simulation look, None for any other look"""
    if not L or not L.get('sim'): return None
    f = next((f for f in FILMS if f['id'] == L['film']), None)
    if not f: raise RuntimeError(f'{L["film"]} 的 LUT 文件不在 {LUTS} 里了')
    return f['lut']


def base_args(L):
    if L.get('sim'): return ['--lut', sim_lut(L), '--no-auto-exposure']          # as the camera exposed it, like its own JPEG
    return ['--film', L['film']] + (['--scan', '--scanner', L['scanner']] if L['scan'] else ['--print', L['print']])


def trim_of(path, meta):
    """pixels to cut from every edge: only DxO's DNGs have the black wedge, not a JPEG or TIFF that DxO exported"""
    return DXO_TRIM if Path(path).suffix.lower() == '.dng' and 'DxO' in str(meta.get('software') or '') else 0


def auto(a):
    """what the file itself decides, the same in every render of it (preview, reference image, export) and part
    of the preview cache key: noise reduction by ISO for a RAW, which a look that sets the value overrides, and
    the trim of DxO's faded rim. Resolved at render time and never written into an edit, so a pasted effect or
    a preset does not carry one photo's ISO to another."""
    if a is None: return {}
    m, out = json.loads(a['meta'] or '{}'), {}
    if Path(a['path']).suffix.lower() in RAW:
        try: iso = float(m.get('iso') or 0)
        except (TypeError, ValueError): iso = 0
        out['raw'] = dict(colorNoiseReduction=0.5, luminanceNoiseReduction=0.3 if iso >= 800 else 0)
    if trim_of(a['path'], m): out.update(trim=trim_of(a['path'], m), ev=engine.DXO_EV)       # ev: only the develop without a film uses it (stage1)
    return out


def patch_file(L, auto_raw=None):
    """the solbe-film --params file for this look's p values, on top of the file's own RAW defaults"""
    params, raw, wb, finish = {}, dict(auto_raw or {}), {}, {}
    old = L['p'].get('raw.noiseReduction')                # an edit saved before the slider was split
    if old is not None: raw.update(colorNoiseReduction=old, luminanceNoiseReduction=old)
    for k, v in L['p'].items():
        if k == 'raw.noiseReduction': continue
        if k.startswith('raw.'): raw[k[4:]] = v
        elif k.startswith('wb.'): wb[k[3:]] = v
        elif k.startswith('finish.'): finish[k[7:]] = v
        else:
            d = params; *parents, leaf = k.split('.')
            for part in parents: d = d.setdefault(part, {})
            d[leaf] = v
    return json_file({k: v for k, v in dict(params=params, raw=raw, wb=wb, finish=finish).items() if v})


def json_file(obj):
    body = json.dumps(obj, sort_keys=True)
    f = CACHE / 'patches' / (hashlib.sha1(body.encode()).hexdigest()[:16] + '.json')
    if not f.exists(): f.parent.mkdir(parents=True, exist_ok=True); f.write_text(body)
    return f


def command(src, dst, L, long_edge=None, crop=True, extra=(), angle=0, auto=None):
    """auto is auto(asset) for a photo of the library; without it the file is rendered as it is"""
    auto = auto or {}
    c = [str(BIN), str(src), '-o', str(dst), *extra] + (['--trim', str(auto['trim'])] if auto.get('trim') else [])
    if long_edge: c += ['--long-edge', str(long_edge)]
    if not L:                                                     # the file as it is; for RAW, a plain decode at the shot exposure
        patch = {k: v for k, v in dict(raw=auto.get('raw'), finish=dict(angle=angle) if angle else None).items() if v}
        return c + ['--no-film', '--no-auto-exposure'] + (['--params', str(json_file(patch))] if patch else [])
    if L.get('sim'): c += base_args(L) + ['--ev', str(round(L['ev'] + (SIM_EV + auto.get('ev', 0) if Path(src).suffix.lower() in RAW else 0), 3)), '--params', str(patch_file(L, auto.get('raw')))]
    else: c += base_args(L) + ['--ev', str(L['ev']), '--film-mm', str(L['mm']), '--params', str(patch_file(L, auto.get('raw')))]
    if crop and L.get('crop'): c += ['--crop', ','.join(map(str, L['crop']))]
    return c


def run(c):
    with gpu: r = subprocess.run(c, capture_output=True, text=True)
    if r.returncode: raise RuntimeError((r.stderr or r.stdout).strip() or 'solbe-film 失败')


class Decoder:
    """`solbe-film --serve` kept alive: the hand-off decode of a RAW without a film (stage1). A fresh solbe-film spends about
    half of its 0.55 s starting Core Image before it decodes; kept alive, a white balance or noise reduction change is the
    decode alone (0.25 to 0.33 s), and the file it writes is the same bit for bit. One decode at a time goes through it; a
    second one at the same moment, and anything that goes wrong, takes a process of its own as before."""
    def __init__(self): self.lock, self.p, self.built = threading.Lock(), None, None

    def decode(self, c, **req):
        """write the hand-off req describes; c is the one-shot command that does the same"""
        if self.lock.acquire(blocking=False):
            try:
                if not self.p or self.p.poll() is not None or self.built != BIN.stat().st_mtime_ns:          # not started, died, or solbe-film was built again
                    self.stop(); self.built = BIN.stat().st_mtime_ns
                    self.p = subprocess.Popen([str(BIN), '--serve'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                with gpu: self.p.stdin.write(json.dumps(req) + '\n'); self.p.stdin.flush(); r = json.loads(self.p.stdout.readline() or 'null')
                if r and r.get('ok'): return
                if r: raise RuntimeError(r.get('error') or 'solbe-film 失败')
                self.stop()                                 # it went away: the one-shot command says why, or does the work
            except (OSError, ValueError): self.stop()
            finally: self.lock.release()
        run(c)

    def stop(self):
        if self.p and self.p.poll() is None: self.p.terminate()
        self.p = None


DECODER = Decoder()


def defaults(L, a=None):
    """what each schema path is when the look does not set it; depends on film, paper or scanner, and for
    noise reduction on the photo (None without one, and for a file that is not RAW)"""
    mine = {'raw.' + p: v for p, v in auto(a).get('raw', {}).items()}
    if not L or not L['film'] or L.get('sim'): return {**{p: i.get('default') for p, i in ITEMS.items()}, **mine}
    k = ' '.join(base_args(L))
    if k not in DEFAULTS:
        d = json.loads(subprocess.run([BIN, '--dump-params', *base_args(L)], capture_output=True, text=True, check=True).stdout)['params']
        def get(path):
            o = d
            for part in path.split('.'): o = o.get(part) if isinstance(o, dict) else None
            return o
        DEFAULTS[k] = {p: (i['default'] if 'default' in i else get(p)) for p, i in ITEMS.items()}
        DEFAULTS[k][SURFACE] = False
    return {**DEFAULTS[k], **mine}


def dodges(R):
    """(the masks' exposures that go before the film, the look without them) for a look with a film whose masks are resolved.
    A lift of the film's finished picture enlarges its grain (+30% at one stop on the eagle's head); given to solbe-film (--dodge)
    the masked area is exposed more or less instead, and its grain is the film's own. Every mask solbe-film can lay out goes:
    a matte (a PGM, with the edge as the matte tool made it), a gradient, an ellipse. A brightness range, a matte whose edge
    slider was moved, a PNG matte and the mask being shown keep their exposure in LightCraft, on the finished picture."""
    d, rest = [], []
    for m in R.get('masks') or []:
        ev = m['adjust'].get('exposure'); k = m['kind']; e = None
        if ev and not m.get('show'):
            if k == 'object' and not m.get('feather') and not m.get('choke') and str(m['matte']).endswith('.pgm'): e = dict(matte=m['matte'], rect=m.get('rect') or [0, 0, 1, 1], at=Path(m['matte']).stat().st_mtime_ns)
            elif k == 'linear': e = dict(start=m['start'], end=m['end'])
            elif k == 'radial': e = dict(center=m['center'], rx=m['rx'], ry=m['ry'], angle=m.get('angle', 0), feather=m.get('feather', 0))
        if e is None: rest.append(m); continue
        d.append(dict(e, ev=ev, invert=bool(m.get('invert')))); adj = {k: v for k, v in m['adjust'].items() if k != 'exposure'}
        if adj: rest.append({**m, 'adjust': adj})
    return d, {**R, 'masks': rest}


def stage1(a, L, size, p3=False, dodge=None):
    """what LightCraft develops for a version 2 look, cached: the film's result when the look has a film, else Apple's
    decode (a RAW as scene light in a float TIFF at filmlab's tonal baseline: engine.BASE_EV, engine.TOE; any other file as the picture it is).
    dodge: mask exposures applied before the film (dodges())"""
    src = Path(a['path']); st = src.stat(); raw = src.suffix.lower() in RAW; au = auto(a)
    if dodge: au = dict(au, dodge=dodge)
    if L.get('sim'): au = dict(au, lut=[sim_lut(L), Path(sim_lut(L)).stat().st_mtime_ns, SIM_EV])          # another LUT file is another picture
    if L['film']: F = {**{k: v for k, v in L.items() if k not in ('v', 'masks', 'crop', 'spots')}, 'p': {k: v for k, v in L['p'].items() if k.split('.')[0] not in engine.SECTIONS and k != ANGLE}}
    else: F = {k: v for k, v in L['p'].items() if k.split('.')[0] in ('wb', 'raw')}
    name = hashlib.sha1(f'1|{src}|{st.st_mtime_ns}|{st.st_size}|{json.dumps([F, au], sort_keys=True)}|{raw and (engine.BASE_EV, engine.TOE)}|{p3}|{size}'.encode()).hexdigest()[:20] + '.tiff'
    out = CACHE / 'stage1' / size / name
    with lock: one = busy.setdefault(out, threading.Lock())
    with one:
        if out.exists(): out.touch()
        else:
            out.parent.mkdir(parents=True, exist_ok=True); tmp = out.with_suffix('.tmp.tiff'); edge = ['--long-edge', str(SIZES[size])] if SIZES[size] else []
            if L['film']: run(command(src, tmp, F, SIZES[size], crop=False, extra=(['--p3'] if p3 else []) + (['--dodge', str(json_file(dodge))] if dodge else []), auto=au))
            else:
                c = [str(BIN), str(src), '-o', str(tmp), '--no-film', '--no-auto-exposure', *edge] + (['--trim', str(au['trim'])] if au.get('trim') else [])
                if raw:   # scene light for LightCraft: the decoder's shadow bias off (it cuts the deepest shadows to exact black), the same black point as a toe
                    ev = round(engine.BASE_EV + au.get('ev', 0), 3); patch = str(patch_file(dict(p=F), {**au.get('raw', {}), 'shadowBias': 0}))
                    DECODER.decode(c + ['--float', '--ev', str(ev), '--toe', str(engine.TOE), '--params', patch], input=str(src), output=str(tmp), ev=ev, longEdge=SIZES[size] or 0, trim=au.get('trim', 0), toe=engine.TOE, params=patch)
                else: run(c)
            tmp.replace(out); RENDERS[1] += 1
            if size == 'full' or RENDERS[1] % 50 == 0: prune1()
    with lock: busy.pop(out, None)
    return out


def prune1():
    """the hand-offs are big (200 MB at full size): keep the newest of each size"""
    for kind, keep in (('sm', 3000), ('lg', 300), ('full', 4)):
        files = []
        for f in (CACHE / 'stage1' / kind).glob('*.tiff'):
            try: files.append((f.stat().st_mtime, f))
            except OSError: pass                                    # another request's temporary file, gone by now
        for _, f in sorted(files, reverse=True)[keep:]:
            if '.tmp.' not in f.name: f.unlink(missing_ok=True)


def resolved(a, L, show=None):
    """a version 2 look with its found masks (subject, person, background, sky) as the mattes of this photo: what the engine renders"""
    return masks.resolved(a['path'], L, trim_of(a['path'], json.loads(a['meta'] or '{}')), show)


def develop(a, L, out, size='full', p3=False, **export):
    """render a version 2 look: stage 1, then LightCraft; uncropped, straightened"""
    R = resolved(a, L); d, R = dodges(R) if L['film'] else (None, R)
    engine.ENGINE.render(stage1(a, L, size, p3, d), R, out, **{'longEdge': SIZES[size] or 0, **export})


def preview(a, L, size, angle=0, show=None):
    """angle only matters without a look: the reference image turned to line up with a straightened edit.
    show = the index of one mask to paint red over the picture ("显示蒙版")"""
    src = Path(a['path']); st = src.stat(); au = auto(a); v2 = bool(L) and L.get('v') == 2
    if v2: L = resolved(a, L, show)             # the mattes' names carry what made them, so the look now names this picture
    if v2: au = dict(au, mattes=[Path(m['matte']).stat().st_mtime_ns for m in L.get('masks', []) if m['kind'] == 'object' and Path(m['matte']).is_file()])     # a matte made again is another picture
    if v2 and not L['film'] and src.suffix.lower() in RAW: au['base'] = [engine.BASE_EV, engine.TOE]             # a preview made at an earlier baseline is another picture
    if L and L.get('sim'): au = dict(au, lut=[sim_lut(L), Path(sim_lut(L)).stat().st_mtime_ns, SIM_EV])
    if v2 and L['film'] and dodges(L)[0]: au['dodge'] = 1        # a mask's exposure went onto the finished picture in previews made before it was given before the film
    name = hashlib.sha1(f'6|{src}|{st.st_mtime_ns}|{st.st_size}|{render_key(L)}|{json.dumps(au, sort_keys=True)}|{angle if not L else 0}|{size}'.encode()).hexdigest()[:20] + '.jpg'
    out = CACHE / 'previews' / name[:2] / name
    with lock: one = busy.setdefault(out, threading.Lock())
    with one:
        if not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True); tmp = out.with_suffix('.tmp.jpg')
            if v2: develop(a, L, tmp, size, quality=92)
            else: run(command(src, tmp, L, SIZES[size], crop=False, angle=angle, auto=au))
            tmp.replace(out)
            RENDERS[0] += 1
            if RENDERS[0] % 300 == 0: threading.Thread(target=prune, daemon=True).start()
    with lock: busy.pop(out, None)
    return out


def reference(a, L=None, size='lg', flat=False):
    """the picture an edit is compared with, in the compare view and in the checks, and what an unedited photo shows:
    the default develop without a film, turned like the edit L. flat (or no LightCraft): the plain decode instead."""
    angle = round(((L or {}).get('p') or {}).get(ANGLE) or 0, 1)
    if flat or not engine.available(): return preview(a, None, size, angle)
    return preview(a, dict(v=2, film=None, p={ANGLE: angle} if angle else {}), size)


def neutral(a, x, y, angle=0):
    """the white-balance shift (wb.temp, wb.tint) that makes the spot at x, y neutral; x, y are fractions of the picture as the page
    shows it uncropped: trimmed, and straightened by angle. Apple's decoder works it out from the RAW, whatever the edit is."""
    import math
    src = Path(a['path']); m = json.loads(a['meta'] or '{}'); w, h = float(m.get('w') or 3), float(m.get('h') or 2); t = trim_of(src, m)
    if src.suffix.lower() not in RAW: raise ValueError('白平衡只能在 RAW 上调')
    if angle:           # undo the straighten: the frame shown is the largest one of the same shape inside the turned photo
        r = -math.radians(angle); k = math.cos(abs(r)) + math.sin(abs(r)) * max(w / h, h / w); X, Y = (x - .5) * w / k, (y - .5) * h / k
        x, y = .5 + (X * math.cos(r) + Y * math.sin(r)) / w, .5 + (Y * math.cos(r) - X * math.sin(r)) / h
    x, y = (min(max((t + v * (n - 2 * t)) / n, 0), 1) for v, n in ((x, w), (y, h)))          # fractions of the untrimmed frame
    r = subprocess.run([BIN, str(src), '--neutral-at', f'{x:.5f},{y:.5f}'], capture_output=True, text=True)
    if r.returncode: raise RuntimeError((r.stderr or r.stdout).strip() or 'solbe-film 失败')
    d = json.loads(r.stdout)
    return {'wb.temp': clamp(ITEMS['wb.temp'], round(d['temp'] - d['asShotTemp'])), 'wb.tint': clamp(ITEMS['wb.tint'], round(d['tint'] - d['asShotTint']))}


def prune(keep=8000):
    """slider drags leave a lot of one-off previews: keep the newest"""
    files = sorted((CACHE / 'previews').rglob('*.jpg'), key=lambda f: f.stat().st_mtime, reverse=True)
    for f in files[keep:]: f.unlink(missing_ok=True)


def parallel(fn, items):
    ts = [threading.Thread(target=fn, args=(x,)) for x in items]; [t.start() for t in ts]; [t.join() for t in ts]


def set_edit(ids, look=None, patch=None):
    """look replaces the edit (None clears it); patch is merged onto each photo's own edit, so its crop stays"""
    c = db()
    for i in ids:
        if patch is not None:
            cur = json.loads(asset(i)['edit'] or 'null') or {}
            q = {**cur, **{k: v for k, v in patch.items() if k != 'p'}, 'p': {**(cur.get('p') or {}), **(patch.get('p') or {})}}
            # a new edit is version 2; one that uses the finishing controls from before LightCraft stays version 1 and renders as it always did
            if 'v' not in q and not cur and not any(ITEMS.get(k, {}).get('when') == 'v1' for k in q['p']): q['v'] = 2
            if 'film' in patch and patch['film'] in (None, '', 'none'): q['v'] = 2             # only version 2 can do without a film
            if q.get('v') != 2: q.pop('v', None)                                               # "v": 1 in a patch: a whole version 1 look (a preset, a pasted effect) laid over the edit
            if 'film' in patch and patch['film'] != cur.get('film'):            # another stock: its own paper and scanner unless given
                for k in ('print', 'scanner', 'scan'):
                    if k not in patch: q.pop(k, None)
            L = look_of(q)
        else: L = look_of(look)
        c.execute('UPDATE asset SET edit=? WHERE id=?', (json.dumps(L) if L else None, i))
    c.commit()


def version(i, save=None, use=None, delete=None, rename=None, name=None, look=None):
    """the versions of one photo: directions kept side by side (natural, low-key, black and white), each a name and a look.
    save: keep a copy of the edit under that name, or of `look` when one is given (一键出图's other directions); a version of the same name is replaced; use: make version n the edit;
    delete, rename: version n. A version never changes by itself. The edit stays what is shown, checked and exported, so
    nothing else needs to know about versions."""
    r = asset(i); vs = json.loads(r['versions'] or '[]'); edit = r['edit']; n = use if use is not None else delete if delete is not None else rename
    if n is not None and not 0 <= int(n) < len(vs): raise ValueError(f'没有第 {n} 个版本')
    if save is not None:
        if not edit and not look: raise ValueError('这张还没有效果，没有可存的')
        v = dict(name=str(save).strip()[:40] or f'版本 {len(vs) + 1}', look=look or json.loads(edit)); same = [k for k, x in enumerate(vs) if x['name'] == v['name']]
        if same: vs[same[0]] = v
        elif len(vs) >= 12: raise ValueError('一张照片最多存 12 个版本，先删掉几个')
        else: vs.append(v)
    elif use is not None: edit = json.dumps(vs[int(use)]['look'])
    elif delete is not None: vs.pop(int(delete))
    elif rename is not None: vs[int(rename)]['name'] = str(name or '').strip()[:40] or vs[int(rename)]['name']
    db().execute('UPDATE asset SET edit=?, versions=? WHERE id=?', (edit, json.dumps(vs, ensure_ascii=False) if vs else None, r['id'])); db().commit()
