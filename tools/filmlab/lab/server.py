"""The HTTP side: the JSON API, the event stream, previews at /img and the page's files."""
import argparse, atexit, json, os, re, signal, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import engine
from .ai import auto, instruct, knobs, recommend
from .check import NOTE, ORDER, check
from .export import export, export_name, reveal
from .library import choose, import_, ls, state
from .looks import catalog, defaults, label, look_of, neutral, parallel, preview, reference, set_edit, version
from .match import match
from .schema import MASK_ADJUST, SCHEMA
from .store import FILMS, HOME, JOB, PAPERS, REV, SIZES, WEB, asset, bump, db, export_settings, kv, rate

TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8'}


def ids_of(b): return [int(i) for i in (b.get('ids') or ([b['id']] if 'id' in b else []))]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def cors(self):                     # other local front ends (a dev server, a desktop shell) may call the API
        o = self.headers.get('Origin') or ''
        if re.fullmatch(r'https?://(127\.0\.0\.1|localhost)(:\d+)?', o):
            self.send_header('Access-Control-Allow-Origin', o); self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type'); self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')

    def do_OPTIONS(self): self.send_response(204); self.cors(); self.send_header('Content-Length', '0'); self.end_headers()

    def events(self):
        """server-sent events: one line whenever the library or a job moves, so every client stays current without polling"""
        self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.send_header('Cache-Control', 'no-store'); self.cors(); self.end_headers()
        last = None
        try:
            while True:
                now = json.dumps(dict(rev=REV[0], job=JOB), ensure_ascii=False)
                if now != last: self.wfile.write(f'data: {now}\n\n'.encode()); self.wfile.flush(); last = now
                time.sleep(.4)
        except (BrokenPipeError, ConnectionResetError, OSError): pass

    def send(self, code, body, ctype='application/json'):
        if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body))); self.cors()
        self.send_header('Cache-Control', 'max-age=86400' if ctype == 'image/jpeg' else 'no-store')
        self.end_headers(); self.wfile.write(body)

    def static(self, path):
        """the page: index.html and the scripts and styles next to it, and nothing outside web/"""
        f = (WEB / (unquote(path).lstrip('/') or 'index.html')).resolve()
        if f.suffix not in TYPES or WEB not in f.parents or not f.is_file(): return self.send(404, dict(error='没有这个地址'))
        self.send(200, f.read_bytes(), TYPES[f.suffix])

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == '/api/events': return self.events()
            if u.path == '/api/describe': return self.send(200, describe())
            if u.path == '/api/engine': return self.send(200, engine.info())
            if u.path == '/api/state': return self.send(200, state(int(q['project']) if q.get('project') else None))
            if u.path == '/api/ls': return self.send(200, ls(q.get('path')))
            if u.path == '/api/defaults': return self.send(200, defaults(look_of(json.loads(q['look'])), asset(q['id']) if q.get('id') else None))
            if u.path == '/api/wbpick': return self.send(200, neutral(asset(q['id']), float(q['x']), float(q['y']), float(q.get('angle') or 0)))
            if u.path == '/api/check':             # id= or ids=1,2; look= as for /img but its crop counts; box=l,t,r,b of the subject in the full frame
                ids = [int(i) for i in (q.get('ids') or q['id']).split(',')]; L = look_of(json.loads(q['look'])) if q.get('look', 'edit') != 'edit' else 'edit'
                box = [float(v) for v in q['box'].split(',')] if q.get('box') else None; out = {}
                if box and (len(box) != 4 or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)): raise ValueError('box 是主体在整幅画面里的 左,上,右,下，都在 0 到 1 之间')
                parallel(lambda i: out.__setitem__(i, check(i, L, box)), ids)
                return self.send(200, dict(checks=sorted((out[i] for i in ids), key=lambda r: ORDER[r['level']]), note=NOTE))
            if u.path == '/img':
                a = asset(q['id']); look = q.get('look', 'edit')
                L = json.loads(a['edit'] or 'null') if look == 'edit' else None if look in ('orig', 'default') else look_of(json.loads(look))
                angle = round(min(max(float(q.get('angle') or 0), -15), 15), 1); size = q.get('size') if q.get('size') in SIZES else 'sm'
                # no look: the default develop ("default", and an unedited photo's "edit"), or the plain decode ("orig"); angle turns either
                f = preview(a, L, size) if L else reference(a, dict(p={'finish.angle': angle}), size, flat=look == 'orig')
                return self.send(200, f.read_bytes(), 'image/jpeg')
            self.static(u.path)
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
            elif p == '/api/version': version(b['id'], b.get('save'), b.get('use'), b.get('delete'), b.get('rename'), b.get('name'))
            elif p == '/api/preset':
                if b.get('delete'): c.execute('DELETE FROM preset WHERE id=?', (b['id'],))
                else:
                    L = look_of(b['look']); L.pop('crop', None)
                    if L.get('masks'): L['masks'] = [m for m in L['masks'] if m['kind'] != 'object']          # a matte belongs to its photo
                    c.execute('INSERT INTO preset(name, look, created) VALUES(?,?,?)', ((b.get('name') or '').strip() or label(L), json.dumps(L), time.time()))
                c.commit()
            elif p == '/api/export':
                if JOB['export'] and JOB['export']['running']: raise ValueError('上一次导出还没完')
                ids = ids_of(b)
                if not ids: raise ValueError('没有选照片')
                o = {**export_settings(), **{k: b[k] for k in ('format', 'quality', 'long_edge', 'p3', 'border', 'out', 'sharpen', 'name') if k in b}}
                if o['format'] not in ('jpg', 'tiff', 'heic', 'png'): raise ValueError('格式只能是 jpg、tiff、heic、png')
                if o.get('sharpen') not in ('', None, 'low', 'standard', 'high'): raise ValueError('输出锐化只能是 low、standard、high，或者不加')
                o['sharpen'] = o.get('sharpen') or ''; o['name'] = str(o.get('name') or '').strip() or '{name}__{style}'
                export_name(asset(ids[0]), None, o['format'], Path(o['out']).expanduser(), {Path(asset(ids[0])['path']).stem.lower(): {''}}, o['name'])          # a bad template is refused here, not photo by photo
                o['quality'] = min(max(float(o['quality']), .3), 1); o['long_edge'] = max(int(o.get('long_edge') or 0), 0); o['border'] = min(max(float(o.get('border') or 0), 0), 20); kv('export', o)
                threading.Thread(target=export, args=(ids, o), daemon=True).start(); time.sleep(.05)
            elif p == '/api/reveal': reveal(b['path'])
            elif p == '/api/ai/clear': kv(f'chat:{project}', [])
            elif p == '/api/ai/recommend': extra['ai'] = recommend(asset(b['id']))
            elif p in ('/api/ai/auto', '/api/ai/command', '/api/match'):
                if JOB['ai'] and JOB['ai']['running']: raise ValueError('AI 还在忙上一件事')
                if p == '/api/match':
                    if not ids_of(b): raise ValueError('没有选照片')
                    threading.Thread(target=match, args=(ids_of(b), b['ref']), daemon=True).start()
                elif p.endswith('auto'): threading.Thread(target=auto, args=(ids_of(b),), daemon=True).start()
                else: threading.Thread(target=instruct, args=(b['text'], ids_of(b), project), daemon=True).start()
                time.sleep(.05)
            else: return self.send(404, dict(error='没有这个地址'))
            bump(); self.send(200, {**state(project), **extra})
        except Exception as e: self.send(400, dict(error=str(e)))


