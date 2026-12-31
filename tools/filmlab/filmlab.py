#!/usr/bin/env python3
"""filmlab: a local photo library and film darkroom in the browser, built on solbe-film.

    python3 tools/filmlab/filmlab.py serve [folder] [--port 8795] [--no-open]

Projects, ratings, edits and presets live in ~/Library/Application Support/filmlab/filmlab.db.
Originals are referenced where they are and never written to. Previews are a cache in
~/.cache/filmlab that can be deleted. Everything the page does is a JSON call (README.md).
"""
import argparse, hashlib, json, os, re, sqlite3, subprocess, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
BIN = Path(os.environ.get('SOLBE_FILM', HERE.parents[1] / 'ios/Packages/SpektrafilmCore/.build/release/solbe-film'))
HOME = Path(os.environ.get('FILMLAB_HOME', Path.home() / 'Library/Application Support/filmlab'))
CACHE = Path(os.environ.get('FILMLAB_CACHE', Path.home() / '.cache/filmlab'))
RAW = {'.arw', '.dng', '.raf', '.cr3', '.cr2', '.nef', '.orf', '.rw2'}
EXTS = RAW | {'.jpg', '.jpeg', '.heic', '.heif', '.hif', '.png', '.tif', '.tiff'}
SIZES = {'sm': 440, 'lg': 1800, 'full': None}
SCANNERS = {'hs1800': 'Noritsu HS-1800', 'sp3000': 'Fujifilm SP-3000', 'flextight_x5': 'Flextight X5', 'drum': '滚筒扫描'}
CINE_PAPER, STILL_PAPER = 'kodak_2383', 'kodak_portra_endura'
NOTES = {  # my own one-line summary of how these stocks are usually described, not measured here
    'kodak_portra_400': '柔和、肤色友好，万用', 'kodak_portra_160': '细腻低反差，人像', 'kodak_portra_800': '弱光，暖一点',
    'kodak_portra_800_push1': 'Portra 800 增感一档', 'kodak_portra_800_push2': 'Portra 800 增感两档',
    'kodak_ektar_100': '浓郁、颗粒极细，风光', 'kodak_gold_200': '暖调，日常怀旧', 'kodak_ultramax_400': '高饱和，消费卷',
    'fujifilm_pro_400h': '清淡，偏青绿', 'fujifilm_c200': '清爽的消费卷', 'fujifilm_xtra_400': '偏绿的消费卷',
    'kodak_vision3_50d': '电影卷，日光，最细腻', 'kodak_vision3_250d': '电影卷，日光', 'kodak_vision3_200t': '电影卷，灯光型，偏冷',
    'kodak_vision3_500t': '电影卷，夜景', 'kodak_verita_200d': '电影卷，日光',
    'fujifilm_velvia_100': '反转片，浓艳，风光', 'fujifilm_provia_100f': '反转片，中性', 'kodak_ektachrome_100': '反转片，清冷干净',
    'kodak_kodachrome_64': '反转片，经典暖红',
}
# One table drives the sliders, the server-side clamp and what an AI plan may set.
# path: "ev" and "mm" are look keys; "wb.*" and "raw.*" go to the RAW decoder; anything else is a solbe-film params path.
# when: print = only when printing on paper, scan = only when scanning the film.
SCHEMA = [
    ('拍摄', [
        dict(path='ev', label='曝光', min=-3, max=3, step=0.05, default=0),
        dict(path='wb.temp', label='色温偏移（+ 暖，仅 RAW）', min=-3000, max=3000, step=50, default=0),
        dict(path='wb.tint', label='色调偏移（+ 洋红，仅 RAW）', min=-60, max=60, step=1, default=0),
        dict(path='raw.saturation', label='进片前饱和度', min=0, max=2, step=0.02, default=1),
        dict(path='raw.vibrance', label='进片前自然饱和度', min=-1, max=1, step=0.02, default=0),
        dict(path='raw.noiseReduction', label='RAW 降噪', min=0, max=1, step=0.02, default=0),
        dict(path='camera.diffusion_filter.active', label='柔焦滤镜', kind='bool'),
        dict(path='camera.diffusion_filter.filter_family', label='柔焦类型', kind='choice',
             options=[['black_pro_mist', 'Black Pro-Mist'], ['pro_mist', 'Pro-Mist'], ['glimmerglass', 'Glimmerglass'], ['cinebloom', 'CineBloom']]),
        dict(path='camera.diffusion_filter.strength', label='柔焦强度', min=0, max=2, step=0.02),
        dict(path='camera.diffusion_filter.halo_warmth', label='柔焦光晕冷暖', min=-1.5, max=1.5, step=0.02),
        dict(path='camera.lens_blur_um', label='镜头柔化（µm）', min=0, max=30, step=0.5),
    ]),
    ('胶片', [
        dict(path='film_render.density_curve_gamma', label='胶片反差', min=0.6, max=1.6, step=0.01),
        dict(path='film_render.dir_couplers.amount', label='耦合剂（饱和与锐度）', min=0, max=1.5, step=0.01),
        dict(path='film_render.grain.active', label='颗粒', kind='bool'),
        dict(path='film_render.grain.agx_particle_area_um2', label='颗粒大小', min=0.01, max=2, step=0.01),
        dict(path='mm', label='片幅（大 = 颗粒细）', kind='choice', default=35,
             options=[[35, '135'], [60, '645'], [70, '6×7'], [127, '4×5']]),
        dict(path='film_render.halation.active', label='光晕', kind='bool'),
        dict(path='film_render.halation.halation_amount', label='光晕强度', min=0, max=3, step=0.02),
        dict(path='film_render.halation.halation_spatial_scale', label='光晕范围', min=0.1, max=3, step=0.02),
        dict(path='film_render.halation.scatter_amount', label='乳剂散射', min=0, max=2, step=0.02),
        dict(path='film_render.halation.boost_ev', label='高光增亮（EV）', min=0, max=4, step=0.05),
        dict(path='settings.apply_hanatos2025_adaptation_surface', label='Adaptation Surface（开了深蓝天空偏紫）', kind='bool'),
    ]),
    ('印相', [
        dict(path='enlarger.print_exposure', label='印相曝光（大 = 暗）', min=0.2, max=3, step=0.01, when='print'),
        dict(path='print_render.density_curves_morph.gamma_factor', label='相纸反差', min=0.4, max=2, step=0.01, when='print'),
        dict(path='enlarger.y_filter_shift', label='黄滤色（+ 偏蓝，− 偏黄）', min=-40, max=40, step=0.5, when='print'),
        dict(path='enlarger.m_filter_shift', label='洋红滤色（+ 偏绿，− 偏洋红）', min=-40, max=40, step=0.5, when='print'),
        dict(path='enlarger.preflash_exposure', label='预闪（压高光）', min=0, max=0.5, step=0.005, when='print'),
        dict(path='print_render.glare.percent', label='相纸眩光', min=0, max=0.3, step=0.005, when='print'),
    ]),
    ('扫描与锐化', [
        dict(path='scanner.tone_contrast', label='扫描反差', min=0, max=3, step=0.02, when='scan'),
        dict(path='scanner.white_level', label='白场', min=0.8, max=1.05, step=0.005, when='scan'),
        dict(path='scanner.black_level', label='黑场', min=0, max=0.15, step=0.002, when='scan'),
        dict(path='scanner.unsharp_mask_enabled', label='锐化', kind='bool'),
        dict(path='scanner.unsharp_mask_amount', label='锐化量', min=0, max=2, step=0.02),
        dict(path='scanner.unsharp_mask_sigma_um', label='锐化半径（µm）', min=0.5, max=20, step=0.5),
        dict(path='scanner.chroma_nr_enabled', label='彩色颗粒抑制', kind='bool', when='scan'),
        dict(path='scanner.chroma_nr_amount', label='抑制量', min=0, max=1, step=0.02, when='scan'),
    ]),
]
ITEMS = {i['path']: i for _, g in SCHEMA for i in g}
LOOK_KEYS = ('ev', 'mm')
SURFACE = 'settings.apply_hanatos2025_adaptation_surface'

