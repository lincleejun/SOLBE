"""Where things are, what the parts share while the daemon runs, and the database (projects, assets, presets, kv)."""
import hashlib, json, os, sqlite3, threading, time
from pathlib import Path

from .schema import ANGLE

HERE = Path(__file__).resolve().parents[1]           # tools/filmlab
WEB = HERE / 'web'
BIN = Path(os.environ.get('SOLBE_FILM', HERE.parents[1] / 'ios/Packages/SpektrafilmCore/.build/release/solbe-film'))
HOME = Path(os.environ.get('FILMLAB_HOME', Path.home() / 'Library/Application Support/filmlab'))
CACHE = Path(os.environ.get('FILMLAB_CACHE', Path.home() / '.cache/filmlab'))
LUTS = Path(os.environ.get('FILMLAB_LUTS', HOME / 'luts'))      # Fujifilm's F-Log2 Film Simulation LUTs (FLog2_to_*.cube); theirs, so not in the repository
RAW = {'.arw', '.dng', '.raf', '.cr3', '.cr2', '.nef', '.orf', '.rw2'}
EXTS = RAW | {'.jpg', '.jpeg', '.heic', '.heif', '.hif', '.png', '.tif', '.tiff'}
SIZES = {'sm': 440, 'lg': 1800, 'full': None}

lock = threading.RLock()
gpu = threading.Semaphore(4)            # solbe-film processes at once
busy = {}                               # cache file -> Lock, so one image is rendered once
JOB = dict(export=None, ai=None, auto=None, denoise=None)      # background work the page follows
FILMS, PAPERS, DEFAULTS, RENDERS = [], [], {}, [0, 0]          # RENDERS: previews made, stage 1 pictures made
# REV counts changes; clients reload when it rises (/api/events). It starts at the clock, in milliseconds, and not at 0: a page that was open before
# the daemon restarted holds the old daemon's number, and would take every event of a counter that began again for old news
REV = [int(time.time() * 1000)]


def bump(): REV[0] += 1          # something changed: clients on /api/events reload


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
            CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
            -- lab/cull.py: what the culling job knows about a photo
            CREATE TABLE IF NOT EXISTS cull(asset_id INTEGER PRIMARY KEY, src TEXT, data TEXT, sig BLOB);''')
        # dxo: a library from before the denoise job. versions: looks kept for a photo, [{name, look}]: snapshots beside the edit, which stays the one that is shown, checked and exported
        # crops: named crops for delivery (lab/reframe.py), {name: [x, y, w, h]}: geometry kept beside the edit, so they follow whatever the edit becomes
        for col in ('dxo', 'versions', 'note', 'crops'):          # note: the title and note typed for a photo, {title, note} (lab/page.py)
            if not any(r['name'] == col for r in c.execute('PRAGMA table_info(asset)')):
                try: c.execute(f'ALTER TABLE asset ADD COLUMN {col} TEXT'); c.commit()
                except sqlite3.OperationalError: pass                                             # another thread got there first
    return c


def kv(k, v=None):
    if v is None:
        r = db().execute('SELECT v FROM kv WHERE k=?', (k,)).fetchone(); return json.loads(r['v']) if r else None
    db().execute('INSERT OR REPLACE INTO kv VALUES(?,?)', (k, json.dumps(v))); db().commit()


def chat(project, role=None, text=None):
    """the conversation with the AI, per project; kept here so every client shows the same thread"""
    h = kv(f'chat:{project}') or []
    if role: h.append(dict(role=role, text=text, at=time.time())); h = h[-60:]; kv(f'chat:{project}', h)
    return h


def asset(i):
    r = db().execute('SELECT * FROM asset WHERE id=?', (int(i),)).fetchone()
    if not r: raise ValueError(f'没有这张照片：{i}')
    # what every render reads: with a denoised DNG in use (lab/dxo.py) its path and EXIF stand in for the original's, which stays in orig
    a = dict(r, orig=r['path']); d = json.loads(r['dxo'] or 'null')
    if d and d['on'] and Path(d['path']).is_file(): a.update(path=d['path'], meta=json.dumps(d['meta']))
    return a


def crops_moved(crops, edit, fn):
    """the named crops (JSON text) in another frame; fn moves an edit's crop there (dxo.remap, library.retrimmed). They are fractions of the picture straightened like the edit."""
    p = {k: v for k, v in ((json.loads(edit or 'null') or {}).get('p') or {}).items() if k == ANGLE}
    full = [0, 0, 1, 1]            # the whole frame stays the whole frame, as an edit without a crop does
    out = {n: c if c == full else (json.loads(fn(json.dumps(dict(p=p, crop=c))) or 'null') or {}).get('crop') or full for n, c in json.loads(crops or '{}').items()}
    return json.dumps(out, ensure_ascii=False) if out else None


def row(r): return dict(id=r['id'], name=r['name'], path=dict(r).get('orig') or r['path'], meta=json.loads(r['meta'] or '{}'), rating=r['rating'], flag=r['flag'],
                        edit=json.loads(r['edit']) if r['edit'] else None, versions=json.loads(r['versions'] or '[]'), crops=json.loads(r['crops'] or '{}'), ai=json.loads(r['ai']) if r['ai'] else None,
                        raw=Path(dict(r).get('orig') or r['path']).suffix.lower() in RAW, **json.loads(dict(r).get('note') or '{}'),
                        # goes into image URLs: row ids are reused after a removal, and browsers cache images by URL
                        key=hashlib.sha1(f"{dict(r).get('orig') or r['path']}|{r['added']}".encode()).hexdigest()[:10])


def export_settings(): return {**dict(format='jpg', quality=0.94, long_edge=0, p3=False, border=0, sharpen='', name='{name}__{style}', out=str(Path.home() / 'Pictures/filmlab')), **(kv('export') or {})}


def rate(ids, rating=None, flag=None):
    c = db()
    if rating is not None: c.executemany('UPDATE asset SET rating=? WHERE id=?', [(min(max(int(rating), 0), 5), i) for i in ids])
    if flag is not None: c.executemany('UPDATE asset SET flag=? WHERE id=?', [(min(max(int(flag), -1), 1), i) for i in ids])
    c.commit()
