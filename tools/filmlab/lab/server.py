"""The HTTP side: the JSON API, the event stream, previews at /img and the page's files."""
import argparse, atexit, json, os, re, signal, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import auto as oneclick, bw, cull, dxo, engine, entry, masks, page, reframe, series, spots
from .ai import auto, instruct, knobs, recommend
from .check import NOTE, ORDER, check
from .export import export, export_name, reveal
from .library import choose, import_, ls, state
from .looks import DECODER, catalog, defaults, label, look_of, neutral, parallel, preview, reference, set_edit, trim_of, version
from .match import match
from .schema import MASK_ADJUST, MASKS, SCHEMA
from .store import FILMS, HOME, JOB, PAPERS, REV, SIZES, WEB, asset, bump, db, export_settings, kv, rate, row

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

    def send(self, code, body, ctype='application/json', keep=True):
        if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body))); self.cors()
        self.send_header('Cache-Control', 'max-age=86400' if ctype == 'image/jpeg' and keep else 'no-store')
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
            if u.path == '/api/job': return self.send(200, JOB)
            if u.path == '/api/ls': return self.send(200, ls(q.get('path')))
            if u.path == '/api/defaults': return self.send(200, defaults(look_of(json.loads(q['look'])), asset(q['id']) if q.get('id') else None))
            if u.path == '/api/wbpick': return self.send(200, neutral(asset(q['id']), float(q['x']), float(q['y']), float(q.get('angle') or 0)))
            if u.path == '/api/check':             # id= or ids=1,2; look= as for /img but its crop counts; box=l,t,r,b of the subject in the full frame
                ids = [int(i) for i in (q.get('ids') or q['id']).split(',')]; L = look_of(json.loads(q['look'])) if q.get('look', 'edit') != 'edit' else 'edit'
                box = [float(v) for v in q['box'].split(',')] if q.get('box') else None; out = {}
                if box and (len(box) != 4 or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)): raise ValueError('box 是主体在整幅画面里的 左,上,右,下，都在 0 到 1 之间')
                parallel(lambda i: out.__setitem__(i, check(i, L, box)), ids)
                return self.send(200, dict(checks=sorted((out[i] for i in ids), key=lambda r: ORDER[r['level']]), note=NOTE))
            if u.path == '/api/bursts':             # the project's bursts, their proposed best frames first, and the counts
                B = cull.bursts(int(q['project']) if q.get('project') else None, q.get('gap'))
                return self.send(200, dict(bursts=B, counts=cull.counts(B=B), job=JOB['cull']))
            if u.path == '/api/cull': return self.send(200, dict(proposals=cull.proposals(int(q['project']) if q.get('project') else None, int(q.get('keep') or 1)), applied=False))
            if u.path == '/api/matte':             # what filmlab-matte finds in a photo: kind=subject|person|background|sky, pick=x,y or all=1, choke=
                a = asset(q['id']); pick = [float(v) for v in q['pick'].split(',')] if q.get('pick') else None
                return self.send(200, masks.matte(a['path'], q.get('kind') if q.get('kind') in masks.FOUND else 'subject', pick, bool(q.get('all')),
                                                  float(q['choke']) if q.get('choke') else None, trim_of(a['path'], json.loads(a['meta'] or '{}')), bool(q.get('twigs'))))
            if u.path == '/api/bw/plan': return self.send(200, bw.plan(asset(q['id']), bool(q.get('rank'))))          # the black-and-white set of one photo, nothing saved
            if u.path == '/api/series':            # the frames shot with this one: its burst at a gap of minutes (gap= seconds)
                ids = series.series(q['id'], float(q['gap']) if q.get('gap') else None); return self.send(200, dict(ids=ids, names=[asset(i)['name'] for i in ids]))
            if u.path == '/api/auto/plan':         # what 一键出图 would do to one photo, nothing saved: id=, ratio=3:2, style=<preset>
                return self.send(200, oneclick.plan(asset(q['id']), oneclick.ratio_of(q.get('ratio', '3:2')), q.get('model') or False, oneclick.style_of(q.get('style')), bool(q.get('every')), q.get('second') != '0', oneclick.also_of(q.get('also'))))
            if u.path == '/api/spots':             # candidates for 去脏点 on one photo: id=, region=l,t,r,b (lab/spots.py)
                a = asset(q['id']); return self.send(200, spots.find(a, json.loads(a['edit'] or 'null'), [float(v) for v in q['region'].split(',')] if q.get('region') else None))
            if u.path == '/api/spots/sheet': return self.send(200, spots.sheet(q['k']), 'image/jpeg')
            if u.path == '/api/entry': return self.send(200, entry.verdicts([int(i) for i in q['ids'].split(',')], json.loads(q['rules']) if q.get('rules', '').startswith('{') else q.get('rules') or 'strict'))
            if u.path == '/img':
                a = asset(q['id']); look = q.get('look', 'edit')
                if look == 'emb': return self.send(200, cull.picture(a, q.get('size') if q.get('size') in SIZES else 'sm'), 'image/jpeg')
                L = json.loads(a['edit'] or 'null') if look == 'edit' else None if look in ('orig', 'default') else look_of(json.loads(look))
                angle = round(min(max(float(q.get('angle') or 0), -15), 15), 1); size = q.get('size') if q.get('size') in SIZES else 'sm'
                # k names the photo and its source: a request that was on its way while the source changed must not be kept by the browser under the old name
                fresh = 'k' not in q or q['k'] == dxo.seen(row(a), a)['key']
                # no look: the default develop ("default", and an unedited photo's "edit"), or the plain decode ("orig"); angle turns either
                f = preview(a, L, size, 0, int(q['show']) if q.get('show') else None) if L else reference(a, dict(p={'finish.angle': angle}), size, flat=look == 'orig')
                return self.send(200, f.read_bytes(), 'image/jpeg', fresh)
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
                    kv('lastdir', str(Path(paths[0]).parent))              # the next import opens beside this one: the shoot's sibling folders, or the folder the files were picked in
                    cull.start()
            elif p == '/api/remove': c.executemany('DELETE FROM asset WHERE id=?', [(i,) for i in ids_of(b)]); c.commit()
            elif p == '/api/edit':                  # k: the key the client knew the photo by; when its source has changed since, the look is in the other frame
                look = dxo.current(ids_of(b)[0], b['look'], b['k']) if b.get('k') and b.get('look') and len(ids_of(b)) == 1 else b.get('look')
                set_edit(ids_of(b), look, b.get('patch'))
            elif p == '/api/rate': rate(ids_of(b), b.get('rating'), b.get('flag'))
            elif p == '/api/version': version(b['id'], b.get('save'), b.get('use'), b.get('delete'), b.get('rename'), b.get('name'))
            elif p == '/api/cull':                  # {keep, reject_rest} flags the proposed frames; {gap} sets the burst gap; {scan} looks for photos the job has not seen
                if b.get('gap'): kv('cull_gap', min(max(float(b['gap']), .02), 600))
                if b.get('scan'): cull.start()
                if 'keep' in b: extra.update(proposals=cull.apply(project, int(b['keep'] or 1), bool(b.get('reject_rest'))), applied=True)
            elif p == '/api/preset':
                if b.get('delete'): c.execute('DELETE FROM preset WHERE id=?', (b['id'],))
                else:
                    L = look_of(b['look']); L.pop('crop', None); L.pop('spots', None)          # the crop and the removed spots belong to their photo
                    if L.get('masks'): L['masks'] = masks.portable(L['masks'])          # a pick point, a hand-placed gradient, a matte file belong to their photo
                    if not L.get('masks'): L.pop('masks', None)
                    c.execute('INSERT INTO preset(name, look, created) VALUES(?,?,?)', ((b.get('name') or '').strip() or label(L), json.dumps(L), time.time()))
                c.commit()
            elif p == '/api/export':
                if JOB['export'] and JOB['export']['running']: raise ValueError('上一次导出还没完')
                ids = ids_of(b)
                if not ids: raise ValueError('没有选照片')
                o = {**export_settings(), **{k: b[k] for k in ('format', 'quality', 'long_edge', 'p3', 'border', 'out', 'sharpen', 'name') if k in b}, 'crops': bool(b.get('crops'))}
                if o['format'] not in ('jpg', 'tiff', 'heic', 'png'): raise ValueError('格式只能是 jpg、tiff、heic、png')
                if o.get('sharpen') not in ('', None, 'low', 'standard', 'high'): raise ValueError('输出锐化只能是 low、standard、high，或者不加')
                o['sharpen'] = o.get('sharpen') or ''; o['name'] = str(o.get('name') or '').strip() or '{name}__{style}'
                export_name(asset(ids[0]), None, o['format'], Path(o['out']).expanduser(), {Path(asset(ids[0])['orig']).stem.lower(): {''}}, o['name'])          # a bad template is refused here, not photo by photo
                o['quality'] = min(max(float(o['quality']), .3), 1); o['long_edge'] = max(int(o.get('long_edge') or 0), 0); o['border'] = min(max(float(o.get('border') or 0), 0), 20); kv('export', {k: v for k, v in o.items() if k != 'crops'})
                threading.Thread(target=export, args=(ids, o), daemon=True).start(); time.sleep(.05)
            elif p == '/api/reveal': reveal(b['path'])
            elif p == '/api/entry':                 # {ids, rules: name | {...}, out, force}: export for a competition (lab/entry.py); {save: {...}} | {delete: name}: the photographer's own rule sets
                if b.get('save') or b.get('delete'): entry.save(b.get('save') or b['delete'], bool(b.get('delete')))
                else:
                    if JOB['export'] and JOB['export']['running']: raise ValueError('上一次导出还没完')
                    if not ids_of(b): raise ValueError('没有选照片')
                    if b.get('crops'): raise ValueError('投稿一张原片只出一个文件，用的是现在的裁切；交付裁切走普通导出')
                    R = entry.rule_of(b.get('rules') or 'strict'); V = {p['id']: p['breaks'] for p in entry.verdicts(ids_of(b), R)['photos']}; JOB['export'] = dict(total=len(V), done=0, failed=[], out=str(b.get('out') or ''), running=True, files=[], of={})          # the verdicts first, then a job at once: whoever looks sees this run, not the last one
                    threading.Thread(target=entry.run, args=(list(V), R, V, b.get('out') or export_settings()['out'], bool(b.get('force'))), daemon=True).start(); time.sleep(.05)
            elif p == '/api/note': page.note(b['id'], b.get('title'), b.get('note'))
            elif p == '/api/page':                  # {ids, out, title}: 生成交付页 (lab/page.py), watch job.page; {open: path} shows the page just made
                if b.get('open'): page.open_(b['open'])
                else:
                    if JOB['page'] and JOB['page']['running']: raise ValueError('上一个交付页还没做完')
                    if not ids_of(b): raise ValueError('没有选照片')
                    threading.Thread(target=page.make, args=(ids_of(b), b.get('out') or str(Path(export_settings()['out']) / '交付页'), b.get('title')), daemon=True).start(); time.sleep(.05)
            elif p == '/api/denoise':               # {ids}: queue for DxO PureRAW; {ids, use: false|true}: back to the original, or to the denoised DNG again
                if not ids_of(b): raise ValueError('没有选照片')
                if 'use' in b: dxo.use(ids_of(b), b['use'])
                else: dxo.queue(ids_of(b)); time.sleep(.05)
            elif p == '/api/auto':                  # {ids, ratio: '3:2' | 'none', model: false | 'haiku' | 'sonnet', style: <preset name>, out: <folder>, also: ['bw']}
                if JOB['auto'] and JOB['auto']['running']: raise ValueError('上一批一键出图还没完')
                if not ids_of(b): raise ValueError('没有选照片')
                args = (ids_of(b), oneclick.ratio_of(b.get('ratio', '3:2')), b.get('model') or False, oneclick.style_of(b.get('style')), b.get('out'), oneclick.also_of(b.get('also')))
                threading.Thread(target=oneclick.run, args=args, daemon=True).start(); time.sleep(.05)
            elif p == '/api/bw':                    # {ids, use?: 黑白 | 黑白 高调 | 黑白 低调, rank?: true}
                if JOB['auto'] and JOB['auto']['running']: raise ValueError('上一批还没完')
                if not ids_of(b): raise ValueError('没有选照片')
                if b.get('use') and b['use'] not in bw.NAMES.values(): raise ValueError(f'use 只能是 {"、".join(bw.NAMES.values())}')
                if engine.problem(): raise ValueError(engine.problem())
                threading.Thread(target=bw.run, args=(ids_of(b), b.get('use') or None, bool(b.get('rank'))), daemon=True).start(); time.sleep(.05)
            elif p == '/api/reframe':               # {ids, shapes?} reframe and keep; {id, use: name} that crop becomes the edit's; {id, save: name} the edit's crop under a name; {id, drop: name}
                if 'use' in b: c = reframe.crop_named(asset(b['id']), b['use']); set_edit([b['id']], patch=dict(crop=c or [0, 0, 1, 1]))
                elif 'save' in b: extra['reframe'] = {str(b['id']): dict(name=asset(b['id'])['name'], shapes=reframe.keep(b['id'], b['save']))}
                elif 'drop' in b: reframe.drop(b['id'], b['drop'])
                elif not ids_of(b): raise ValueError('没有选照片')
                else: extra['reframe'] = reframe.run(ids_of(b), b.get('shapes') or reframe.SHAPES)
            elif p == '/api/sync':                  # {ref, ids | series: true, only: [group names], match: true}
                if JOB['auto'] and JOB['auto']['running']: raise ValueError('上一批还没完')
                only = b.get('only') or None; series.check(b['ref'], only); ids = [i for i in (series.series(b['ref']) if b.get('series') else ids_of(b)) if i != int(b['ref'])]
                if not ids: raise ValueError('这一组里只有这一张，没有可同步的' if b.get('series') else '没有选要同步到的照片')
                threading.Thread(target=series.run, args=(b['ref'], ids, only, b.get('match', True)), daemon=True).start(); time.sleep(.05); extra['syncing'] = len(ids)
            elif p == '/api/auto/undo': extra['undone'], extra['changed'] = oneclick.undo(ids_of(b))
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
            bump(); self.send(200, dict(rev=REV[0], **extra) if b.get('brief') else {**state(project), **extra})       # brief: a client that keeps its own copy current
        except Exception as e: self.send(400, dict(error=str(e)))


