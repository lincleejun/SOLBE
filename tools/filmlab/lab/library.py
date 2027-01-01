"""The library as clients see it: the folder browser, import, and the state every POST answers with."""
import json, subprocess, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import cull
from . import dxo, engine, entry
from .looks import look_of, trim_of
from .schema import BUILTINS, MASKS, SCANNERS, SCHEMA
from .store import EXTS, FILMS, JOB, PAPERS, REV, chat, crops_moved, db, export_settings, kv, row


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
    def one(part):
        r = subprocess.run(['exiftool', '-n', '-j', '-Model', '-LensModel', '-ISO', '-ExposureTime', '-FNumber', '-FocalLength', '-DateTimeOriginal',
                            '-ImageWidth', '-ImageHeight', '-Orientation', '-Software', *map(str, part)], capture_output=True, text=True)
        return json.loads(r.stdout or '[]')
    with ThreadPoolExecutor(8) as ex:               # one exiftool reads about 70 files a second; a day's shoot is thousands
        for d in (d for part in ex.map(one, [files[k:k + 100] for k in range(0, len(files), 100)]) for d in part):
            w, h = d.get('ImageWidth'), d.get('ImageHeight')
            if d.get('Orientation') in (5, 6, 7, 8): w, h = h, w
            meta[d['SourceFile']] = {k: v for k, v in dict(camera=d.get('Model'), lens=d.get('LensModel'), iso=d.get('ISO'), shutter=d.get('ExposureTime'),
                                     f=d.get('FNumber'), mm=d.get('FocalLength'), date=d.get('DateTimeOriginal'), w=w, h=h, software=d.get('Software')).items() if v is not None}
    return meta


def import_(project, paths, recursive=True):
    files = scan(paths, recursive)
    if not files: raise ValueError('没有找到支持的照片（' + ' '.join(sorted(e[1:] for e in EXTS)) + '）')
    try: meta = exif(files)
    except (FileNotFoundError, json.JSONDecodeError): meta = {}       # no exiftool: still import, just without EXIF
    c = db(); before = c.total_changes
    c.executemany('INSERT OR IGNORE INTO asset(project_id, path, name, meta, added) VALUES(?,?,?,?,?)',
                  [(project, str(f), f.name, json.dumps(meta.get(str(f), {})), time.time()) for f in files])
    added = c.total_changes - before
    for f in files:             # a photo that was already here: take what the file says about itself now (Software came later)
        r = c.execute('SELECT id, meta, edit, versions, crops FROM asset WHERE project_id=? AND path=?', (project, str(f))).fetchone()
        new, old = meta.get(str(f)), json.loads(r['meta'] or '{}')
        if not new or new == old: continue
        t0, t1 = trim_of(f, old), trim_of(f, new); vs = [dict(v, look=json.loads(retrimmed(json.dumps(v['look']), new, t0, t1))) for v in json.loads(r['versions'] or '[]')]
        c.execute('UPDATE asset SET meta=?, edit=?, versions=?, crops=? WHERE id=?', (json.dumps(new), retrimmed(r['edit'], new, t0, t1), json.dumps(vs, ensure_ascii=False) if vs else None,
                                                                                 crops_moved(r['crops'], r['edit'], lambda e: retrimmed(e, new, t0, t1)), r['id']))
    c.commit(); return added, len(files)


def retrimmed(edit, meta, t0, t1):
    """the edit with its crop moved so it frames the same picture area when the trim of the frame changes from t0 to t1 pixels
    (crops are fractions of the trimmed frame, which is what previews and exports show)"""
    L = json.loads(edit or 'null'); W, H = meta.get('w'), meta.get('h')
    if t0 == t1 or not L or not L.get('crop') or not W or not H: return edit
    x, y, w, h = L['crop']
    k = lambda v, size, n: ((t0 + v * (size - 2 * t0) - t1) if n else v * (size - 2 * t0)) / (size - 2 * t1)
    L['crop'] = [round(min(max(v, 0), 1), 5) for v in (k(x, W, 1), k(y, H, 1), k(w, W, 0), k(h, H, 0))]
    return json.dumps(L)


def state(project=None):
    c = db(); project = project or kv('project')
    projects = [dict(id=p['id'], name=p['name'], count=p['n']) for p in c.execute(
        'SELECT p.id, p.name, COUNT(a.id) n FROM project p LEFT JOIN asset a ON a.project_id=p.id GROUP BY p.id ORDER BY p.created DESC')]
    if projects and not any(p['id'] == project for p in projects): project = projects[0]['id']
    assets = [dxo.seen(row(r), r) for r in c.execute('SELECT * FROM asset WHERE project_id=? ORDER BY name COLLATE NOCASE', (project,))] if projects else []
    bursts, per = cull.view(project) if projects else ([], {})
    for a in assets: a['cull'] = per.get(a['id'])
    presets = [dict(id=r['id'], name=r['name'], look=json.loads(r['look'])) for r in c.execute('SELECT * FROM preset ORDER BY created')]
    return dict(projects=projects, project=project if projects else None, assets=assets, presets=presets, films=FILMS, papers=PAPERS, scanners=SCANNERS,
                schema=[dict(group=g, items=i) for g, i in SCHEMA], masks=MASKS, job=JOB, export=export_settings(), rev=REV[0],
                chat=chat(project) if projects else [], lightcraft=engine.problem(), auto=kv(f'auto:{project}') or {}, bursts=bursts, cull_gap=float(kv('cull_gap') or cull.GAP),
                builtins=[dict(name=n, look=look_of(q)) for n, q in BUILTINS], entry=entry.rules())