lock = threading.RLock()
gpu = threading.Semaphore(4)            # solbe-film processes at once
busy = {}                               # cache file -> Lock, so one image is rendered once
JOB = dict(export=None, ai=None)        # background work the page polls
FILMS, PAPERS, DEFAULTS, RENDERS = [], [], {}, [0]


# ---- store ----------------------------------------------------------------------------------

def db():
    t = threading.current_thread(); c = getattr(t, 'db', None)
    if c is None:
        HOME.mkdir(parents=True, exist_ok=True)
        c = t.db = sqlite3.connect(HOME / 'filmlab.db', timeout=30)
        c.row_factory = sqlite3.Row
        c.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS project(id INTEGER PRIMARY KEY, name TEXT NOT NULL, created REAL);
            CREATE TABLE IF NOT EXISTS asset(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, path TEXT NOT NULL, name TEXT, meta TEXT,
                rating INTEGER DEFAULT 0, flag INTEGER DEFAULT 0, edit TEXT, ai TEXT, added REAL, UNIQUE(project_id, path));
            CREATE TABLE IF NOT EXISTS preset(id INTEGER PRIMARY KEY, name TEXT NOT NULL, look TEXT NOT NULL, created REAL);
            CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);''')
    return c


def kv(k, v=None):
    if v is None:
        r = db().execute('SELECT v FROM kv WHERE k=?', (k,)).fetchone(); return json.loads(r['v']) if r else None
    db().execute('INSERT OR REPLACE INTO kv VALUES(?,?)', (k, json.dumps(v))); db().commit()


def asset(i):
    r = db().execute('SELECT * FROM asset WHERE id=?', (int(i),)).fetchone()
    if not r: raise ValueError(f'没有这张照片：{i}')
    return r


def row(r): return dict(id=r['id'], name=r['name'], path=r['path'], meta=json.loads(r['meta'] or '{}'), rating=r['rating'], flag=r['flag'],
                        edit=json.loads(r['edit']) if r['edit'] else None, ai=json.loads(r['ai']) if r['ai'] else None,
                        raw=Path(r['path']).suffix.lower() in RAW)


def export_settings(): return kv('export') or dict(format='jpg', quality=0.94, long_edge=0, p3=False, out=str(Path.home() / 'Pictures/filmlab'))


def state(project=None):
    c = db(); project = project or kv('project')
    projects = [dict(id=p['id'], name=p['name'], count=p['n']) for p in c.execute(
        'SELECT p.id, p.name, COUNT(a.id) n FROM project p LEFT JOIN asset a ON a.project_id=p.id GROUP BY p.id ORDER BY p.created DESC')]
    if projects and not any(p['id'] == project for p in projects): project = projects[0]['id']
    assets = [row(r) for r in c.execute('SELECT * FROM asset WHERE project_id=? ORDER BY name COLLATE NOCASE', (project,))] if projects else []
    presets = [dict(id=r['id'], name=r['name'], look=json.loads(r['look'])) for r in c.execute('SELECT * FROM preset ORDER BY created')]
    return dict(projects=projects, project=project if projects else None, assets=assets, presets=presets, films=FILMS, papers=PAPERS, scanners=SCANNERS,
                schema=[dict(group=g, items=i) for g, i in SCHEMA], job=JOB, export=export_settings())


# ---- import ---------------------------------------------------------------------------------

def choose(kind):
    """native macOS picker; returns [] when cancelled"""
    if kind == 'files':
        script = ('set fs to choose file with prompt "选择照片" with multiple selections allowed\nset out to ""\n'
                  'repeat with f in fs\nset out to out & POSIX path of f & linefeed\nend repeat\nreturn out')
    else: script = 'return POSIX path of (choose folder with prompt "选择文件夹")'
    r = subprocess.run(['osascript', '-e', 'tell application "System Events" to activate', '-e', script], capture_output=True, text=True)
    return [l for l in r.stdout.splitlines() if l.strip()]


def ls(path=None):
    """one folder for the in-page folder browser: its subfolders and how many photos sit directly in it"""
    d = Path(path or kv('lastdir') or Path.home()).expanduser()
    while not d.is_dir() and d != d.parent: d = d.parent           # a path that is gone or mistyped: nearest folder above it
    dirs, files = [], []
    try:
        for f in d.iterdir():
            if f.name.startswith('.'): continue
            if f.is_dir(): dirs.append(f.name)
            elif f.suffix.lower() in EXTS: files.append(f.name)
    except PermissionError: raise ValueError(f'macOS 不让读这个文件夹：{d}。在“系统设置 → 隐私与安全性 → 文件和文件夹”里给终端或 Python 授权')
    places = [('个人', Path.home()), ('图片', Path.home() / 'Pictures'), ('桌面', Path.home() / 'Desktop'), ('下载', Path.home() / 'Downloads')]
    if Path('/Volumes').is_dir(): places += [(v.name, v) for v in sorted(Path('/Volumes').iterdir()) if not v.name.startswith('.')]
    return dict(path=str(d), parent=str(d.parent) if d != d.parent else None, dirs=sorted(dirs, key=str.lower), photos=len(files), files=sorted(files, key=str.lower)[:3000],
                places=[dict(name=n, path=str(q)) for n, q in places if q.is_dir()])


def scan(paths, recursive=True):
    out = []
    for p in (Path(s).expanduser() for s in paths):
        if p.is_dir(): out += [f for f in (p.rglob('*') if recursive else p.iterdir()) if f.is_file()]
        elif p.exists(): out.append(p)
        else: raise ValueError(f'找不到：{p}')
    return sorted({f.absolute() for f in out if f.suffix.lower() in EXTS and not f.name.startswith('.')})


def exif(files):
    meta = {}
    for k in range(0, len(files), 400):
        r = subprocess.run(['exiftool', '-n', '-j', '-Model', '-LensModel', '-ISO', '-ExposureTime', '-FNumber', '-FocalLength', '-DateTimeOriginal',
                            '-ImageWidth', '-ImageHeight', '-Orientation', *map(str, files[k:k + 400])], capture_output=True, text=True)
        for d in json.loads(r.stdout or '[]'):
            w, h = d.get('ImageWidth'), d.get('ImageHeight')
            if d.get('Orientation') in (5, 6, 7, 8): w, h = h, w
            meta[d['SourceFile']] = {k: v for k, v in dict(camera=d.get('Model'), lens=d.get('LensModel'), iso=d.get('ISO'), shutter=d.get('ExposureTime'),
                                     f=d.get('FNumber'), mm=d.get('FocalLength'), date=d.get('DateTimeOriginal'), w=w, h=h).items() if v is not None}
    return meta


def import_(project, paths, recursive=True):
    files = scan(paths, recursive)
    if not files: raise ValueError('没有找到支持的照片（' + ' '.join(sorted(e[1:] for e in EXTS)) + '）')
    try: meta = exif(files)
    except (FileNotFoundError, json.JSONDecodeError): meta = {}       # no exiftool: still import, just without EXIF
    c = db(); before = c.total_changes
    c.executemany('INSERT OR IGNORE INTO asset(project_id, path, name, meta, added) VALUES(?,?,?,?,?)',
                  [(project, str(f), f.name, json.dumps(meta.get(str(f), {})), time.time()) for f in files])
    c.commit(); return c.total_changes - before, len(files)


# ---- looks ----------------------------------------------------------------------------------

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
    return films, papers


def clamp(item, v):
    if item.get('kind') == 'bool': return v in ('1', 'true', 'True') if isinstance(v, str) else bool(v)
    if item.get('kind') == 'choice':
        m = next((o[0] for o in item['options'] if str(o[0]) == str(v)), None)
        if m is None: raise ValueError(f'{item["label"]} 不能是 {v}')
        return m
    return round(min(max(float(v), item['min']), item['max']), 4)


def look_of(q):
    """a canonical look from anything the page or an AI sends; unknown keys are dropped, values clamped"""
    if not q or q.get('film') in (None, '', 'orig'): return None
    film = next((f for f in FILMS if f['id'] == q['film']), None)
    if not film: raise ValueError(f'没有这种胶片：{q["film"]}')
    scan_ = film['positive'] or bool(q.get('scan'))
    L = dict(film=film['id'], scan=scan_, ev=clamp(ITEMS['ev'], q.get('ev', 0)), mm=clamp(ITEMS['mm'], q.get('mm', 35)))
    if scan_: L['scanner'] = q.get('scanner') if q.get('scanner') in SCANNERS else 'drum'
    else: L['print'] = q.get('print') if any(p['id'] == q.get('print') for p in PAPERS) else film['paper']
    p = {SURFACE: False, **(q.get('p') or {})}        # filmlab's default; the SOLBE app has the surface on
    L['p'] = {k: clamp(ITEMS[k], v) for k, v in sorted(p.items()) if k in ITEMS and k not in LOOK_KEYS and v is not None}
    c = q.get('crop')
    if c and len(c) == 4:
        x, y = min(max(float(c[0]), 0), .98), min(max(float(c[1]), 0), .98)
        w, h = min(max(float(c[2]), .02), 1 - x), min(max(float(c[3]), .02), 1 - y)
        if (x, y, w, h) != (0, 0, 1, 1): L['crop'] = [round(v, 5) for v in (x, y, w, h)]
    return L


def render_key(L): return json.dumps({k: v for k, v in L.items() if k != 'crop'}, sort_keys=True) if L else 'orig'


def label(L):
    if not L: return '原片'
    f = next(f for f in FILMS if f['id'] == L['film'])
    return f['name'] + (' · ' + SCANNERS[L['scanner']] if L['scan'] else ' → ' + next(p['name'] for p in PAPERS if p['id'] == L['print']))


def base_args(L): return ['--film', L['film']] + (['--scan', '--scanner', L['scanner']] if L['scan'] else ['--print', L['print']])


def patch_file(L):
    """the solbe-film --params file for this look's p values"""
    params, raw, wb = {}, {}, {}
    for k, v in L['p'].items():
        if k.startswith('raw.'): raw[k[4:]] = v
        elif k.startswith('wb.'): wb[k[3:]] = v
        else:
            d = params; *parents, leaf = k.split('.')
            for part in parents: d = d.setdefault(part, {})
            d[leaf] = v
    body = json.dumps({k: v for k, v in dict(params=params, raw=raw, wb=wb).items() if v}, sort_keys=True)
    f = CACHE / 'patches' / (hashlib.sha1(body.encode()).hexdigest()[:16] + '.json')
    if not f.exists(): f.parent.mkdir(parents=True, exist_ok=True); f.write_text(body)
    return f


def command(src, dst, L, long_edge=None, crop=True, extra=()):
    c = [str(BIN), str(src), '-o', str(dst), *extra]
    if long_edge: c += ['--long-edge', str(long_edge)]
    if not L: return c + ['--no-film', '--no-auto-exposure']      # the file as it is; for RAW, a plain decode at the shot exposure
    c += base_args(L) + ['--ev', str(L['ev']), '--film-mm', str(L['mm']), '--params', str(patch_file(L))]
    if crop and L.get('crop'): c += ['--crop', ','.join(map(str, L['crop']))]
    return c


def run(c):
    with gpu: r = subprocess.run(c, capture_output=True, text=True)
    if r.returncode: raise RuntimeError((r.stderr or r.stdout).strip() or 'solbe-film 失败')


def defaults(L):
    """what each schema path is when the look does not set it; depends on film, paper or scanner"""
    k = ' '.join(base_args(L))
    if k not in DEFAULTS:
        d = json.loads(subprocess.run([BIN, '--dump-params', *base_args(L)], capture_output=True, text=True, check=True).stdout)['params']
        def get(path):
            o = d
            for part in path.split('.'): o = o.get(part) if isinstance(o, dict) else None
            return o
        DEFAULTS[k] = {p: (i['default'] if 'default' in i else get(p)) for p, i in ITEMS.items()}
        DEFAULTS[k][SURFACE] = False
    return DEFAULTS[k]


def preview(a, L, size):
    src = Path(a['path']); st = src.stat()
    name = hashlib.sha1(f'3|{src}|{st.st_mtime_ns}|{st.st_size}|{render_key(L)}|{size}'.encode()).hexdigest()[:20] + '.jpg'
    out = CACHE / 'previews' / name[:2] / name
    with lock: one = busy.setdefault(out, threading.Lock())
    with one:
        if not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True); tmp = out.with_suffix('.tmp.jpg')
            run(command(src, tmp, L, SIZES[size], crop=False)); tmp.replace(out)
            RENDERS[0] += 1
            if RENDERS[0] % 300 == 0: threading.Thread(target=prune, daemon=True).start()
    with lock: busy.pop(out, None)
    return out


def prune(keep=8000):
    """slider drags leave a lot of one-off previews: keep the newest"""
    files = sorted((CACHE / 'previews').rglob('*.jpg'), key=lambda f: f.stat().st_mtime, reverse=True)
    for f in files[keep:]: f.unlink(missing_ok=True)


# ---- edits ----------------------------------------------------------------------------------

def ids_of(b): return [int(i) for i in (b.get('ids') or ([b['id']] if 'id' in b else []))]


def set_edit(ids, look=None, patch=None):
    """look replaces the edit (None clears it); patch is merged onto each photo's own edit, so its crop stays"""
    c = db()
    for i in ids:
        if patch is not None:
            cur = json.loads(asset(i)['edit'] or 'null') or {}
            q = {**cur, **{k: v for k, v in patch.items() if k != 'p'}, 'p': {**(cur.get('p') or {}), **(patch.get('p') or {})}}
            if 'film' in patch and patch['film'] != cur.get('film'):            # another stock: its own paper and scanner unless given
                for k in ('print', 'scanner', 'scan'):
                    if k not in patch: q.pop(k, None)
            L = look_of(q)
        else: L = look_of(look)
        c.execute('UPDATE asset SET edit=? WHERE id=?', (json.dumps(L) if L else None, i))
    c.commit()


def rate(ids, rating=None, flag=None):
    c = db()
    if rating is not None: c.executemany('UPDATE asset SET rating=? WHERE id=?', [(min(max(int(rating), 0), 5), i) for i in ids])
    if flag is not None: c.executemany('UPDATE asset SET flag=? WHERE id=?', [(min(max(int(flag), -1), 1), i) for i in ids])
    c.commit()


def export_name(a, L, fmt, out, twins):
    src = Path(a['path'])
    stem = src.stem + (src.suffix.replace('.', '-').lower() if twins[src.stem] > 1 else '')
    slug = (L['film'] + '-' + (L['scanner'] if L['scan'] else L['print'])).replace('_', '-') if L else 'original'
    f = out / f'{stem}__{slug}.{fmt}'; n = 2
    while f.exists(): f = out / f'{stem}__{slug}-{n}.{fmt}'; n += 1            # never overwrite an earlier export
    return f


def export(ids, o):
    out = Path(o['out']).expanduser(); out.mkdir(parents=True, exist_ok=True)
    job = JOB['export'] = dict(total=len(ids), done=0, failed=[], out=str(out), running=True, files=[])
    rows = [asset(i) for i in ids]; twins = {}
    for a in rows: twins[Path(a['path']).stem] = twins.get(Path(a['path']).stem, 0) + 1
    for a in rows:
        try:
            L = json.loads(a['edit'] or 'null'); f = export_name(a, L, o['format'], out, twins)
            extra = ['--quality', str(o['quality'])] + (['--out-long-edge', str(int(o['long_edge']))] if o.get('long_edge') else []) + (['--p3'] if o.get('p3') else [])
            run(command(a['path'], f, L, extra=extra)); job['files'].append(str(f))
        except Exception as e: job['failed'].append(f'{a["name"]}: {e}')
        job['done'] += 1
    job['running'] = False


# ---- AI -------------------------------------------------------------------------------------

def claude(prompt, timeout=420):
    r = subprocess.run(['claude', '-p', prompt, '--allowedTools', 'Read', '--model', 'sonnet'], capture_output=True, text=True, timeout=timeout)
    m = re.search(r'\{.*\}', r.stdout, re.S)
    if not m: raise RuntimeError('AI 没有返回可用的结果：' + (r.stdout or r.stderr)[-300:])
    return json.loads(m.group(0))


def taste():
    f = Path.home() / '.claude/skills/fineart-retouch/preference.md'
    return f'用户的偏好写在 {f}，先读它的第一、二节（颜色、明暗）再判断。' if f.exists() else ''


def parallel(fn, items):
    ts = [threading.Thread(target=fn, args=(x,)) for x in items]; [t.start() for t in ts]; [t.join() for t in ts]


def recommend(a):
    """which stocks suit this photo: a headless Claude reads the small previews"""
    looks = [look_of(dict(film=f['id'])) for f in FILMS if 'push' not in f['id']]
    parallel(lambda L: preview(a, L, 'sm'), looks + [None])
    files = '\n'.join(f'- {L["film"]}: {preview(a, L, "sm")}' for L in looks)
    r = claude(f'''这是同一张照片过不同胶片的小样。先 Read 对照图 {preview(a, None, "sm")}（没过胶片；RAW 的话是不带相机调色的平解码，本来就偏平偏灰，不要拿它当“好看”的标准），再 Read 下面每一张：
{files}
{taste()}
选出最适合这张照片的 3 个，按好到差排。判断标准：颜色还像真的（天空、水、皮肤、羽毛不变成假色），主体清楚，有味道而不是更闷。
只输出一行 JSON，不要别的字：{{"picks":[{{"film":"<上面的 id>","why":"<不超过 30 字，说这张图上看到了什么>"}}],"avoid":"<最不合适的一个 id>：<原因，不超过 20 字>"}}''')
    r['picks'] = [p for p in r.get('picks', []) if any(f['id'] == p.get('film') for f in FILMS)][:3]
    db().execute('UPDATE asset SET ai=? WHERE id=?', (json.dumps(r, ensure_ascii=False), a['id'])); db().commit()
    return r


def auto(ids):
    """recommend for each photo and apply the first pick; three at a time"""
    job = JOB['ai'] = dict(kind='auto', total=len(ids), done=0, failed=[], running=True, say='')
    sem = threading.Semaphore(3)
    def one(i):
        with sem:
            try:
                r = recommend(asset(i))
                if r['picks']: set_edit([i], patch=dict(film=r['picks'][0]['film']))
            except Exception as e: job['failed'].append(f'{i}: {e}')
            job['done'] += 1
    parallel(one, ids)
    job['say'] = f'给 {len(ids) - len(job["failed"])} 张照片各选了一种胶片' + (f'，{len(job["failed"])} 张没成：{job["failed"][0]}' if job['failed'] else '')
    job['running'] = False


def instruct(text, ids, project):
    """turn one sentence into a list of operations, check them, run them"""
    job = JOB['ai'] = dict(kind='command', total=1, done=0, failed=[], running=True, say='', select=None)
    try:
        rows = [row(asset(i)) for i in ids] if ids else state(project)['assets']
        look_at = {a['id'] for a in rows[:48]}
        shots = {}
        def shoot(a): shots[a['id']] = str(preview(asset(a['id']), a['edit'], 'sm'))
        parallel(shoot, [a for a in rows if a['id'] in look_at])
        table = '\n'.join(json.dumps(dict(id=a['id'], name=a['name'], date=a['meta'].get('date'), camera=a['meta'].get('camera'), mm=a['meta'].get('mm'),
                          iso=a['meta'].get('iso'), rating=a['rating'], flag=a['flag'], film=(a['edit'] or {}).get('film'), p=(a['edit'] or {}).get('p') or None,
                          preview=shots.get(a['id'])), ensure_ascii=False) for a in rows[:400])
        knobs = '\n'.join(f'- {i["path"]}: {i["label"]}' + (f'，{i["min"]} 到 {i["max"]}' if 'min' in i else '，true/false' if i.get('kind') == 'bool'
                          else '，可选 ' + '/'.join(str(o[0]) for o in i['options'])) for i in ITEMS.values() if i['path'] not in LOOK_KEYS)
        r = claude(f'''你在操作一个胶片修图软件。用户说：「{text}」