def describe():
    """the API in a form a program or an AI can read"""
    E = lambda m, path, body, does: dict(method=m, path=path, body=body, does=does)
    return dict(name='filmlab', api=2, note='POST needs Content-Type: application/json and returns the new state. Edits are "looks"; previews are never cropped. '
                'A look with "v": 2 is developed by LightCraft, with or without a film ("film": null); p holds the schema paths, where the develop tools are '
                'LightCraft\'s own settings keys and units. A look without "v" is from before LightCraft: a film through solbe-film alone, and it renders as it always did.',
        look=dict(v=2, film='kodak_gold_200', scan=False, print='kodak_portra_endura', ev=0.3, mm=35,
                  p={'wb.temp': 300, 'light.shadows': 20, 'mixer.green.sat': -20, 'curve.master': [[0, 0], [.25, .2], [.5, .5], [.75, .8], [1, 1]], 'finish.angle': -1.2},
                  masks=[dict(kind='subject', pick=[.41, .62], choke=.0013, algo='vision-fg-2pass/1', adjust=dict(exposure=.25, shadows=14, texture=15)),
                         dict(kind='background', adjust=dict(exposure=-.12, saturation=-18, clarity=-12)),
                         dict(kind='sky', adjust=dict(exposure=-.25, highlights=-15)),
                         dict(kind='radial', center=[.5, .5], rx=.4, ry=.3, angle=0, feather=60, invert=True, on=False, adjust=dict(exposure=-.3)),
                         dict(kind='linear', start=[.5, 0], end=[.5, .4], adjust=dict(exposure=-.5)),
                         dict(kind='luminance', lo=.7, hi=1, feather=10, adjust=dict(highlights=-40)),
                         dict(kind='object', matte='/path/to/matte.pgm', feather=0, choke=0, adjust=dict(exposure=.4, shadows=20))],
                  crop=[0.1, 0.1, 0.8, 0.8]),
        masks=MASKS, mask_adjust={k: list(v) for k, v in MASK_ADJUST.items()}, ai_knobs=knobs(),
        endpoints=[
            E('GET', '/api/state?project=', None, 'projects, assets, presets, built-in presets, films, papers, scanners, slider schema, jobs, export settings, rev'),
            E('GET', '/api/job', None, 'the background jobs alone: {export, ai, cull: {running, stage, done, total, took}}'),
            E('GET', '/api/events', None, 'server-sent events: {rev, job} whenever something changes'),
            E('GET', '/img?id=&size=sm|lg|full&look=edit|default|orig|emb|<JSON look>&angle=&show=', None, 'JPEG preview, rendered on first request; default = the default develop without a film (also what edit gives for an unedited photo), orig = the plain decode, emb = the camera\'s embedded JPEG; show=N paints mask N (from 0) red over the picture instead of applying it'),
            E('GET', '/api/matte?id=&kind=subject|person|background|sky&pick=x,y&all=1&choke=&twigs=1', None, 'what filmlab-matte finds, cached (twigs=1: without the branches that cross in front of it): {found, box, instances: [{index, box, point, area, score}], chosen, coverage, confidence, sure, warnings}; boxes and pick are fractions of the uncropped photo as shown. A sky is applied only when sure, or when its recipe says "confirmed": true'),
            E('GET', '/api/check?id=|ids=1,2&look=edit|<JSON look>&box=l,t,r,b', None, 'the result measured against the default develop of the photo (no film, no adjustments), inside the crop: {checks: [{id, name, level: ok|warn|bad|err, rules: [{id, name, level: ok|warn|bad|na, text}], m}], note}, worst first; box is the subject in full-frame fractions; without it the look\'s subject mask, or what filmlab-matte finds, gives the box'),
            E('GET', '/api/defaults?look=<JSON>&id=', None, 'default of every schema path for that film and paper or scanner; with id, that photo\'s noise reduction by ISO'),
            E('GET', '/api/wbpick?id=&x=&y=&angle=', None, 'the white-balance shift {wb.temp, wb.tint} that makes the spot at x, y neutral (RAW only); x, y are fractions of the uncropped picture as shown, angle the edit\'s finish.angle'),
            E('GET', '/api/engine', None, 'the two engines: solbe-film and LightCraft, their paths, whether they are there, how to build what is missing'),
            E('GET', '/api/ls?path=', None, 'subfolders and photos of a folder, for a folder browser'),
            E('POST', '/api/project', '{name} | {id} | {id,name} | {id,delete:true}', 'new, open, rename, remove a project'),
            E('POST', '/api/import', '{paths:[...], recursive:true, new:false, project?}', 'add folders or files'),
            E('POST', '/api/remove', '{ids}', 'take photos out of the project; files stay'),
            E('POST', '/api/edit', '{ids, look|null, k?} | {ids, patch}', 'replace or clear the edit, or merge keys onto each photo\'s own edit. k (one photo): the asset key the look was made under; if the photo has switched between original and denoised DNG since, crop and masks are moved to the frame in use'),
            E('POST', '/api/edit', '{ids, look|null} | {ids, patch}', 'replace or clear the edit, or merge keys onto each photo\'s own edit'),
            E('POST', '/api/version', '{id, save:"name"} | {id, use:n} | {id, delete:n} | {id, rename:n, name}', 'versions of one photo (asset.versions = [{name, look}]): keep a copy of the edit under a name (the same name replaces), make version n the edit, delete or rename one. The edit is always what is shown, checked and exported; a version never changes by itself'),
            E('POST', '/api/rate', '{ids, rating:0-5, flag:1|0|-1}', 'stars and keep/reject'),
            E('GET', '/img?id=&size=sm|lg|full&look=emb', None, 'the camera\'s own JPEG of the photo, no develop: thumbnail, embedded preview, full-size embedded JPEG; the plain decode when the file has none'),
            E('GET', '/api/bursts?gap=&project=', None, '{bursts: [{n, group: neighbouring bursts of one subject in one pose share it, soft: no frame of the burst is crisp, ids, names, t0, t1, count, scored, best: [ids, the proposed frame first: sharp where the camera focused and the head showing], kept, rejected, decided, frames: [{id, t, rel: score against the burst\'s best, flags: none|cut|soft, box, c, flag}]}], counts: {photos, kept, rejected, undecided, bursts, bursts_undecided}, job}; a burst is decided once a frame is kept or all are rejected'),
            E('GET', '/api/cull?keep=1', None, '{proposals: [{burst, group, soft, count, keep: [ids], keep_names, flags, rest: [ids]}]} for bursts without a kept frame; changes nothing'),
            E('POST', '/api/cull', '{keep: 1, reject_rest: false, brief?} | {gap: seconds} | {scan: true}', 'flag the proposed frames as kept (the rest rejected only with reject_rest); set the gap that starts a new burst; wait for job.cull before reading scores'),
            E('POST', '/api/preset', '{name, look} | {id, delete:true}', 'save or delete a preset'),
            E('POST', '/api/match', '{ids, ref:"/path/to/picture"}', 'fit stock and settings to a reference picture; poll job.ai'),
            E('POST', '/api/export', '{ids, format:jpg|tiff|heic|png, quality, long_edge, p3, border, out, sharpen:""|low|standard|high, name:"{name}__{style}"}', 'export in the background; watch job.export (its files lists what was written). sharpen: output sharpening for the screen at the final size (looks developed by LightCraft). name: the file name from {name} {style} {date} {seq}; an existing file is never overwritten'),
            E('POST', '/api/reveal', '{path}', 'show a file of the last export in Finder'),
            E('GET', '/api/spots?id=&region=l,t,r,b', None, '去脏点: candidates on one photo, found at full size in the sky (when filmlab-matte is sure of one), a region, or the smooth areas: {spots: [{x, y, r, kind, depth}], where, sheet, tile, cols, say}; /api/spots/sheet?k=<sheet> is a JPEG of them zoomed, tile px each, cols to a row. To remove some, put [[x, y, r], ...] into the look as "spots" (x, y: fractions of the uncropped photo, r: of its long edge); LightCraft fills each from its surroundings'),
            E('GET', '/api/entry?ids=1,2&rules=strict|loose|<name>|<JSON>', None, '投稿: what in each photo\'s edit breaks a rule set: {rules, photos: [{id, name, breaks: [text]}]}; state.entry lists the rule sets {id, label, spots, masks, film, crop_keep, long_edge, quality, name}'),
            E('POST', '/api/entry', '{ids, rules, out, force:false} | {save: {id, label, ...}} | {delete: name}', 'export for a competition: sRGB JPEG, long edge, quality and file name from the rule set, EXIF kept, and beside each file a .txt record (original name, SHA-256, capture data, every adjustment in words). Photos that break the rules are left out (job.export.refused) unless force. Or save / delete a rule set of your own'),
            E('POST', '/api/note', '{id, title, note}', 'the title and note of a photo (asset.title, asset.note), shown on the delivery page'),
            E('POST', '/api/page', '{ids, out, title} | {open: path}', '生成交付页: a self-contained folder (index.html, img/, manifest.json, manifest.csv) that opens from disk; watch job.page {total, done, failed, out, index, running}'),
            E('POST', '/api/export', '{ids, format:jpg|tiff|heic|png, quality, long_edge, p3, border, out}', 'export in the background; watch job.export'),
            E('POST', '/api/denoise', '{ids} | {ids, use:false|true}', 'queue photos for DxO PureRAW, one at a time in the background; watch job.denoise ({total, done, running, current, results: {id: {name, state: done|skipped|failed, why, seconds}}}). '
              'A photo with a denoised DNG is rendered from it (asset.dxo = {on}); use:false goes back to the original, use:true to the DNG again; crop and masks are moved to the other frame. asset.wants = it would gain (RAW from ISO 800)'),
            E('POST', '/api/ai/command', '{text, ids}', 'one turn of the conversation: a sentence becomes operations; watch job.ai, read state.chat'),
            E('POST', '/api/auto', '{ids, ratio:"3:2"|"16:9"|"none", model:false|"haiku", style:"<preset name>", out:"<folder>", also:["bw"]}', '一键出图 (also: keep another direction as a second version of the photos it clearly suits; the edit stays the natural one; items[].also names them): tone, crop, level and check each photo with no model (or a small one for the unsure ones); watch job.auto {total, done, items:[{id, name, state: done|look|failed, why, line}], say}; state.auto keeps each photo\'s report and its earlier edit'),
            E('POST', '/api/bw', '{ids, use?:"黑白"|"黑白 高调"|"黑白 低调", rank?:true}', '黑白: for each photo three versions (asset.versions) named 黑白, 黑白 高调, 黑白 低调: bw_mix found on the render so the subject\'s grey leaves the ground\'s, whites and blacks moved until there is a real black and white; the edit is not changed unless use names the version to switch to (undo with /api/auto/undo). rank: only the hint, nothing saved. Watch job.auto (title 黑白): items [{id, name, state: done|look|failed, hint: strong|fair|weak, gap, line, why}], strongest shapes first'),
            E('GET', '/api/bw/plan?id=&rank=', None, 'the same for one photo, nothing saved: {hint, say, gap: [before the mix, after], mix: {band: value}, looks: {name: look}, lacks: {name: words}}'),
            E('POST', '/api/reframe', '{ids, shapes:["3:2","16:9","4:5","1:1"]} | {id, use:"4:5"} | {id, save:"4:5"} | {id, drop:"4:5"}', '交付裁切: a crop round the subject for each shape, each checked ({reframe: {id: {name, shapes: {"4:5": {state: ok|cut|none, crop, px:[w,h], why}}}}}); the ones that hold the subject are kept in asset.crops = {name: [x,y,w,h]}, beside the edit. A wide shape follows the photo (a vertical one gets 9:16), a tall one is as written. use: that crop becomes the edit\'s crop; save: the edit\'s crop under that name; drop: forget it. POST /api/export with crops:true sends one file per named crop (…__16x9)'),
            E('POST', '/api/sync', '{ref, ids | series:true, only:["光影","颜色",...], match:true}', '同步: the reference photo\'s look (version 2) on the other photos, or with series on every frame of its series; each keeps its own crop and straighten, found masks find their place, a radial follows the subject, and light.exposure is nudged (at most 1 stop) until the median lightness inside the crop is the reference\'s. only: the schema group names to carry (and 蒙版); watch job.auto (title 同步); undo with /api/auto/undo'),
            E('GET', '/api/series?id=&gap=180', None, '{ids, names}: the frames shot with this one, in time order: no gap longer than `gap` seconds and no change of scene between them'),
            E('POST', '/api/auto/undo', '{ids}', 'give these photos back the edit they had before 一键出图 ({undone}); one that was changed by hand since is left alone ({changed})'),
            E('GET', '/api/auto/plan?id=&ratio=&style=&also=bw', None, 'what 一键出图 would do to one photo, nothing saved: {look, state, why, line, u, also: [{name, look}]}'),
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
    atexit.register(engine.ENGINE.stop); atexit.register(DECODER.stop)
    for port in range(a.port, a.port + 20):
        try: srv = ThreadingHTTPServer(('127.0.0.1', port), H); break
        except OSError: continue
    else: sys.exit(f'{a.port} 起的 20 个端口都被占用')
    url = f'http://127.0.0.1:{port}/'; info = HOME / 'daemon.json'
    HOME.mkdir(parents=True, exist_ok=True); info.write_text(json.dumps(dict(pid=os.getpid(), port=port, url=url, started=time.time())))
    atexit.register(lambda: info.unlink(missing_ok=True) if info.exists() and json.loads(info.read_text()).get('pid') == os.getpid() else None)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))          # so `filmlab daemon stop` leaves no stale daemon.json
    if a.with_parent: threading.Thread(target=follow, args=(a.with_parent,), daemon=True).start()
    cull.start()                                                    # photos imported by an earlier version, or while the daemon was down
    print(f'filmlabd：{url}   （Ctrl-C 退出）', flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