def describe():
    """the API in a form a program or an AI can read"""
    E = lambda m, path, body, does: dict(method=m, path=path, body=body, does=does)
    return dict(name='filmlab', api=2, note='POST needs Content-Type: application/json and returns the new state. Edits are "looks"; previews are never cropped. '
                'A look with "v": 2 is developed by LightCraft, with or without a film ("film": null); p holds the schema paths, where the develop tools are '
                'LightCraft\'s own settings keys and units. A look without "v" is from before LightCraft: a film through solbe-film alone, and it renders as it always did.',
        look=dict(v=2, film='kodak_gold_200', scan=False, print='kodak_portra_endura', ev=0.3, mm=35,
                  p={'wb.temp': 300, 'light.shadows': 20, 'mixer.green.sat': -20, 'curve.master': [[0, 0], [.25, .2], [.5, .5], [.75, .8], [1, 1]], 'finish.angle': -1.2},
                  masks=[dict(kind='radial', center=[.5, .5], rx=.4, ry=.3, angle=0, feather=60, invert=True, adjust=dict(exposure=-.3)),
                         dict(kind='linear', start=[.5, 0], end=[.5, .4], adjust=dict(exposure=-.5)),
                         dict(kind='luminance', lo=.7, hi=1, feather=10, adjust=dict(highlights=-40)),
                         dict(kind='object', matte='/path/to/matte.pgm', feather=0, choke=0, adjust=dict(exposure=.4, shadows=20))],
                  crop=[0.1, 0.1, 0.8, 0.8]),
        mask_adjust={k: list(v) for k, v in MASK_ADJUST.items()}, ai_knobs=knobs(),
        endpoints=[
            E('GET', '/api/state?project=', None, 'projects, assets, presets, built-in presets, films, papers, scanners, slider schema, jobs, export settings, rev'),
            E('GET', '/api/events', None, 'server-sent events: {rev, job} whenever something changes'),
            E('GET', '/img?id=&size=sm|lg|full&look=edit|default|orig|<JSON look>&angle=', None, 'JPEG preview, rendered on first request; default = the default develop without a film (also what edit gives for an unedited photo), orig = the plain decode'),
            E('GET', '/api/check?id=|ids=1,2&look=edit|<JSON look>&box=l,t,r,b', None, 'the result measured against the default develop of the photo (no film, no adjustments), inside the crop: {checks: [{id, name, level: ok|warn|bad|err, rules: [{id, name, level: ok|warn|bad|na, text}], m}], note}, worst first; box is the subject in full-frame fractions, without it the subject rules are na'),
            E('GET', '/api/defaults?look=<JSON>&id=', None, 'default of every schema path for that film and paper or scanner; with id, that photo\'s noise reduction by ISO'),
            E('GET', '/api/wbpick?id=&x=&y=&angle=', None, 'the white-balance shift {wb.temp, wb.tint} that makes the spot at x, y neutral (RAW only); x, y are fractions of the uncropped picture as shown, angle the edit\'s finish.angle'),
            E('GET', '/api/engine', None, 'the two engines: solbe-film and LightCraft, their paths, whether they are there, how to build what is missing'),
            E('GET', '/api/ls?path=', None, 'subfolders and photos of a folder, for a folder browser'),
            E('POST', '/api/project', '{name} | {id} | {id,name} | {id,delete:true}', 'new, open, rename, remove a project'),
            E('POST', '/api/import', '{paths:[...], recursive:true, new:false, project?}', 'add folders or files'),
            E('POST', '/api/remove', '{ids}', 'take photos out of the project; files stay'),
            E('POST', '/api/edit', '{ids, look|null} | {ids, patch}', 'replace or clear the edit, or merge keys onto each photo\'s own edit'),
            E('POST', '/api/version', '{id, save:"name"} | {id, use:n} | {id, delete:n} | {id, rename:n, name}', 'versions of one photo (asset.versions = [{name, look}]): keep a copy of the edit under a name (the same name replaces), make version n the edit, delete or rename one. The edit is always what is shown, checked and exported; a version never changes by itself'),
            E('POST', '/api/rate', '{ids, rating:0-5, flag:1|0|-1}', 'stars and keep/reject'),
            E('POST', '/api/preset', '{name, look} | {id, delete:true}', 'save or delete a preset'),
            E('POST', '/api/match', '{ids, ref:"/path/to/picture"}', 'fit stock and settings to a reference picture; poll job.ai'),
            E('POST', '/api/export', '{ids, format:jpg|tiff|heic|png, quality, long_edge, p3, border, out, sharpen:""|low|standard|high, name:"{name}__{style}"}', 'export in the background; watch job.export (its files lists what was written). sharpen: output sharpening for the screen at the final size (looks developed by LightCraft). name: the file name from {name} {style} {date} {seq}; an existing file is never overwritten'),
            E('POST', '/api/reveal', '{path}', 'show a file of the last export in Finder'),
            E('POST', '/api/ai/command', '{text, ids}', 'one turn of the conversation: a sentence becomes operations; watch job.ai, read state.chat'),
            E('POST', '/api/ai/auto', '{ids}', 'pick a stock for each photo; watch job.ai'),
            E('POST', '/api/ai/clear', '{}', 'forget the conversation of the current project (state.chat)'),
            E('POST', '/api/ai/recommend', '{id}', 'three stocks for one photo with reasons'),
        ], schema=[dict(group=g, items=i) for g, i in SCHEMA])


