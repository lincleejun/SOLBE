#!/usr/bin/env python3
"""filmlab: open a folder of photos, try film looks on them in the browser, export the ones you pick.

    python3 tools/filmlab/filmlab.py serve [folder] [--port 8795] [--out DIR] [--no-open]

Everything the page does is a JSON call an agent can make too (see README.md). Originals are
never written to: previews go to ~/.cache/filmlab, exports to --out (default ~/Pictures/filmlab/<folder>).
Rendering is done by solbe-film (ios/Packages/SpektrafilmCore), one process per image.
"""
import argparse, hashlib, json, os, re, subprocess, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
BIN = Path(os.environ.get('SOLBE_FILM', HERE.parents[1] / 'ios/Packages/SpektrafilmCore/.build/release/solbe-film'))
CACHE = Path.home() / '.cache/filmlab'
EXTS = {'.arw', '.dng', '.raf', '.cr3', '.cr2', '.nef', '.orf', '.rw2', '.jpg', '.jpeg', '.heic', '.heif', '.hif', '.png', '.tif', '.tiff'}
SIZES = {'sm': 440, 'lg': 1800}
SCANNERS = {'hs1800': 'Noritsu HS-1800', 'sp3000': 'Fujifilm SP-3000', 'flextight_x5': 'Flextight X5', 'drum': '滚筒扫描'}
CINE_PAPER, STILL_PAPER = 'kodak_2383', 'kodak_portra_endura'
NOTES = {  # one line each; my own summary of how these stocks are usually described, not measured here
    'kodak_portra_400': '柔和、肤色友好，万用', 'kodak_portra_160': '细腻低反差，人像', 'kodak_portra_800': '弱光，暖一点',
    'kodak_portra_800_push1': 'Portra 800 增感一档', 'kodak_portra_800_push2': 'Portra 800 增感两档',
    'kodak_ektar_100': '浓郁、颗粒极细，风光', 'kodak_gold_200': '暖调，日常怀旧', 'kodak_ultramax_400': '高饱和，消费卷',
    'fujifilm_pro_400h': '清淡，偏青绿', 'fujifilm_c200': '清爽的消费卷', 'fujifilm_xtra_400': '偏绿的消费卷',
    'kodak_vision3_50d': '电影卷，日光，最细腻', 'kodak_vision3_250d': '电影卷，日光', 'kodak_vision3_200t': '电影卷，灯光型，偏冷',
    'kodak_vision3_500t': '电影卷，夜景', 'kodak_verita_200d': '电影卷，日光',
    'fujifilm_velvia_100': '反转片，浓艳，风光', 'fujifilm_provia_100f': '反转片，中性', 'kodak_ektachrome_100': '反转片，清冷干净',
    'kodak_kodachrome_64': '反转片，经典暖红',
}

lock = threading.Lock()
gpu = threading.Semaphore(4)            # solbe-film processes at once
busy = {}                               # cache file -> Lock, so one image is rendered once
S = dict(dir=None, photos=[], picks={}, out=None, job=None, ai={})


def catalog():
    """films and papers from `solbe-film --list`"""
    if not BIN.exists():
        sys.exit(f'找不到 {BIN}\n先编译：cd {HERE.parents[1]}/ios/Packages/SpektrafilmCore && '
                 'DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer swift build -c release')
    films, papers, cur = [], [], None
    for line in subprocess.run([BIN, '--list'], capture_output=True, text=True, check=True).stdout.splitlines():
        if line.endswith(':'): cur = films if line.startswith('films') else papers; continue
        p = line.strip().split('\t')
        if cur is films:
            cine = 'vision3' in p[0] or 'verita' in p[0]
            cur.append(dict(id=p[0], name=p[1], positive=p[2] == 'positive', cine=cine, note=NOTES.get(p[0], ''),
                            group='反转片' if p[2] == 'positive' else '电影卷' if cine else '负片',
                            paper=None if p[2] == 'positive' else CINE_PAPER if cine else STILL_PAPER))
        else: cur.append(dict(id=p[0], name=p[1]))
    return films, papers


FILMS, PAPERS = [], []


def open_dir(d):
    d = Path(d).expanduser().resolve()
    if not d.is_dir(): raise ValueError(f'不是目录：{d}')
    photos = sorted((p for p in d.iterdir() if p.suffix.lower() in EXTS and not p.name.startswith('.')), key=lambda p: p.name.lower())
    if not photos: raise ValueError(f'{d} 里没有照片（支持 {" ".join(sorted(EXTS))}）')
    with lock:
        S.update(dir=d, photos=photos, ai={}, out=S.get('out_arg') or Path.home() / 'Pictures/filmlab' / d.name)
        f = store() / 'picks.json'
        S['picks'] = json.loads(f.read_text()) if f.exists() else {}