范围是{"用户选中的照片" if ids else "当前项目的全部照片"}，每行一张（preview 是它现在的小图，需要看内容时才 Read）：
{table}

可用胶片：{", ".join(f["id"] + ("(反转片)" if f["positive"] else "") for f in FILMS)}
相纸：{", ".join(p["id"] for p in PAPERS)}；扫描仪：{", ".join(SCANNERS)}
look 的写法：{{"film": "...", "ev": 0.3, "mm": 35, "scan": false, "print": "...", "scanner": "...", "p": {{"<参数路径>": 值}}}}，只写要改的键，其余保持原样。
p 里可用的参数路径：
{knobs}
{taste()}
把这句话变成操作，只输出一行 JSON，不要别的字：
{{"say": "<一两句话告诉用户你做了什么、为什么>", "ops": [
  {{"op": "edit", "ids": [..], "look": {{..}}}},          给这些照片改效果；还没有效果的照片必须带 film
  {{"op": "clear", "ids": [..]}},                          去掉效果
  {{"op": "rate", "ids": [..], "rating": 0-5, "flag": 1|0|-1}},   评星、留用(1)、淘汰(-1)，两个键可以只写一个
  {{"op": "select", "ids": [..]}},                        在界面上选中这些照片
  {{"op": "export", "ids": [..]}}                         按当前导出设置导出
]}}
只用上面出现过的 id。用户没要求的不要做。看不出来或做不到，就让 ops 为空并在 say 里说明。''')
        known = {a['id'] for a in rows}; done = []
        for op in r.get('ops', []):
            ids_ = [int(i) for i in op.get('ids', []) if int(i) in known]
            if not ids_: continue
            if op['op'] == 'edit':
                todo = [i for i in ids_ if asset(i)['edit'] or (op.get('look') or {}).get('film')]
                set_edit(todo, patch=op.get('look') or {}); done.append(f'改效果 {len(todo)} 张')
            elif op['op'] == 'clear': set_edit(ids_, None); done.append(f'去掉效果 {len(ids_)} 张')
            elif op['op'] == 'rate': rate(ids_, op.get('rating'), op.get('flag')); done.append(f'评级 {len(ids_)} 张')
            elif op['op'] == 'select': job['select'] = ids_; done.append(f'选中 {len(ids_)} 张')
            elif op['op'] == 'export':
                threading.Thread(target=export, args=(ids_, export_settings()), daemon=True).start(); done.append(f'导出 {len(ids_)} 张')
        job['say'] = (r.get('say') or '') + ('（' + '，'.join(done) + '）' if done else '（没有改动）')
    except Exception as e: job['failed'].append(str(e)); job['say'] = f'没做成：{e}'
    job['done'] = 1; job['running'] = False


# ---- http -----------------------------------------------------------------------------------

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, body, ctype='application/json'):
        if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'max-age=86400' if ctype == 'image/jpeg' else 'no-store')
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == '/': return self.send(200, (HERE / 'index.html').read_bytes(), 'text/html; charset=utf-8')
            if u.path == '/api/state': return self.send(200, state(int(q['project']) if q.get('project') else None))
            if u.path == '/api/ls': return self.send(200, ls(q.get('path')))
            if u.path == '/api/defaults': return self.send(200, defaults(look_of(json.loads(q['look']))))
            if u.path == '/img':
                a = asset(q['id']); look = q.get('look', 'edit')
                L = json.loads(a['edit'] or 'null') if look == 'edit' else None if look == 'orig' else look_of(json.loads(look))
                return self.send(200, preview(a, L, q.get('size') if q.get('size') in SIZES else 'sm').read_bytes(), 'image/jpeg')
            self.send(404, dict(error='没有这个地址'))
        except Exception as e: self.send(400, dict(error=str(e)))

    def do_POST(self):
        if 'application/json' not in (self.headers.get('Content-Type') or ''): return self.send(415, dict(error='需要 Content-Type: application/json'))
        try:
            b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}'); p = urlparse(self.path).path; c = db(); extra = {}
            project = b.get('project') or kv('project')
            if p == '/api/project':                 # {name} new; {id} open; {id, name} rename; {id, delete} remove (files stay)
                if b.get('delete'): c.execute('DELETE FROM asset WHERE project_id=?', (b['id'],)); c.execute('DELETE FROM project WHERE id=?', (b['id'],))
                elif b.get('id') and b.get('name'): c.execute('UPDATE project SET name=? WHERE id=?', (b['name'].strip(), b['id']))
                elif b.get('id'): kv('project', int(b['id']))
                else: kv('project', c.execute('INSERT INTO project(name, created) VALUES(?,?)', ((b.get('name') or '').strip() or time.strftime('%Y-%m-%d'), time.time())).lastrowid)
                c.commit(); project = kv('project')
            elif p == '/api/choose': extra['paths'] = choose(b.get('kind', 'folder'))
            elif p == '/api/import':                # {paths: [...]} or {choose: folder|files} for the native picker
                paths = b.get('paths') or choose(b.get('choose', 'folder'))
                if paths:
                    if not project or b.get('new'):
                        project = c.execute('INSERT INTO project(name, created) VALUES(?,?)', ((Path(paths[0]) if Path(paths[0]).is_dir() else Path(paths[0]).parent).name or '照片', time.time())).lastrowid
                        c.commit(); kv('project', project)
                    extra['imported'], extra['found'] = import_(project, paths, b.get('recursive', True))
                    if Path(paths[0]).is_dir(): kv('lastdir', str(Path(paths[0]).parent))
            elif p == '/api/remove': c.executemany('DELETE FROM asset WHERE id=?', [(i,) for i in ids_of(b)]); c.commit()
            elif p == '/api/edit': set_edit(ids_of(b), b.get('look'), b.get('patch'))
            elif p == '/api/rate': rate(ids_of(b), b.get('rating'), b.get('flag'))
            elif p == '/api/preset':
                if b.get('delete'): c.execute('DELETE FROM preset WHERE id=?', (b['id'],))
                else:
                    L = look_of(b['look']); L.pop('crop', None)
                    c.execute('INSERT INTO preset(name, look, created) VALUES(?,?,?)', ((b.get('name') or '').strip() or label(L), json.dumps(L), time.time()))
                c.commit()
            elif p == '/api/export':
                if JOB['export'] and JOB['export']['running']: raise ValueError('上一次导出还没完')
                ids = ids_of(b)
                if not ids: raise ValueError('没有选照片')
                o = {**export_settings(), **{k: b[k] for k in ('format', 'quality', 'long_edge', 'p3', 'out') if k in b}}
                if o['format'] not in ('jpg', 'tiff', 'heic', 'png'): raise ValueError('格式只能是 jpg、tiff、heic、png')
                o['quality'] = min(max(float(o['quality']), .3), 1); o['long_edge'] = max(int(o.get('long_edge') or 0), 0); kv('export', o)
                threading.Thread(target=export, args=(ids, o), daemon=True).start(); time.sleep(.05)
            elif p == '/api/ai/recommend': extra['ai'] = recommend(asset(b['id']))
            elif p in ('/api/ai/auto', '/api/ai/command'):
                if JOB['ai'] and JOB['ai']['running']: raise ValueError('AI 还在忙上一件事')
                if p.endswith('auto'): threading.Thread(target=auto, args=(ids_of(b),), daemon=True).start()
                else: threading.Thread(target=instruct, args=(b['text'], ids_of(b), project), daemon=True).start()
                time.sleep(.05)
            else: return self.send(404, dict(error='没有这个地址'))
            self.send(200, {**state(project), **extra})
        except Exception as e: self.send(400, dict(error=str(e)))


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('cmd', choices=['serve']); a.add_argument('dir', nargs='?', help='import this folder into a project named after it, and open it')
    a.add_argument('--port', type=int, default=8795); a.add_argument('--no-open', action='store_true')
    a = a.parse_args()
    FILMS[:], PAPERS[:] = catalog()
    if a.dir:
        d = Path(a.dir).expanduser().resolve(); c = db()
        r = c.execute('SELECT id FROM project WHERE name=?', (d.name,)).fetchone()
        pid = r['id'] if r else c.execute('INSERT INTO project(name, created) VALUES(?,?)', (d.name, time.time())).lastrowid
        c.commit(); kv('project', pid)
        try: import_(pid, [d])
        except ValueError as e: sys.exit(str(e))
    for port in range(a.port, a.port + 20):
        try: srv = ThreadingHTTPServer(('127.0.0.1', port), H); break
        except OSError: continue
    else: sys.exit(f'{a.port} 起的 20 个端口都被占用')
    url = f'http://127.0.0.1:{port}/'
    print(f'filmlab：{url}   （Ctrl-C 退出）', flush=True)
    if not a.no_open: webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass


if __name__ == '__main__': main()