def follow(parent):
    """a private daemon must not outlive the selftest that started it, even one that was killed with SIGKILL"""
    while os.getppid() == parent: time.sleep(1)           # an orphan gets a new parent
    os.kill(os.getpid(), signal.SIGTERM)                  # the ordinary way out, so daemon.json is removed


def main(doc=None):
    a = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--port', type=int, default=8795)
    a.add_argument('--with-parent', type=int, metavar='PID', help='exit when this process is no longer the daemon\'s parent; the selftest passes its own pid')
    a = a.parse_args()
    FILMS[:], PAPERS[:] = catalog()
    if engine.problem(): print(engine.problem(), flush=True)          # the daemon still runs: version 1 film edits need only solbe-film
    atexit.register(engine.ENGINE.stop)
    for port in range(a.port, a.port + 20):
        try: srv = ThreadingHTTPServer(('127.0.0.1', port), H); break
        except OSError: continue
    else: sys.exit(f'{a.port} 起的 20 个端口都被占用')
    url = f'http://127.0.0.1:{port}/'; info = HOME / 'daemon.json'
    HOME.mkdir(parents=True, exist_ok=True); info.write_text(json.dumps(dict(pid=os.getpid(), port=port, url=url, started=time.time())))
    atexit.register(lambda: info.unlink(missing_ok=True) if info.exists() and json.loads(info.read_text()).get('pid') == os.getpid() else None)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))          # so `filmlab daemon stop` leaves no stale daemon.json
    if a.with_parent: threading.Thread(target=follow, args=(a.with_parent,), daemon=True).start()
    print(f'filmlabd：{url}   （Ctrl-C 退出）', flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