def store(): d = CACHE / hashlib.sha1(str(S['dir']).encode()).hexdigest()[:12]; d.mkdir(parents=True, exist_ok=True); return d


def look_of(q):
    """normalise a look from query/JSON: unknown values fall back, so a cache key is always canonical"""
    g = lambda k, d=None: (q.get(k) if not isinstance(q.get(k), list) else q[k][0]) if q.get(k) not in (None, [], '') else d
    if g('film') == 'orig': return dict(film='orig')
    film = next((f for f in FILMS if f['id'] == g('film')), FILMS[0])
    scan = film['positive'] or str(g('scan', '0')) in ('1', 'true', 'True')
    num = lambda k, d, lo, hi: min(max(float(g(k, d)), lo), hi)
    on = lambda k, d: str(g(k, d)) in ('1', 'true', 'True')
    L = dict(film=film['id'], grain=on('grain', 1), surface=on('surface', 0), ev=round(num('ev', 0, -3, 3), 2), mm=int(num('mm', 35, 16, 250)))
    if scan: L['scanner'] = g('scanner') if g('scanner') in SCANNERS else 'drum'
    else: L['print'] = g('print') if any(p['id'] == g('print') for p in PAPERS) else film['paper']
    return L


def key(L): return 'orig' if L['film'] == 'orig' else '&'.join(f'{k}={int(v) if isinstance(v, bool) else v}' for k, v in sorted(L.items()))


def label(L):
    if L['film'] == 'orig': return '原片'
    f = next(f for f in FILMS if f['id'] == L['film'])
    return f['name'] + (' · ' + SCANNERS[L['scanner']] if 'scanner' in L else ' → ' + next(p['name'] for p in PAPERS if p['id'] == L['print']))


def command(src, dst, L, long_edge=None):
    c = [str(BIN), str(src), '-o', str(dst)]
    if long_edge: c += ['--long-edge', str(long_edge)]
    if L['film'] == 'orig': return c + ['--no-film', '--no-auto-exposure']   # the file as it is; for RAW, a plain decode at the shot exposure
    c += ['--film', L['film'], '--ev', str(L['ev']), '--film-mm', str(L['mm'])]
    c += ['--scan', '--scanner', L['scanner']] if 'scanner' in L else ['--print', L['print']]
    if not L['grain']: c.append('--no-grain')
    if not L['surface']: c.append('--no-adaptation-surface')
    return c


def run(c):
    with gpu: r = subprocess.run(c, capture_output=True, text=True)
    if r.returncode: raise RuntimeError((r.stderr or r.stdout).strip() or 'solbe-film 失败')


def preview(i, L, size):
    src = S['photos'][i]; st = src.stat()
    name = hashlib.sha1(f'2|{src}|{st.st_mtime_ns}|{st.st_size}|{key(L)}|{size}'.encode()).hexdigest()[:20] + '.jpg'
    out = store() / name
    with lock: one = busy.setdefault(out, threading.Lock())
    with one:
        if not out.exists():
            tmp = out.with_suffix('.tmp.jpg'); run(command(src, tmp, L, SIZES[size])); tmp.replace(out)
    return out


def state():
    return dict(dir=str(S['dir']), rev=store().name, out=str(S['out']), photos=[p.name for p in S['photos']], picks=S['picks'],
                films=FILMS, papers=PAPERS, scanners=SCANNERS, job=S['job'], ai=S['ai'])


def save_picks(): (store() / 'picks.json').write_text(json.dumps(S['picks'], ensure_ascii=False, indent=1))


def export(names, fmt):
    out = Path(S['out']); out.mkdir(parents=True, exist_ok=True)
    job = S['job'] = dict(total=len(names), done=0, failed=[], out=str(out), running=True)
    for n in names:
        try:
            src = next(p for p in S['photos'] if p.name == n); L = look_of(S['picks'][n])
            slug = (L['film'] + '-' + (L.get('scanner') or L['print'])).replace('_', '-')
            twin = sum(p.stem == src.stem for p in S['photos']) > 1          # RAW+JPG pairs share a stem
            run(command(src, out / f'{src.stem}{src.suffix.replace(".", "-").lower() if twin else ""}__{slug}.{fmt}', L))
        except Exception as e: job['failed'].append(f'{n}: {e}')
        job['done'] += 1
    job['running'] = False


def advise(i):
    """ask a headless Claude which looks suit this photo; it reads the small previews"""
    src = S['photos'][i]
    looks = [look_of(dict(film=f['id'])) for f in FILMS if 'push' not in f['id']]
    threads = [threading.Thread(target=preview, args=(i, L, 'sm')) for L in looks + [dict(film='orig')]]
    [t.start() for t in threads]; [t.join() for t in threads]
    files = '\n'.join(f'- {L["film"]}: {preview(i, L, "sm")}' for L in looks)
    pref = Path.home() / '.claude/skills/fineart-retouch/preference.md'
    prompt = f'''这是同一张照片过不同胶片的小样。先 Read 对照图 {preview(i, dict(film="orig"), "sm")}（没过胶片；RAW 的话是不带相机调色的平解码，本来就偏平偏灰，不要拿它当“好看”的标准），再 Read 下面每一张：
{files}
{f"用户的偏好写在 {pref}，先读它的第一、二节（颜色、明暗）再判断。" if pref.exists() else ""}
选出最适合这张照片的 3 个，按好到差排。判断标准：颜色还像真的（天空、水、皮肤、羽毛不变成假色），主体清楚，比原片更有味道而不是更闷。
只输出一行 JSON，不要别的字：{{"picks":[{{"film":"<上面的 id>","why":"<不超过 30 字，说这张图上看到了什么>"}}],"avoid":"<最不合适的一个 id>：<原因，不超过 20 字>"}}'''
    r = subprocess.run(['claude', '-p', prompt, '--allowedTools', 'Read', '--model', 'sonnet'], capture_output=True, text=True, timeout=300)
    m = re.search(r'\{.*\}', r.stdout, re.S)
    if not m: raise RuntimeError('AI 没有返回可用的结果：' + (r.stdout or r.stderr)[-300:])
    return json.loads(m.group(0))


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, body, ctype='application/json'):
        if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store' if ctype.startswith('application/json') or ctype.startswith('text/html') else 'max-age=86400')
        self.end_headers(); self.wfile.write(body)

    def photo(self, v):
        v = v[0] if isinstance(v, list) else v
        i = int(v) if str(v).isdigit() else next((k for k, p in enumerate(S['photos']) if p.name == v), -1)
        if not 0 <= i < len(S['photos']): raise ValueError(f'没有这张照片：{v}')
        return i

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        try:
            if u.path == '/': return self.send(200, (HERE / 'index.html').read_bytes(), 'text/html; charset=utf-8')
            if u.path == '/api/state': return self.send(200, state())
            if u.path == '/img':
                size = q.get('size', ['sm'])[0]
                return self.send(200, preview(self.photo(q['photo']), look_of(q), size if size in SIZES else 'sm').read_bytes(), 'image/jpeg')
            self.send(404, dict(error='没有这个地址'))
        except Exception as e: self.send(400, dict(error=str(e)))

    def do_POST(self):
        if 'application/json' not in (self.headers.get('Content-Type') or ''): return self.send(415, dict(error='需要 Content-Type: application/json'))
        try:
            b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}'); p = urlparse(self.path).path
            if p == '/api/open': open_dir(b['dir'])
            elif p == '/api/pick':           # {photo, look} sets; {photo} clears; {all: true, look} applies to every photo
                names = [x.name for x in S['photos']] if b.get('all') else [S['photos'][self.photo(b['photo'])].name]
                for n in names:
                    if b.get('look'): S['picks'][n] = look_of(b['look'])
                    else: S['picks'].pop(n, None)
                save_picks()
            elif p == '/api/export':
                if S['job'] and S['job']['running']: raise ValueError('上一次导出还没完')
                names = [n for n in (b.get('photos') or S['picks']) if n in S['picks']]
                if not names: raise ValueError('还没有选定任何照片')
                if b.get('out'): S['out'] = Path(b['out']).expanduser()
                threading.Thread(target=export, args=(names, b.get('format') if b.get('format') in ('jpg', 'tiff', 'heic') else 'jpg'), daemon=True).start()
                time.sleep(.05)
            elif p == '/api/ai':
                i = self.photo(b['photo']); S['ai'][S['photos'][i].name] = advise(i)
            else: return self.send(404, dict(error='没有这个地址'))
            self.send(200, state())
        except Exception as e: self.send(400, dict(error=str(e)))


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('cmd', choices=['serve']); a.add_argument('dir', nargs='?', default='.')
    a.add_argument('--port', type=int, default=8795); a.add_argument('--out'); a.add_argument('--no-open', action='store_true')
    a = a.parse_args()
    FILMS[:], PAPERS[:] = catalog()
    if a.out: S['out_arg'] = Path(a.out).expanduser()
    try: open_dir(a.dir)
    except ValueError as e: sys.exit(str(e))
    for port in range(a.port, a.port + 20):
        try: srv = ThreadingHTTPServer(('127.0.0.1', port), H); break
        except OSError: continue
    else: sys.exit(f'{a.port} 起的 20 个端口都被占用')
    url = f'http://127.0.0.1:{port}/'
    print(f'filmlab：{len(S["photos"])} 张照片，{S["dir"]}\n打开 {url}   （Ctrl-C 退出）', flush=True)
    if not a.no_open: webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass


if __name__ == '__main__': main()
