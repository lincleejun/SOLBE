"""filmlab selftest: the regression gate. Run it as `filmlab selftest [--swift] [--keep] [--only NAME[,NAME]]`.

It starts a private daemon in a temporary FILMLAB_HOME and FILMLAB_CACHE (never the owner's), makes a few
small PNG fixtures, runs every function marked @check from top to bottom and prints one line each. Exit code 1
when any check fails. Checks share the daemon and the library, so the order matters: add new ones at the end
of their section. --swift also runs the Swift package tests (about six minutes). --keep leaves the temporary
folder; it is also left when a check fails, and its path is printed. A run that is interrupted (Ctrl-C, kill, a closed
terminal) stops its daemon and removes the folder. --only runs the checks whose names contain one of the given words
(a word that matches none is a failure; a check that builds on an earlier one fails without it). The AI endpoints are
never called.
"""
import http.client, itertools, json, math, os, re, shutil, signal, struct, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lab.schema import DXO_TRIM                   # the table only; the daemon's code is imported in one check, after its folders are set
PACKAGE = HERE.parents[1] / 'ios/Packages/SpektrafilmCore'
BIN = Path(os.environ.get('SOLBE_FILM', PACKAGE / '.build/release/solbe-film'))
DXO_DEFAULT = '/Volumes/Media/fineart-jobs/fast-24c/dxo/fast-24c_DSC00176.dng'       # a DxO PureRAW linear DNG; FILMLAB_SELFTEST_DXO overrides
MATTE = Path(os.environ.get('FILMLAB_MATTE', PACKAGE / '.build/release/filmlab-matte'))
EAGLE, EAGLE_BOX = '/Volumes/Media/fineart-jobs/_input/verify-24/DSC00176.ARW', [.363, .485, .491, .77]    # the box the owner's earlier pipeline stored
RAW_DEFAULTS = ['/Volumes/Media/fineart-jobs/_input/verify-24/DSC00176.ARW', '/Volumes/Media/landscape/2026-1-11 del valle/_DSC5416.ARW']
FILM = 'kodak_portra_400'
QUIET = {'film_render.grain.active': False}       # the direction checks compare means; grain would only add noise
CHECKS = []


class Skip(Exception): pass


class T: pass                                     # what the checks share: url, port, dir, fix, out, ids ...


def check(fn): CHECKS.append(fn); return fn


def ok(cond, why):
    if not cond: raise AssertionError(why)


# ---- pictures, with the standard library only ---------------------------------------------------

def write_png(path, w, h, rgb):
    """8-bit RGB; rgb is w*h*3 bytes"""
    def chunk(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    rows = b''.join(b'\0' + bytes(rgb[y * w * 3:(y + 1) * w * 3]) for y in range(h))
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


class Pic:
    """w, h and v: w*h*3 numbers in 0...1, row by row"""
    def __init__(self, w, h, v): self.w, self.h, self.v, self.l = w, h, v, None
    def px(self, x, y): i = (y * self.w + x) * 3; return self.v[i:i + 3]
    def luma(self):
        v = self.v; self.l = self.l or [.2126 * v[i] + .7152 * v[i + 1] + .0722 * v[i + 2] for i in range(0, len(v), 3)]; return self.l
    def channel(self, c): return self.v[c::3]
    def crop(self, x, y, w, h): return Pic(w, h, [n for r in range(y, y + h) for n in self.v[(r * self.w + x) * 3:(r * self.w + x + w) * 3]])
    def row(self, y): return self.crop(0, y, self.w, 1)


def write_grey_png(path, w, h, px):
    """8-bit greyscale, the rows filtered in turn with each of PNG's five filters, as an encoder like ImageIO's does"""
    def chunk(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    rows, prev = b'', bytes(w)
    for y in range(h):
        line = px[y * w:(y + 1) * w]; f = y % 5; out = bytearray(w)
        for x in range(w):
            a, b, c = line[x - 1] if x else 0, prev[x], prev[x - 1] if x else 0; q = a + b - c
            out[x] = (line[x] - (0, a, b, (a + b) >> 1, a if abs(q - a) <= abs(q - b) and abs(q - a) <= abs(q - c) else b if abs(q - b) <= abs(q - c) else c)[f]) & 255
        rows += bytes([f]) + out; prev = line
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 0, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def read_png(path):
    """8 or 16 bit, grey or RGB, with or without alpha, not interlaced"""
    b = Path(path).read_bytes(); ok(b[:8] == b'\x89PNG\r\n\x1a\n', f'{path} is not a PNG'); i, idat = 8, b''
    while i < len(b):
        n, t = struct.unpack('>I4s', b[i:i + 8]); d = b[i + 8:i + 8 + n]; i += 12 + n
        if t == b'IHDR': w, h, depth, kind, _, _, lace = struct.unpack('>IIBBBBB', d)
        elif t == b'IDAT': idat += d
    ok(depth in (8, 16) and kind in (0, 2, 4, 6) and not lace, f'{path}: PNG kind {kind}, depth {depth}, interlace {lace} is not read here')
    ch = {0: 1, 2: 3, 4: 2, 6: 4}[kind]; bpp = ch * depth // 8; stride = w * bpp
    raw = zlib.decompress(idat); prev = bytearray(stride); lines = []
    for y in range(h):
        f = raw[y * (stride + 1)]; line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if f == 1:
            for x in range(bpp, stride): line[x] = (line[x] + line[x - bpp]) & 255
        elif f == 2:
            for x in range(stride): line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(stride): line[x] = (line[x] + (((line[x - bpp] if x >= bpp else 0) + prev[x]) >> 1)) & 255
        elif f == 4:
            for x in range(stride):
                a, up, c = (line[x - bpp], prev[x], prev[x - bpp]) if x >= bpp else (0, prev[x], 0)
                p = a + up - c; pa, pb, pc = abs(p - a), abs(p - up), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else up if pb <= pc else c)) & 255
        lines.append(line); prev = line
    data = b''.join(lines)
    vals = [n / 255 for n in data] if depth == 8 else [n / 65535 for n in struct.unpack(f'>{len(data) // 2}H', data)]
    if ch < 3: vals = [vals[k] for k in range(0, len(vals), ch) for _ in range(3)]
    elif ch == 4: vals = [n for k in range(0, len(vals), 4) for n in vals[k:k + 3]]
    return Pic(w, h, vals)


def read_jpg(path):
    png = Path(path).with_suffix('.png')
    r = subprocess.run(['sips', '-s', 'format', 'png', str(path), '--out', str(png)], capture_output=True, text=True)
    ok(r.returncode == 0 and png.exists(), f'sips could not convert {path}: {r.stderr.strip()}')
    return read_png(png)


def mean(xs): xs = list(xs); return sum(xs) / max(len(xs), 1)


def std(xs): xs = list(xs); m = mean(xs); return mean((x - m) ** 2 for x in xs) ** .5


def chart(w=300, h=200):
    """top half: a grey ramp from black to white; bottom half: six colour patches"""
    patches = [(200, 60, 50), (60, 170, 70), (50, 80, 200), (220, 200, 60), (210, 160, 130), (110, 160, 220)]
    out = bytearray()
    for y in range(h):
        for x in range(w): out += bytes([round(x * 255 / (w - 1))] * 3) if y < h // 2 else bytes(patches[x * 6 // w])
    return bytes(out)


# ---- talking to the private daemon --------------------------------------------------------------

def call(path, body=None, raw=False):
    """GET, or POST when body is given; an error answer raises AssertionError with the daemon's message"""
    req = urllib.request.Request(T.url + path, data=json.dumps(body).encode() if body is not None else None, headers={'Content-Type': 'application/json'} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=300) as r: data = r.read()
    except urllib.error.HTTPError as e: raise AssertionError(f'{path} -> {e.code} {e.read().decode(errors="replace")[:200]}')
    return data if raw else json.loads(data)


def refused(path, body=None):
    """the error text of a request that must be refused"""
    try: call(path, body)
    except AssertionError as e: return str(e)
    raise AssertionError(f'{path} {body} was accepted, expected an error')


def raw_get(path):
    """status, headers and body of a GET whose path is sent exactly as written"""
    c = http.client.HTTPConnection('127.0.0.1', T.port, timeout=30); c.request('GET', path); r = c.getresponse()
    out = r.status, {k.lower(): v for k, v in r.getheaders()}, r.read(); c.close(); return out


def par(fn, items):
    out = [None] * len(items)
    def one(i):
        try: out[i] = fn(items[i])
        except Exception as e: out[i] = e
    ts = [threading.Thread(target=one, args=(i,)) for i in range(len(items))]; [t.start() for t in ts]; [t.join() for t in ts]
    for o in out:
        if isinstance(o, Exception): raise o
    return out


def look(p=None, **kw): return dict(film=FILM, p={**QUIET, **(p or {})}, **kw)


def shot(id, L, size='sm'):
    """one preview from /img as a Pic"""
    q = urllib.parse.urlencode(dict(id=id, size=size, look=json.dumps(L) if L else 'orig'))
    f = T.dir / 'shots' / f'{next(T.shots)}.jpg'; f.write_bytes(call('/img?' + q, raw=True))
    return read_jpg(f)


def asset(id): return next(a for a in call('/api/state')['assets'] if a['id'] == id)


def job(kind, timeout=240):
    """wait for a background job and return it"""
    end = time.time() + timeout
    while time.time() < end:
        j = call('/api/state')['job'][kind]
        if j and not j['running']: return j
        time.sleep(.3)
    raise AssertionError(f'the {kind} job did not finish in {timeout} s')


def export(ids, **o):
    call('/api/export', {**dict(ids=ids, out=str(T.out), format='png', quality=.94, long_edge=0, border=0, p3=False, sharpen='', name='{name}__{style}'), **o}); j = job('export')
    ok(not j['failed'], f'export failed: {j["failed"]}'); ok(len(j['files']) == len(ids), f'{len(ids)} photos gave {len(j["files"])} files')
    return [Path(f) for f in j['files']]


def film(*args):
    r = subprocess.run([str(BIN), *map(str, args)], capture_output=True, text=True)
    ok(r.returncode == 0, f'solbe-film {" ".join(map(str, args))}: {(r.stderr or r.stdout).strip()[:300]}')
    return r.stdout


# ---- 1. the renderer ----------------------------------------------------------------------------

@check
def renderer_lists_films_and_papers():
    out = film('--list'); films = out.split('papers:')[0].strip().splitlines()[1:]; papers = out.split('papers:')[1].strip().splitlines()
    ok(len(films) == 20 and len(papers) == 8, f'--list gave {len(films)} films and {len(papers)} papers, expected 20 and 8')


@check
def renderer_dumps_params():
    d = json.loads(film('--dump-params', '--film', FILM, '--print', 'kodak_portra_endura'))['params']
    for k in ('film_render', 'print_render', 'camera', 'enlarger', 'scanner', 'settings', 'raw'): ok(isinstance(d.get(k), dict), f'--dump-params has no "{k}"')
    json.loads(film('--dump-params', '--film', 'fujifilm_velvia_100', '--scan', '--scanner', 'drum'))


@check
def renderer_takes_split_noise_reduction():
    f = T.dir / 'nr.json'
    def raw(**kw): f.write_text(json.dumps(dict(raw=kw))); return json.loads(film('--dump-params', '--film', FILM, '--params', f))['params']['raw']
    r = raw(colorNoiseReduction=.5, luminanceNoiseReduction=.3)
    ok(r.get('colorNoiseReduction') == .5 and r.get('luminanceNoiseReduction') == .3 and r.get('noiseReduction') == 0, f'split noise reduction did not reach the decode parameters: {r}')
    r = raw(noiseReduction=.4, shadowBias=0)
    ok(r.get('noiseReduction') == .4 and 'colorNoiseReduction' not in r and r.get('shadowBias') == 0, f'the old single key or shadowBias was lost: {r}')


@check
def renderer_trims_the_decoded_frame():
    src = T.fix / 'chart.png'; whole, cut, small, dev = (T.dir / 'shots' / n for n in ('trim0.png', 'trim10.png', 'trim-small.png', 'trim-film.png'))
    plain = ['--no-film', '--no-auto-exposure']
    film(src, '-o', whole, *plain); film(src, '-o', cut, *plain, '--trim', 10); film(src, '-o', small, *plain, '--trim', 10, '--long-edge', 150)
    film(src, '-o', dev, '--film', FILM, '--trim', 10)
    a, b, c, d = read_png(whole), read_png(cut), read_png(small), read_png(dev)
    ok((b.w, b.h) == (280, 180), f'--trim 10 of 300x200 gave {b.w}x{b.h}'); ok(b.v == a.crop(10, 10, 280, 180).v, '--trim 10 is not the inner part of the untrimmed decode')
    ok((c.w, c.h) == (140, 90), f'--trim 10 at half size should cut 5 px, gave {c.w}x{c.h}'); ok((d.w, d.h) == (280, 180), f'--trim 10 before the film gave {d.w}x{d.h}')


# ---- 2. the API on a generated folder -----------------------------------------------------------

@check
def page_files_are_served():
    code, head, body = raw_get('/')
    ok(code == 200 and head['content-type'].startswith('text/html') and head['cache-control'] == 'no-store' and b'FILMLAB' in body, f'/ gave {code} {head}')
    web = HERE / 'web'; types = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}; n = 0
    loads = re.compile(r'''(?:from|import)\s+['"]\./([\w./-]+)['"]|(?:src|href)="([\w./-]+\.(?:js|css))"''')
    for f in sorted(p for p in web.rglob('*') if p.suffix in types):
        code, head, body = raw_get('/' + f.relative_to(web).as_posix()); n += 1
        ok(code == 200 and head['content-type'].startswith(types[f.suffix]) and head['cache-control'] == 'no-store' and body == f.read_bytes(), f'/{f.relative_to(web)} gave {code} {head.get("content-type")}')
        for a, b in loads.findall(body.decode()): ok((f.parent / (a or b)).is_file(), f'{f.name} loads {a or b}, which is not there')
    for path in ('/nothing-here', '/../filmlabd.py', '/%2e%2e/filmlabd.py', '/..%2ffilmlabd.py', '/x/../../filmlabd.py', '/%2e%2e/%2e%2e/%2e%2e/README.md', '//etc/passwd', '/%2fetc/passwd', '/index.html/../../filmlab'):
        ok(raw_get(path)[0] == 404, f'{path} should be 404, got {raw_get(path)[0]}')       # nothing outside web/ is served
    return f'{n} file(s)'


@check
def describe_and_state():
    d = call('/api/describe'); s = call('/api/state')
    ok(len(d['endpoints']) >= 16 and any(e['path'].startswith('/api/check') for e in d['endpoints']) and d['schema'] == s['schema'], 'describe and state disagree on the schema, or an endpoint is missing')
    ok(len([f for f in s['films'] if not f.get('sim')]) == 20 and len(s['papers']) == 8 and len(s['builtins']) >= 10 and not s['projects'], f'fresh state is off: {len(s["films"])} films, {len(s["papers"])} papers, projects {s["projects"]}')
    paths = [i['path'] for g in s['schema'] for i in g['items']]
    ok(len(paths) == len(set(paths)) and {'ev', 'mm', 'wb.temp', 'finish.shadows', 'finish.angle'} <= set(paths), 'schema paths are missing or doubled')
    ok('404' in refused('/api/nothing', {}), 'an unknown POST address was not refused')


@check
def folder_listing():
    d = call('/api/ls?path=' + urllib.parse.quote(str(T.fix)))
    ok(d['path'] == str(T.fix) and d['photos'] == 3 and d['files'] == ['chart.png', 'chart2.png', 'grey.png'] and d['dirs'] == ['sub'], f'ls of the fixtures: {d}')
    ok(call('/api/ls?path=' + urllib.parse.quote(str(T.fix / 'gone/deeper')))['path'] == str(T.fix), 'a missing folder should list the nearest one above it')


@check
def import_folder():
    s = call('/api/import', dict(paths=[str(T.fix)], recursive=False, new=True))
    ok((s['found'], s['imported']) == (3, 3) and len(s['assets']) == 3, f'flat import found {s["found"]}, added {s["imported"]}')
    ok(s['projects'][0]['name'] == T.fix.name and s['project'] == s['projects'][0]['id'], 'a new project should take the folder name and become current')
    s = call('/api/import', dict(paths=[str(T.fix)]))
    ok((s['found'], s['imported']) == (4, 1), f'recursive re-import found {s["found"]}, added {s["imported"]}; expected 4 and 1')
    T.project, T.ids = s['project'], {a['name']: a['id'] for a in s['assets']}; a = s['assets'][0]
    ok(not a['raw'] and a['edit'] is None and a['rating'] == 0 and len(a['key']) == 10, f'a new asset looks wrong: {a}')
    ok('找不到' in refused('/api/import', dict(paths=[str(T.fix / 'nope.png')])), 'importing a missing file was not refused')


@check
def edit_with_a_look_is_clamped():
    i = T.ids['chart.png']
    call('/api/edit', dict(ids=[i], look=dict(film=FILM, ev=9, mm=60, bogus=1, crop=[.1, .1, .5, .5], p={'finish.contrast': 99, 'finish.shadows': -5, 'finish.bw': 'true', 'no.such.path': 1, 'ev': 2})))
    e = asset(i)['edit']
    ok(e['ev'] == 3 and e['mm'] == 60 and e['print'] == 'kodak_portra_endura' and e['scan'] is False and 'bogus' not in e, f'look keys not canonical: {e}')
    ok(e['p']['finish.contrast'] == 1.5 and e['p']['finish.shadows'] == -1 and e['p']['finish.bw'] is True, f'values not clamped: {e["p"]}')
    ok('no.such.path' not in e['p'] and 'ev' not in e['p'] and e['p']['settings.apply_hanatos2025_adaptation_surface'] is False, f'unknown keys kept or surface default lost: {e["p"]}')
    ok(e['crop'] == [.1, .1, .5, .5], f'crop changed: {e.get("crop")}')
    ok('片幅' in refused('/api/edit', dict(ids=[i], look=dict(film=FILM, mm=50))), 'a film format that is not offered was accepted')
    ok('没有这种胶片' in refused('/api/edit', dict(ids=[i], look=dict(film='nope'))), 'an unknown film was accepted')
    ok(asset(i)['edit'] == e, 'a refused edit changed the photo')
    call('/api/edit', dict(ids=[i], look=dict(film='fujifilm_velvia_100', scan=False, print='kodak_portra_endura', crop=[0, 0, 1, 1])))       # asks for paper
    e = asset(i)['edit']; ok(e['scan'] is True and e['scanner'] == 'drum' and 'print' not in e and 'crop' not in e, f'a slide should be scanned on the drum, and a full crop dropped: {e}')


@check
def edit_with_a_patch_merges():
    i = T.ids['chart.png']
    call('/api/edit', dict(ids=[i], look=dict(film=FILM, crop=[.1, .1, .5, .5], p={'finish.contrast': 1.2})))
    call('/api/edit', dict(ids=[i], patch=dict(ev=.5, p={'finish.shadows': .2})))
    e = asset(i)['edit']
    ok(e['crop'] == [.1, .1, .5, .5] and e['ev'] == .5 and e['p']['finish.contrast'] == 1.2 and e['p']['finish.shadows'] == .2, f'patch did not merge: {e}')
    call('/api/edit', dict(ids=[i], patch=dict(film='kodak_vision3_250d')))
    e = asset(i)['edit']; ok(e['print'] == 'kodak_2383' and e['crop'] == [.1, .1, .5, .5] and e['p']['finish.shadows'] == .2, f'another stock should bring its own paper and keep the rest: {e}')
    call('/api/edit', dict(ids=[i], look=None)); ok(asset(i)['edit'] is None, 'look null did not clear the edit')


@check
def rating_and_flags():
    i = T.ids['grey.png']
    call('/api/rate', dict(ids=[i], rating=9, flag=-7)); a = asset(i); ok((a['rating'], a['flag']) == (5, -1), f'rating 9, flag -7 became {a["rating"]}, {a["flag"]}')
    call('/api/rate', dict(ids=[i], rating=3)); a = asset(i); ok((a['rating'], a['flag']) == (3, -1), 'setting the rating alone touched the flag')
    call('/api/rate', dict(ids=[i], rating=0, flag=0))


@check
def presets():
    n = len(call('/api/state')['presets'])
    s = call('/api/preset', dict(name='selftest', look=dict(film=FILM, crop=[.2, .2, .5, .5], p={'finish.contrast': 1.1})))
    p = s['presets'][-1]; ok(len(s['presets']) == n + 1 and p['name'] == 'selftest' and 'crop' not in p['look'] and p['look']['p']['finish.contrast'] == 1.1, f'saved preset: {p}')
    ok(len(call('/api/preset', dict(id=p['id'], delete=True))['presets']) == n, 'the preset was not deleted')
    here = [dict(kind='object', matte='/x.png', adjust=dict(exposure=1)), dict(kind='linear', start=[.5, 0], end=[.5, .5], adjust=dict(exposure=-1)), dict(kind='radial', center=[.5, .5], rx=.3, ry=.3, adjust={}),
            dict(kind='subject', pick=[.4, .6], adjust=dict(exposure=.3))]                              # a matte file, shapes placed by hand, a picked subject: they belong to one photo
    s = call('/api/preset', dict(name='selftest 2', look=dict(v=2, film=None, crop=[.2, .2, .5, .5], masks=here + [dict(kind='subject', adjust=dict(exposure=.3)), dict(kind='background', adjust=dict(saturation=-18)),
                                                                                                                dict(kind='sky', confirmed=True, adjust=dict(exposure=-.2)), dict(kind='luminance', lo=.7, hi=1, adjust=dict(highlights=-30))])))
    p = s['presets'][-1]; m = p['look']['masks']
    ok([x['kind'] for x in m] == ['subject', 'background', 'sky', 'luminance'] and 'pick' not in m[0] and 'crop' not in p['look'], f'a preset should carry only the masks that find their own place on a photo, and not the crop: {p}')
    ok('confirmed' not in m[2], f'a sky that was confirmed on one photo must earn its confidence again on the next: {m[2]}')
    call('/api/preset', dict(id=p['id'], delete=True))
    s = call('/api/preset', dict(name='selftest 3', look=dict(v=2, film=None, masks=here))); p = s['presets'][-1]; ok('masks' not in p['look'], f'a preset whose masks all stay behind has none: {p}')
    call('/api/preset', dict(id=p['id'], delete=True))


@check
def versions_of_a_photo():
    """several directions kept on one photo as snapshots; using one makes it the edit, which is what the library shows and what is exported"""
    a = T.ids['chart.png']; me = lambda: asset(a); A, B = look(ev=.5), look({'finish.bw': True}); names = lambda x: [v['name'] for v in x['versions']]
    ok('没有可存的' in refused('/api/version', dict(id=a, save='x')), 'a photo without an edit has nothing to keep as a version')
    call('/api/edit', dict(ids=[a], look=A)); call('/api/version', dict(id=a, save='自然')); x = me()
    ok(names(x) == ['自然'] and x['versions'][0]['look'] == x['edit'], f'the first version: {x["versions"]}')
    call('/api/edit', dict(ids=[a], look=B)); x = me(); ok(x['versions'][0]['look']['ev'] == .5 and 'finish.bw' not in x['versions'][0]['look']['p'], f'a kept version must not follow later edits: {x["versions"]}')
    call('/api/version', dict(id=a, save='')); x = me(); ok(names(x) == ['自然', '版本 2'] and x['versions'][1]['look']['p'].get('finish.bw') is True, f'a second version: {x["versions"]}')
    call('/api/version', dict(id=a, use=0)); x = me(); ok(x['edit']['ev'] == .5 and 'finish.bw' not in x['edit']['p'], f'using version 0 should make it the edit: {x["edit"]}')
    f, = export([a], out=str(T.out / 'versions')); colour = chroma(read_png(f)); call('/api/version', dict(id=a, use=1)); g, = export([a], out=str(T.out / 'versions')); grey = chroma(read_png(g))
    ok(colour > .05 > grey, f'the export should be the version in use: chroma {colour:.3f} with the colour version, {grey:.3f} with the black and white one')
    call('/api/edit', dict(ids=[a], look=look(ev=-.5))); call('/api/version', dict(id=a, save='自然')); x = me(); ok(names(x) == ['自然', '版本 2'] and x['versions'][0]['look']['ev'] == -.5, f'saving under a name that is there should replace that version: {x["versions"]}')
    call('/api/version', dict(id=a, rename=0, name='日常')); call('/api/edit', dict(ids=[a], look=None)); x = me()
    ok(x['edit'] is None and names(x) == ['日常', '版本 2'] and x['versions'][1]['look']['p'].get('finish.bw'), f'clearing the edit should leave the kept versions alone: {x}')
    ok('没有第' in refused('/api/version', dict(id=a, use=5)), 'a version that is not there was accepted')
    call('/api/version', dict(id=a, delete=0)); call('/api/version', dict(id=a, delete=0)); ok(me()['versions'] == [] and me()['edit'] is None, 'the versions should be gone')


@check
def defaults_for_a_look():
    s = call('/api/state'); paths = {i['path'] for g in s['schema'] for i in g['items']}
    d = call('/api/defaults?look=' + urllib.parse.quote(json.dumps(dict(film=FILM))))
    ok(set(d) == paths, f'defaults miss {paths - set(d)} or add {set(d) - paths}')
    ok(d['finish.contrast'] == 1 and d['ev'] == 0 and d['mm'] == 35 and d['settings.apply_hanatos2025_adaptation_surface'] is False, f'fixed defaults are off: {d}')
    ok(isinstance(d['film_render.density_curve_gamma'], (int, float)) and isinstance(d['film_render.grain.active'], bool), 'renderer defaults did not come through')


@check
def noise_reduction_is_two_sliders():
    s = call('/api/state'); items = {i['path']: i for g in s['schema'] for i in g['items']}; i = T.ids['chart.png']; before = asset(i)['edit']
    ok('raw.noiseReduction' not in items and items['raw.colorNoiseReduction']['max'] == 1 and items['raw.luminanceNoiseReduction']['max'] == .6, 'the schema should have 彩色降噪 0-1 and 亮度降噪 0-0.6 in place of RAW 降噪')
    call('/api/edit', dict(ids=[i], look=look({'raw.colorNoiseReduction': .7, 'raw.luminanceNoiseReduction': 1}))); e = asset(i)['edit']['p']
    ok(e['raw.colorNoiseReduction'] == .7 and e['raw.luminanceNoiseReduction'] == .6, f'luminance noise reduction is not capped at 0.6: {e}')
    call('/api/edit', dict(ids=[i], look=look({'raw.noiseReduction': .4}))); e = asset(i)['edit']['p']
    ok(e.get('raw.colorNoiseReduction') == .4 and e.get('raw.luminanceNoiseReduction') == .4 and 'raw.noiseReduction' not in e, f'the old raw.noiseReduction should set both: {e}')
    call('/api/edit', dict(ids=[i], look=look({'raw.noiseReduction': .4, 'raw.luminanceNoiseReduction': .1}))); e = asset(i)['edit']['p']
    ok(e['raw.colorNoiseReduction'] == .4 and e['raw.luminanceNoiseReduction'] == .1, f'a new key should win over the old one: {e}')
    call('/api/edit', dict(ids=[i], look=before))
    d = call(f'/api/defaults?id={i}&look=' + urllib.parse.quote(json.dumps(dict(film=FILM))))
    ok(d['raw.colorNoiseReduction'] is None and d['raw.luminanceNoiseReduction'] is None, f'a PNG should have no noise reduction default: {d}')
    ok(shot(i, look()).v == shot(i, look({'raw.colorNoiseReduction': .9, 'raw.luminanceNoiseReduction': .5})).v, 'noise reduction changed a file that is not RAW')


@check
def auto_settings_follow_the_file():
    os.environ.update(FILMLAB_HOME=str(T.dir / 'home'), FILMLAB_CACHE=str(T.dir / 'cache'))       # lab/ is imported here: keep it off the owner's folders
    from lab.library import retrimmed; from lab.looks import auto, command, patch_file
    A = lambda path, **m: auto(dict(path=path, meta=json.dumps(m)))
    ok(A('a.ARW', iso=3200) == dict(raw=dict(colorNoiseReduction=.5, luminanceNoiseReduction=.3)), f'ISO 3200 RAW: {A("a.ARW", iso=3200)}')
    ok(A('a.arw', iso=800)['raw']['luminanceNoiseReduction'] == .3 and A('a.arw', iso=640)['raw']['luminanceNoiseReduction'] == 0 and A('a.arw')['raw']['luminanceNoiseReduction'] == 0, 'luminance noise reduction should start at ISO 800')
    ok(A('a.jpg', iso=3200) == {} and auto(None) == {}, 'a file that is not RAW should get nothing')
    ok(A('a.dng', iso=100, software='DxO PureRAW 6').get('trim') == DXO_TRIM and 'trim' not in A('a.dng', software='Adobe DNG Converter 18.0') and 'trim' not in A('a.tif', software='DxO PhotoLab 9'), 'only a DxO DNG should be trimmed')
    au = A('a.dng', iso=3200, software='DxO PureRAW 6'); raw = lambda p: json.loads(patch_file(dict(p=p), au['raw']).read_text())['raw']
    ok(raw({}) == au['raw'], f'a look without noise reduction should get the file\'s own: {raw({})}')
    ok(raw({'raw.luminanceNoiseReduction': 0}) == dict(colorNoiseReduction=.5, luminanceNoiseReduction=0), 'an explicit 0 should stay 0')
    ok(raw({'raw.noiseReduction': .2}) == dict(colorNoiseReduction=.2, luminanceNoiseReduction=.2), 'an edit saved with the old single slider should keep its value')
    c = command('a.dng', 'o.jpg', None, 440, auto=au); ok(c[c.index('--trim') + 1] == str(DXO_TRIM) and json.loads(Path(c[c.index('--params') + 1]).read_text()) == dict(raw=au['raw']), f'the reference render should get the same trim and noise reduction: {c}')
    ok('--trim' not in command('a.jpg', 'o.jpg', None, 440) and '--params' not in command('a.jpg', 'o.jpg', None, 440), 'a render without a photo of the library should be plain')
    # a crop is a fraction of the trimmed frame; when the trim appears, the crop must still frame the same pixels of the file
    W, H, t = 4608, 3069, 18; x, y, w, h = json.loads(retrimmed(json.dumps(dict(film=FILM, crop=[.25, .2, .5, .6])), dict(w=W, h=H), 0, t))['crop']
    got = [t + x * (W - 2 * t), t + y * (H - 2 * t), w * (W - 2 * t), h * (H - 2 * t)]; want = [.25 * W, .2 * H, .5 * W, .6 * H]
    ok(max(abs(a - b) for a, b in zip(got, want)) < .1, f'the crop moved: {got} instead of {want}')


@check
def events_follow_changes():
    c = http.client.HTTPConnection('127.0.0.1', T.port, timeout=10); c.request('GET', '/api/events'); r = c.getresponse()
    def event():
        while True:
            line = r.readline(); ok(line, 'the event stream closed')
            if line.startswith(b'data: '): return json.loads(line[6:])
    try:
        ok(r.status == 200 and r.getheader('Content-Type') == 'text/event-stream', f'/api/events gave {r.status} {r.getheader("Content-Type")}')
        first = event(); ok('rev' in first and 'job' in first, f'first event: {first}')
        s = call('/api/rate', dict(ids=[T.ids['grey.png']], rating=1)); ok(s['rev'] > first['rev'], 'a POST did not raise rev in its answer')
        try: ok(event()['rev'] > first['rev'], 'rev in the stream did not rise after a POST')
        except TimeoutError: raise AssertionError('no event within 10 s of a POST')
    finally: c.close()


# ---- 3. pictures: export and /img ---------------------------------------------------------------

@check
def export_never_overwrites_and_renders_repeat():
    a, b = T.ids['chart.png'], T.ids['chart2.png']                     # the same picture under two names; grain is on
    call('/api/edit', dict(ids=[a, b], look=dict(film=FILM)))
    fa, fb = export([a, b]); T.whole = fa
    ok(fa.name == 'chart__kodak-portra-400-kodak-portra-endura.png' and fb.name == 'chart2__kodak-portra-400-kodak-portra-endura.png', f'export names: {fa.name}, {fb.name}')
    pa, pb = read_png(fa), read_png(fb); T.whole_pic = pa
    ok((pa.w, pa.h) == (300, 200), f'export is {pa.w}x{pa.h}, the fixture is 300x200')
    ok(pa.v == pb.v, 'the same picture and look rendered twice is not pixel-identical')
    before = fa.read_bytes(); again, = export([a])
    ok(again.name == 'chart__kodak-portra-400-kodak-portra-endura-2.png' and fa.read_bytes() == before, f'a second export should be "-2" and leave the first alone, got {again.name}')
    ok(read_png(again).v == pa.v, 'exporting the same photo again gave other pixels')
    ok('格式' in refused('/api/export', dict(ids=[a], format='gif', out=str(T.out))) and '没有选照片' in refused('/api/export', dict(ids=[], out=str(T.out))), 'a bad export request was accepted')


@check
def export_crop_is_that_part_of_the_whole():
    a = T.ids['chart.png']
    call('/api/edit', dict(ids=[a], patch=dict(crop=[.1, .1, .5, .5])))            # 30,20 150x100 on the 300x200 fixture
    f, = export([a]); p = read_png(f)
    ok((p.w, p.h) == (150, 100), f'cropped export is {p.w}x{p.h}, expected 150x100')
    ok(p.v == T.whole_pic.crop(30, 20, 150, 100).v, 'the cropped export is not pixel-identical to that part of the uncropped one')


@check
def export_long_edge_and_border():
    a = T.ids['chart.png']                                                         # still cropped to 150x100
    f, = export([a], long_edge=120); p = read_png(f); ok((p.w, p.h) == (120, 80), f'long edge 120 gave {p.w}x{p.h}')
    f, = export([a], long_edge=120, border=10); p = read_png(f)                    # 10% of 120 = 12 px on every side
    ok((p.w, p.h) == (144, 104), f'long edge 120 with a 10% border gave {p.w}x{p.h}, expected 144x104')
    edge = p.row(0).v + p.row(11).v + p.row(92).v + p.crop(0, 0, 12, p.h).v + p.crop(132, 0, 12, p.h).v
    ok(min(edge) > .995, 'the border is not white'); ok(mean(p.crop(12, 12, 120, 80).v) < .9, 'the picture inside the border is missing')
    call('/api/edit', dict(ids=[a], look=None)); f, = export([a]); ok(f.name == 'chart__original.png', f'a photo without a look should export as original, got {f.name}')


@check
def export_with_a_photo_that_is_gone():
    d = T.dir / 'export-gone'; d.mkdir(); out = T.dir / 'out-gone'
    for n in ('stay.png', 'leave.png'): write_png(d / n, 30, 20, bytes([110]) * (30 * 20 * 3))
    s = call('/api/import', dict(paths=[str(d)])); stay, leave = (next(x['id'] for x in s['assets'] if x['name'] == n) for n in ('stay.png', 'leave.png'))
    try:
        (d / 'leave.png').rename(d / 'moved.bak')
        call('/api/export', dict(ids=[leave, stay, 987654], out=str(out), format='png', long_edge=0, border=0, p3=False)); j = job('export', 30)
        ok(j and (j['total'], j['done'], len(j['files'])) == (3, 3, 1) and len(j['failed']) == 2, f'a missing file and a photo that is no longer in the project should each fail alone and the job end: {j}')
        ok(any('找不到文件' in f for f in j['failed']) and any('没有这张照片' in f for f in j['failed']), f'the failures should say what is missing: {j["failed"]}')
        call('/api/export', dict(ids=[stay], out=str(out), format='png', long_edge=0, border=0, p3=False)); ok(not job('export', 30)['failed'], 'the next export should start: the job must not be left running')
    finally: call('/api/remove', dict(ids=[stay, leave]))


@check
def export_names_say_which_file():
    a = T.ids['chart.png']; d = T.dir / 'twins'; d.mkdir(); out = T.dir / 'out-names'            # chart.png has no look by now
    def names(ids):
        call('/api/export', dict(ids=ids, out=str(out), format='png', long_edge=0, border=0, p3=False)); j = job('export')
        ok(not j['failed'], f'export failed: {j["failed"]}'); return j['total'], [Path(f).name for f in j['files']]
    ok(names([a, a]) == (1, ['chart__original.png']), 'a photo named twice in one export should be exported once, under its plain name')
    write_png(d / 'a.png', 30, 20, bytes([110]) * (30 * 20 * 3)); film(d / 'a.png', '-o', d / 'a.jpg', '--no-film', '--no-auto-exposure')
    s = call('/api/import', dict(paths=[str(d)])); png, jpg = (next(x['id'] for x in s['assets'] if x['name'] == n) for n in ('a.png', 'a.jpg'))
    try:
        ok(names([png, jpg]) == (2, ['a-png__original.png', 'a-jpg__original.png']), 'a.png and a.jpg exported together should carry their extensions')
        _, alone = names([jpg]); ok(alone == ['a-jpg__original-2.png'], f'a.jpg exported without its twin should still say jpg and never overwrite, got {alone}')
        call('/api/edit', dict(ids=[png], look=dict(film=FILM))); _, one = names([png])
        ok(one == ['a-png__kodak-portra-400-kodak-portra-endura.png'], f'an edited twin exported as {one}')
    finally: call('/api/remove', dict(ids=[png, jpg]))


@check
def previews_are_never_cropped():
    a = T.ids['chart.png']; p = shot(a, look(crop=[.1, .1, .5, .5])); ok((p.w, p.h) == (300, 200), f'a preview of a cropped look is {p.w}x{p.h}')
    o = shot(a, None); ok((o.w, o.h) == (300, 200) and o.px(299, 10)[0] > o.px(0, 10)[0] + .5, 'the plain preview is not the fixture')


@check
def finishing_controls_move_the_picture():
    a = T.ids['chart.png']
    names = ['base', 'shadows', 'highlights', 'contrast', 'saturation', 'bw', 'vignette', 'angle']
    looks = [look(), look({'finish.shadows': .6}), look({'finish.highlights': .8}), look({'finish.contrast': 1.4}), look({'finish.saturation': 0}),
             look({'finish.bw': True}), look({'finish.vignette': 1}), look({'finish.angle': 5})]
    P = dict(zip(names, par(lambda L: shot(a, L), looks))); base = P['base']; bl = base.luma()
    for n, p in P.items(): ok((p.w, p.h) == (base.w, base.h), f'{n} changed the size to {p.w}x{p.h}')
    dark = [k for k, v in enumerate(bl) if v < .25]; bright = [k for k, v in enumerate(bl) if v > .7]
    ok(len(dark) > 500 and len(bright) > 500, f'the fixture should render with dark and bright parts, got {len(dark)} and {len(bright)} pixels')
    def part(p, idx): l = p.luma(); return mean(l[k] for k in idx)
    ok(part(P['shadows'], dark) > part(base, dark) + .01, f'shadows +0.6 should lift the dark pixels: {part(base, dark):.3f} -> {part(P["shadows"], dark):.3f}')
    ok(part(P['highlights'], bright) < part(base, bright) - .01, f'highlights 0.8 should lower the bright pixels: {part(base, bright):.3f} -> {part(P["highlights"], bright):.3f}')
    ok(std(P['contrast'].luma()) > std(bl) + .01, f'contrast 1.4 should spread the tones: {std(bl):.3f} -> {std(P["contrast"].luma()):.3f}')
    spread = lambda p: mean(max(p.v[k:k + 3]) - min(p.v[k:k + 3]) for k in range(0, len(p.v), 3))
    ok(spread(base) > .05, 'the base render has no colour to remove')
    for n in ('saturation', 'bw'): ok(spread(P[n]) < .012, f'{n} should give equal channels, the mean channel spread is {spread(P[n]):.3f}')
    drop = lambda x, y: mean(base.crop(x, y, 24, 24).luma()) - mean(P['vignette'].crop(x, y, 24, 24).luma())
    corners, centre = mean([drop(276, 0), drop(0, 176), drop(276, 176)]), drop(138, 88)
    ok(corners > centre + .02, f'vignette should darken the corners more than the centre: corners -{corners:.3f}, centre -{centre:.3f}')
    ok(mean(abs(x - y) for x, y in zip(P['angle'].v, base.v)) > .01, 'angle 5 did not change the pixels')


@check
def exposure_moves_brightness():
    a = T.ids['grey.png']; lo, hi = par(lambda L: shot(a, L), [look(ev=-1), look(ev=1)])
    ok(mean(hi.luma()) > mean(lo.luma()) + .05, f'ev +1 should be brighter than ev -1: {mean(lo.luma()):.3f} vs {mean(hi.luma()):.3f}')


@check
def film_simulation_luts_are_looks():
    """a Fujifilm Film Simulation LUT is chosen like a film: listed when its file is there, a look without paper, scanner or film controls,
    and rendered as F-Log2 in F-Gamut through the LUT (tools/filmlab/fujilut.py is the same thing in Python; measured against X-T5 JPEGs)"""
    sims = [f for f in call('/api/state')['films'] if f.get('sim')]; g = T.ids['grey.png']; c = T.ids['chart.png']
    ok([f['id'] for f in sims] == ['fujisim_provia', 'fujisim_acros'] and all(f['group'] == '富士模拟' for f in sims), f'the two LUTs in the library should be two simulations: {sims}')
    before = asset(g)['edit']
    call('/api/edit', dict(ids=[g], look=dict(film='fujisim_provia', ev=.5, mm=60, scan=True, print='kodak_portra_endura', p={'film_render.grain.active': False, 'finish.contrast': 1.2})))
    e = asset(g)['edit']; ok(e == dict(film='fujisim_provia', sim=True, ev=.5, p={'finish.contrast': 1.2}), f'a simulation keeps only its exposure and the finishing controls: {e}')
    f, = export([g]); ok(f.name == 'grey__fujisim-provia.png', f'export name: {f.name}')
    call('/api/edit', dict(ids=[g], patch=dict(film=FILM))); e = asset(g)['edit']
    ok(e['film'] == FILM and 'sim' not in e and e['print'] == 'kodak_portra_endura' and e['mm'] == 35, f'from a simulation to a stock: {e}')
    call('/api/edit', dict(ids=[g], look=before))
    d = call('/api/defaults?look=' + urllib.parse.quote(json.dumps(dict(film='fujisim_provia')))); ok(d['ev'] == 0 and d.get('film_render.grain.active') is None, f'a simulation has no film defaults: ev {d["ev"]}')
    # grey 110/255 is 0.1559 in linear light; F-Log2 of that is 0.245281 * log10(5.555556 * 0.1559 + 0.064829) + 0.384316 = 0.3767, and one stop more 0.4469
    want = lambda x: .245281 * math.log10(5.555556 * x + .064829) + .384316; lin = ((110 / 255 + .055) / 1.055) ** 2.4
    flat, up, mono, colour = par(lambda L: shot(*L), [(g, dict(film='fujisim_provia')), (g, dict(film='fujisim_provia', ev=1)), (c, dict(film='fujisim_acros')), (c, dict(film='fujisim_provia'))])
    for pic, x, name in ((flat, lin, 'as shot'), (up, lin * 2, '+1 EV')):
        ok(abs(mean(pic.v) - want(x)) < .006 and std(pic.v) < .004, f'F-Log2 of a grey card {name} should be {want(x):.4f}, the picture is {mean(pic.v):.4f}')
    spread = lambda p: mean(max(p.v[i:i + 3]) - min(p.v[i:i + 3]) for i in range(0, len(p.v), 3))
    ok(spread(mono) < .012 < .05 < spread(colour), f'the grey LUT should give equal channels and the other keep the colours: {spread(mono):.3f}, {spread(colour):.3f}')
    ok('没有这种胶片' in refused('/api/edit', dict(ids=[g], look=dict(film='fujisim_velvia'))), 'a simulation without its LUT file was accepted')
    return f'grey card {mean(flat.v):.4f} (F-Log2 {want(lin):.4f})'


# ---- 4. RAW, when one is around -----------------------------------------------------------------

def raws():
    env = os.environ.get('FILMLAB_SELFTEST_RAW')
    found = [p for p in (env.split(os.pathsep) if env else RAW_DEFAULTS) if Path(p).is_file()]
    if not found: raise Skip('no RAW file: set FILMLAB_SELFTEST_RAW=/path/to/file.ARW' + (f' ({env} does not exist)' if env else ''))
    return found


def first_row_is_clean(p, what):
    """a coloured line at the top shows as a jump in colour between row 0 and row 6 that rows 6 and 12 do not have
    (at 440 px the line bleeds into rows 1 and 2, so row 2 is too close to compare with)"""
    def tint(y): r = p.row(y); return mean(r.channel(0)) - mean(r.channel(1)), mean(r.channel(2)) - mean(r.channel(1))
    def gap(a, b): return max(abs(x - y) for x, y in zip(tint(a), tint(b)))
    ok(gap(0, 6) < max(.02, 3 * gap(6, 12)), f'{what}: row 0 differs in colour from row 6 by {gap(0, 6):.3f} (rows 6 and 12: {gap(6, 12):.3f})')


@check
def raw_previews():
    files = raws(); T.raw_assets = call('/api/import', dict(paths=files, new=True))['assets']
    try: par(raw_preview, list(enumerate(files)))
    finally: call('/api/project', dict(id=T.project))            # back to the fixture project for the checks below
    return f'{len(files)} file(s)'


def raw_preview(item):
    n, path = item
    a = next(x for x in T.raw_assets if x['path'] == path); name = a['name']; ok(a['raw'], f'{name} is not marked as RAW')
    t = time.time(); p = shot(a['id'], look()); took = time.time() - t
    ok(max(p.w, p.h) == 440, f'{name}: the small preview is {p.w}x{p.h}'); ok(took < 30, f'{name}: a 440 px preview took {took:.1f} s')
    first_row_is_clean(p, f'{name} at 440 px')
    f = T.dir / 'shots' / f'raw700-{n}.png'; film(path, '-o', f, '--film', FILM, '--long-edge', 700, '--no-grain'); q = read_png(f)
    ok(max(q.w, q.h) == 700, f'{name}: --long-edge 700 gave {q.w}x{q.h}'); first_row_is_clean(q, f'{name} at 700 px')
    lum = .3 if (a['meta'].get('iso') or 0) >= 800 else 0; nr = {'raw.colorNoiseReduction': .5, 'raw.luminanceNoiseReduction': lum}
    d = call(f'/api/defaults?id={a["id"]}&look=' + urllib.parse.quote(json.dumps(look())))
    ok({k: d[k] for k in nr} == nr, f'{name} (ISO {a["meta"].get("iso")}): default noise reduction should be {nr}, got {d["raw.colorNoiseReduction"]}, {d["raw.luminanceNoiseReduction"]}')
    off = shot(a['id'], look({k: 0 for k in nr}))
    ok(shot(a['id'], look(nr)).v == p.v, f'{name}: the default preview is not the one with noise reduction {nr}'); ok(off.v != p.v, f'{name}: the default preview has no noise reduction')
    ok(shot(a['id'], look({'raw.noiseReduction': 0})).v == off.v, f'{name}: the old raw.noiseReduction key no longer works')
    patch = T.dir / f'ref-nr-{n}.json'; patch.write_text(json.dumps(dict(raw={k[4:]: v for k, v in nr.items()}))); plain = ['-o', T.dir / 'shots' / f'ref-{n}.jpg', '--long-edge', 440, '--no-film', '--no-auto-exposure']
    ref = shot(a['id'], None); film(path, *plain, '--params', patch); same = read_jpg(plain[1]); film(path, *plain); bare = read_jpg(plain[1])
    ok(ref.v == same.v and ref.v != bare.v, f'{name}: the image before film should be decoded with the same noise reduction')
    warm = shot(a['id'], look({'wb.temp': 1500})); rb = lambda x: mean(x.channel(0)) / max(mean(x.channel(2)), 1e-6)
    ok(rb(warm) > rb(p) * 1.03, f'{name}: wb.temp +1500 should be warmer, red/blue went {rb(p):.3f} -> {rb(warm):.3f}')


@check
def dxo_linear_dng_keeps_shadows_and_loses_its_rim():
    path = os.environ.get('FILMLAB_SELFTEST_DXO', DXO_DEFAULT)
    if not Path(path).is_file(): raise Skip(f'no DxO DNG at {path}: set FILMLAB_SELFTEST_DXO')
    plain = ['--no-film', '--no-auto-exposure', '--ev', 3, '--long-edge', 900]; whole, cut = T.dir / 'shots' / 'dxo.png', T.dir / 'shots' / 'dxo-trim.png'
    par(lambda x: film(path, '-o', x[0], *plain, *x[1]), [(whole, []), (cut, ['--trim', DXO_TRIM])]); u, t = read_png(whole), read_png(cut)
    # Apple's decoder subtracts a shadow bias before exposure; on a linear DNG with zero black that left the darkest 3% at exact 0 at any EV
    black = mean(1 if r + g + b == 0 else 0 for r, g, b in zip(t.channel(0), t.channel(1), t.channel(2)))
    ok(black < .002, f'{100 * black:.1f}% of the frame decodes to exact black at +3 EV: shadows are cut off')
    edge = lambda p: min(mean(a.luma()) / max(mean(b.luma()), 1e-6) for a, b in ((p.crop(0, 0, 1, p.h), p.crop(12, 0, 1, p.h)), (p.crop(p.w - 1, 0, 1, p.h), p.crop(p.w - 13, 0, 1, p.h)), (p.row(0), p.row(12)), (p.row(p.h - 1), p.row(p.h - 13))))
    ok(edge(u) < .7, f'this file has no dark rim (outer row or column is {edge(u):.2f} of the 12th): not a DxO DNG?'); ok(edge(t) > .75, f'--trim {DXO_TRIM} left a dark rim: outer row or column is {edge(t):.2f} of the 12th')
    try:
        a = next(x for x in call('/api/import', dict(paths=[path], new=True))['assets'] if x['path'] == path)
        ok('DxO' in a['meta'].get('software', ''), f'import did not keep EXIF Software: {a["meta"]}')
        p = shot(a['id'], None); q = shot(a['id'], look())
        ok(425 <= max(p.w, p.h) < 440 and (p.w, p.h) == (q.w, q.h), f'the daemon should trim a DxO file in both renders: {p.w}x{p.h} before film, {q.w}x{q.h} after'); ok(edge(p) > .75, f'the preview before film still has the rim: {edge(p):.2f}')
    finally: call('/api/project', dict(id=T.project))
    return f'exact black {100 * black:.2f}%, rim {edge(u):.2f} -> {edge(t):.2f}'


# ---- 5. colour matching -------------------------------------------------------------------------

@check
def colour_matching_gets_closer():
    try: import numpy, PIL  # noqa: F401
    except ImportError: raise Skip('numpy or Pillow is not installed')
    lightcraft()                                                # the candidates are version 2 looks: no film, or a film, and the develop tools
    a = T.ids['chart2.png']
    call('/api/edit', dict(ids=[a], look=None))
    ref = T.dir / 'ref.jpg'            # the same picture on another stock, warmer and brighter: a target that can be reached
    q = urllib.parse.urlencode(dict(id=a, size='sm', look=json.dumps(dict(film='kodak_ektar_100', ev=.5, p={**QUIET, 'finish.saturation': 1.5}))))
    ref.write_bytes(call('/img?' + q, raw=True))
    call('/api/match', dict(ids=[a], ref=str(ref))); j = job('ai')
    ok(not j['failed'], f'match failed: {j["failed"]}')
    m = re.search(r'从 ([\d.]+) 降到 ([\d.]+)', j['say']); ok(m, f'no distances in: {j["say"]}')
    before, after = float(m.group(1)), float(m.group(2))
    ok(after < before, f'the distance went from {before} to {after}')
    ok(asset(a)['edit'], 'match did not leave an edit on the photo'); ok(call('/api/state')['chat'][-1]['text'] == j['say'], 'the result is not in the conversation')
    call('/api/match', dict(ids=[a], ref=str(T.dir / 'none.jpg'))); ok('找不到参考图' in ' '.join(job('ai')['failed']), 'a missing reference was not reported')
    return f'distance {before} -> {after}'


# ---- 6. checks ----------------------------------------------------------------------------------

@check
def check_rules_on_made_up_frames():
    try: import numpy as np; from PIL import Image
    except ImportError: raise Skip('numpy or Pillow is not installed')
    sys.path.insert(0, str(HERE)); from lab.check import judge, measure, worst
    y, x = np.mgrid[:240, :360]; rng = np.random.default_rng(1)            # a sky that fades down to a textured, greenish ground
    base = np.where(y[..., None] < 120, 200 - y[..., None] * .5 + np.array([-10, 0, 14]), np.array([96, 110, 70]) + rng.normal(0, 14, (240, 360, 1))).clip(0, 255)
    pic = lambda a: Image.fromarray(a.clip(0, 255).astype('uint8')); O = pic(base)
    def levels(a, box=None): m = measure(O, pic(a), box); r = judge(m); return {**{k['id']: k['level'] for k in r}, 'worst': worst(r)}, r, m
    v, r, _ = levels(base * 1.04 + 2)
    ok(v['worst'] == 'ok' and v['subject'] == v['cutout'] == 'na' and all('没有识别到主体' in k['text'] for k in r if k['level'] == 'na'), f'a clean frame without a subject box: {v}')
    v, _, m = levels((base - 135) * 1.6); ok(v['black'] == 'warn' and m['black'] > 40 and v['white'] == 'ok', f'a crushed frame: {v}, black {m["black"]}')
    v, _, m = levels(np.where(base < 150, 13 + (base - 96) * .03, base)); ok(v['black'] == 'warn' and m['black'] < 1 and m['lost'] > 30, f'shadows blocked at paper black, above luma 2: {v}, black {m["black"]}, lost {m["lost"]}')
    g = base.mean(2, keepdims=True); paper = pic(np.where(g < 130, 14, np.where(g > 170, 216, base))); m0, m1 = measure(O, paper), measure(O, paper, film=True)       # a print: black at 14, white at 216
    ok(m0['black'] == m0['white'] == 0 and m1['black'] > 30 and m1['white'] > 20 and m1['black0'] == m0['black0'], f'tones piled at paper black and paper white count with a film only: {m0["black"]}, {m0["white"]} without, {m1["black"]}, {m1["white"]} with')
    dull = np.minimum(base * 1.6, 215); a0, a1 = judge(measure(pic(base * 1.6), pic(dull))), judge(measure(pic(base * 1.6), pic(dull), film=True)); tone = lambda r: next(k['level'] for k in r if k['id'] == 'tone')
    ok(tone(a0) == 'warn' and tone(a1) == 'ok', f'a white that went grey is a warning without a film and the paper\'s white with one: {tone(a0)}, {tone(a1)}')
    v, _, m = levels(base * 2.2); ok(v['white'] == 'warn' and m['white'] > 40 and v['black'] == 'ok', f'a blown frame: {v}, white {m["white"]}')
    v, _, m = levels(base + np.array([0, 0, 60])); ok(v['cast'] == 'bad' and v['worst'] == 'bad', f'a strong blue cast: {v}, cast {m["cast"]}')
    v, _, m = levels(base * 1.3); ok(v['cast'] == 'ok', f'more of the same colour is not a cast: {v}, cast {m["cast"]}')
    v, _, m = levels(base * .2); ok(v['light'] == 'bad', f'a frame that fell to black: {v}, light {m["light"]}')
    v, _, m = levels(base + rng.normal(0, 16, base.shape[:2] + (1,))); ok(v['noise'] == 'warn' and v['sharp'] == 'ok', f'a noisy frame: {v}, noise {m["noise"]}')
    v, _, m = levels(np.asarray(O.resize((90, 60)).resize((360, 240)), float)); ok(v['sharp'] == 'warn', f'a soft frame: {v}, sharp {m["sharp"]}')
    box = [.4, .55, .6, .9]; lit = base.copy(); lit[132:216, 144:216] *= 8                   # the subject lifted three stops, nothing else
    v, _, m = levels(lit, box); ok(v['cutout'] == 'bad' and abs(m['sep'] - 3) < .4, f'a subject lifted three stops: {v}, sep {m.get("sep")}')
    v, _, m = levels(base * 1.04, box); ok(v['cutout'] == v['subject'] == 'ok' and v['worst'] == 'ok', f'a clean frame with a subject box: {v}')
    # skin under a person mask: a face lifted until its red channel is at the top is a warning that names the mask's whites; only with a person mask
    face = base.copy(); face[132:216, 144:216] = np.array([200, 160, 135]) + rng.normal(0, 5, (84, 72, 1)); F = pic(face); up = face.copy(); up[132:216, 144:216] *= 1.32
    rule = lambda a, person: {k['id']: k for k in judge(measure(F, pic(a), box, person=person))}
    s = rule(up, True); ok(s['skin']['level'] == 'warn' and '白色' in s['skin']['text'] and '羽毛' not in s['subject']['text'], f'skin lifted to the top of the red channel: {s.get("skin")}, {s["subject"]["text"]}')
    ok('skin' not in rule(up, False) and rule(face * 1.1, True)['skin']['level'] == 'ok', 'the skin rule fired without a person mask, or on a small lift')


@check
def check_api_and_cli():
    try: import numpy, PIL  # noqa: F401
    except ImportError: raise Skip('numpy or Pillow is not installed')
    a, b = T.ids['chart.png'], T.ids['chart2.png']; q = lambda L: urllib.parse.quote(json.dumps(L))
    call('/api/edit', dict(ids=[a, b], look=None))
    r = call(f'/api/check?id={a}'); c = r['checks'][0]
    ok('机器只能拦明显的问题' in r['note'] and c['level'] == 'ok' and c['rules'] == [] and c['name'] == 'chart.png', f'a photo without a look: {r}')
    c = call(f'/api/check?id={a}&look={q(look())}')['checks'][0]; ids = [k['id'] for k in c['rules']]
    ok(ids == ['black', 'white', 'tone', 'light', 'cast', 'dense', 'noise', 'sharp', 'subject', 'cutout'] and c['level'] != 'bad', f'a plain look on the chart: {c["level"]} {ids}')
    ok(asset(a)['edit'] is None, 'checking a look saved it')
    top = call(f'/api/check?id={a}&look={q(look(crop=[0, 0, 1, .5]))}')['checks'][0]['m']          # the grey ramp only: no colour
    ok(top['dense'] != c['m']['dense'] and abs(top['med0'] - c['m']['med0']) > 2, f'the crop was not measured: {top} against {c["m"]}')
    boxed = call(f'/api/check?id={a}&look={q(look())}&box=.3,.3,.7,.7')['checks'][0]
    ok(all(k['level'] != 'na' for k in boxed['rules']) and 'sep' in boxed['m'], f'a subject box did not turn the subject rules on: {boxed["rules"][-2:]}')
    ok('box' in refused(f'/api/check?id={a}&box=.7,.3,.3,.7'), 'a subject box that is inside out was accepted')
    call('/api/edit', dict(ids=[b], look=look())); call('/api/edit', dict(ids=[a], look=look(ev=-3)))          # three stops under: the frame falls to black
    cs = call(f'/api/check?ids={b},{a}')['checks']; dark = cs[0]
    ok([k['id'] for k in cs] == [a, b] and dark['level'] == 'bad' and cs[1]['level'] != 'bad', f'worst first: {[(k["id"], k["level"]) for k in cs]}')
    ok(any(k['id'] == 'light' and k['level'] == 'bad' and '曝光' in k['text'] for k in dark['rules']), f'the dark look: {[k for k in dark["rules"] if k["level"] != "ok"]}')
    env = {**os.environ, 'FILMLAB_HOME': str(T.dir / 'home'), 'FILMLAB_CACHE': str(T.dir / 'cache')}; cli = lambda *args: subprocess.run([sys.executable, str(HERE / 'filmlab'), *args], env=env, capture_output=True, text=True)
    r = cli('check', 'chart*.png'); first = r.stdout.splitlines()[0]
    ok(r.returncode == 1 and first.startswith('问题') and 'chart.png' in first and '周围有光' in r.stdout and '机器只能拦明显的问题' in r.stderr, f'filmlab check: exit {r.returncode}\n{r.stdout}{r.stderr}')
    r = cli('check', 'chart2.png'); ok(r.returncode == 0, f'filmlab check on a photo without a problem: exit {r.returncode} {r.stdout}{r.stderr}')
    r = cli('export', 'chart*.png', '--format', 'png', '--out', str(T.out / 'checked'))           # it says so and exports anyway
    ok(r.returncode == 0 and '2 张里有 1 张检查出问题' in r.stderr and 'chart.png' in r.stderr and len(list((T.out / 'checked').glob('*.png'))) == 2, f'filmlab export with a problem: exit {r.returncode}\n{r.stdout}{r.stderr}')
    call('/api/edit', dict(ids=[a, b], look=None))
    gone = T.dir / 'gone' / 'gone.png'; gone.parent.mkdir(); shutil.copy(T.fix / 'chart.png', gone)          # a photo whose file went away cannot be checked: that is not a pass
    g = next(x['id'] for x in call('/api/import', dict(paths=[str(gone)]))['assets'] if x['name'] == 'gone.png'); call('/api/edit', dict(ids=[g], look=look())); gone.unlink()
    r = cli('check', 'gone.png'); ok(r.returncode == 2 and r.stdout.startswith('没查成'), f'filmlab check on a photo that cannot be checked: exit {r.returncode}\n{r.stdout}{r.stderr}')
    call('/api/remove', dict(ids=[g]))
# ---- 7. mattes (filmlab-matte), on their own: the daemon does not call it yet -------------------

def matte(*args):
    """exit code, the JSON on stdout, the one line on stderr"""
    if not MATTE.exists(): raise Skip(f'{MATTE} is missing; build the package first')
    r = subprocess.run([str(MATTE), *map(str, args)], capture_output=True, text=True)
    try: j = json.loads(r.stdout) if r.stdout.strip() else None
    except ValueError: raise AssertionError(f'filmlab-matte {" ".join(map(str, args))}: stdout is not JSON: {r.stdout[:200]}')
    return r.returncode, j, r.stderr.strip()


def overlap(a, b):
    i = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i)


@check
def matte_finds_a_disc():
    w, h, cx, cy, r = 600, 400, 330, 180, 90; disc = T.fix / 'disc.png'; want = [(cx - r) / w, (cy - r) / h, (cx + r) / w, (cy + r) / h]
    write_png(disc, w, h, bytes(c for y in range(h) for x in range(w) for c in ((235, 225, 200) if (x - cx) ** 2 + (y - cy) ** 2 <= r * r else (28, 30, 34))))
    out = T.dir / 'shots' / 'matte.png'; code, j, err = matte('subject', disc, '-o', out)
    ok(code == 0 and j, f'subject on a bright disc: exit {code} {err} {j and j["warnings"]}')
    ok(all(k in j for k in ('kind', 'algorithm', 'macos_build', 'input', 'output', 'instances', 'chosen', 'coverage', 'seconds', 'warnings')), f'keys missing from the JSON: {sorted(j)}')
    ok(j['algorithm'] == 'vision-fg-2pass/1' and j['input']['width'] == w and len(j['instances']) == 1 and j['chosen'] == [1], f'unexpected description: {j}')
    ok(all(abs(a - b) < .03 for a, b in zip(j['box'], want)), f'the disc is at {[round(v, 3) for v in want]}, the matte box is {j["box"]}')
    m = read_png(out); ok((m.w, m.h) == (w, h), f'the matte is {m.w}x{m.h}'); v = m.channel(0)
    ok(v[cy * w + cx] > .98 and v[10 * w + 10] < .02, 'the matte is not white on the disc and black in the corner')
    ok(abs(mean(v) - j['coverage']) < .002, f'coverage says {j["coverage"]}, the file has {mean(v):.4f}')
    inv = T.dir / 'shots' / 'matte-inv.png'; code, ji, err = matte('subject', disc, '-o', inv, '--invert'); ok(code == 0, f'--invert: exit {code} {err}')
    ok(max(abs(a + b - 1) for a, b in zip(v, read_png(inv).channel(0))) < .005 and abs(ji['coverage'] + j['coverage'] - 1) < .001, '--invert is not the complement')
    code, jc, err = matte('subject', disc, '-o', T.dir / 'shots' / 'matte-choke.png', '--choke', .02); ok(code == 0 and jc['coverage'] < j['coverage'] * .9, f'--choke 0.02 should shrink the matte: {j["coverage"]} -> {jc and jc.get("coverage")}')
    code, jp, err = matte('subject', disc, '--pick', '0.05,0.05'); ok(code == 2 and jp['instances'] and 'under --pick' in ' '.join(jp['warnings']), f'--pick on the background: exit {code} {jp and jp["warnings"]}')
    code, jp, err = matte('subject', disc, '--pick', f'{cx / w},{cy / h}'); ok(code == 0 and jp['chosen'] == [1], f'--pick on the disc: exit {code}')
    return f'box {j["box"]}, {j["seconds"]} s'


@check
def matte_finds_nothing_on_flat_grey():
    out = T.dir / 'shots' / 'matte-grey.png'
    for kind in ('subject', 'person', 'sky'):
        code, j, err = matte(kind, T.fix / 'grey.png', '-o', out)
        ok(code == 2 and j and j['warnings'] and not out.exists(), f'{kind} on flat grey: exit {code}, warnings {j and j["warnings"]}, file written: {out.exists()}')
    code, j, err = matte('subject', T.fix / 'notes.txt', '-o', out); ok(code == 1 and err.startswith('filmlab-matte: ') and '\n' not in err, f'a text file: exit {code}, stderr {err!r}')


@check
def matte_finds_the_sky_over_a_horizon():
    w, h = 600, 400; f = T.fix / 'horizon.png'            # blue sky getting paler down to a dark, speckled ground at 55%
    def px(x, y):
        if y < 220: return (90 + y // 4, 140 + y // 4, 215)
        g = 40 + (x * 37 + y * 91) % 40; return (g, g + 10, g // 2)
    write_png(f, w, h, bytes(c for y in range(h) for x in range(w) for c in px(x, y)))
    code, j, err = matte('sky', f, '-o', T.dir / 'shots' / 'matte-sky.png'); ok(code == 0, f'sky over a clear horizon: exit {code} {err} {j and j["warnings"]}')
    ok(abs(j['box'][3] - .55) < .02 and abs(j['coverage'] - .55) < .02 and j['confidence'] > .9, f'the sky ends at 0.55: box {j["box"]}, coverage {j["coverage"]}, confidence {j["confidence"]}')


@check
def matte_agrees_with_the_stored_eagle_box():
    if not Path(EAGLE).is_file(): raise Skip(f'{EAGLE} is not there')
    code, j, err = matte('subject', EAGLE); ok(code == 0, f'exit {code} {err}')
    ok(overlap(j['box'], EAGLE_BOX) > .8, f'the eagle is at {EAGLE_BOX}, the matte box is {j["box"]}')
    return f'overlap {overlap(j["box"], EAGLE_BOX):.2f}, {j["seconds"]} s'


# ---- 8. the develop engine: LightCraft after solbe-film ------------------------------------------

def lightcraft():
    """the engine report; a check that needs LightCraft is skipped with one clear line when it is not built"""
    e = call('/api/engine')['develop']
    if not e['available']: raise Skip(f'LightCraft cannot be used ({e["path"]} is not built, or is not filmlab\'s fork; `filmlab engine` says which and how to build it)')
    return e


def legacy_render(src, dst, L, *more):
    """how a version 1 look was rendered before LightCraft came in, written out here so that a change in lab/ cannot move it"""
    patch = dict(params={}, raw={}, wb={}, finish={})
    for k, v in L['p'].items():
        head, _, rest = k.partition('.')
        if head in ('raw', 'wb', 'finish'): patch[head][rest] = v
        else:
            d = patch['params']; *parents, leaf = k.split('.')
            for part in parents: d = d.setdefault(part, {})
            d[leaf] = v
    f = T.dir / 'legacy.json'; f.write_text(json.dumps({k: v for k, v in patch.items() if v}))
    film(src, '-o', dst, '--film', L['film'], *(['--scan', '--scanner', L['scanner']] if L['scan'] else ['--print', L['print']]), '--ev', L['ev'], '--film-mm', L['mm'],
         '--params', f, *(['--crop', ','.join(map(str, L['crop']))] if L.get('crop') else []), *more)


def dev(p=None, **kw): return dict(v=2, film=None, p=p or {}, **kw)


def swatch(p, k): return p.crop(k * 50 + 10, 125, 30, 50)            # the k-th colour patch of the chart: red, green, blue, yellow, skin, light blue


def chroma(p): return mean(max(p.v[k:k + 3]) - min(p.v[k:k + 3]) for k in range(0, len(p.v), 3))


def apart(a, b): return mean(abs(x - y) for x, y in zip(a.v, b.v))


@check
def engines_are_reported():
    e = call('/api/engine'); s = call('/api/state')
    ok(e['film']['available'] and e['film']['path'] == str(BIN) and e['film']['built'], f'solbe-film is reported wrongly: {e["film"]}')
    d = e['develop']; ok(d['path'] and d['config'].startswith(str(T.dir / 'home')), f'LightCraft must keep its settings inside FILMLAB_HOME, got {d["config"]}')
    ok((d['missing'] is None) == d['available'] and (s['lightcraft'] is None) == d['available'], 'the engine report and the state disagree on whether LightCraft is there')
    ok(d['available'] or 'cargo build' in d['missing'], f'the message for a missing LightCraft does not say how to build it: {d["missing"]}')
    sys.path.insert(0, str(HERE)); from lab.engine import FLAG, FRAME, problem             # a LightCraft without the fork's changes must be refused: it would develop a RAW as a finished picture, or put the vignette off the crop
    fake = T.dir / 'upstream-lightcraft-cli'; fake.write_bytes(b'#!/bin/sh\necho lightcraft-cli 0.11.0\n'); why = problem(fake) or ''
    ok(FLAG in why and 'cargo build' in why, f'a LightCraft build without {FLAG} should be refused with the reason, got: {why!r}')
    fake.write_bytes(b'... ' + FLAG.encode() + b' ...'); time.sleep(.01); why = problem(fake) or ''; ok(FRAME in why and FLAG not in why, f'a fork built before {FRAME} should be refused with the reason, got: {why!r}')
    fake.write_bytes(b'... ' + FLAG.encode() + b' ' + FRAME.encode() + b' ...'); time.sleep(.01); ok(problem(fake) is None, 'a build that has both changes was refused')
    return f'LightCraft {d["version"]}' if d['available'] else 'LightCraft is not built'


@check
def version_1_looks_render_as_before():
    a = T.ids['chart.png']; n = 0
    for q in (dict(film=FILM, ev=.3, p={'finish.shadows': .3, 'finish.contrast': 1.1, 'finish.vignette': .5}),
              dict(film='kodak_gold_200', mm=60, crop=[.1, .1, .5, .5], p={'finish.angle': 2, 'finish.bw': True}),
              dict(film='fujifilm_velvia_100', p={'finish.highlights': .4, 'scanner.unsharp_mask_enabled': True, 'wb.temp': 300})):
        call('/api/edit', dict(ids=[a], look=q)); e = asset(a)['edit']
        ok('v' not in e and e['film'] == q['film'] and all(e['p'][k] == v for k, v in q['p'].items()), f'a version 1 look is stored differently now: {e}')
        f, = export([a]); old = T.dir / f'legacy{n}.png'; legacy_render(T.fix / 'chart.png', old, e); n += 1
        ok(read_png(f).v == read_png(old).v, f'{q["film"]}: a version 1 look no longer renders pixel for pixel as solbe-film alone does')
    call('/api/edit', dict(ids=[a], look=None))
    return f'{n} looks, pixel-identical'


@check
def version_2_looks_are_canonical():
    a, b = T.ids['chart.png'], T.ids['chart2.png']
    call('/api/edit', dict(ids=[a], look=dev({'light.exposure': 99, 'mixer.blue.sat': -400, 'treatment': 'bw', 'finish.contrast': 1.3, 'finish.angle': 3, 'film_render.grain.active': False,
                                              'curve.master': [[1, .9], [0, 0], [.5, .6], [.5, .7], [2, 2]], 'wb.temp': 200}, crop=[.1, .1, .5, .5],
                                             masks=[dict(kind='radial', center=[.5, .5], rx=.3, ry=9, invert=1, adjust=dict(exposure=-9, bogus=1, clarity=0)), dict(kind='linear', start=[.5, 0], end=[.5, .4], adjust={})])))
    e = asset(a)['edit']; p = e['p']
    ok(e['v'] == 2 and e['film'] is None and 'ev' not in e and 'print' not in e and e['crop'] == [.1, .1, .5, .5], f'a look without a film: {e}')
    ok(p['light.exposure'] == 5 and p['mixer.blue.sat'] == -100 and p['treatment'] == 'bw' and p['finish.angle'] == 3 and p['wb.temp'] == 200, f'values not clamped or lost: {p}')
    ok('finish.contrast' not in p and 'film_render.grain.active' not in p, f'a version 1 control or a film parameter stayed in a look without a film: {p}')
    ok(p['curve.master'] == [[0, 0], [.5, .7], [1, 1]], f'the curve should be sorted, one point per x, inside 0...1: {p["curve.master"]}')
    m = e['masks']; ok(len(m) == 2 and m[0] == dict(kind='radial', invert=True, feather=50, center=[.5, .5], rx=.3, ry=3, angle=0, adjust=dict(exposure=-4)), f'mask recipe not canonical: {m}')
    ok('蒙版' in refused('/api/edit', dict(ids=[a], look=dev(masks=[dict(kind='circle')]))) and '蒙版' in refused('/api/edit', dict(ids=[a], look=dev(masks=[dict(kind='radial')]))), 'a bad mask was accepted')
    ok('处理方式' in refused('/api/edit', dict(ids=[a], look=dev({'treatment': 'sepia'}))), 'a treatment that is not offered was accepted')
    call('/api/edit', dict(ids=[a], look=dev({'curve.master': [[0, 0], [.5, .5], [1, 1]]}))); ok(asset(a)['edit']['p']['curve.master'] == [], 'a straight curve should be stored as no curve')
    call('/api/edit', dict(ids=[a], look=dev({'curve.blue': [[0, .0312345], [.33333333, .25], [1, 1]]}))); stored = json.dumps(asset(a)['edit']['p'])
    ok(stored == '{"curve.blue": [[0.0, 0.031], [0.333, 0.25], [1.0, 1.0]]}', f'a channel curve should be stored as short pairs: {stored}')
    call('/api/edit', dict(ids=[a], look=dict(v=2, film=FILM, p={'light.shadows': 20, 'finish.shadows': .3})))
    e = asset(a)['edit']; ok(e['v'] == 2 and e['print'] == 'kodak_portra_endura' and e['ev'] == 0 and e['p'] == {'light.shadows': 20, 'settings.apply_hanatos2025_adaptation_surface': False}, f'a version 2 look with a film: {e}')
    # a patch: a new edit is version 2, the old finishing controls keep version 1, and "no film" moves an old edit to version 2
    call('/api/edit', dict(ids=[a, b], look=None)); call('/api/edit', dict(ids=[a], patch=dict(p={'light.contrast': 10}))); call('/api/edit', dict(ids=[b], patch=dict(film=FILM, p={'finish.shadows': .2})))
    ea, eb = asset(a)['edit'], asset(b)['edit']
    ok(ea == dict(v=2, film=None, p={'light.contrast': 10}), f'a first patch without a film should make a version 2 look: {ea}'); ok('v' not in eb and eb['p']['finish.shadows'] == .2, f'a first patch with an old finishing control should stay version 1: {eb}')
    call('/api/edit', dict(ids=[b], patch=dict(film=None))); eb = asset(b)['edit']; ok(eb == dict(v=2, film=None, p={}), f'"no film" on a version 1 edit: {eb}')
    call('/api/edit', dict(ids=[a], patch=dict(film='kodak_gold_200'))); ea = asset(a)['edit']; ok(ea['v'] == 2 and ea['film'] == 'kodak_gold_200' and ea['p']['light.contrast'] == 10, f'a film patched onto a version 2 edit: {ea}')
    # a whole version 1 look (a preset or a pasted effect says "v": 1) laid over a version 2 edit gives that look, and the other way round
    call('/api/edit', dict(ids=[a], patch=dict(v=1, film=FILM, scan=False, ev=0, mm=35, p={'finish.bw': True}))); ea = asset(a)['edit']
    ok('v' not in ea and ea['p']['finish.bw'] is True and 'light.contrast' not in ea['p'], f'a version 1 look laid over a version 2 edit should give a version 1 edit: {ea}')
    call('/api/edit', dict(ids=[a], patch=dict(v=2, film=None, p={'treatment': 'bw'}))); ea = asset(a)['edit']
    ok(ea == dict(v=2, film=None, p={'treatment': 'bw'}), f'a version 2 look laid over a version 1 edit should give a version 2 edit without the old finishing values: {ea}')
    d = call('/api/defaults?look=' + urllib.parse.quote(json.dumps(dev())))
    ok(d['light.exposure'] == 0 and d['curve.master'] == [] and d['treatment'] == 'color' and d['grading.blending'] == 50 and d['film_render.density_curve_gamma'] is None, f'defaults of a look without a film: {d}')
    s = call('/api/state'); paths = {i['path'] for g in s['schema'] for i in g['items']}; hsl = [i for g in s['schema'] for i in g['items'] if i['path'].startswith('mixer.')]
    ok(len(hsl) == 24 and all(i.get('row') and i.get('col') and i['when'] == 'v2' for i in hsl), 'the HSL grid should be 8 colours x 3 in the schema')
    ok({'light.whites', 'light.blacks', 'curve.master', 'grading.shadows.hue', 'grading.balance', 'effects.clarity', 'effects.dehaze', 'bw_mix.red', 'detail.sharpen_amount', 'detail.nr_luminance', 'vignette.amount'} <= paths, 'a develop tool is missing from the schema')
    ok(s['builtins'][0]['look'] == dict(v=2, film=None, p={}) and all(x['look']['v'] == 2 for x in s['builtins']), 'the built-in starting points should be version 2, the first one without a film')
    knobs = '\n'.join(call('/api/describe')['ai_knobs'])            # what the AI prompt lists: built from the schema, without the old finishing controls
    ok(all(k in knobs for k in ('light.exposure', 'mixer.green.sat', 'curve.master', 'curve.red', 'curve.blue', 'grading.highlights.hue', 'wb.temp', 'finish.angle')) and 'finish.contrast' not in knobs, 'the AI\'s parameter list does not follow the schema')
    call('/api/edit', dict(ids=[a, b], look=None))


@check
def the_owners_recipes_can_be_entered():
    """every HSL and colour grading value of the accepted job is a value the schema keeps as it is"""
    f = Path('/Volumes/Media/fineart-jobs/fast-24c/versions.json')
    if not f.is_file(): raise Skip(f'{f} is not there')
    lightcraft(); a = T.ids['chart.png']; band = dict(Hue='hue', Saturation='sat', Luminance='lum'); n = 0
    names = {'SplitToningShadowHue': 'grading.shadows.hue', 'SplitToningShadowSaturation': 'grading.shadows.sat', 'SplitToningHighlightHue': 'grading.highlights.hue', 'SplitToningHighlightSaturation': 'grading.highlights.sat',
             'SplitToningBalance': 'grading.balance', 'ColorGradeMidtoneHue': 'grading.midtones.hue', 'ColorGradeMidtoneSat': 'grading.midtones.sat', 'ColorGradeMidtoneLum': 'grading.midtones.lum',
             'ColorGradeShadowLum': 'grading.shadows.lum', 'ColorGradeHighlightLum': 'grading.highlights.lum', 'ColorGradeBlending': 'grading.blending'}
    for v in json.loads(f.read_text()):
        p = {names[k]: x for k, x in v['settings'].items() if k in names}
        for k, x in v['settings'].items():
            m = re.fullmatch(r'(Hue|Saturation|Luminance)Adjustment(\w+)', k)
            if m: p[f'mixer.{m.group(2).lower()}.{band[m.group(1)]}'] = x
        got = call('/api/edit', dict(ids=[a], look=dev(p)))['assets']; got = next(x for x in got if x['id'] == a)['edit']['p']; n += len(p)
        bad = {k: (x, got.get(k)) for k, x in p.items() if got.get(k) != x}; ok(not bad, f'{v["name"]}: the schema changed these values: {bad}')
    S = {i['path']: i for g in call('/api/state')['schema'] for i in g['items']}
    ok(S['mixer.green.sat'].get('deg') == 120 and S['mixer.green.sat'].get('axis') == 'sat' and S['grading.shadows.hue'].get('wheel') and S['grading.shadows.hue'].get('axis') == 'hue' and not S['grading.balance'].get('wheel'), 'the page draws the HSL tracks and the grading wheels from deg, axis and wheel in the schema')
    call('/api/edit', dict(ids=[a], look=None)); return f'{n} values'


@check
def develop_without_a_film():
    lightcraft(); a = T.ids['chart.png']
    base = shot(a, dev()); src = shot(a, None)
    ok((base.w, base.h) == (300, 200), f'a preview without a film is {base.w}x{base.h}'); ok(apart(base, src) < .02, f'a finished picture developed with nothing changed should be that picture, mean difference {apart(base, src):.3f}')
    x, y, z = shot(a, dev({'light.exposure': 1})), shot(a, dev({'light.exposure': -1})), shot(a, dev({'light.exposure': 1.0}))
    ok(x.v == z.v and x.v != y.v, 'look A, look B, look A: the two renders of A are not identical')
    evs = [-2, -1.5, -1, -.5, .5, 1.25, 1.5, 2]; got = par(lambda ev: mean(shot(a, dev({'light.exposure': ev, 'light.contrast': 1})).luma()), evs)      # eight looks at once through the one LightCraft process
    ok(all(q < r for q, r in zip(got, got[1:])), f'looks rendered at the same time got mixed up: brightness by exposure is {[round(g, 3) for g in got]}')


@check
def develop_tools_move_the_picture():
    lightcraft(); a = T.ids['chart.png']
    looks = dict(base={}, contrast={'light.contrast': 80}, shadows={'light.shadows': 100}, highlights={'light.highlights': -100}, whites={'light.whites': 100}, blacks={'light.blacks': -100},
                 saturation={'color.saturation': -100}, vibrance={'color.vibrance': 100}, bw={'treatment': 'bw'}, bwmix={'treatment': 'bw', 'bw_mix.red': 100},
                 curve={'curve.master': [[0, 0], [.5, .7], [1, 1]]}, redcurve={'curve.red': [[0, 0], [.5, .7], [1, 1]]}, blue={'mixer.blue.sat': -100}, redlum={'mixer.red.lum': -100}, greenhue={'mixer.green.hue': 100},
                 grade={'grading.shadows.hue': 240, 'grading.shadows.sat': 100}, clarity={'effects.clarity': 100}, texture={'effects.texture': 100}, dehaze={'effects.dehaze': 100},
                 sharpen={'detail.sharpen_amount': 150}, vignette={'vignette.amount': -100}, angle={'finish.angle': 5})
    P = dict(zip(looks, par(lambda p: shot(a, dev(p)), list(looks.values())))); base = P['base']; bl = base.luma()
    dark = [k for k, v in enumerate(bl) if v < .2]; bright = [k for k, v in enumerate(bl) if v > .75]; mid = [k for k, v in enumerate(bl) if .35 < v < .6]
    def part(n, idx): l = P[n].luma(); return mean(l[k] for k in idx)
    ok(std(P['contrast'].luma()) > std(bl) + .01, 'contrast +80 should spread the tones')
    ok(part('shadows', dark) > part('base', dark) + .01, f'shadows +100 should lift the dark pixels: {part("base", dark):.3f} -> {part("shadows", dark):.3f}')
    ok(part('highlights', bright) < part('base', bright) - .01, f'highlights -100 should lower the bright pixels: {part("base", bright):.3f} -> {part("highlights", bright):.3f}')
    ok(part('whites', bright) > part('base', bright) + .003 and part('blacks', dark) < part('base', dark) - .003, 'whites +100 should raise the top and blacks -100 lower the bottom')
    ok(part('curve', mid) > part('base', mid) + .05, f'a curve lifted in the middle should brighten the middle: {part("base", mid):.3f} -> {part("curve", mid):.3f}')
    warm = lambda p: mean(p.crop(120, 20, 60, 60).channel(0)) - mean(p.crop(120, 20, 60, 60).channel(1))          # the middle of the grey ramp
    ok(warm(P['redcurve']) > warm(base) + .05 and abs(warm(P['curve']) - warm(base)) < .01, f'the red curve lifted in the middle should redden the mid greys, the master curve should not: {warm(base):.3f} -> {warm(P["redcurve"]):.3f}')
    ok(chroma(base) > .05 and chroma(P['saturation']) < .012 and chroma(P['bw']) < .012, 'saturation -100 and black and white should give equal channels')
    ok(chroma(swatch(P['vibrance'], 4)) > chroma(swatch(base, 4)) + .01, 'vibrance +100 should add colour to the pale patch')
    ok(mean(swatch(P['bwmix'], 0).luma()) > mean(swatch(P['bw'], 0).luma()) + .03, 'the red slider of the black and white mix should brighten the red patch')
    ok(chroma(swatch(P['blue'], 2)) < chroma(swatch(base, 2)) * .6 and abs(chroma(swatch(P['blue'], 0)) - chroma(swatch(base, 0))) < .02, 'blue saturation -100 should take the colour out of the blue patch and leave the red one')
    ok(mean(swatch(P['redlum'], 0).luma()) < mean(swatch(base, 0).luma()) - .02 and apart(swatch(P['redlum'], 2), swatch(base, 2)) < .01, 'red luminance -100 should darken the red patch and leave the blue one')
    ok(apart(swatch(P['greenhue'], 1), swatch(base, 1)) > .03, 'green hue +100 should move the green patch')
    tint = lambda p: mean(p.crop(10, 20, 60, 60).channel(2)) - mean(p.crop(10, 20, 60, 60).channel(0))
    ok(tint(P['grade']) > tint(base) + .01, f'grading the shadows blue should tint the dark end of the ramp: blue minus red {tint(base):.3f} -> {tint(P["grade"]):.3f}')
    for n in ('clarity', 'texture', 'dehaze', 'sharpen'): ok(apart(P[n], base) > .002, f'{n} did not change the pixels')
    drop = lambda x, y: mean(base.crop(x, y, 24, 24).luma()) - mean(P['vignette'].crop(x, y, 24, 24).luma())
    ok(mean([drop(276, 0), drop(0, 176), drop(276, 176)]) > drop(138, 88) + .05, 'vignette -100 should darken the corners more than the centre')
    old = shot(a, look({'finish.angle': 5})); new, other = shot(a, dict(v=2, film=FILM, p={**QUIET, 'finish.angle': 5})), shot(a, dict(v=2, film=FILM, p={**QUIET, 'finish.angle': -5}))
    ok(apart(P['angle'], base) > .01, 'angle 5 did not change the pixels')
    fit = lambda p: Pic(60, 40, [p.px(min(p.w - 1, x * p.w // 60), min(p.h - 1, y * p.h // 40))[c] for y in range(40) for x in range(60) for c in range(3)])       # the straightened frame is a little smaller
    ok(apart(fit(new), fit(old)) < apart(fit(other), fit(old)) * .6, f'straighten should turn the way it did in version 1: same angle differs by {apart(fit(new), fit(old)):.3f}, the opposite by {apart(fit(other), fit(old)):.3f}')
    return f'{len(looks) - 1} tools'


@check
def masks_change_their_part():
    lightcraft(); a = T.ids['chart.png']; base = shot(a, dev())
    top, bottom, left, right = (lambda p: p.crop(100, 10, 100, 30)), (lambda p: p.crop(100, 160, 100, 30)), (lambda p: p.crop(20, 110, 60, 80)), (lambda p: p.crop(220, 110, 60, 80))
    L = lambda p: mean(p.luma())
    lin = shot(a, dev(masks=[dict(kind='linear', start=[.5, .15], end=[.5, .35], adjust=dict(exposure=-2))]))        # full at start and beyond, gone at end
    ok(L(top(lin)) < L(top(base)) - .05 and abs(L(bottom(lin)) - L(bottom(base))) < .01, f'a linear mask over the top should darken the top only: top {L(top(base)):.3f} -> {L(top(lin)):.3f}, bottom {L(bottom(base)):.3f} -> {L(bottom(lin)):.3f}')
    rad = dict(kind='radial', center=[.15, .75], rx=.12, ry=.2, feather=20, adjust=dict(exposure=-2))
    r, ri = shot(a, dev(masks=[rad])), shot(a, dev(masks=[dict(rad, invert=True)]))
    ok(L(left(r)) < L(left(base)) - .05 and abs(L(right(r)) - L(right(base))) < .01, 'a radial mask on the left patch should darken that patch only')
    ok(L(right(ri)) < L(right(base)) - .05 and L(left(ri)) > L(left(r)) + .05, 'an inverted radial mask should darken everything but its inside')
    lum = shot(a, dev(masks=[dict(kind='luminance', lo=.7, hi=1, feather=5, adjust=dict(exposure=-2))])); ramp = lambda p, x: L(p.crop(x, 20, 20, 60))
    ok(ramp(lum, 270) < ramp(base, 270) - .05 and abs(ramp(lum, 40) - ramp(base, 40)) < .01, 'a luminance mask on the bright range should darken the bright end of the ramp only')
    matte = T.dir / 'matte.pgm'; matte.write_bytes(b'P5\n40 20\n255\n' + b''.join(bytes([255] * 20 + [0] * 20) for _ in range(20)))          # the left half, drawn elsewhere
    obj = shot(a, dev(masks=[dict(kind='object', matte=str(matte), adjust=dict(exposure=-2))]))
    ok(L(left(obj)) < L(left(base)) - .05 and abs(L(right(obj)) - L(right(base))) < .01, 'an object mask from a matte file of the left half should darken the left half only')
    soft = lambda x: 255 if x < 18 else 0 if x > 22 else 255 - (x - 18) * 51                    # the left half with a soft edge, so the PNG's filters have something to undo
    png = T.dir / 'matte.png'; write_grey_png(png, 40, 25, bytes(soft(x) for _ in range(25) for x in range(40))); look_png = dev(masks=[dict(kind='object', matte=str(png), adjust=dict(exposure=-2))])
    one = shot(a, look_png); ok(L(left(one)) < L(left(base)) - .05 and abs(L(right(one)) - L(right(base))) < .01, 'an object mask from a greyscale PNG (as filmlab-matte writes it) should darken the left half only')
    time.sleep(.01); write_grey_png(png, 40, 25, bytes(255 - soft(x) for _ in range(25) for x in range(40))); two = shot(a, look_png)       # the same file made again, now the right half
    ok(L(right(two)) < L(right(base)) - .05 and abs(L(left(two)) - L(left(base))) < .01, 'a matte written again at the same path should give a new render, not the cached one')
    rgb = T.dir / 'matte-rgb.png'; write_png(rgb, 40, 20, bytes(40 * 20 * 3))
    q = urllib.parse.urlencode(dict(id=a, size='sm', look=json.dumps(dev(masks=[dict(kind='object', matte=str(rgb), adjust=dict(exposure=1))]))))
    ok('灰度' in refused('/img?' + q), 'a colour PNG as a matte should be refused with the reason')
    q = urllib.parse.urlencode(dict(id=a, size='sm', look=json.dumps(dev(masks=[dict(kind='object', matte=str(T.dir / 'none.pgm'), adjust=dict(exposure=1))]))))
    ok('找不到蒙版文件' in refused('/img?' + q), 'a missing matte file was not reported')
    return 'linear, radial, luminance, object'


@check
def film_then_develop():
    lightcraft(); a = T.ids['chart.png']; grain = dict(film='kodak_gold_200')                         # grain on: the film stage must be the same picture, grain and all
    old, new = shot(a, grain), shot(a, dict(v=2, **grain))
    ok(apart(old, new) < .005, f'a film with nothing developed after it should be solbe-film\'s picture (two JPEGs of it here): mean difference {apart(old, new):.4f}')
    up, none = shot(a, dict(v=2, film='kodak_gold_200', p={'light.exposure': 1})), shot(a, dev())
    ok(mean(up.luma()) > mean(new.luma()) + .03, 'exposure +1 after the film should brighten the picture'); ok(apart(none, new) > .02, 'with and without a film gave the same picture')
    warm, more = shot(a, dict(v=2, film='kodak_gold_200', ev=1)), shot(a, dict(film='kodak_gold_200', ev=1))
    ok(apart(warm, more) < .005 and mean(warm.luma()) > mean(new.luma()) + .03, 'the film\'s own exposure should work as it does in version 1')


@check
def export_of_a_developed_look():
    lightcraft(); a = T.ids['chart.png']
    q = dev({'finish.angle': 3, 'light.contrast': 20}, masks=[dict(kind='radial', center=[.4, .4], rx=.3, ry=.3, invert=True, adjust=dict(exposure=-.5))])
    call('/api/edit', dict(ids=[a], look=q)); whole, = export([a]); W = read_png(whole)
    ok(whole.name == 'chart__develop.png' and 250 < W.w < 300 and abs(W.w / W.h - 1.5) < .02, f'a straightened export without a film: {whole.name} {W.w}x{W.h}')
    call('/api/edit', dict(ids=[a], patch=dict(crop=[.25, .25, .5, .5]))); f, = export([a]); C = read_png(f)
    x, y, w, h = (int(k * n + .5) for k, n in ((.25, W.w), (.25, W.h), (.5, W.w), (.5, W.h)))          # halves round up, as solbe-film's crop does
    ok((C.w, C.h) == (w, h) and C.v == W.crop(x, y, w, h).v, f'the cropped export ({C.w}x{C.h}) is not pixel-identical to that part of the whole ({w}x{h})')
    pre = shot(a, q); ok(abs(pre.w - W.w) <= 1 and apart(Pic(W.w, W.h, W.v).crop(0, 0, min(pre.w, W.w), min(pre.h, W.h)), pre.crop(0, 0, min(pre.w, W.w), min(pre.h, W.h))) < .02, 'the export is not the picture the preview shows')
    f, = export([a], long_edge=100, border=10); p = read_png(f); ok((p.w, p.h) == (120, round(100 * h / w) + 20) and min(p.row(0).v + p.row(p.h - 1).v) > .995, f'long edge 100 with a 10% border gave {p.w}x{p.h}')
    f, = export([a], format='jpg'); ok(f.suffix == '.jpg' and f.stat().st_size > 2000, 'the JPEG export of a developed look is missing or empty')
    call('/api/edit', dict(ids=[a], look=dict(v=2, film=FILM))); f, = export([a]); ok(f.name.startswith('chart__kodak-portra-400-kodak-portra-endura'), f'a version 2 look with a film should be named after the film: {f.name}')
    call('/api/edit', dict(ids=[a], look=None))


@check
def export_names_and_output_sharpening():
    lightcraft(); a, b = T.ids['chart.png'], T.ids['chart2.png']; out = T.out / 'named'; call('/api/edit', dict(ids=[a, b], look=dev()))
    x, y = export([a, b], out=str(out), name='{date}_{seq}_{name}'); ok(re.fullmatch(r'\d{8}_001_chart\.png', x.name) and re.fullmatch(r'\d{8}_002_chart2\.png', y.name), f'a name from date, place in the export and name: {x.name}, {y.name}')
    z, = export([a], out=str(out), name='{date}_{seq}_{name}'); ok(z.name == x.name.replace('.png', '-2.png') and x.exists(), f'a template must not overwrite either: {z.name}')
    z, = export([a], out=str(out), name='sub/{name} {style}'); ok(z.parent == out and z.name == 'sub-chart develop.png', f'a name cannot leave the folder: {z}')
    ok('{who}' in refused('/api/export', dict(ids=[a], out=str(out), name='{who}')) and call('/api/state')['export']['name'] == 'sub/{name} {style}', 'a template with an unknown field should be refused and not kept')
    ok('锐化' in refused('/api/export', dict(ids=[a], out=str(out), sharpen='lots')), 'an unknown sharpening amount was accepted')
    bite = lambda p: mean(abs(p.v[k] - p.v[k + 3]) for k in range(0, len(p.v) - 3, 3))          # how hard neighbouring pixels differ
    for crop, size in ((None, (150, 100)), ([.2, .3, .6, .6], (150, 100))):
        call('/api/edit', dict(ids=[a], look=dev(crop=crop) if crop else dev()))
        soft, = export([a], out=str(out), long_edge=150); crisp, = export([a], out=str(out), long_edge=150, sharpen='high'); S, C = read_png(soft), read_png(crisp)
        ok((S.w, S.h) == size and C.w == S.w and abs(C.h - S.h) <= 1 and bite(C) > bite(S) * 1.03,          # the short side may round one pixel apart: the crop is cut from a frame of another size
           f'output sharpening (crop {crop}) should keep the size and raise edge contrast: {S.w}x{S.h} {bite(S):.4f} -> {C.w}x{C.h} {bite(C):.4f}')
    ok('刚导出' in refused('/api/reveal', dict(path=str(T.fix / 'chart.png'))), 'a file that is not from the last export could be shown in Finder')
    call('/api/edit', dict(ids=[a, b], look=None))


@check
def the_reference_is_the_default_develop():
    """what an unedited photo shows, the "before" picture and what the checks measure against: the default develop, not the plain decode"""
    lightcraft(); a = T.ids['chart.png']; call('/api/edit', dict(ids=[a], look=None))
    def pic(look, **kw): f = T.dir / 'shots' / f'{next(T.shots)}.jpg'; f.write_bytes(call('/img?' + urllib.parse.urlencode(dict(id=a, size='sm', look=look, **kw)), raw=True)); return read_jpg(f)
    ok(pic('default').v == shot(a, dev()).v == pic('edit').v, 'look=default, and look=edit of an unedited photo, should be the default develop')
    ok(pic('default', angle=3).v == shot(a, dev({'finish.angle': 3})).v != pic('default').v, 'look=default&angle=3 should be the default develop turned 3 degrees')
    chk = lambda L: call('/api/check?id=%d&look=%s' % (a, urllib.parse.quote(json.dumps(L))))['checks'][0]
    same = chk(dev()); ok(same['level'] == 'ok' and abs(same['m']['stops']) < .01 and same['m']['cast'] < .1 and abs(same['m']['dense'] - 1) < .01, f'the default develop measured against the reference should be no change at all: {same["m"]}')
    up = chk(dev({'light.exposure': 1, 'finish.angle': 3})); tone = next(k for k in up['rules'] if k['id'] == 'tone')
    ok(.6 < up['m']['stops'] < 1.4 and '默认显影' in tone['text'] and '过胶片前' not in json.dumps(up, ensure_ascii=False), f'one stop over the default develop: {up["m"]["stops"]} stops, "{tone["text"]}"')


@check
def the_vignette_sits_on_the_crop():
    """previews stay uncropped, but a vignette is centred on the crop and sized to it, in the preview and in the export"""
    lightcraft(); a = T.ids['grey.png']; v = {'vignette.amount': -100}; crop = [.5, 0, .5, 1]          # a flat grey, so only the vignette shapes it; the crop is the right half
    flat, whole, right = shot(a, dev()), shot(a, dev(v)), shot(a, dev(v, crop=crop))
    at = lambda p, x, y=.5: mean(p.crop(min(int(x * p.w), p.w - 4), min(int(y * p.h), p.h - 4), 4, 4).luma())          # brightness at fractions x, y of the frame
    ok((right.w, right.h) == (whole.w, whole.h) == (flat.w, flat.h), 'a preview with a crop and a vignette is still the whole frame')
    ok(abs(at(whole, .48) - at(flat, .48)) < .01 and at(whole, 1) < at(flat, 1) - .05, 'without a crop the vignette is centred on the frame')
    corners = [at(right, x, y) for x in (.52, .96) for y in (.02, .96)]; mid = at(right, .73, .48)
    ok(abs(mid - at(flat, .73, .48)) < .01 and max(corners) < mid - .05 and max(corners) - min(corners) < .03 and abs(at(right, 0, .48) - at(flat, 0, .48)) > .05,
       f'with the right half as the crop the vignette should be centred on it: its corners {[round(c, 3) for c in corners]}, its centre {mid:.3f} (no vignette {at(flat, .73, .48):.3f})')
    ok(shot(a, dev(crop=crop)).v == flat.v, 'a crop without a vignette should not change the preview')
    call('/api/edit', dict(ids=[a], look=dev(v, crop=crop))); f, = export([a]); C = read_png(f); edge = lambda x, y: mean(C.crop(x, y, 3, 3).luma()); cs = [edge(x, y) for x in (1, C.w - 4) for y in (1, C.h - 4)]
    ok(C.w == 60 and max(cs) - min(cs) < .03 and edge(C.w // 2 - 1, C.h // 2 - 1) > max(cs) + .05, f'the cropped export should carry the vignette centred on itself: corners {[round(c, 3) for c in cs]}, centre {edge(C.w // 2 - 1, C.h // 2 - 1):.3f}')
    call('/api/edit', dict(ids=[a], look=None))


@check
def lightcraft_is_restarted():
    pid = lightcraft()['pid'] or ok(False, 'LightCraft should be running after the checks above'); a = T.ids['chart.png']
    os.kill(pid, signal.SIGKILL); time.sleep(.2)
    p = shot(a, dev({'light.exposure': .33})); now = call('/api/engine')['develop']['pid']
    ok((p.w, p.h) == (300, 200) and now and now != pid, f'after LightCraft was killed the next render should start a new one: pid {pid} -> {now}')


@check
def raw_develops_without_a_film():
    lightcraft(); files = raws(); A = call('/api/import', dict(paths=files[:1], new=True))['assets']
    try:
        a = A[0]; i = a['id']; p = shot(i, dev()); m = mean(p.luma())
        ok(max(p.w, p.h) == 440 and .08 < m < .8, f'{a["name"]}: the default develop is {p.w}x{p.h} with mean brightness {m:.2f}'); first_row_is_clean(p, f'{a["name"]} developed at 440 px')
        cool = shot(i, dev({'wb.temp': -3000})); rb = lambda x: mean(x.channel(0)) / max(mean(x.channel(2)), 1e-6)
        ok(rb(cool) < rb(p) * .97, f'{a["name"]}: wb.temp -3000 should be cooler without a film too, red/blue went {rb(p):.3f} -> {rb(cool):.3f}')
        def grey(pic): q = pic.crop(int(.3 * pic.w) - 6, int(.2 * pic.h) - 6, 12, 12); c = [mean(q.channel(k)) for k in range(3)]; return max(c) - min(c)        # how far the spot at .3, .2 is from neutral
        for ang in (0, 8):          # the white-balance picker: the spot it is given comes out neutral, in a straightened picture too
            w = call(f'/api/wbpick?id={i}&x=.3&y=.2&angle={ang}'); turn = {'finish.angle': ang} if ang else {}; was, now = grey(shot(i, dev(turn))), grey(shot(i, dev({**turn, **w})))
            ok(set(w) == {'wb.temp', 'wb.tint'} and now < .03 and (now < was or was < .03), f'{a["name"]}: the picker at .3, .2 (angle {ang}) gave {w}; the spot went from {was:.3f} to {now:.3f} off neutral')
        down = shot(i, dev({'light.exposure': -2})); ok(mean(down.luma()) < m - .05, 'exposure -2 should darken the default develop')
        flat = shot(i, None); ok(apart(flat, p) > .02, f'{a["name"]}: the default develop of a RAW should not be its plain decode (mean difference {apart(flat, p):.3f})')
        f, = export([i], format='jpg', long_edge=400); x = mean(read_jpg(f).luma()); ok(f.name.endswith('__develop.jpg') and abs(x - m) < .02 < abs(x - mean(flat.luma())), f'an unedited RAW should be exported as its default develop: {f.name}, brightness {x:.3f} against {m:.3f} on the page')
        url = lambda q: '/img?' + urllib.parse.urlencode(dict(id=i, size='lg', look=json.dumps(q)))
        t = time.time(); call(url(dev()), raw=True); cold = time.time() - t; times = []
        for k in range(1, 6): t = time.time(); call(url(dev({'light.shadows': 10 * k, 'mixer.blue.sat': -5 * k, 'curve.master': [[0, 0], [.5, .5 + .02 * k], [1, 1]]})), raw=True); times.append(time.time() - t)
        ok(max(times) < .5, f'a tool change at 1800 px took {max(times):.2f} s; it should be well under half a second')
        t = time.time(); call(url(dict(v=2, film=FILM, p={'light.shadows': 10})), raw=True); film_s = time.time() - t
        # white balance is the decoder's: a solbe-film kept alive by the daemon decodes it, the same file as a fresh process writes, and is started again when it is gone
        kept = lambda: subprocess.run(['pgrep', '-P', str(json.loads((T.dir / 'home' / 'daemon.json').read_text())['pid']), '-f', 'solbe-film --serve'], capture_output=True, text=True).stdout.split()
        wb = []
        for k in range(1, 6): t = time.time(); call(url(dev({'wb.temp': 40 * k})), raw=True); wb.append(time.time() - t)
        was = kept(); ok(len(was) == 1, f'the daemon should keep one solbe-film --serve alive for RAW decodes, found {was}')
        os.kill(int(was[0]), signal.SIGKILL); time.sleep(.2); call(url(dev({'wb.temp': 777})), raw=True); ok(len(kept()) == 1 and kept() != was, f'after the kept decoder was killed the next decode should start a new one: {was} -> {kept()}')
        one, two, patch = T.dir / 'shots' / 'one.tiff', T.dir / 'shots' / 'two.tiff', T.dir / 'shots' / 'wb.json'; patch.write_text(json.dumps(dict(wb=dict(temp=250, tint=-4), raw=dict(shadowBias=0, luminanceNoiseReduction=.2))))
        film(files[0], '-o', one, '--no-film', '--no-auto-exposure', '--long-edge', 700, '--float', '--ev', .85, '--toe', .009, '--params', patch)
        r = subprocess.run([str(BIN), '--serve'], input=json.dumps(dict(input=files[0], output=str(two), ev=.85, longEdge=700, toe=.009, params=str(patch))) + '\n{"input": "/nothing.ARW", "output": "/dev/null"}\n', capture_output=True, text=True)
        ans = [json.loads(l) for l in r.stdout.splitlines()]; ok(len(ans) == 2 and ans[0].get('ok') and 'error' in ans[1], f'solbe-film --serve answered {r.stdout!r} {r.stderr[-200:]!r}')
        ok(one.read_bytes() == two.read_bytes(), 'the hand-off the kept decoder writes is not the file a fresh solbe-film writes')
    finally: call('/api/project', dict(id=T.project))
    return f'1800 px: first {cold:.2f} s, tool change {sorted(times)[2] * 1000:.0f} ms, white balance change {sorted(wb)[2] * 1000:.0f} ms, film change {film_s:.2f} s'


@check
def daemon_runs_without_lightcraft():
    """a second daemon that cannot find LightCraft: it starts, says what is missing, and version 1 edits still render"""
    home = T.dir / 'nolc'; env = {**os.environ, 'FILMLAB_HOME': str(home / 'home'), 'FILMLAB_CACHE': str(home / 'cache'), 'SOLBE_FILM': str(BIN), 'LIGHTCRAFT_CLI': str(home / 'no-lightcraft-cli')}
    proc = subprocess.Popen([sys.executable, str(HERE / 'filmlabd.py'), '--port', '8840', '--with-parent', str(os.getpid())], env=env, stdout=open(T.dir / 'nolc.log', 'w'), stderr=subprocess.STDOUT); mine = T.url, T.port
    try:
        for _ in range(100):
            time.sleep(.1)
            try: d = json.loads((home / 'home' / 'daemon.json').read_text()); urllib.request.urlopen(d['url'] + 'api/describe', timeout=2); break
            except (OSError, ValueError, KeyError): pass
        else: raise AssertionError('a daemon without LightCraft did not start: ' + (T.dir / 'nolc.log').read_text()[-300:])
        T.url, T.port = d['url'].rstrip('/'), d['port']
        e = call('/api/engine')['develop']; ok(not e['available'] and 'cargo build' in e['missing'] and 'cargo build' in call('/api/state')['lightcraft'], f'the daemon does not say what is missing: {e}')
        ok('cargo build' in (T.dir / 'nolc.log').read_text(), 'the daemon\'s log does not say that LightCraft is missing')
        i = call('/api/import', dict(paths=[str(T.fix / 'chart.png')], new=True))['assets'][0]['id']
        p = shot(i, look({'finish.contrast': 1.2})); ok((p.w, p.h) == (300, 200), 'a version 1 look did not render without LightCraft')
        q = urllib.parse.urlencode(dict(id=i, size='sm', look=json.dumps(dev())))
        ok('没有找到 LightCraft' in refused('/img?' + q), 'a version 2 look without LightCraft should fail with the reason')
    finally: T.url, T.port = mine; proc.terminate(); proc.wait(10)


@check
def a_restarted_daemon_is_heard():
    """a page that stays open across a restart compares the new daemon's rev with the one it holds (web/main.js): the new one must be the higher"""
    home = T.dir / 'again'; env = {**os.environ, 'FILMLAB_HOME': str(home / 'home'), 'FILMLAB_CACHE': str(home / 'cache'), 'SOLBE_FILM': str(BIN)}
    def run():
        proc = subprocess.Popen([sys.executable, str(HERE / 'filmlabd.py'), '--port', '8860', '--with-parent', str(os.getpid())], env=env, stdout=open(T.dir / 'again.log', 'a'), stderr=subprocess.STDOUT)
        for _ in range(100):
            time.sleep(.1)
            try:
                d = json.loads((home / 'home' / 'daemon.json').read_text())
                if d['pid'] == proc.pid: urllib.request.urlopen(d['url'] + 'api/describe', timeout=2); return proc, d['url'].rstrip('/'), d['port']
            except (OSError, ValueError, KeyError): pass
        proc.kill(); raise AssertionError('a second daemon did not start: ' + (T.dir / 'again.log').read_text()[-300:])
    def heard(port):                            # the first event of the stream, as the page's EventSource gets it on connecting
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=10); c.request('GET', '/api/events'); r = c.getresponse()
        try:
            while True:
                line = r.readline(); ok(line, 'the event stream closed')
                if line.startswith(b'data: '): return json.loads(line[6:])['rev']
        finally: c.close()
    mine = T.url, T.port; proc, T.url, T.port = run()
    try:
        for k in range(30): held = call('/api/project', dict(name=f'p{k}'))['rev']           # the page's number after some work
        ok(heard(T.port) == held, 'the stream and the state do not carry the same rev')
        proc.terminate(); proc.wait(10); proc, T.url, T.port = run(); now = heard(T.port)
        ok(now > held, f'after a restart the daemon says rev {now}, an open page holds {held}: it would ignore every event')
        ok('m.rev <= S.st.rev' in (HERE / 'web' / 'main.js').read_text(), 'web/main.js no longer compares revs this way: look at this check again')
    finally: T.url, T.port = mine; proc.terminate(); proc.wait(10)


# ---- 9. masks: recipes, mattes made by the daemon, the page's table, the command line --------------

def daemon_code():
    os.environ.update(FILMLAB_HOME=str(T.dir / 'home'), FILMLAB_CACHE=str(T.dir / 'cache'))       # lab/ is imported here: keep it off the owner's folders
    from lab import masks; return masks


def cli(*args):
    env = {**os.environ, 'FILMLAB_HOME': str(T.dir / 'home'), 'FILMLAB_CACHE': str(T.dir / 'cache')}
    return subprocess.run([sys.executable, str(HERE / 'filmlab'), *map(str, args)], env=env, capture_output=True, text=True)


def disc_photo():
    """the bright disc on a dark ground that matte_finds_a_disc drew, in the project: the one thing filmlab-matte is sure to find"""
    f = T.fix / 'disc.png'
    if not MATTE.exists() or not f.exists(): raise Skip(f'{MATTE} is missing; build the package first')
    if 'disc.png' not in T.ids: T.ids['disc.png'] = next(a['id'] for a in call('/api/import', dict(paths=[str(f)]))['assets'] if a['name'] == 'disc.png')
    return T.ids['disc.png']


def dusk_photo():
    """a dark smooth top over bright speckled ground: filmlab-matte finds a "sky" there and says it is not sure"""
    if 'dusk.png' not in T.ids:
        w, h = 600, 400; f = T.dir / 'dusk.png'; px = lambda x, y: (30 + y // 10, 34 + y // 10, 40 + y // 10) if y < 200 else (150 + (x * 37 + y * 91) % 60,) * 2 + (120 + (x * 37 + y * 91) % 60,)
        write_png(f, w, h, bytes(c for y in range(h) for x in range(w) for c in px(x, y)))
        T.ids['dusk.png'] = next(a['id'] for a in call('/api/import', dict(paths=[str(f)]))['assets'] if a['name'] == 'dusk.png')
    return T.ids['dusk.png']


def changed(a, b, by=.06):
    """the box [x0, y0, x1, y1] (fractions) round the pixels of Pic a that differ from b, or None"""
    la, lb = a.luma(), b.luma(); hit = [(i % a.w, i // a.w) for i in range(len(la)) if abs(la[i] - lb[i]) > by]
    return [min(x for x, _ in hit) / a.w, min(y for _, y in hit) / a.h, (max(x for x, _ in hit) + 1) / a.w, (max(y for _, y in hit) + 1) / a.h] if hit else None


@check
def mask_recipes_are_canonical():
    a = T.ids['chart.png']; s = call('/api/state'); M = s['masks']; kinds = {k['kind']: k for k in M['kinds']}
    ok(M == call('/api/describe')['masks'] and {'subject', 'person', 'background', 'sky', 'linear', 'radial', 'luminance'} <= set(kinds), f'the mask table is missing from the state or describe: {list(kinds)}')
    ok([i['key'] for i in M['adjust']][:4] == ['exposure', 'contrast', 'highlights', 'shadows'] and all({'key', 'label', 'min', 'max', 'step'} <= set(i) for i in M['adjust']), 'the mask adjustments are not a slider table')
    call('/api/edit', dict(ids=[a], look=dev(masks=[
        dict(kind='subject', pick=[.41, 1.7], choke=.5, bogus=1, adjust=dict(exposure=9, shadows=20, nothing=3)), dict(kind='background', adjust=dict(saturation=-18)), dict(kind='person', all=True, on=False, adjust={}),
        dict(kind='sky', confirmed=1, pick=[.5, .5], adjust=dict(exposure=-.25)), dict(kind='luminance', lo=.9, hi=.2, on=True, adjust=dict(highlights=-30))])))
    m = asset(a)['edit']['masks']
    ok(m[0] == dict(kind='subject', invert=False, feather=0, choke=.02, algo=kinds['subject']['algo'], pick=[.41, 1], adjust=dict(exposure=4, shadows=20)), f'a subject recipe: {m[0]}')
    ok(m[1] == dict(kind='background', invert=False, feather=0, choke=.0013, algo=kinds['subject']['algo'], all=True, adjust=dict(saturation=-18)), f'a background is everything no subject covers: {m[1]}')
    ok(m[2]['on'] is False and m[2]['all'] is True and m[2]['choke'] == .0006 and m[3] == dict(kind='sky', invert=False, feather=0, choke=0, algo='sky-topfill/1', confirmed=True, adjust=dict(exposure=-.25)), f'person and sky recipes: {m[2:4]}')
    ok(m[4] == dict(kind='luminance', invert=False, feather=10, lo=.2, hi=.9, adjust=dict(highlights=-30)), f'a mask that is on carries no "on": {m[4]}')
    for kind in ('subject', 'person', 'sky'):                         # the recipe's algorithm is the one filmlab-matte reports
        if MATTE.exists(): ok(matte(kind, T.fix / 'grey.png')[1]['algorithm'] == kinds[kind]['algo'], f'the schema says {kinds[kind]["algo"]} for {kind}, filmlab-matte says otherwise')
    # what the AI is told and what it may send: its operation is this patch, the whole list at once
    call('/api/edit', dict(ids=[a], patch=dict(v=2, masks=[dict(kind='subject', adjust=dict(exposure=.3)), dict(kind='background', adjust=dict(exposure=-.3, bogus=2))])))
    m = asset(a)['edit']['masks']; ok([x['kind'] for x in m] == ['subject', 'background'] and m[1]['adjust'] == dict(exposure=-.3), f'a patch replaces the whole mask list: {m}')
    call('/api/edit', dict(ids=[a], patch=dict(masks=[]))); ok('masks' not in asset(a)['edit'], 'an empty list should take the masks away')
    call('/api/edit', dict(ids=[a], look=None))
    lab = daemon_code(); ai = __import__('lab.ai', fromlist=['x']); told = '\n'.join(ai.mask_knobs())
    plan = [dict(kind='subject', pick=[.4, .6], adjust=dict(exposure=.3)), dict(kind='sky', confirmed=True, adjust=dict(exposure=-.2))]; bare = [dict(kind='subject', adjust=dict(exposure=.3)), dict(kind='sky', adjust=dict(exposure=-.2))]
    ok(ai.plan_masks(plan, None) == bare and ai.plan_masks(plan, [dict(kind='subject', pick=[.1, .1]), dict(kind='sky')]) == bare, 'an AI plan must not bring a pick point or a sky\'s confirmation to a photo that does not have them')
    ok(ai.plan_masks(plan, [dict(kind='subject', pick=[.4, .6]), dict(kind='sky', confirmed=True)]) == plan, 'an AI plan should keep the pick point and the confirmation the photo already has')
    ok(all(k in told for k in ('subject', 'background', 'sky', 'linear', 'exposure', 'saturation', 'clarity', '贴上去')), 'the AI is not told how to write a mask')
    # the two frames: a DxO DNG is shown without its 48 px rim, filmlab-matte sees it with the rim
    w, h, t = 4608, 3069, 48
    ok(abs(lab.decoded(lab.shown(.3657, w, t), w, t) - .3657) < 1e-9 and abs(lab.shown(t / w, w, t)) < 1e-9 and abs(lab.shown(1 - t / h, h, t) - 1) < 1e-9, 'shown() and decoded() are not each other\'s inverse, or the rim is not at 0 and 1')
    ok(lab.shown_box([0, 0, 1, 1], w, h, t) == [-.01064, -.01615, 1.01064, 1.01615], f'the whole decoded frame reaches past the shown one: {lab.shown_box([0, 0, 1, 1], w, h, t)}')
    ok(lab.turned([.2, .3, .4, .5], 0, 1.5) == [.2, .3, .4, .5] and lab.turned([.45, .45, .55, .55], 5, 1.5)[0] < .45 - .005, 'turned(): nothing at 0 degrees, and a straightened picture is the photo zoomed in')


@check
def mask_adjustments_move_their_part():
    lightcraft(); w, h = 300, 200; f = T.dir / 'weave.png'                    # dark at the top to bright at the bottom with texture everywhere: something for every tool to hold
    def px(x, y): v = 12 + y + 30 * ((x // 3 + y // 3) % 2) + (x * 7 + y * 13) % 11; return (min(v + 25, 255), v, max(v - 12, 0))
    write_png(f, w, h, bytes(c for y in range(h) for x in range(w) for c in px(x, y)))
    a = next(x['id'] for x in call('/api/import', dict(paths=[str(f)]))['assets'] if x['name'] == 'weave.png'); T.ids['weave.png'] = a
    base = shot(a, dev()); left, right = (lambda p: p.crop(10, 20, 100, 160)), (lambda p: p.crop(190, 20, 100, 160)); moved = []
    for i in call('/api/state')['masks']['adjust']:
        v = i['max'] if i['key'] != 'exposure' else 1.5
        p = shot(a, dev(masks=[dict(kind='linear', start=[.4, .5], end=[.6, .5], adjust={i['key']: v})]))           # the left side, gone by 60% of the width
        ok(apart(left(p), left(base)) > .0005, f'{i["key"]} = {v} through a mask did not move the masked side ({apart(left(p), left(base)):.4f})')
        ok(apart(right(p), right(base)) < .0002, f'{i["key"]} through a mask moved the other side too ({apart(right(p), right(base)):.4f})'); moved.append(f'{i["key"]} {apart(left(p), left(base)):.3f}')
    off = shot(a, dev(masks=[dict(kind='linear', start=[.4, .5], end=[.6, .5], on=False, adjust=dict(exposure=1.5))]))
    ok(apart(off, base) < .002, 'a mask that is switched off still changed the picture')
    return f'{len(moved)} adjustments: {" ".join(moved)}'


@check
def mask_handles_sit_on_the_mask():
    """web/maskgeo.js, run in node: the points a gradient or an ellipse is held by are where LightCraft puts the mask, a drag of one changes
    the one thing it stands for, and picture-to-photo is undone by photo-to-picture under a crop and a straighten"""
    if not shutil.which('node'): raise Skip('node is not installed')
    lightcraft(); a = T.ids['weave.png']; m = dict(kind='radial', center=[.45, .55], rx=.3, ry=.1, angle=30, feather=0); lin = dict(kind='linear', start=[.2, .3], end=[.7, .6])
    js = f"""import {{ grips, moved, outline, toPhoto, toShown }} from '{(HERE / 'web' / 'maskgeo.js').as_uri()}'
const m = {json.dumps(m)}, ar = 1.5, g = grips(m, ar), far = k => [m.center[0] + (g[k][0] - m.center[0]) * 2, m.center[1] + (g[k][1] - m.center[1]) * 2]
const crop = [.1, .2, .7, .6], trip = [[.3, .4], [.9, .1], [0, 1]].map(p => toPhoto(toShown(p, crop, 3.5, ar), crop, 3.5, ar).map((v, i) => Math.abs(v - p[i])))
console.log(JSON.stringify({{ g, lin: grips({json.dumps(lin)}, ar), same: moved(m, 'rx', g.rx, ar), twice: moved(m, 'rx', far('rx'), ar), tall: moved(m, 'ry', far('ry'), ar), to: moved(m, 'center', [.2, .9], ar),
  end: moved({json.dumps(lin)}, 'end', [1.4, -.2], ar), ring: outline(m, ar, 4), trip: Math.max(...trip.flat()), plain: toShown([.3, .4], null, 0, ar) }}))"""
    r = subprocess.run(['node', '--input-type=module'], input=js, capture_output=True, text=True); ok(r.returncode == 0, f'maskgeo.js in node: {r.stderr.strip()[:300]}'); j = json.loads(r.stdout)
    ok(j['same'] == dict(rx=.3) and j['twice'] == dict(rx=.6) and j['tall'] == dict(ry=.2) and j['to'] == dict(center=[.2, .9]) and j['end'] == dict(end=[1.4, -.2]), f'a dragged point: {j}')
    ok(j['lin'] == dict(start=lin['start'], end=lin['end']) and j['trip'] < 1e-9 and j['plain'] == [.3, .4], f'a gradient is held by its two ends; picture to photo and back is off by {j["trip"]}')
    ok(all(abs(x - y) < 1e-9 for p, q in zip(j['ring'][:2], (j['g']['rx'], j['g']['ry'])) for x, y in zip(p, q)), f'the outline does not pass through the radius points: {j["ring"]}, {j["g"]}')
    # against the engine: inside the radius points the ellipse lifts the picture, just outside them it does not, and the ellipse is not turned the other way
    base = shot(a, dev()); p = shot(a, dev(masks=[dict(m, adjust=dict(exposure=2))])); c = m['center']
    def lift(q): x, y = round(q[0] * p.w), round(q[1] * p.h); return mean(p.crop(x - 2, y - 2, 5, 5).luma()) - mean(base.crop(x - 2, y - 2, 5, 5).luma())
    along = lambda k, t: [c[0] + (j['g'][k][0] - c[0]) * t, c[1] + (j['g'][k][1] - c[1]) * t]; mirror = [along('rx', .8)[0], c[1] - (along('rx', .8)[1] - c[1])]
    got = dict(rx_in=lift(along('rx', .8)), rx_out=lift(along('rx', 1.2)), ry_in=lift(along('ry', .7)), ry_out=lift(along('ry', 1.4)), mirror=lift(mirror))
    ok(got['rx_in'] > .05 and got['ry_in'] > .05 and abs(got['rx_out']) < .01 and abs(got['ry_out']) < .01 and abs(got['mirror']) < .01, f'the ellipse LightCraft renders is not where the handles are: {got}')
    page = (HERE / 'web' / 'index.html').read_text(); ok('id="maskHandles"' in page and 'drawHandles()' in (HERE / 'web' / 'stage.js').read_text(), 'the page has no layer for the handles, or the stage does not redraw them')
    return f'lift inside {got["rx_in"]:.2f}, {got["ry_in"]:.2f}; outside {got["rx_out"]:.3f}, {got["ry_out"]:.3f}'


@check
def mask_exposure_with_a_film_is_given_before_the_film():
    """a mask's exposure on a look with a film: the masked side is the film exposed that much more (level and grain), the other side is untouched;
    what solbe-film cannot lay out stays with LightCraft"""
    lightcraft(); f = T.dir / 'flat.png'; write_png(f, 600, 400, bytes([110]) * (600 * 400 * 3))          # large enough for the grain to show
    a = next(x['id'] for x in call('/api/import', dict(paths=[str(f)]))['assets'] if x['name'] == 'flat.png'); T.ids['flat.png'] = a; L = dict(v=2, film=FILM, p={}); gr = dict(kind='linear', start=[.45, .5], end=[.55, .5], adjust=dict(exposure=1))
    plain, up, masked = shot(a, L), shot(a, dict(L, ev=1)), shot(a, dict(L, masks=[gr])); k = plain.w / 120; box = lambda p, x, y, w, h: p.crop(round(x * k), round(y * k), round(w * k), round(h * k)).luma(); left, right = (lambda p: box(p, 6, 10, 36, 60)), (lambda p: box(p, 78, 10, 36, 60))
    ok(abs(mean(left(masked)) - mean(left(up))) < .02 and mean(left(up)) - mean(left(plain)) > .08, f'the masked side should be the film one stop up: {mean(left(masked)):.3f}, film +1 {mean(left(up)):.3f}, film {mean(left(plain)):.3f}')
    ok(abs(mean(right(masked)) - mean(right(plain))) < .005, f'the other side moved: {mean(right(masked)):.3f} against {mean(right(plain)):.3f}')
    g = std(left(masked)) / max(std(left(up)), 1e-6); ok(std(left(plain)) > .001 and .8 < g < 1.2, f'grain on the masked side is {g:.2f} times the film\'s own at that exposure (film alone {std(left(plain)):.4f})')
    ell = shot(a, dict(L, masks=[dict(kind='radial', center=[.25, .5], rx=.15, ry=.3, feather=0, adjust=dict(exposure=1))]))
    ok(abs(mean(box(ell, 24, 30, 12, 20)) - mean(box(up, 24, 30, 12, 20))) < .03 and abs(mean(right(ell)) - mean(right(plain))) < .005, 'an ellipse with a film is not lifted where it lies, or moved the rest')
    d = disc_photo(); dp, du, dm = shot(d, L), shot(d, dict(L, ev=1)), shot(d, dict(L, masks=[dict(kind='subject', adjust=dict(exposure=1))]))          # a found mask: the matte's way into solbe-film
    mid, corner = (lambda p: mean(p.crop(round(.5 * p.w), round(.4 * p.h), 30, 30).luma())), (lambda p: mean(p.crop(8, 8, 40, 40).luma()))
    ok(abs(mid(dm) - mid(du)) < .02 and mid(du) - mid(dp) > .03 and abs(corner(dm) - corner(dp)) < .005, f'a subject lifted with a film: the disc {mid(dp):.3f} -> {mid(dm):.3f} (film +1: {mid(du):.3f}), the corner {corner(dp):.3f} -> {corner(dm):.3f}')
    lab = __import__('lab.looks', fromlist=['x']); m = T.dir / 'shots' / 'dodge.pgm'; m.write_bytes(b'P5\n2 2\n255\n' + bytes([255] * 4))
    R = dict(v=2, film=FILM, p={}, masks=[dict(kind='object', matte=str(m), rect=[.1, .1, .5, .5], invert=True, feather=0, choke=0, adjust=dict(exposure=.5, saturation=-10)), dict(kind='object', matte=str(m), feather=20, choke=0, adjust=dict(exposure=.5)),
                                          dict(kind='luminance', lo=0, hi=.5, feather=10, adjust=dict(exposure=.3)), dict(gr, show=True), dict(gr, adjust=dict(exposure=-.3)), dict(gr, adjust=dict(contrast=10))])
    d, rest = lab.dodges(R)
    ok([(x['ev'], x['invert'], 'matte' in x, 'start' in x) for x in d] == [(.5, True, True, False), (-.3, False, False, True)] and d[0]['rect'] == [.1, .1, .5, .5], f'what goes before the film: {d}')
    ok([x['adjust'] for x in rest['masks']] == [dict(saturation=-10), dict(exposure=.5), dict(exposure=.3), dict(exposure=1), dict(contrast=10)], f'what stays with LightCraft: {[x["adjust"] for x in rest["masks"]]}')
    return f'level {mean(left(masked)):.3f} (film +1: {mean(left(up)):.3f}), grain x{g:.2f}'


@check
def found_masks_follow_the_photo():
    lightcraft(); w, h, cx, cy, r = 600, 400, 330, 180, 90; a = disc_photo(); box = [(cx - r) / w, (cy - r) / h, (cx + r) / w, (cy + r) / h]
    centre = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2); near = lambda p, q, by=.02: abs(p[0] - q[0]) < by and abs(p[1] - q[1]) < by
    L = lambda p: mean(p.luma()); disc, corner = (lambda p: p.crop(p.w * cx // w - 12, p.h * cy // h - 12, 24, 24)), (lambda p: p.crop(8, p.h - 40, 60, 30))
    base = shot(a, dev()); t = time.time(); sub = shot(a, dev(masks=[dict(kind='subject', adjust=dict(exposure=-2))])); first = time.time() - t           # the matte is made here
    i = call(f'/api/matte?id={a}&kind=subject'); ok(i['found'] and i['sure'] and all(abs(x - y) < .03 for x, y in zip(i['box'], box)) and len(i['instances']) == 1, f'/api/matte on the disc: {i}')
    ok(L(disc(sub)) < L(disc(base)) - .15 and abs(L(corner(sub)) - L(corner(base))) < .01, f'a subject mask should darken the disc only: disc {L(disc(base)):.2f} -> {L(disc(sub)):.2f}, corner {L(corner(base)):.3f} -> {L(corner(sub)):.3f}')
    got = changed(sub, base); ok(got and all(abs(x - y) < .03 for x, y in zip(got, box)), f'the darkened part {got and [round(v, 3) for v in got]} is not the disc {[round(v, 3) for v in box]}')
    t = time.time(); shot(a, dev(masks=[dict(kind='subject', adjust=dict(exposure=-1.9))])); again = time.time() - t
    bg = shot(a, dev({'light.exposure': 2}, masks=[dict(kind='background', adjust=dict(exposure=-3))])); lit = shot(a, dev({'light.exposure': 2}))
    ok(L(corner(bg)) < L(corner(lit)) - .05 and abs(L(disc(bg)) - L(disc(lit))) < .02, 'a background mask should darken everything but the disc')
    # straightened: the mask turns with the photo, and the checks' box is where turned() says
    lab = daemon_code(); ang = 10; s0, s1 = shot(a, dev({'finish.angle': ang})), shot(a, dev({'finish.angle': ang}, masks=[dict(kind='subject', adjust=dict(exposure=-2))])); got = changed(s1, s0)
    ok(got and near(centre(got), centre(lab.turned(box, ang, w / h)), .008) and not near(centre(got), centre(box), .008), f'straightened by {ang} degrees the darkened part is at {got and [round(v, 3) for v in centre(got)]}, turned() says {[round(v, 3) for v in centre(lab.turned(box, ang, w / h))]}')
    # "显示蒙版": the mask painted red instead of applied, whatever its state
    q = urllib.parse.urlencode(dict(id=a, size='sm', show=0, look=json.dumps(dev(masks=[dict(kind='subject', on=False, adjust=dict(exposure=-2))])))); f = T.dir / 'shots' / 'show.jpg'; f.write_bytes(call('/img?' + q, raw=True)); red = disc(read_jpg(f))
    ok(mean(red.channel(0)) > mean(red.channel(2)) + .25 and mean(disc(base).channel(0)) < mean(disc(base).channel(2)) + .15, f'show=0 should paint the disc red: red {mean(red.channel(0)):.2f}, blue {mean(red.channel(2)):.2f}')
    # a point on the ground picks nothing: the mask does nothing and says why, in plain words
    i = call(f'/api/matte?id={a}&kind=subject&pick=.05,.9'); ok(not i['found'] and '换个位置' in ' '.join(i['warnings']), f'a pick on the background: {i}')
    none = shot(a, dev(masks=[dict(kind='subject', pick=[.05, .9], adjust=dict(exposure=-2))])); ok(apart(none, base) < .002, 'a mask that found nothing changed the picture')
    i = call(f'/api/matte?id={a}&kind=subject&pick={cx / w},{cy / h}'); ok(i['found'] and i['chosen'] == [1], f'a pick on the disc: {i}')
    p = i['instances'][0]['point']; ok(abs(p[0] - cx / w) < .02 and abs(p[1] - cy / h) < .02 and call(f'/api/matte?id={a}&kind=subject&pick={p[0]},{p[1]}')['chosen'] == [1], f'an instance\'s point should pick it: {p}')
    # a sky the tool is not sure of is not applied until the photographer confirms it on this photo
    dk = dusk_photo(); i = call(f'/api/matte?id={dk}&kind=sky'); ok(i['found'] and not i['sure'] and i['confidence'] < .8 and '暗背景' in ' '.join(i['warnings']), f'a dark smooth top over bright ground is no sure sky: {i}')
    d0, held, used = shot(dk, dev()), shot(dk, dev(masks=[dict(kind='sky', adjust=dict(exposure=2))])), shot(dk, dev(masks=[dict(kind='sky', confirmed=True, adjust=dict(exposure=2))])); top = lambda p: p.crop(20, 10, 100, 60)
    ok(apart(held, d0) < .002 and L(top(used)) > L(top(d0)) + .05, f'an unsure sky: unconfirmed {apart(held, d0):.4f} from the base (should be 0), confirmed top {L(top(d0)):.3f} -> {L(top(used)):.3f}')
    hz = next(x['id'] for x in call('/api/import', dict(paths=[str(T.fix / 'horizon.png')]))['assets'] if x['name'] == 'horizon.png')
    i = call(f'/api/matte?id={hz}&kind=sky'); sky0, sky1 = shot(hz, dev()), shot(hz, dev(masks=[dict(kind='sky', adjust=dict(exposure=-2))])); got = changed(sky1, sky0)
    ok(i['sure'] and got and abs(got[3] - .55) < .03 and got[1] < .02, f'a clear sky over a horizon is applied unseen, down to the horizon: {i["confidence"]}, changed {got}')
    call('/api/remove', dict(ids=[hz]))
    ok(first < 3 and again < .6, f'the first matte and render took {first:.2f} s, a change of the mask\'s slider {again:.2f} s')
    return f'subject, background, straightened, shown, sky; first matte + render {first:.2f} s, a slider change {again * 1000:.0f} ms'


@check
def twigs_leave_a_crossing_branch_out():
    """lab/twigs.py on made-up pictures: a bar that crosses a disc and carries on at both sides leaves the matte; nothing else does"""
    try: import numpy as np
    except ImportError: raise Skip('numpy is not installed')
    daemon_code(); tw = __import__('lab.twigs', fromlist=['x']); n, c, r = 400, 200, 110; yy, xx = np.mgrid[0:n, 0:n]; rr = np.hypot(xx - c, yy - c)
    M = np.clip((r - rr) / 3 + .5, 0, 1).astype(np.float32); tex = ((xx * 7 + yy * 13) % 11 - 5) / 255
    def picture(x0=0, x1=n, bar=(.12, .10, .09)):
        A = np.empty((n, n, 3), np.float32); A[:] = (.35, .5, .85); A[rr < r] = (.8, .8, .78); A += tex[..., None]
        k = np.clip((14 - np.abs(yy - 225)) / 4, 0, 1) * ((xx >= x0) & (xx < x1)); return A * (1 - k[..., None]) + np.array(bar, np.float32) * k[..., None]
    on_bar = (np.abs(yy - 225) < 10) & (rr < r - 6); off_bar = (np.abs(yy - 225) > 24) & (rr < r)
    B = tw.bands(picture(), M); ok(B[on_bar].mean() > .85 and B[off_bar].max() < .05, f'a bar across the disc: {B[on_bar].mean():.2f} of it found, {B[off_bar].max():.2f} beside it')
    ok(tw.bands(picture(0, 0), M).max() == 0, 'a disc with nothing in front lost part of its matte')
    ok(tw.bands(picture(0, c), M).max() == 0, 'a bar that ends on the disc is not a branch crossing in front of it')
    ok(tw.bands(picture(c - r + 12, c + r - 12), M).max() == 0, 'a stripe that stays inside the disc (a marking of the subject) was taken for a branch')
    f = T.dir / 'shots' / 'twigs.pgm'; p = f.with_suffix('.ppm'); f.write_bytes(b'P5\n%d %d\n255\n' % (n, n) + (M * 255).astype(np.uint8).tobytes())
    p.write_bytes(b'P6\n%d %d\n255\n' % (n, n) + (np.clip(picture(), 0, 1) * 255).astype(np.uint8).tobytes()); share = tw.leave_out(f, p)
    ok(.08 < share < .2 and tw.netpbm(f)[225, c] < 20 and tw.netpbm(f)[150, c] > 235, f'leave_out() on the files: {share} of the matte taken')
    # the recipe keeps the wish, a sky has none; the daemon makes another matte for it and says how much was taken (nothing, on a bare disc)
    a = disc_photo(); call('/api/edit', dict(ids=[a], look=dev(masks=[dict(kind='subject', twigs=1, adjust=dict(exposure=.3)), dict(kind='sky', twigs=1, adjust={}), dict(kind='background', adjust={})])))
    m = asset(a)['edit']['masks']; ok(m[0].get('twigs') is True and 'twigs' not in m[1] and 'twigs' not in m[2], f'twigs in the recipes: {m}')
    plain, cut = call(f'/api/matte?id={a}&kind=subject'), call(f'/api/matte?id={a}&kind=subject&twigs=1')
    ok('twigs' not in plain and cut['found'] and cut['twigs'] == 0 and cut['file'] != plain['file'] and cut['box'] == plain['box'], f'the matte with twigs=1: {cut}')
    shot(a, asset(a)['edit']); r = cli('mask', a, 'list'); ok(r.returncode == 0 and '没有找到横在前面的枝条' in r.stdout, f'filmlab mask list: {r.stdout} {r.stderr}')
    r = cli('mask', a, 'set', 1, '--no-twigs'); ok(r.returncode == 0 and 'twigs' not in asset(a)['edit']['masks'][0], f'--no-twigs: {r.stderr}')
    call('/api/edit', dict(ids=[a], look=None))


@check
def matte_patch_is_the_part_round_the_subject():
    w, h, cx, cy, r = 600, 400, 330, 180, 90; disc_photo(); out = T.dir / 'shots' / 'patch.pgm'
    code, j, err = matte('subject', T.fix / 'disc.png', '-o', out, '--patch', 64); ok(code == 0, f'--patch: exit {code} {err}')
    rect = j['output']['rect']; b = out.read_bytes()
    ok(b.startswith(b'P5\n64 64\n255\n') and len(b) == 13 + 64 * 64 and b[13 + 32 * 64 + 32] > 250 and b[13] < 5, 'a .pgm matte should be a binary PGM of the patch, white in the middle of the disc')
    ok(rect[0] < (cx - r) / w < (cx + r) / w < rect[2] and rect[1] < (cy - r) / h < (cy + r) / h < rect[3] and rect[2] - rect[0] < .6, f'the patch {rect} should hold the disc with a margin, not the whole frame')
    ok(all(abs(x - y) < .03 for x, y in zip(j['box'], [(cx - r) / w, (cy - r) / h, (cx + r) / w, (cy + r) / h])) and abs(j['coverage'] - 3.1416 * r * r / (w * h)) < .006, f'box and coverage are still of the whole frame: {j["box"]} {j["coverage"]}')
    code, j, err = matte('subject', T.fix / 'disc.png', '-o', out, '--patch', 64, '--invert'); ok(code == 1 and '--patch' in err, f'--patch with --invert should be refused: exit {code} {err}')


@check
def dxo_matte_lines_up_with_the_trimmed_frame():
    path = os.environ.get('FILMLAB_SELFTEST_DXO', DXO_DEFAULT); lightcraft()
    if not Path(path).is_file() or not MATTE.exists(): raise Skip(f'no DxO DNG at {path} (set FILMLAB_SELFTEST_DXO), or filmlab-matte is not built')
    a = next(x for x in call('/api/import', dict(paths=[path]))['assets'] if x['path'] == path)['id']
    try:
        i = call(f'/api/matte?id={a}&kind=subject'); tool = matte('subject', path)[1]['box']; ok(i['found'], f'no subject in {path}: {i["warnings"]}')
        f0, f1 = T.dir / 'shots' / 'dxo0.jpg', T.dir / 'shots' / 'dxo1.jpg'; lift = {'light.exposure': 1.5}
        for f, L in ((f0, dev(lift)), (f1, dev(lift, masks=[dict(kind='subject', adjust=dict(exposure=-3))]))): f.write_bytes(call('/img?' + urllib.parse.urlencode(dict(id=a, size='lg', look=json.dumps(L))), raw=True))
        try: import numpy as np; from PIL import Image
        except ImportError: raise Skip('numpy or Pillow is not installed')
        d = np.abs(np.asarray(Image.open(f0).convert('L'), float) - np.asarray(Image.open(f1).convert('L'), float)) > 12; ys, xs = np.where(d); H, W = d.shape
        got = [xs.min() / W, ys.min() / H, (xs.max() + 1) / W, (ys.max() + 1) / H]; off = max(abs(x - y) for x, y in zip(got, i['box'])); raw = max(abs(x - y) for x, y in zip(got, tool))
        ok(off < .004, f'the darkened subject {[round(v, 4) for v in got]} is not where /api/matte says {i["box"]} (off by {off:.4f} of the frame)')
        ok(raw > off + .003, f'on this file the box in the decoded frame {tool} should be visibly off ({raw:.4f}); is the rim still trimmed?')
    finally: call('/api/remove', dict(ids=[a]))
    return f'mapped box within {100 * off:.2f}% of the frame; unmapped it is {100 * raw:.2f}% off'


@check
def checks_and_command_line_use_the_masks():
    try: checks_and_command_line()
    finally: call('/api/remove', dict(ids=[T.ids.pop(n) for n in ('disc.png', 'weave.png', 'dusk.png', 'flat.png') if n in T.ids]))          # the photos the mask checks added


def checks_and_command_line():
    try: import numpy, PIL  # noqa: F401
    except ImportError: raise Skip('numpy or Pillow is not installed')
    lightcraft(); a = disc_photo(); w, h, cx, cy, r = 600, 400, 330, 180, 90; q = lambda L: urllib.parse.quote(json.dumps(L))
    c = call(f'/api/check?id={a}&look={q(dev())}')['checks'][0]; rules = {k['id']: k for k in c['rules']}
    ok(rules['subject']['level'] != 'na' and rules['cutout']['level'] != 'na' and all(abs(x - y) < .03 for x, y in zip(c['box'], [(cx - r) / w, (cy - r) / h, (cx + r) / w, (cy + r) / h])), f'the checks should find the subject themselves: box {c.get("box")}, {rules["subject"]}')
    c = call(f'/api/check?id={a}&look={q(dev(masks=[dict(kind="subject", adjust=dict(exposure=-4))]))}')['checks'][0]; rules = {k['id']: k for k in c['rules']}
    ok(rules['subject']['level'] == 'warn' and '暗' in rules['subject']['text'], f'a subject pushed four stops down should be reported: {rules["subject"]}')
    c = call(f'/api/check?id={T.ids["grey.png"]}&look={q(dev())}')['checks'][0]; ok({k['id']: k for k in c['rules']}['cutout']['level'] == 'na', 'flat grey has no subject: the subject rules should say so, not guess')
    call('/api/edit', dict(ids=[a], look=None))
    r = cli('mask', 'disc.png', 'add', 'subject', '--set', 'exposure=0.3', '--set', 'shadows=20'); e = asset(a)['edit']
    ok(r.returncode == 0 and e['v'] == 2 and e['masks'][0]['adjust'] == dict(exposure=.3, shadows=20) and '主体' in r.stdout and '占画面' in r.stdout, f'filmlab mask add subject: exit {r.returncode}\n{r.stdout}{r.stderr}')
    dk = dusk_photo(); r = cli('mask', 'dusk.png', 'add', 'sky', '--set', 'exposure=-0.2'); ok(r.returncode == 0 and '没有启用' in r.stdout and '暗背景' in r.stdout, f'an unsure sky should say that it is not used, and why:\n{r.stdout}{r.stderr}')
    r = cli('mask', 'dusk.png', 'set', 1, '--force', '--set', 'highlights=-15'); m = asset(dk)['edit']['masks'][0]; ok(m.get('confirmed') and m['adjust'] == dict(exposure=-.2, highlights=-15) and '没有启用' not in r.stdout, f'mask set N --force: {m}\n{r.stdout}{r.stderr}')
    r = cli('mask', 'disc.png', 'add', 'luminance', '--lo', '0.7', '--hi', '1', '--set', 'highlights=-30')
    r = cli('mask', 'disc.png', 'add', 'radial', '--center', '0.5,0.5', '--rx', '0.4', '--ry', '0.3', '--invert', '--set', 'exposure=-0.3'); r = cli('mask', 'disc.png', 'list')
    ok([l.split()[0] for l in r.stdout.splitlines()[1:] if l[:3].strip().isdigit()] == ['1', '2', '3'] and '径向（反相）' in r.stdout, f'filmlab mask list:\n{r.stdout}{r.stderr}')
    r = cli('mask', 'disc.png', 'remove', 2); ok([m['kind'] for m in asset(a)['edit']['masks']] == ['subject', 'radial'], f'mask remove 2: {r.stdout}{r.stderr}')
    r = cli('mask', 'disc.png', 'add', 'subject', '--set', 'glow=1'); ok(r.returncode != 0 and '没有这一项' in r.stderr, f'an unknown adjustment should be refused: {r.stdout}{r.stderr}')
    r = cli('mask', 'disc.png', 'clear'); ok('masks' not in asset(a)['edit'] and '没有蒙版' in r.stdout, f'mask clear: {r.stdout}{r.stderr}')
    r = cli('matte', 'disc.png'); ok(r.returncode == 0 and '占画面' in r.stdout and '* 1' in r.stdout, f'filmlab matte:\n{r.stdout}{r.stderr}')
    r = cli('matte', 'grey.png', 'sky'); ok(r.returncode == 0 and '没有找到' in r.stdout, f'filmlab matte on flat grey:\n{r.stdout}{r.stderr}')
    call('/api/edit', dict(ids=[a], look=None))
# ---- 7. culling: camera previews, bursts, focus scores, proposals ---------------------------------

def frame(path, blur=0, bg=(40, 60, 90), at=(450, 300), when=None, turn=None, gain=1):
    """a 900x600 JPEG of a speckled disc on a plain ground, blurred by so many pixels, with a capture time and an orientation in its EXIF"""
    import random
    from PIL import Image, ImageDraw, ImageFilter
    rnd = random.Random(5); im = Image.new('RGB', (900, 600), bg); d = ImageDraw.Draw(im); cx, cy = at; r = 110
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(215, 200, 170))
    for _ in range(900):                                    # fine detail inside the disc only
        x, y = rnd.randint(cx - r, cx + r), rnd.randint(cy - r, cy + r)
        if (x - cx) ** 2 + (y - cy) ** 2 < (r - 4) ** 2: d.rectangle([x, y, x + 2, y + 2], fill=(60, 50, 40))
    if blur: im = im.filter(ImageFilter.GaussianBlur(blur))
    if gain != 1: im = im.point(lambda v: min(255, round(v * gain)))            # the same view, exposed differently
    im.save(path, quality=92)
    r = subprocess.run(['exiftool', '-q', '-overwrite_original', f'-DateTimeOriginal={when[0]}', f'-SubSecTimeOriginal={when[1]}', *([f'-Orientation#={turn}'] if turn else []), str(path)], capture_output=True, text=True)
    ok(r.returncode == 0, f'exiftool could not write the fixture: {r.stderr}')


def jpeg_size(b):
    import io
    from PIL import Image
    ok(b[:2] == b'\xff\xd8', 'not a JPEG'); return Image.open(io.BytesIO(b)).size


@check
def cull_thumbnails_are_the_file_not_a_develop():
    try: import numpy, PIL  # noqa: F401
    except ImportError: raise Skip('numpy or Pillow is not installed')
    if not shutil.which('exiftool'): raise Skip('exiftool is not installed')
    d = T.dir / 'cull'; d.mkdir(); day = '2026:12:12 09:00:'
    for k, blur in enumerate((2.5, 1.2, 0, 1.6, 5)): frame(d / f'a{k}.jpg', blur, when=(day + '01', f'{k}00'))           # one burst, 0.1 s apart, a2 the sharp one
    for k in range(2): frame(d / f'b{k}.jpg', 0, bg=(190, 200, 180), at=(250, 380), when=(day + '01', f'{5 + k}00'))  # no pause, another scene
    for k, blur in enumerate((0, 2)): frame(d / f'c{k}.jpg', blur, when=(day + f'2{k}', '000'))                         # 10 s later, 1 s apart
    frame(d / 'tall.jpg', 0, when=(day + '50', '000'), turn=6)                                                          # stored on its side
    renders = lambda: sum(1 for _ in (T.dir / 'cache' / 'previews').rglob('*.jpg'))
    before = renders(); s = call('/api/import', dict(paths=[str(d)], new=True)); ok(s['imported'] == 10, f'imported {s["imported"]} of 10')
    T.cull = {a['name']: a['id'] for a in s['assets']}; j = job('cull', 60); ok(not j.get('error') and j['took'] is not None, f'the cull job: {j}')
    w, h = jpeg_size(call(f'/img?id={T.cull["a2.jpg"]}&size=sm&look=emb', raw=True)); ok((w, h) == (440, 293), f'the thumbnail is {w}x{h}')
    w, h = jpeg_size(call(f'/img?id={T.cull["tall.jpg"]}&size=sm&look=emb', raw=True)); ok((w, h) == (293, 440), f'a frame stored on its side came out {w}x{h}')
    ok(jpeg_size(call(f'/img?id={T.cull["tall.jpg"]}&size=full&look=emb', raw=True)) == (600, 900), 'the full-size picture of a turned frame is not upright')
    ok(call(f'/img?id={T.cull["a2.jpg"]}&size=full&look=emb', raw=True) == (d / 'a2.jpg').read_bytes(), 'an upright JPEG should be served as it is')
    w, h = jpeg_size(call(f'/img?id={T.ids["chart.png"]}&size=sm&look=emb', raw=True)); ok(w == 300, f'a PNG as its own thumbnail is {w} px wide')
    ok(renders() == before, f'{renders() - before} preview(s) were developed for thumbnails')
    return f'job {j["took"]} s'


@check
def cull_bursts_scores_and_proposals():
    if not getattr(T, 'cull', None): raise Skip('the culling fixtures were not made')
    if not MATTE.exists(): raise Skip(f'{MATTE} is missing; build the package first')
    r = call('/api/bursts'); B = r['bursts']; ids = T.cull; name = {v: k for k, v in ids.items()}
    ok([[name[i] for i in b['ids']] for b in B] == [['a0.jpg', 'a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg'], ['b0.jpg', 'b1.jpg'], ['c0.jpg', 'c1.jpg'], ['tall.jpg']],
       f'bursts: {[[name[i] for i in b["ids"]] for b in B]}')            # a to b is a change of scene without a pause; c0 to c1 is one second
    a = B[0]; F = {name[f['id']]: f for f in a['frames']}
    ok(a['scored'] and name[a['best'][0]] == 'a2.jpg' and F['a2.jpg']['rel'] == 1, f'the sharp frame is not the proposal: {[name[i] for i in a["best"]]}')
    ok([name[i] for i in a['best']] == ['a2.jpg', 'a1.jpg', 'a3.jpg', 'a0.jpg', 'a4.jpg'], f'frames are not ordered by blur: {[(name[i], F[name[i]]["rel"]) for i in a["best"]]}')
    ok('soft' in F['a4.jpg']['flags'] and not F['a2.jpg']['flags'], f'flags: {[(n, f["flags"]) for n, f in F.items()]}')
    b = F['a2.jpg']['box']; ok(abs(b[0] - 340 / 900) < .03 and abs(b[3] - 410 / 600) < .03 and b[0] < F['a2.jpg']['c'][0] < b[2], f'the subject box is {b}')
    ok(abs(a['t1'] - a['t0'] - .4) < .01 and name[B[2]['best'][0]] == 'c0.jpg', 'sub-second times or the second burst are off')
    c = r['counts']; ok(c == dict(photos=10, kept=0, rejected=0, undecided=10, bursts=4, bursts_undecided=4), f'counts: {c}')
    s = call('/api/state'); ok(len(s['bursts']) == 4 and s['bursts'][0]['best'] == a['best'] and next(x for x in s['assets'] if x['name'] == 'a4.jpg')['cull']['flags'] == ['soft'], 'the state does not carry bursts and flags')
    ok([len(b['ids']) for b in call('/api/bursts?gap=.5')['bursts']] == [5, 2, 1, 1, 1] and len(call('/api/cull', dict(gap=.05))['bursts']) == 10, 'the gap does not regroup the bursts')
    call('/api/cull', dict(gap=2))
    # proposals: reading changes nothing; applying keeps and never rejects unless told to
    p = call('/api/cull?keep=2')['proposals']; ok([[name[i] for i in x['keep']] for x in p] == [['a2.jpg', 'a1.jpg'], ['b0.jpg', 'b1.jpg'], ['c0.jpg'], ['tall.jpg']], f'proposals: {[x["keep_names"] for x in p]}')       # a second frame only when it is not flagged: c1 is soft
    ok(all(x['flag'] == 0 for x in call('/api/state')['assets']), 'reading the proposals flagged something')
    call('/api/rate', dict(ids=[ids['a2.jpg']], flag=-1)); p = call('/api/cull?keep=1')['proposals']; ok(p[0]['keep_names'] == ['a1.jpg'], 'a rejected frame was proposed')
    call('/api/rate', dict(ids=[ids['a2.jpg']], flag=0)); call('/api/rate', dict(ids=[ids['c1.jpg']], flag=1))
    r = call('/api/cull', dict(keep=1, brief=True)); ok(set(r) == {'rev', 'proposals', 'applied'} and r['applied'] and len(r['proposals']) == 3, f'a brief answer: {sorted(r)}')
    flags = {x['name']: x['flag'] for x in call('/api/state')['assets']}
    ok(flags == {**dict.fromkeys(flags, 0), 'a2.jpg': 1, 'b0.jpg': 1, 'c1.jpg': 1, 'tall.jpg': 1}, f'after applying: {flags}')        # the burst decided by hand keeps its choice
    c = call('/api/bursts')['counts']; ok((c['kept'], c['rejected'], c['bursts_undecided']) == (4, 0, 0), f'counts after applying: {c}')
    env = {**os.environ, 'FILMLAB_HOME': str(T.dir / 'home'), 'FILMLAB_CACHE': str(T.dir / 'cache')}; cli = lambda *args: subprocess.run([sys.executable, str(HERE / 'filmlab'), *args], env=env, capture_output=True, text=True)
    call('/api/rate', dict(ids=list(ids.values()), flag=0)); r = cli('cull', '--propose'); ok(r.returncode == 0 and r.stdout.count('\n') == 4 and 'a2.jpg' in r.stdout, f'filmlab cull --propose: {r.stdout}{r.stderr}')
    ok(all(x['flag'] == 0 for x in call('/api/state')['assets']), 'filmlab cull --propose flagged something')
    r = cli('cull', '--apply-proposals', '--reject-rest'); flags = {x['name']: x['flag'] for x in call('/api/state')['assets']}
    ok(r.returncode == 0 and sum(v == 1 for v in flags.values()) == 4 and sum(v == -1 for v in flags.values()) == 6 and flags['a2.jpg'] == 1, f'--apply-proposals --reject-rest: {flags} {r.stderr}')
    r = cli('bursts'); ok(r.returncode == 0 and r.stdout.count('\n') == 4 and '建议 a2.jpg' in r.stdout and '留 1' in r.stdout, f'filmlab bursts: {r.stdout}{r.stderr}')
    ok(any(e['path'].startswith('/api/bursts') for e in call('/api/describe')['endpoints']), '/api/bursts is not described')
    call('/api/project', dict(id=T.project))
    return f'a2 {F["a2.jpg"]["rel"]}, a1 {F["a1.jpg"]["rel"]}, a4 {F["a4.jpg"]["rel"]}'


@check
def cull_ranks_head_and_focus_marks_soft_bursts_and_groups():
    sys.path.insert(0, str(HERE)); from lab import cull                       # bursts() on made-up records: no picture is read
    box = [.4, .4, .6, .6]; fr = lambda t, **k: dict(t=t, box=box, af=[.5, .5], c=[.5, .5], **k)
    D = [fr(0, score=20, sa=20, pk=.4, crisp=.5), fr(.1, score=18, sa=18, pk=.9, crisp=.5), fr(.2, score=19, sa=9, pk=.88, crisp=.5),      # the sharpest looks away; the third is soft where the camera focused
         fr(10, score=9, crisp=.2), fr(10.1, score=12, crisp=.25),                                                                       # a record of the older pass: no sa, no pk; nothing crisp
         dict(fr(20, score=10, crisp=.5), box=[0, 0, .2, .2])]                                                                           # the subject is elsewhere
    rows = [dict(id=k, name=f'f{k}', flag=0, sig=None, data=json.dumps(d)) for k, d in enumerate(D)]; db = cull.db; cull.db = lambda: type('DB', (), dict(execute=lambda self, *a: rows))()
    try: B = cull.bursts(1, 2)
    finally: cull.db = db
    ok([b['ids'] for b in B] == [[0, 1, 2], [3, 4], [5]], f'bursts: {[b["ids"] for b in B]}')
    ok(B[0]['best'] == [1, 2, 0], f'the frame with the head showing and the focus on it is not the proposal: {B[0]["best"]}')
    ok(B[0]['frames'][0]['rel'] == 1 and not any(f['flags'] for f in B[0]['frames']), 'the pose must not change the sharpness bar or flag a frame soft')
    ok(B[1]['best'] == [4, 3], f'records without the new measures are not ordered by their score: {B[1]["best"]}')
    ok([b['soft'] for b in B] == [False, True, False], f'soft throughout: {[b["soft"] for b in B]}')
    ok([b['group'] for b in B] == [1, 1, 2], f'groups: {[b["group"] for b in B]}')


@check
def cull_reads_the_pictures_inside_a_raw():
    f = next((Path(p) for p in ([os.environ['FILMLAB_SELFTEST_RAW']] if os.environ.get('FILMLAB_SELFTEST_RAW') else []) + RAW_DEFAULTS if Path(p).suffix.lower() == '.arw' and Path(p).is_file()), None)
    if not f or not shutil.which('exiftool'): raise Skip('no Sony ARW at hand, or no exiftool')
    s = call('/api/import', dict(paths=[str(f)], new=True)); a = s['assets'][0]; job('cull', 60)
    emb = lambda tag: subprocess.run(['exiftool', '-b', '-' + tag, str(f)], capture_output=True).stdout
    ok(call(f'/img?id={a["id"]}&size=lg&look=emb', raw=True) == emb('PreviewImage'), 'lg is not the embedded preview')
    full = call(f'/img?id={a["id"]}&size=full&look=emb', raw=True); ok(full == emb('JpgFromRaw') and len(full) > 500000, 'full is not the full-size embedded JPEG')
    b = call('/api/bursts')['bursts'][0]; fr = b['frames'][0]; note = ''
    if f == Path(EAGLE) and MATTE.exists(): ok(overlap(fr['box'], EAGLE_BOX) > .7 and b['scored'], f'the eagle is at {EAGLE_BOX}, the preview gave {fr.get("box")}'); note = f'box overlap {overlap(fr["box"], EAGLE_BOX):.2f}'
    call('/api/project', dict(id=s['project'], delete=True)); call('/api/project', dict(id=T.project))
    return note


# ---- 9. the denoise job (DxO PureRAW) and the switch of a photo's source ------------------------------

FAKE_DXO = """import os, shutil, sys, time
from pathlib import Path
for line in Path(sys.argv[-1]).read_text().splitlines():       # stand-in for DxO PureRAW: the batch file names the RAWs
    raw = Path(line)
    if 'hang' in raw.stem: time.sleep(600)
    if 'none' in raw.stem or not os.environ.get('FAKE_DXO_DNG'): continue
    shutil.copy(os.environ['FAKE_DXO_DNG'], raw.parent / f'{raw.stem}-DxO_DeepPRIME XD2s.dng')
"""


@check
def denoise_maps_crops_and_masks_between_frames():
    os.environ.update(FILMLAB_HOME=str(T.dir / 'home'), FILMLAB_CACHE=str(T.dir / 'cache')); from lab import dxo
    m = dict(map=[.98, -30.5, .985, 12.25], size0=[7008, 4672], size1=[6842, 4576]); there = lambda L, back=False: json.loads(dxo.remap(json.dumps(L), m, back))
    near = lambda a, b, e: all(abs(x - y) <= e for x, y in zip(a, b))
    def corners(L, W, H):
        """the crop's corners in pixels of the unturned frame, written out here from the definition of the straightened frame"""
        t = math.radians(L['p'].get('finish.angle', 0)); z = math.cos(t) + abs(math.sin(t)) * max(W / H, H / W); x, y, w, h = L['crop']
        return [(W / 2 + (u - .5) * W / z * math.cos(t) - (v - .5) * H / z * math.sin(t), H / 2 + (u - .5) * W / z * math.sin(t) + (v - .5) * H / z * math.cos(t)) for u, v in ((x, y), (x + w, y), (x, y + h), (x + w, y + h))]
    for angle, (sx, tx, sy, ty) in ((0, m['map']), (4.5, (.98, -80.5, .98, 42.25)), (-12, (.98, -80.5, .98, 42.25))):          # turned, the picture area stays a rectangle only when both scales are one
        k = dict(m, map=[sx, tx, sy, ty]); L = dict(v=2, film=None, p={'finish.angle': angle} if angle else {}, crop=[.3, .25, .45, .5]); D = json.loads(dxo.remap(json.dumps(L), k))
        want = [(sx * px + tx, sy * py + ty) for px, py in corners(L, 7008, 4672)]; got = corners(D, 6842, 4576)
        ok(all(near(a, b, .3) for a, b in zip(got, want)), f'angle {angle}: the crop\'s corners moved off the picture area: {got} instead of {want}')
        B = json.loads(dxo.remap(json.dumps(D), k, True))['crop']; ok(near(B, L['crop'], 2e-5), f'angle {angle}: there and back is not the same crop: {B}')
    L = dict(v=2, film=None, p={}, crop=[0, 0, .5, .5]); D = there(L)             # the DNG lacks the original's left edge: the crop is cut there, the rest stays
    ok(D['crop'][0] == 0 and abs(D['crop'][2] * 6842 - (.98 * 3504 - 30.5)) < .1 and abs((D['crop'][1] + D['crop'][3]) * 4576 - (.985 * 2336 + 12.25)) < .1, f'a crop past the DNG\'s edge: {D["crop"]}')
    ok('crop' not in there(dict(v=2, film=None, p={})) and dxo.remap(None, m) is None, 'an edit without a crop should stay without one')
    L = dict(v=2, film=None, p={}, masks=[dict(kind='radial', invert=False, feather=50, center=[.4, .6], rx=.1, ry=.2, angle=0, adjust=dict(exposure=.5)),
                                          dict(kind='linear', invert=False, feather=0, start=[.5, 0], end=[.5, .4], adjust=dict(exposure=-.5)),
                                          dict(kind='luminance', invert=False, feather=10, lo=.7, hi=1, adjust=dict(highlights=-40))])
    D = there(L)['masks']; c = D[0]['center']
    ok(near([c[0] * 6842, c[1] * 4576], [.98 * .4 * 7008 - 30.5, .985 * .6 * 4672 + 12.25], .5) and abs(D[0]['rx'] * 6842 - .98 * .1 * 7008) < .5 and abs(D[0]['ry'] * 4576 - .985 * .2 * 4672) < .5, f'the radial mask moved off its place: {D[0]}')
    ok(near([D[1]['end'][0] * 6842, D[1]['end'][1] * 4576], [.98 * .5 * 7008 - 30.5, .985 * .4 * 4672 + 12.25], .5) and D[2] == L['masks'][2], f'the linear mask moved off its place, or the luminance mask changed: {D[1:]}')
    B = there(dict(L, masks=D), True)['masks']; ok(near(B[0]['center'] + [B[0]['rx'], B[0]['ry']] + B[1]['start'] + B[1]['end'], [.4, .6, .1, .2, .5, 0, .5, .4], 3e-4), f'masks there and back: {B}')
    # a matte file stays the file it is; the part of the frame it lies over moves, and a point that picks a subject moves with the picture
    K = there(dict(v=2, film=None, p={}, masks=[dict(kind='object', invert=False, feather=0, choke=0, matte='/m.pgm', adjust=dict(exposure=.4)), dict(kind='subject', invert=False, feather=0, pick=[.4, .6], adjust=dict(exposure=.4))]))['masks']
    ok(K[0]['matte'] == '/m.pgm' and near([K[0]['rect'][0] * 6842, K[0]['rect'][1] * 4576, K[0]['rect'][2] * 6842, K[0]['rect'][3] * 4576], [-30.5, 12.25, .98 * 7008 - 30.5, .985 * 4672 + 12.25], .1), f'the matte should lie over the same picture area: {K[0]}')
    ok(near([K[1]['pick'][0] * 6842, K[1]['pick'][1] * 4576], [.98 * .4 * 7008 - 30.5, .985 * .6 * 4672 + 12.25], .5), f'the pick point moved off its subject: {K[1]}')
    B = there(dict(v=2, film=None, p={}, masks=K), True)['masks']; ok('rect' not in B[0] and near(B[1]['pick'], [.4, .6], 3e-4), f'a matte and a pick point there and back: {B}')
    try: import numpy as np
    except ImportError: return 'registration not checked: no numpy'
    r = np.random.default_rng(1); A = np.kron(r.normal(size=(140, 200)), np.ones((6, 6))) + r.normal(size=(840, 1200)); got = dxo.register(A, A[10:-14, 6:-2])
    ok(got and near(got[:4], [1, -6, 1, -10], .05), f'a frame cut by 6 and 10 px registers as {got}')
    ok(dxo.register(np.zeros((600, 800)), np.zeros((590, 790))) is None, 'a flat picture should not register')
    ok(dxo.wants(dict(path='a.ARW', meta=dict(iso=800))) and not dxo.wants(dict(path='a.ARW', meta=dict(iso=640))) and not dxo.wants(dict(path='a.dng', meta=dict(iso=3200))) and not dxo.wants(dict(path='a.ARW', meta='{"iso": 3200}', dxo='{"on": true}')),
       'wants() should say yes to a camera RAW from ISO 800 that has no denoised DNG')


@check
def a_matte_may_reach_past_the_frame():
    """after a switch of source a matte lies over a rectangle a little larger or smaller than the frame"""
    lightcraft(); a = T.ids['chart.png']; pgm = T.dir / 'half.pgm'; pgm.write_bytes(b'P5\n256 256\n255\n' + b''.join(bytes(255 if x < 128 else 0 for x in range(256)) for y in range(256)))
    m = lambda rect: shot(a, dev(masks=[dict(kind='object', matte=str(pgm), adjust=dict(exposure=2), **({'rect': rect} if rect else {}))])); left = lambda p: mean(p.crop(0, 0, p.w // 2 - 8, p.h // 2).luma()); right = lambda p: mean(p.crop(p.w // 2 + 8, 0, p.w // 2 - 8, p.h // 2).luma())
    base, whole, wide, off = shot(a, dev()), m(None), m([-.012, -.01, 1.012, 1.01]), m([.5, 0, 1.5, 1])
    ok(left(whole) > left(base) + .03 and abs(right(whole) - right(base)) < .01, 'a matte of the left half should lift the left half only')
    ok(abs(left(wide) - left(whole)) < .01 and abs(right(wide) - right(base)) < .01, f'a matte that reaches 1% past the frame should do what the whole-frame one does: left {left(wide):.3f} against {left(whole):.3f}')
    ok(right(off) > right(base) + .03 and abs(left(off) - left(base)) < .01, 'a matte laid over the right half and beyond should lift the right half, and nothing where it does not lie')


@check
def denoise_job_skips_fails_and_gives_up():
    """the queue with a stand-in for PureRAW: never the real application"""
    before = sorted(p.name for p in (T.dir / 'camera').rglob('*')); s = call('/api/import', dict(paths=[str(T.dir / 'camera')])); ids = {a['name']: a['id'] for a in s['assets']}
    ok(s['job']['denoise'] is None and all(a['dxo'] is None and not a['wants'] for a in s['assets']), 'the state should say that nothing is denoised yet')
    ok('没有选照片' in refused('/api/denoise', dict(ids=[])) and '还没有降噪后的 DNG' in refused('/api/denoise', dict(ids=[ids['chart.png']], use=True)), 'an empty request, or a switch without a DNG, should be refused')
    t = time.time(); call('/api/denoise', dict(ids=[ids['chart.png'], ids['none.ARW']])); s = call('/api/denoise', dict(ids=[ids['hang.ARW'], ids['none.ARW']])); j = s['job']['denoise']
    ok(j['running'] and j['total'] == 3, f'two requests should be one queue of three photos: {j}'); j = job('denoise', 60); r = {x['name']: x for x in j['results'].values()}; took = time.time() - t
    ok(j['done'] == 3 and r['chart.png']['state'] == 'skipped' and 'RAW' in r['chart.png']['why'], f'a PNG should be skipped with the reason: {r.get("chart.png")}')
    ok(r['none.ARW']['state'] == 'failed' and '没有输出' in r['none.ARW']['why'], f'a file DxO wrote nothing for should fail with the reason: {r.get("none.ARW")}')
    ok(r['hang.ARW']['state'] == 'failed' and '没有动静' in r['hang.ARW']['why'] and 2 < took < 30, f'a file DxO hangs on should be given up after the limit (took {took:.1f} s): {r.get("hang.ARW")}')
    ok(len(j['failed']) == 2 and all(a['dxo'] is None for a in call('/api/state')['assets']), 'a failed photo must stay on its original')
    ok(sorted(p.name for p in (T.dir / 'camera').rglob('*')) == before, 'the job wrote beside the originals')
    ok(not any((T.dir / 'home' / 'dxo').rglob('*.ARW')), 'the copies of the RAW files were left behind')
    call('/api/remove', dict(ids=[ids['hang.ARW'], ids['none.ARW']]))
    return f'{took:.1f} s'


def offset(a, b, reach=12):
    """how far picture b lies from picture a, in pixels (dx, dy), by the best match of their edges"""
    import numpy as np
    def edges(p): g = np.array(p.luma()).reshape(p.h, p.w); g = np.log(g + .02); return np.abs(np.diff(g, axis=1))[:-1] + np.abs(np.diff(g, axis=0))[:, :-1]
    A, B = edges(a), edges(b); h, w = min(A.shape[0], B.shape[0]) - 2 * reach, min(A.shape[1], B.shape[1]) - 2 * reach; core = A[reach:reach + h, reach:reach + w]; core = core - core.mean()
    score = {(dx, dy): float((core * (lambda q: q - q.mean())(B[reach + dy:reach + dy + h, reach + dx:reach + dx + w])).sum()) for dx in range(-reach, reach + 1) for dy in range(-reach, reach + 1)}
    return max(score, key=score.get)


@check
def denoised_dng_becomes_the_source():
    lightcraft(); dng = os.environ.get('FILMLAB_SELFTEST_DXO', DXO_DEFAULT)
    if not Path(dng).is_file() or not Path(EAGLE).is_file(): raise Skip(f'needs {EAGLE} and its DxO DNG at {dng}')
    try: import numpy  # noqa: F401
    except ImportError: raise Skip('numpy is not installed')
    try:
        a = next(x for x in call('/api/import', dict(paths=[EAGLE], new=True))['assets'] if x['path'] == EAGLE); i = a['id']; ok(a['wants'] and a['dxo'] is None, f'an ISO 3200 RAW should be offered for denoising: {a}')
        L = dev({'finish.angle': 2, 'light.exposure': 1.5}, crop=[.25, .4, .45, .45], masks=[dict(kind='radial', center=[.43, .62], rx=.1, ry=.2, adjust=dict(exposure=.5))])
        call('/api/edit', dict(ids=[i], look=L)); L = asset(i)['edit']; call('/api/version', dict(id=i, save='裁过')); first, = export([i], long_edge=1200); P0 = read_png(first); before = shot(i, None)
        call('/api/denoise', dict(ids=[i])); j = job('denoise', 120); r = j['results'][str(i)]; ok(r['state'] == 'done', f'the job did not finish: {r}')
        b = asset(i); D = b['edit']; ok(b['dxo'] == dict(on=True) and not b['wants'] and b['key'] != a['key'] and b['path'] == EAGLE and b['name'] == a['name'], f'the asset should say it uses the denoised DNG and stay the same photo: {b}')
        f = next((T.dir / 'home' / 'dxo' / str(i)).glob('*.dng'), None); ok(f and not list(Path(EAGLE).parent.glob('*DxO*')), 'the DNG should be in filmlab\'s own folder and nowhere near the original')
        ok(D['crop'] != L['crop'] and D['masks'][0]['center'] != L['masks'][0]['center'] and D['p'] == L['p'], f'the crop and the mask should have moved to the DNG\'s frame: {D}')
        ok(b['versions'][0]['look'] == D, f'a kept version should move to the DNG\'s frame with the edit: {b["versions"]}')
        after = shot(i, None); ok(before.w / before.h != after.w / after.h and 425 <= max(after.w, after.h) < 440, f'the picture before the edit should come from the trimmed DNG: {before.w}x{before.h} -> {after.w}x{after.h}')
        img = lambda k: raw_get('/img?' + urllib.parse.urlencode(dict(id=i, k=k, size='sm', look='orig')))[1]['cache-control']
        ok('max-age' in img(b['key']) and img(a['key']) == 'no-store', 'a preview asked for under the photo\'s earlier source must not be cached by the browser')
        second, = export([i], long_edge=1200); P1 = read_png(second); ok(second.name.startswith('DSC00176__develop'), f'an export should keep the photo\'s own name: {second.name}')
        d1 = offset(P0, P1); ok(max(map(abs, d1)) <= 2, f'the same crop from the DNG lies {d1} px away from the one from the RAW (1200 px wide)')
        call('/api/edit', dict(ids=[i], look=L)); loose, = export([i], long_edge=1200); d2 = offset(P0, read_png(loose)); ok(max(map(abs, d2)) >= 4, f'this pair cannot show a crop that was not moved: {d2}')
        call('/api/edit', dict(ids=[i], look=L, k=a['key'])); ok(asset(i)['edit'] == D, f'an edit made on the original that arrives after the DNG should be moved to the DNG\'s frame: {asset(i)["edit"]}')
        call('/api/edit', dict(ids=[i], look=D, k=b['key'])); ok(asset(i)['edit'] == D, 'an edit made on the DNG should be stored as it is')
        ok('已经降噪过' in (call('/api/denoise', dict(ids=[i])) and job('denoise')['results'][str(i)]['why']), 'a photo with a DNG should not be denoised twice')
        back = call('/api/denoise', dict(ids=[i], use=False)); c = asset(i); E = c['edit']
        ok(c['dxo'] == dict(on=False) and c['key'] == a['key'] and all(abs(x - y) < 2e-5 for x, y in zip(E['crop'], L['crop'])) and all(abs(x - y) < 3e-4 for x, y in zip(E['masks'][0]['center'], L['masks'][0]['center'])), f'back on the original the edit should be what it was: {E}')
        ok(all(abs(x - y) < 2e-5 for x, y in zip(c['versions'][0]['look']['crop'], L['crop'])), f'back on the original the kept version should be where it was: {c["versions"]}')
        third, = export([i], long_edge=1200); ok(max(map(abs, offset(P0, read_png(third)))) == 0 and apart(P0, read_png(third)) < .004, 'back on the original the export is not the first one')
        call('/api/denoise', dict(ids=[i], use=True)); ok(asset(i)['dxo'] == dict(on=True) and all(abs(x - y) < 2e-5 for x, y in zip(asset(i)['edit']['crop'], D['crop'])), 'switching to the DNG again should give the same crop again')
        def grey(pic): q = pic.crop(int(.3 * pic.w) - 6, int(.2 * pic.h) - 6, 12, 12); ch = [mean(q.channel(n)) for n in range(3)]; return max(ch) - min(ch)
        w = call(f'/api/wbpick?id={i}&x=.3&y=.2'); was, now = grey(shot(i, dev())), grey(shot(i, dev(w)))          # the picker asks the DNG, in the DNG's trimmed frame
        ok(now < .03 and (now < was or was < .03), f'the white-balance picker on the denoised DNG gave {w}; the spot went from {was:.3f} to {now:.3f} off neutral')
    finally: call('/api/project', dict(id=T.project))
    return f'{r["seconds"]} s for the stand-in and the registration; crop from the DNG {d1} px off, unmoved {d2} px'


@check
def page_scripts_parse():
    """a module that does not parse stops the whole page without a word"""
    if not shutil.which('node'): raise Skip('node is not installed')
    for f in sorted((HERE / 'web').glob('*.js')):
        r = subprocess.run(['node', '--check', '--input-type=module'], input=f.read_text(), capture_output=True, text=True); ok(r.returncode == 0, f'{f.name}: {r.stderr.strip()[:300]}')


# ---- 10. the tonal baseline of a RAW without a film -------------------------------------------------

@check
def baseline_is_one_for_a_raw_and_its_dxo_dng_and_keeps_deep_shadows():
    lightcraft(); dng = os.environ.get('FILMLAB_SELFTEST_DXO', DXO_DEFAULT)
    if not Path(dng).is_file() or not Path(EAGLE).is_file(): raise Skip(f'needs {EAGLE} and its DxO DNG at {dng}')
    try:
        A = call('/api/import', dict(paths=[EAGLE, dng], new=True))['assets']; a = next(x['id'] for x in A if x['path'] == EAGLE); d = next(x['id'] for x in A if x['path'] == dng)
        # a version 1 edit of a RAW is still solbe-film alone with the decoder as it was: the new baseline is only the hand-off to LightCraft
        call('/api/edit', dict(ids=[a], look=look({'raw.colorNoiseReduction': .5, 'raw.luminanceNoiseReduction': .3, 'finish.contrast': 1.1}, ev=.3))); e = asset(a)['edit']
        old = T.dir / 'shots' / 'v1raw.jpg'; legacy_render(EAGLE, old, e, '--long-edge', 440); ok('v' not in e and read_jpg(old).v == shot(a, e).v, 'a version 1 edit of a RAW no longer renders as solbe-film alone does')
        call('/api/edit', dict(ids=[a], look=None))
        def tones(p): c = p.crop(p.w // 4, p.h // 4, p.w // 2, p.h // 2); l = sorted(c.luma()); return mean(l), l[len(l) // 20]          # the middle of the frame: the two frames differ at the edges
        (ma, sa), (md, sd) = tones(shot(a, dev())), tones(shot(d, dev()))
        ok(abs(ma - md) < .02 and abs(sa - sd) < .02, f'the default develop of the RAW and of its DxO DNG should open alike: brightness {ma:.3f} and {md:.3f}, darkest 5% at {sa:.3f} and {sd:.3f}')
        ok(.2 < ma < .45 and sa < .08, f'the default develop of this dark photo: brightness {ma:.3f}, darkest 5% at {sa:.3f}; it should be neither lifted to grey nor far from where it was')
        l, t, r, b = EAGLE_BOX; res = []
        for i in (a, d):                # the eagle's body, lifted three stops: the decoder's shadow bias left it exact black, with nothing for a mask to lift
            p = shot(i, dev({'light.exposure': 3})); body = p.crop(int(l * p.w), int((t + b) / 2 * p.h), int((r - l) * p.w), int((b - t) / 2 * p.h)).luma(); res.append((mean(1 if v < .012 else 0 for v in body), mean(body)))
        ok(all(k < .05 and m > .05 for k, m in res), f'lifted by 3 EV the darkest part should hold tone: share of black and brightness for the RAW and the DNG: {res}')
    finally: call('/api/project', dict(id=T.project))
    return f'RAW {ma:.3f}/{sa:.3f}, DxO {md:.3f}/{sd:.3f}; lifted: black {100 * res[0][0]:.1f}% and {100 * res[1][0]:.1f}%'


# ---- last: removal ------------------------------------------------------------------------------

# ---- 9. 一键出图 (lab/auto.py): no model is ever called here ------------------------------------------

@check
def oneclick_rules_are_pure():
    try: import numpy, PIL  # noqa: F401
    except ImportError: raise Skip('numpy or Pillow is not installed')
    os.environ.update(FILMLAB_HOME=str(T.dir / 'home'), FILMLAB_CACHE=str(T.dir / 'cache'))
    from lab import auto as A
    ok(A.ratio_of('16:9') == 16 / 9 and A.ratio_of('2:3') == 1.5 and A.ratio_of('none') is None and A.ratio_of('1.5') == 1.5, 'ratio_of')
    try: A.ratio_of('wide'); raise AssertionError('a ratio that is not one was accepted')
    except ValueError: pass
    inst = lambda area, edge: dict(instances=[dict(index=1, area=area, touches_edge=edge)], chosen=[1], box=[.3, .3, .6, 1]); person = dict(coverage=.1, box=[.32, .3, .58, 1])
    ok([A.kind_of(inst(.02, False), None), A.kind_of(None, None), A.kind_of(inst(.3, True), None), A.kind_of(inst(.26, False), dict(coverage=.006, box=[0, 0, 1, 1])), A.kind_of(inst(.3, True), person),
        A.kind_of(inst(.08, False), dict(coverage=.34, box=[0, .1, .65, 1])), A.kind_of(None, person)] == ['animal', 'landscape', 'landscape', 'animal', 'person', 'animal', 'person'],
       'kind_of: a small subject is an animal, none or one that runs off the frame is a landscape, a person is a person matte where the subject is; a "person" somewhere else (an owl day) is not')
    owl = dict(inst(.3, True), animal=.6); ok([A.kind_of(owl, None), A.kind_of(owl, person), A.kind_of(dict(inst(.3, True), animal=.002), None)] == ['animal', 'animal', 'landscape'],
       'kind_of: a subject that fills the frame is an animal when the classifier sees one (an owl cut by the lower edge), also where the person matte sees a "person"; a rock is still the scene')
    u = dict(w=6000, h=4000, kind='animal', box=[.36, .48, .49, .77]); inside = lambda c, b: c[0] <= b[0] and c[1] <= b[1] and c[0] + c[2] >= b[2] and c[1] + c[3] >= b[3]
    for r in (16 / 9, 1.5, 1, .8, 4 / 3):
        for v in (u, dict(u, w=4000, h=6000), dict(u, box=[.02, .5, .2, .9]), dict(u, kind='person', box=[.3, .3, .6, .95])):
            c, word = A.crop_for(v, r); want = r if v['w'] >= v['h'] else 1 / r
            if c is None: ok(word == '' or '没有裁切' in word, f'no crop without a reason: {word}'); continue
            ok(abs(c[2] * v['w'] / (c[3] * v['h']) - want) < .01 * want, f'crop {c} of {v["w"]}x{v["h"]} is not {want:.3f}')
            ok(inside(c, v['box']) and c[0] >= 0 and c[1] >= 0 and c[0] + c[2] <= 1.0001 and c[1] + c[3] <= 1.0001, f'crop {c} cuts the subject {v["box"]} or leaves the frame')
    c, _ = A.crop_for(u, 16 / 9); ok(abs(c[0] + c[2] / 2 - .425) < .01 and abs(c[1] + c[3] / 2 - .625) < .01 and .45 < c[3] < .62, f'a small subject should sit in the middle of a crop about half the frame high: {c}')
    c, word = A.crop_for(dict(u, box=[.3, .02, .7, .98]), 16 / 9); ok(c is None and '装不下' in word, f'a subject taller than a 16:9 crop must leave the photo uncropped and say so: {c} {word}')
    c, word = A.crop_for(dict(u, kind='landscape', box=None), 1.5); ok(c is None and word == '', f'3:2 of a 3:2 landscape is no crop: {c}')
    c, _ = A.crop_for(dict(u, kind='landscape', box=None), 16 / 9); ok(c[0] == 0 and c[2] == 1 and abs(c[1] + c[3] / 2 - .5) < .001, f'a landscape is cut evenly top and bottom: {c}')
    c, _ = A.crop_for(dict(u, kind='person', box=[.36, .36, .62, .97]), 16 / 9); ok(abs(c[1] - .1562) < .01, f'a person keeps the feet when headroom and feet do not both fit: {c}')
    c, _ = A.crop_for(dict(u, kind='person', box=[.36, .36, .62, .8]), 16 / 9); ok(abs(c[1] - .1562) < .01 or abs(c[1] - .23) < .01, f'headroom above a person: {c}')
    c, _ = A.crop_for(dict(u, frame=[.2, .4, .6, .7]), 16 / 9); ok(inside(c, [.2, .4, .6, .7]), f'two subjects are framed together: {c}')
    third = [.4, .2, .5, .36]; c0, _ = A.crop_for(u, 16 / 9); c, _ = A.crop_for(dict(u, all=[u['box'], third]), 16 / 9)
    ok(c0[1] > third[1] and inside(c, third) and inside(c, u['box']), f'another subject on the edge of the crop comes in whole: {c0} -> {c}')
    # exposure: only a dim frame is raised, a landscape is left, white feathers are pulled under the top; never chased by the subject
    t = lambda kind, s, ev=0, **k: A.target(dict(kind=kind, n={'med': 30, **s}, **k), {'med': 30, **s}, ev)        # n: the photo as it came, s: as it is now
    ok(t('animal', dict(p95=30, sub=5)) > .5 and t('animal', dict(p95=70, sub=5)) == 0 and t('landscape', dict(p95=20)) == 0 and t('person', dict(p95=50)) > .5, 'target: a dim frame goes up, a dark subject in a bright frame does not move the exposure')
    ok(t('animal', dict(p95=30), ev=1.8) == 0 and t('animal', dict(p95=95, sub95=99), white=True) < 0, 'target: the exposure stops at its limit; white feathers come down')
    ok(0 < t('animal', dict(p95=60, sub=5)) <= .4, 'target: a bright end that fell short comes up, by at most 0.4 stops')
    ok(t('animal', dict(med=60, p95=80, sub=50, out=55)) < 0 and t('animal', dict(med=60, p95=80, sub=20, out=60)) == 0, 'target: a bright frame comes down, but not when the subject is darker than what surrounds it')
    L = dict(p={'light.highlights': -10, 'light.whites': 10, 'vignette.amount': -8}, masks=[dict(name='主体', adjust=dict(exposure=.25, shadows=14)), dict(name='四周收光', adjust=dict(exposure=-.3))])
    did = A.second_try(L, [('white', 'warn', '', ''), ('light', 'bad', '', ''), ('cutout', 'warn', '', '')])
    ok(did and L['p']['light.highlights'] == -40 and L['p']['light.whites'] == 0 and [m['name'] for m in L['masks']] == ['主体'] and L['masks'][0]['adjust']['exposure'] < .25 and 'vignette.amount' not in L['p'],
       f'the second try should pull back what caused each warning: {did} {L}')
    ok(A.second_try(dict(p={}, masks=[]), [('err', 'bad', '', '')]) == '', 'nothing to pull back should say so')
    from lab.schema import ITEMS
    ok(all(set(A.RULES[k]['p'] if k != 'base' else A.RULES[k]) <= set(ITEMS) for k in ('base', 'animal', 'white', 'landscape', 'person')), 'a rule sets a path the schema does not have')
    # round 3: the crop on an even ground, a vertical landscape's dark foreground, the busy background, black and white as an offer
    small = dict(u, box=[.45, .45, .53, .55]); loose, _ = A.crop_for(small, 16 / 9); tight, _ = A.crop_for(dict(small, even=6), 16 / 9)
    ok(tight[3] < loose[3] - .1 and inside(tight, small['box']) and abs(tight[3] - max(.1 / .4, A.min_side(small, tight[2] / tight[3]))) < .02, f'a small bird on open water is framed closer than one with things around it: {loose} -> {tight}')
    big = dict(u, box=[.2, .2, .7, .8]); ok(A.crop_for(big, 16 / 9) == A.crop_for(dict(big, even=6), 16 / 9), 'an even ground must never make a crop looser')
    land = dict(u, w=4000, h=6000, kind='landscape', box=None); c, word = A.crop_for(dict(land, fore=(.17, True)), 16 / 9); c0, _ = A.crop_for(land, 16 / 9); c1, _ = A.crop_for(dict(land, fore=(.17, False)), 16 / 9)
    ok(c0[3] == 1 and c1 == c0 and c[1] == 0 and abs(c[3] - .83) < .001 and abs(c[2] * 4000 / (c[3] * 6000) - 9 / 16) < .01 and '暗前景' in word, f'a vertical landscape loses a dark foreground that ends in a hard step, and only that: {c0} {c1} {c} {word}')
    fake = dict(path='x.png', orig='x.png', meta='{}'); n = dict(med=45, p5=10, p95=70, sub=40, sub95=60, out=45, out_c=30, out_w=45, out_mix=0)
    tone = lambda **k: A.tone(fake, dict(kind='animal', n={**n, **k}, matte='m', box=[.4, .4, .6, .6], rect=None, moved=False, sky=None))
    (grass, said), (willow, said2) = tone(), tone(out_mix=25); names = lambda L: [m.get('name') for m in L['masks']]
    ok('背景收敛' not in names(grass) and '背景杂乱' not in ' '.join(said) and grass['p']['mixer.green.sat'] == -25, f'a bird on sunlit grass is not a busy background (the grass went grey): {said} {grass["p"]}')
    ok('背景收敛' in names(willow) and willow['p']['mixer.green.sat'] == -40 and '背景杂乱' in ' '.join(said2), f'leaves against a sky are a busy background: {said2} {names(willow)}')
    L = dict(v=2, film=None, p={'light.exposure': .2, 'mixer.blue.sat': -26, 'color.vibrance': 4, 'effects.clarity': 9}, masks=[], crop=[0, .1, 1, .8]); sea = dict(c=8.8, p2=2, p98=75, dark=27)
    got = A.offers(L, dict(kind='landscape', n=sea), ('bw',)); q = got and got[0]['look']
    ok(len(got) == 1 and got[0]['name'] == A.ALSO['bw'] and q['p']['treatment'] == 'bw' and q['p']['light.exposure'] == .2 and q['crop'] == L['crop'] and 'mixer.blue.sat' not in q['p'] and q['p']['effects.clarity'] == 8, f'black and white is the natural look with its recipe over it: {got}')
    ok(not A.offers(L, dict(kind='landscape', n=sea), ()) and not A.offers(L, dict(kind='animal', n=sea), ('bw',)) and not any(A.offers(L, dict(kind='landscape', n={**sea, **k}), ('bw',)) for k in (dict(c=11), dict(p98=55), dict(dark=42))),
       'black and white is offered only when asked, for a landscape, with little colour, a full range, not mostly dark')
    ok(A.also_of('bw') == ('bw',) and A.also_of(None) == () and A.also_of(['bw']) == ('bw',), 'also_of')
    try: A.also_of('sepia'); raise AssertionError('a direction that does not exist was accepted')
    except ValueError: pass


@check
def oneclick_batch():
    try: import numpy, PIL  # noqa: F401
    except ImportError: raise Skip('numpy or Pillow is not installed')
    lightcraft()
    if not MATTE.exists(): raise Skip(f'{MATTE} is missing; build the package first')
    w, h, cx, cy, r = 600, 400, 330, 180, 70; d = T.dir / 'oneclick'; d.mkdir(); tex = lambda x, y: (x * 37 + y * 91) % 23 - 11
    def disc(name, inside, outside): write_png(d / name, w, h, bytes(max(0, min(255, c + tex(x, y))) for y in range(h) for x in range(w) for c in (inside if (x - cx) ** 2 + (y - cy) ** 2 <= r * r else outside)))
    disc('bird.png', (176, 140, 100), (84, 104, 122)); disc('black.png', (4, 4, 4), (150, 160, 172)); disc('night.png', (58, 50, 40), (12, 13, 16))
    write_png(d / 'flat.png', 120, 80, bytes([110, 120, 130]) * (120 * 80))
    ids = {a['name']: a['id'] for a in call('/api/import', dict(paths=[str(d)]))['assets'] if a['name'] in ('bird.png', 'black.png', 'night.png', 'flat.png')}; ok(len(ids) == 4, f'the fixtures were not imported: {ids}')
    before = dev({'light.contrast': 20}); call('/api/edit', dict(ids=[ids['bird.png']], look=before)); before = asset(ids['bird.png'])['edit']
    plan = call(f'/api/auto/plan?id={ids["bird.png"]}&ratio=16:9'); ok(plan['look']['v'] == 2 and asset(ids['bird.png'])['edit'] == before, 'a plan must not save anything')
    ok('没有选照片' in refused('/api/auto', dict(ids=[])) and '比例' in refused('/api/auto', dict(ids=[1], ratio='wide')) and '没有这个预设' in refused('/api/auto', dict(ids=[1], style='nope')), 'bad requests were not refused')
    s = call('/api/auto', dict(ids=list(ids.values()), ratio='16:9')); ok(s['job']['auto']['total'] == 4, f'the job did not start: {s["job"]["auto"]}')
    j = job('auto'); it = {x['name']: x for x in j['items']}
    ok(j['done'] == 4 and not j['failed'] and not j['calls'] and '4 张' in j['say'] and all(x['state'] in ('done', 'look') and x['line'] for x in j['items']), f'the batch: {j}')
    ok([x['state'] for x in j['items']] == sorted((x['state'] for x in j['items']), key=['failed', 'look', 'done'].index), 'the photos that need a look come first')
    b = asset(ids['bird.png'])['edit']; box = plan['u']['box']; want = [(cx - r) / w, (cy - r) / h, (cx + r) / w, (cy + r) / h]
    ok(plan['u']['kind'] == 'animal' and all(abs(p - q) < .04 for p, q in zip(box, want)), f'the disc is at {want}, understood as {plan["u"]}')
    ok(b['v'] == 2 and b['film'] is None and b['p']['light.shadows'] == 14 and b['p']['curve.master'], f'the accepted base is not in the edit: {b}')
    m = {x.get('name'): x for x in b['masks']}; ok(m['主体']['kind'] == 'subject' and m['四周收光']['invert'] and m['四周收光']['adjust']['exposure'] < 0, f'masks: {b["masks"]}')
    c = b['crop']; ok(abs(c[2] * w / (c[3] * h) - 16 / 9) < .02 and c[0] <= box[0] and c[1] <= box[1] and c[0] + c[2] >= box[2] and c[1] + c[3] >= box[3], f'the crop {c} is not 16:9 round the subject {box}')
    mine, plain = shot(ids['bird.png'], b), shot(ids['bird.png'], dev()); ok(apart(mine, plain) > .004, 'the one-click edit renders like the default develop')
    corner, mid = (lambda p: mean(p.crop(4, 4, 30, 20).luma())), (lambda p: mean(p.crop(int(cx / w * p.w) - 8, int(cy / h * p.h) - 8, 16, 16).luma()))
    ok(corner(mine) < corner(plain) and mid(mine) - corner(mine) > mid(plain) - corner(plain), f'the surroundings should be quieter and the subject stand out more: corner {corner(plain):.3f} -> {corner(mine):.3f}, subject {mid(plain):.3f} -> {mid(mine):.3f}')
    ok(it['black.png']['state'] == 'look' and any('主体几乎是黑的' in y for y in it['black.png']['why']), f'a black subject must be flagged, not passed: {it["black.png"]}')
    n = asset(ids['night.png'])['edit']; ok(n['p'].get('light.exposure', 0) > .4 and '曝光 +' in it['night.png']['line'], f'a dim frame should be raised: {n["p"]} {it["night.png"]}')
    f = asset(ids['flat.png'])['edit']; ok(not f.get('masks') and abs(f['crop'][3] - .84375) < .01 and '风光' in it['flat.png']['line'], f'a frame without a subject is a landscape, cut to 16:9: {f} {it["flat.png"]}')
    kept = call('/api/state')['auto']; ok(kept[str(ids['bird.png'])]['prev'] == before and kept[str(ids['flat.png'])]['prev'] is None and kept[str(ids['bird.png'])]['look'] == b, 'the earlier edit of each photo is not kept')
    call('/api/edit', dict(ids=[ids['night.png']], patch=dict(p={'light.contrast': 33})))          # changed by hand after the batch: undo must leave it
    s = call('/api/auto/undo', dict(ids=list(ids.values()))); back = {a['name']: a['edit'] for a in s['assets']}
    ok((s['undone'], s['changed']) == (3, 1) and back['bird.png'] == before and back['flat.png'] is None and back['night.png']['p']['light.contrast'] == 33 and str(ids['bird.png']) not in s['auto'], f'undo: {s["undone"]} {s["changed"]} {back["bird.png"]}')
    ok(call('/api/auto/undo', dict(ids=[ids['bird.png']]))['undone'] == 0, 'a second undo should do nothing')
    call('/api/auto', dict(ids=[ids['flat.png']], ratio='none', style='黑白')); job('auto'); f = asset(ids['flat.png'])['edit']
    ok(f['p']['treatment'] == 'bw' and f['p']['light.contrast'] == 22 and 'crop' not in f, f'--style lays the preset over the automatic tone; ratio none does not crop: {f}')
    env = {**os.environ, 'FILMLAB_HOME': str(T.dir / 'home'), 'FILMLAB_CACHE': str(T.dir / 'cache')}; cli = lambda *args: subprocess.run([sys.executable, str(HERE / 'filmlab'), *args], env=env, capture_output=True, text=True)
    out = T.out / 'oneclick'; r = cli('auto', 'bird.png,black.png', '--ratio', '1:1', '--no-model', '--export', str(out)); c = asset(ids['bird.png'])['edit']['crop']
    ok(r.returncode == 0 and r.stdout.startswith('看一眼  black.png') and '好了    bird.png' in r.stdout and '1 张需要你看一眼' in r.stdout and abs(c[2] * w / (c[3] * h) - 1) < .02, f'filmlab auto: exit {r.returncode}\n{r.stdout}{r.stderr}')
    ok(len(list(out.glob('bird*.jpg'))) == 1 and len(list((out / '需要看一眼').glob('black*.jpg'))) == 1, f'--export should put the finished ones in the folder and the others under 需要看一眼: {sorted(p.name for p in out.rglob("*"))}')
    r = cli('auto', 'bird.png', '--undo'); ok(r.returncode == 0 and '还原了 1 张' in r.stdout and asset(ids['bird.png'])['edit'] == before, f'filmlab auto --undo: {r.stdout}{r.stderr}')
    ok('--stock' in cli('--help').stdout and any(e['path'] == '/api/ai/auto' for e in call('/api/describe')['endpoints']), 'the AI that picks a film stock should still be reachable (filmlab auto --stock)')
    write_png(d / 'ramp.png', 240, 160, bytes(v for y in range(160) for x in range(240) for v in [min(255, max(0, x * 255 // 239 + tex(x, y)))] * 3))          # no subject, no colour, every tone
    ramp = next(a['id'] for a in call('/api/import', dict(paths=[str(d / 'ramp.png')]))['assets'] if a['name'] == 'ramp.png'); ok('另存的方向' in refused('/api/auto', dict(ids=[ramp], also=['sepia'])), 'a direction that does not exist was not refused')
    call('/api/auto', dict(ids=[ramp], ratio='3:2')); job('auto'); first = asset(ramp)['edit']; ok(not asset(ramp)['versions'], 'without "also" no version may be added')
    call('/api/auto', dict(ids=[ramp], ratio='3:2', also=['bw'])); x = job('auto')['items'][0]; r = asset(ramp)
    ok(x['also'] == ['黑白'] and '另存了一个版本' in x['line'] and [v['name'] for v in r['versions']] == x['also'] and r['versions'][0]['look']['p']['treatment'] == 'bw' and r['edit']['p'].get('treatment') != 'bw', f'black and white should be kept as a second version, the edit staying natural: {x} {r["versions"]}')
    call('/api/auto/undo', dict(ids=[ramp])); ok(not asset(ramp)['versions'] and asset(ramp)['edit'] == first, f'undo should take the added version away too: {asset(ramp)["versions"]}')
    call('/api/remove', dict(ids=list(ids.values()) + [ramp]))
    return f'{j["seconds"]} s for 4 photos, no model'


# ---- 10. 同步 (lab/series.py): one look across a series ------------------------------------------------

def median_in(p, c=None):
    """median luma of a Pic inside the crop c = [x, y, w, h] in fractions"""
    c = c or [0, 0, 1, 1]; l = sorted(p.crop(round(c[0] * p.w), round(c[1] * p.h), max(1, round(c[2] * p.w)), max(1, round(c[3] * p.h))).luma()); return l[len(l) // 2]


@check
def series_sync_keeps_crops_and_matches_exposure():
    try: import numpy, PIL  # noqa: F401
    except ImportError: raise Skip('numpy or Pillow is not installed')
    if not shutil.which('exiftool'): raise Skip('exiftool is not installed')
    lightcraft()
    if not MATTE.exists(): raise Skip(f'{MATTE} is missing; build the package first')
    d = T.dir / 'series'; d.mkdir(); day = '2026:12:13 10:'; at = [(450, 300), (480, 310), (420, 290), (500, 330)]; gain = [1, .8, .9, 1.1]
    for k in range(4): frame(d / f's{k}.jpg', at=at[k], gain=gain[k], when=(day + f'0{k // 3}:{k % 3 * 20:02d}', '000'))                # 20 s apart: four bursts, one series; exposed differently
    frame(d / 'later.jpg', when=(day + '20:00', '000')); frame(d / 'elsewhere.jpg', at=(250, 380), when=(day + '01:40', '000'))      # twenty minutes later; another view right after the series
    frame(d / 's4.jpg', at=at[0], gain=.3, when=(day + '01:20', '000'))                                                       # the same view, far darker than one stop can mend
    from PIL import Image
    im = Image.open(d / 'elsewhere.jpg'); im.paste((230, 230, 220), (0, 0, 450, 600)); im.save(d / 'elsewhere.jpg', exif=im.info['exif'])
    ids = {a['name']: a['id'] for a in call('/api/import', dict(paths=[str(d)]))['assets'] if a['path'].startswith(str(d))}; ok(len(ids) == 7, f'the fixtures were not imported: {ids}'); job('cull', 60)
    s = [ids[f's{k}.jpg'] for k in range(4)]; r = call(f'/api/series?id={s[1]}'); ok(r['names'] == [f's{k}.jpg' for k in range(5)], f'the series of s1: {r["names"]}')
    ok(call(f'/api/series?id={ids["later.jpg"]}')['ids'] == [ids['later.jpg']] and len(call(f'/api/series?id={s[0]}&gap=10')['ids']) == 1, 'a frame far off in time, or a shorter gap, should stand alone')
    ok('还没有效果' in refused('/api/sync', dict(ref=s[0], series=True)), 'a reference without an edit was accepted')
    cx, cy = at[0][0] / 900, at[0][1] / 600
    ref = dev({'light.contrast': 20, 'color.saturation': -10, 'light.exposure': .2}, crop=[.2, .1, .6, .8], masks=[dict(kind='subject', pick=[cx, cy], adjust=dict(exposure=.2)),
              dict(kind='radial', center=[cx, cy], rx=.3, ry=.4, invert=True, adjust=dict(exposure=-.3)), dict(kind='linear', start=[.5, 0], end=[.5, .3], adjust=dict(exposure=-.2))])
    ref['spots'] = [[.3, .3, .01]]; own = dev({'finish.angle': 1, 'light.contrast': -5}, crop=[.1, .1, .7, .7], spots=[[.6, .6, .01]]); call('/api/edit', dict(ids=[s[0]], look=ref)); call('/api/edit', dict(ids=[s[1]], look=own)); ref, own = asset(s[0])['edit'], asset(s[1])['edit']
    call('/api/edit', dict(ids=[ids['later.jpg']], look=look()))
    ok('没有这一组' in refused('/api/sync', dict(ref=s[0], series=True, only=['nope'])) and '旧版' in refused('/api/sync', dict(ref=ids['later.jpg'], ids=[s[2]])), 'a group that is not one, or a version 1 reference, was accepted')
    n = call('/api/sync', dict(ref=s[0], series=True))['syncing']; j = job('auto'); E = [asset(i)['edit'] for i in s]
    ok(n == 4 and j['title'] == '同步' and j['done'] == 4 and not j['failed'] and all('同步自 s0.jpg' in x['line'] for x in j['items']), f'the job: {j}')
    far = j['items'][0]; ok(far['name'] == 's4.jpg' and far['state'] == 'look' and '上限' in far['why'][0] and abs(asset(ids['s4.jpg'])['edit']['p']['light.exposure'] - 1.2) < .01 and j['look'] == 1, f'a frame one stop cannot mend gets the stop, is listed first and says what is missing: {far}')
    ok(E[0] == ref, 'the reference itself was changed')
    ok(E[1]['crop'] == own['crop'] and E[1]['p']['finish.angle'] == 1 and 'crop' not in E[2] and 'finish.angle' not in E[2]['p'], f'each frame keeps its own crop and straighten: {E[1]} {E[2]}')
    ok(E[1]['spots'] == own['spots'] == [[.6, .6, .01]] and 'spots' not in E[2] and E[0]['spots'] == [[.3, .3, .01]], f'removed spots are each photo\'s own: the reference\'s stay behind, a frame\'s stay: {E[1].get("spots")} {E[2].get("spots")}')
    ok(all(e['p']['light.contrast'] == 20 and e['p']['color.saturation'] == -10 for e in E[1:]), f'the look was not carried: {[e["p"] for e in E[1:]]}')
    for k in (1, 2, 3):
        m = E[k]['masks']; c = m[1]['center']
        ok([x['kind'] for x in m] == ['subject', 'radial', 'linear'] and 'pick' not in m[0] and m[2]['start'] == [.5, 0], f'masks of s{k}: {m}')
        ok(abs(c[0] - at[k][0] / 900) < .03 and abs(c[1] - at[k][1] / 600) < .03, f'the radial of s{k} should sit on its own subject {at[k]}: {c}')
    ev = [e['p'].get('light.exposure', 0) for e in E]; ok(ev[1] > ev[2] > ev[0] > ev[3] and ev[1] - ev[0] > .3, f'a darker frame should be raised more, a brighter one lowered: {ev}')
    med = [median_in(shot(i, e, 'lg'), e.get('crop')) for i, e in zip(s, E)]; whole = median_in(shot(s[0], ref, 'lg')); flat = median_in(shot(s[1], {**E[1], 'p': {**E[1]['p'], 'light.exposure': ev[0]}}, 'lg'), E[1]['crop'])
    # like with like: s1 has a crop, so it matches the reference inside its crop; s2 and s3 have none and match the whole reference
    ok(abs(med[1] - med[0]) < .02 and abs(med[2] - whole) < .02 and abs(med[3] - whole) < .02 and abs(flat - med[0]) > .04, f'the set should match after the nudge: medians {[round(m, 3) for m in med]}, the whole reference {whole:.3f}, s1 without its nudge {flat:.3f}')
    back = call('/api/auto/undo', dict(ids=s + [ids['s4.jpg']])); ok(back['undone'] == 4 and asset(s[1])['edit'] == own and asset(s[2])['edit'] is None and asset(s[0])['edit'] == ref, f'undo should bring each frame\'s own edit back: {back["undone"]}')
    call('/api/sync', dict(ref=s[0], ids=[s[1], s[2]], only=['颜色'], match=False)); job('auto'); a, b = asset(s[1])['edit'], asset(s[2])['edit']
    ok(a['p'] == {**own['p'], 'color.saturation': -10} and not a.get('masks') and a['crop'] == own['crop'] and b['p'] == {'color.saturation': -10}, f'only 颜色, no match: {a} {b}')
    env = {**os.environ, 'FILMLAB_HOME': str(T.dir / 'home'), 'FILMLAB_CACHE': str(T.dir / 'cache')}; r = subprocess.run([sys.executable, str(HERE / 'filmlab'), 'sync', 's0.jpg', 's3.jpg', '--only', '光影,蒙版'], env=env, capture_output=True, text=True)
    c = asset(s[3])['edit']; ok(r.returncode == 0 and '同步自 s0.jpg' in r.stdout and '同步到了 1 张' in r.stdout and c['p']['light.contrast'] == 20 and 'color.saturation' not in c['p'] and len(c['masks']) == 3, f'filmlab sync: exit {r.returncode}\n{r.stdout}{r.stderr}')
    call('/api/remove', dict(ids=list(ids.values())))
    return f'{j["seconds"]} s for 4 frames; exposure {", ".join(f"{v:+.2f}" for v in ev)}'


# ---- 11. 交付裁切 (lab/reframe.py): one photo in several shapes, each checked ---------------------------

@check
def reframe_gives_checked_crops_in_every_shape():
    try: import numpy, PIL  # noqa: F401
    except ImportError: raise Skip('numpy or Pillow is not installed')
    lightcraft()
    if not MATTE.exists(): raise Skip(f'{MATTE} is missing; build the package first')
    os.environ.update(FILMLAB_HOME=str(T.dir / 'home'), FILMLAB_CACHE=str(T.dir / 'cache'))
    from lab import dxo, library, reframe, store
    ok(reframe.cut([.2, .2, .5, .5], [.3, .3, .6, .6], []) == '' and '主体' in reframe.cut([.2, .2, .5, .5], [.1, .3, .6, .6], []) and '另一个' in reframe.cut([.2, .2, .5, .5], [.3, .3, .6, .6], [[.65, .4, .8, .5]])
       and reframe.cut([.2, .2, .5, .5], [.3, .3, .6, .6], [[.75, .4, .9, .5]]) == '', 'cut: the subject must be inside, another subject inside or wholly outside')
    ok(reframe.shape('16:9')[1] == 16 / 9 and reframe.shape('4x5') == ('4:5', .8), 'shape')
    # the named crops follow the frame like the edit's own crop: a DxO DNG's frame, and a trim that appears at a later import
    crops = json.dumps({'4:5': [.3, .2, .4, .5], 'full': [0, 0, 1, 1]}); m = dict(size0=[1000, 800], size1=[960, 760], map=[1, -20, 1, -20]); there = store.crops_moved(crops, None, lambda e: dxo.remap(e, m))
    c = json.loads(there)['4:5']; ok(all(abs(a - b) < 1e-4 for a, b in zip(c, [(300 - 20) / 960, (160 - 20) / 760, 400 / 960, 400 / 760])), f'a named crop in the DNG\'s frame: {c}')
    back = json.loads(store.crops_moved(there, None, lambda e: dxo.remap(e, m, back=True))); ok(all(abs(a - b) < 1e-4 for a, b in zip(back['4:5'], [.3, .2, .4, .5])) and back['full'] == [0, 0, 1, 1], f'and back: {back}')
    t = json.loads(store.crops_moved(crops, None, lambda e: library.retrimmed(e, dict(w=1000, h=800), 0, 48)))['4:5']; ok(abs(t[0] - (300 - 48) / 904) < 1e-4 and abs(t[2] - 400 / 904) < 1e-4, f'a named crop after the frame is trimmed: {t}')
    d = T.dir / 'reframe'; d.mkdir(); tex = lambda x, y: (x * 37 + y * 91) % 23 - 11
    def disc(name, w, h, spots, r=32): write_png(d / name, w, h, bytes(max(0, min(255, c + tex(x, y))) for y in range(h) for x in range(w) for c in ((176, 140, 100) if any((x - cx) ** 2 + (y - cy) ** 2 <= r * r for cx, cy in spots) else (84, 104, 122))))
    disc('small.png', 600, 400, [(400, 150)]); disc('tall.png', 400, 600, [(150, 380)]); disc('pair.png', 600, 400, [(70, 200), (530, 200)]); write_png(d / 'plain.png', 120, 80, bytes([110, 120, 130]) * (120 * 80))
    ids = {a['name']: a['id'] for a in call('/api/import', dict(paths=[str(d)]))['assets'] if a['path'].startswith(str(d))}; ok(len(ids) == 4, f'the fixtures were not imported: {ids}')
    ok('没有选照片' in refused('/api/reframe', dict(ids=[])) and '比例' in refused('/api/reframe', dict(ids=[ids['small.png']], shapes=['wide'])), 'bad requests were not refused')
    R = call('/api/reframe', dict(ids=list(ids.values())))['reframe']; inside = lambda c, b: c[0] <= b[0] and c[1] <= b[1] and c[0] + c[2] >= b[2] and c[1] + c[3] >= b[3]
    for name, w, h, (cx, cy), want in (('small.png', 600, 400, (400, 150), {'3:2': 1.5, '16:9': 16 / 9, '4:5': .8, '1:1': 1}), ('tall.png', 400, 600, (150, 380), {'3:2': 2 / 3, '16:9': 9 / 16, '4:5': .8, '1:1': 1})):
        p = R[str(ids[name])]['shapes']; box = [(cx - 32) / w, (cy - 32) / h, (cx + 32) / w, (cy + 32) / h]; ok(list(p) == list(want), f'{name}: {list(p)}')
        for n, v in p.items():
            c = v['crop']; ok(v['state'] == 'ok' and abs(c[2] * w / (c[3] * h) - want[n]) < .02 * want[n] and inside(c, box) and c[0] >= 0 and c[1] >= 0 and c[0] + c[2] <= 1.0001 and c[1] + c[3] <= 1.0001, f'{name} {n}: {v}, the subject is at {box}')
            ok(abs(v['px'][0] - c[2] * w) <= 1 and abs(v['px'][1] - c[3] * h) <= 1 and '像素' in v['why'], f'{name} {n}: the size of the export should be said, and that it is small: {v}')
        a = asset(ids[name]); ok(a['edit'] is None and a['crops'] == {n: v['crop'] for n, v in p.items()}, f'the crops are kept beside the edit, which stays as it was: {a["edit"]} {a["crops"]}')
    p = R[str(ids['pair.png'])]['shapes']; ok(p['3:2']['state'] == 'ok' and p['4:5']['state'] == 'none' and '装不下' in p['4:5']['why'] and '4:5' not in asset(ids['pair.png'])['crops'], f'two subjects framed together do not fit a 4:5: {p}')
    p = R[str(ids['plain.png'])]['shapes']; ok(all(v['state'] == 'ok' and '按画面正中裁' in v['why'] for v in p.values()) and p['3:2']['crop'] == [0, 0, 1, 1], f'a frame without a subject is cut from the middle, and says so: {p}')
    i = ids['small.png']; call('/api/edit', dict(ids=[i], look=dev({'light.contrast': 12}))); e = call('/api/reframe', dict(id=i, use='4:5')); a = asset(i); ok(a['edit']['crop'] == a['crops']['4:5'] and a['edit']['p']['light.contrast'] == 12, f'use: {a["edit"]}')
    call('/api/edit', dict(ids=[i], patch=dict(crop=[0, 0, .68, 1]))); v = call('/api/reframe', dict(id=i, save='mine'))['reframe'][str(i)]['shapes']['mine']
    ok(v['state'] == 'cut' and '切到了主体' in v['why'] and asset(i)['crops']['mine'] == [0, 0, .68, 1], f'a crop kept by hand is checked too, and kept: {v}')
    call('/api/reframe', dict(id=i, drop='mine')); ok(list(asset(i)['crops']) == ['3:2', '16:9', '4:5', '1:1'] and '没有叫' in refused('/api/reframe', dict(id=i, use='mine')), 'drop')
    before = asset(i)['edit']; out = T.out / 'reframe'; call('/api/export', dict(ids=[i, ids['plain.png'], T.ids['chart.png']], out=str(out), format='png', long_edge=0, border=0, name='{name}', crops=True)); j = job('export')
    names = sorted(Path(f).name for f in j['files']); ok(not j['failed'] and j['total'] == 9 and names == ['chart.png', 'plain__16x9.png', 'plain__1x1.png', 'plain__3x2.png', 'plain__4x5.png', 'small__16x9.png', 'small__1x1.png', 'small__3x2.png', 'small__4x5.png'], f'one file per crop, the shape in its name: {j}')
    for n, r in (('3x2', 1.5), ('16x9', 16 / 9), ('4x5', .8), ('1x1', 1)):
        for stem in ('small', 'plain'): p = read_png(out / f'{stem}__{n}.png'); ok(abs(p.w / p.h - r) < .03 * r, f'{stem}__{n}.png is {p.w}x{p.h}')
    ok(asset(i)['edit'] == before, 'the export changed the edit')
    ok('交付裁切走普通导出' in refused('/api/entry', dict(ids=[i], rules='loose', out=str(out), crops=True)), 'an entry is one file per original: named crops must be refused there')
    env = {**os.environ, 'FILMLAB_HOME': str(T.dir / 'home'), 'FILMLAB_CACHE': str(T.dir / 'cache')}; cli = lambda *args: subprocess.run([sys.executable, str(HERE / 'filmlab'), *args], env=env, capture_output=True, text=True)
    r = cli('reframe', 'tall.png', '--shapes', '1:1,9:16'); ok(r.returncode == 0 and r.stdout.count('好') == 2 and list(asset(ids['tall.png'])['crops'])[-1] == '9:16', f'filmlab reframe: exit {r.returncode}\n{r.stdout}{r.stderr}')
    r = cli('reframe', 'pair.png'); ok(r.returncode == 1 and '不行  4:5' in r.stdout, f'filmlab reframe on a subject that does not fit should exit 1: {r.returncode}\n{r.stdout}{r.stderr}')
    call('/api/remove', dict(ids=list(ids.values())))


# ---- 12. 黑白 (lab/bw.py): three versions, a channel mix found on the render, both ends of the range -------------

@check
def black_and_white_set_mixes_channels_and_reaches_both_ends():
    try: import numpy, PIL  # noqa: F401
    except ImportError: raise Skip('numpy or Pillow is not installed')
    lightcraft()
    if not MATTE.exists(): raise Skip(f'{MATTE} is missing; build the package first')
    os.environ.update(FILMLAB_HOME=str(T.dir / 'home'), FILMLAB_CACHE=str(T.dir / 'cache'))
    from lab import bw
    ok([bw.hint(40)[0], bw.hint(-40)[0], bw.hint(20)[0], bw.hint(4)[0], bw.hint(None)[0]] == ['strong', 'strong', 'fair', 'weak', 'fair'], 'hint')
    w, h, cx, cy, r = 600, 400, 330, 180, 70; d = T.dir / 'bw'; d.mkdir(); tex = lambda x, y: (x * 37 + y * 91) % 23 - 11; names = ['黑白', '黑白 高调', '黑白 低调']
    def disc(name, inside, outside): write_png(d / name, w, h, bytes(max(0, min(255, c + tex(x, y))) for y in range(h) for x in range(w) for c in (inside if (x - cx) ** 2 + (y - cy) ** 2 <= r * r else outside)))
    disc('hue.png', (205, 95, 90), (70, 135, 95)); disc('dark.png', (32, 32, 36), (150, 156, 162)); write_png(d / 'even.png', 120, 80, bytes([110, 120, 130]) * (120 * 80))     # a red disc on green of about the same grey; a dark disc on a light ground; nothing
    ids = {a['name']: a['id'] for a in call('/api/import', dict(paths=[str(d)]))['assets'] if a['path'].startswith(str(d))}; ok(len(ids) == 3, f'the fixtures were not imported: {ids}'); hue, dark, even = ids['hue.png'], ids['dark.png'], ids['even.png']
    ok('没有选照片' in refused('/api/bw', dict(ids=[])) and 'use 只能是' in refused('/api/bw', dict(ids=[hue], use='sepia')), 'bad requests were not refused')
    own = dev({'finish.angle': 1, 'light.contrast': 9}, crop=[.1, .05, .8, .9]); call('/api/edit', dict(ids=[dark], look=own)); call('/api/version', dict(id=dark, save='mine')); own = asset(dark)['edit']
    p = call(f'/api/bw/plan?id={hue}'); ok(list(p['looks']) == names and not asset(hue)['versions'] and asset(hue)['edit'] is None, 'a plan must not save anything')
    call('/api/bw', dict(ids=list(ids.values()))); j = job('auto'); it = {x['name']: x for x in j['items']}
    ok(j['title'] == '黑白' and j['done'] == 3 and not j['failed'] and [x['name'] for x in j['items']][0] == 'dark.png' and it['dark.png']['hint'] == 'strong', f'the batch, strongest shape first: {j}')
    ok(asset(hue)['edit'] is None and asset(dark)['edit'] == own and [v['name'] for v in asset(dark)['versions']] == ['mine'] + names and [v['name'] for v in asset(even)['versions']] == names, 'three versions beside the edit, which stays; versions that were there stay')
    V = {n: {v['name']: v['look'] for v in asset(i)['versions']} for n, i in ids.items()}
    for n, vs in V.items():
        for k in names: ok(vs[k]['v'] == 2 and vs[k]['film'] is None and vs[k]['p']['treatment'] == 'bw' and chroma(shot(ids[n], vs[k])) < .01, f'{n} {k} is not black and white: {vs[k]}')
    ok(all(V['dark.png'][k]['crop'] == own['crop'] and V['dark.png'][k]['p']['finish.angle'] == 1 and 'light.contrast' in V['dark.png'][k]['p'] and V['dark.png'][k]['p']['light.contrast'] != 9 for k in names), 'a version keeps the photo\'s crop and straighten, not its colour edit')
    # the channel mix: found on the render, and it does what it says
    mix = {k[7:]: v for k, v in V['hue.png']['黑白']['p'].items() if k.startswith('bw_mix.')}; g0, g1 = p['gap']; ok(mix and abs(g1) >= abs(g0) + 8 and all(abs(v) <= 60 for v in mix.values()) and '通道混合把差距' in it['hue.png']['line'], f'the mix should pull the red disc off the green ground: gap {g0} -> {g1}, {mix}')
    part = lambda pic: (mean(pic.crop(int(cx / w * pic.w) - 8, int(cy / h * pic.h) - 8, 16, 16).luma()), mean(pic.crop(4, 4, 30, 20).luma()))
    L = V['hue.png']['黑白']; a, b = part(shot(hue, L)), part(shot(hue, {**L, 'p': {k: v for k, v in L['p'].items() if not k.startswith('bw_mix.')}}))
    ok(abs(a[0] - a[1]) > abs(b[0] - b[1]) + .04, f'with the mix the disc stands further off the ground: {abs(a[0] - a[1]):.3f} against {abs(b[0] - b[1]):.3f} without')
    ok(not any(k.startswith('bw_mix.') for k in V['even.png']['黑白']['p']) and '没有认出主体' in it['even.png']['line'], 'a frame without a subject gets no mix, and says so')
    # the three directions, and both ends of the range where the picture has them
    med = {}; end = {}
    for k in names: l = sorted(shot(dark, V['dark.png'][k], 'lg').crop(round(.1 * 600) + 8, round(.05 * 400) + 8, 440, 330).luma()); med[k] = l[len(l) // 2]; end[k] = (l[len(l) // 200], l[-len(l) // 200])
    ok(med['黑白 高调'] > med['黑白'] + .08 and med['黑白'] > med['黑白 低调'] + .3 and med['黑白 高调'] > .8, f'high-key raises the ground, low-key takes the frame down: {med}')
    ok(end['黑白'][0] < .05 and end['黑白 高调'][0] < .08 and end['黑白 高调'][1] > .9, f'黑白 and 高调 of a dark disc on a light ground should have a real black, 高调 a real white: {end}')
    ok((end['黑白'][1] > .9) != any(y.startswith('黑白：') and '没有真正的白' in y for y in it['dark.png']['why']), f'an even ground is not stretched to white to fill the range; the version says what it lacks: {end["黑白"]} {it["dark.png"]["why"]}')
    ok(any('黑白 低调' in y and '没有真正的白' in y for y in it['dark.png']['why']), f'a low-key version with nothing light in it must say so: {it["dark.png"]["why"]}')
    call('/api/bw', dict(ids=[hue], use='黑白 低调')); job('auto'); ok(asset(hue)['edit'] == V['hue.png']['黑白 低调'], 'use makes that version the edit')
    back = call('/api/auto/undo', dict(ids=[hue])); ok(back['undone'] == 1 and asset(hue)['edit'] is None and len(asset(hue)['versions']) == 3, 'undo gives the edit back and leaves the versions')
    call('/api/version', dict(id=even, delete=0)); call('/api/bw', dict(ids=[even, dark], rank=True)); j = job('auto'); ok(len(asset(even)['versions']) == 2 and '什么都没存' in j['say'] and j['items'][0]['name'] == 'dark.png', f'rank only orders the frames: {j["say"]}')
    # 一键出图's own black and white and this one are one version named 黑白
    write_png(d / 'ramp.png', 240, 160, bytes(v for y in range(160) for x in range(240) for v in [min(255, max(0, x * 255 // 239 + tex(x, y)))] * 3)); ramp = ids['ramp.png'] = next(a['id'] for a in call('/api/import', dict(paths=[str(d / 'ramp.png')]))['assets'] if a['name'] == 'ramp.png')
    call('/api/auto', dict(ids=[ramp], ratio='3:2', also=['bw'])); x = job('auto')['items'][0]; quick = asset(ramp)['versions']; ok(x['also'] == ['黑白'] and [v['name'] for v in quick] == ['黑白'], f'一键出图 should keep its black and white as 黑白: {x}')
    call('/api/bw', dict(ids=[ramp])); job('auto'); mine = asset(ramp)['versions']; ok(sorted(v['name'] for v in mine) == sorted(names) and next(v for v in mine if v['name'] == '黑白')['look'] != quick[0]['look'], f'黑白三版 after 一键出图: one 黑白, replaced, no second one: {[v["name"] for v in mine]}')
    call('/api/auto/undo', dict(ids=[ramp])); ok(asset(ramp)['versions'] == mine and asset(ramp)['edit'] is None, '一键出图\'s undo must leave the versions 黑白三版 made')
    call('/api/auto', dict(ids=[ramp], ratio='3:2', also=['bw'])); x = job('auto')['items'][0]; ok(asset(ramp)['versions'] == mine and x['also'] == [] and '没有覆盖' in x['line'], f'一键出图 after 黑白三版 must not write over its 黑白: {x}')
    env = {**os.environ, 'FILMLAB_HOME': str(T.dir / 'home'), 'FILMLAB_CACHE': str(T.dir / 'cache')}; r = subprocess.run([sys.executable, str(HERE / 'filmlab'), 'bw', 'hue.png', '--use', '高调'], env=env, capture_output=True, text=True)
    ok(r.returncode == 0 and '现在用的是 黑白 高调' in r.stdout and asset(hue)['edit']['p']['treatment'] == 'bw', f'filmlab bw: exit {r.returncode}\n{r.stdout}{r.stderr}')
    call('/api/remove', dict(ids=list(ids.values())))
    return f'mix {", ".join(f"{k} {v:+.0f}" for k, v in mix.items())}: gap {abs(g0):.0f} -> {abs(g1):.0f}'
# ---- 去脏点, 投稿, 交付页 -----------------------------------------------------------------------------

DOTS = [(.12, .1), (.31, .22), (.5, .08), (.68, .3), (.86, .15), (.44, .4)]         # dust in the sky of sky_photo, as fractions of the frame


def sky_photo():
    """a generated sky over rough ground, 2400 x 1600, with six small dark dots in the sky; imported once"""
    if 'sky.png' in T.ids: return T.ids['sky.png']
    W, H = 2400, 1600; px = bytearray()
    for y in range(H):
        if y < H * .7: v = 150 + y // 24; px += bytes([v - 50, v - 15, min(v + 40, 255)]) * W
        else: r = os.urandom(W); px += bytes(c for b in r for c in (40 + b // 4, 35 + b // 5, 30 + b // 6))
    for u, v in DOTS:
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                if dx * dx + dy * dy <= 5: i = ((int(v * H) + dy) * W + int(u * W) + dx) * 3; px[i:i + 3] = bytes([60, 70, 90])
    d = T.dir / 'sky'; d.mkdir(); write_png(d / 'sky.png', W, H, px)
    s = call('/api/import', dict(paths=[str(d)])); T.ids['sky.png'] = next(x['id'] for x in s['assets'] if x['name'] == 'sky.png'); return T.ids['sky.png']


@check
def spots_are_found_in_the_sky():
    lightcraft(); a = sky_photo()
    try: import numpy, PIL  # noqa: F401
    except ImportError: raise Skip('numpy or Pillow is not installed')
    r = call(f'/api/spots?id={a}'); S = r['spots']; hit = lambda u, v: any(abs(s['x'] - u) < .004 and abs(s['y'] - v) < .006 for s in S)
    ok(all(hit(u, v) for u, v in DOTS), f'every dot in the sky should be a candidate: {[(s["x"], s["y"]) for s in S]}')
    ok(len(S) <= len(DOTS) + 2 and all(s['y'] < .7 for s in S), f'the rough ground and the plain sky should give no candidates: {len(S)} found, lowest at {max(s["y"] for s in S):.2f}')
    ok(all(s['kind'] == '小黑点' and s['depth'] < 0 and .0016 <= s['r'] <= .008 for s in S if hit(s['x'], s['y'])), f'a dot is a small dark spot with a radius: {S[0]}')
    jpg = call('/api/spots/sheet?k=' + r['sheet'], raw=True); ok(jpg[:2] == b'\xff\xd8' and r['tile'] and r['cols'], 'the sheet of zoomed candidates should be a JPEG')
    one = call(f'/api/spots?id={a}&region=0.05,0.02,0.4,0.3'); ok(one['where'] == 'region' and len(one['spots']) == 2, f'a region should hold its two dots only: {one["spots"]}')
    c = cli('spots', 'sky.png', '--find'); ok(c.returncode == 0 and '小黑点' in c.stdout and '放大图' in c.stdout, f'filmlab spots --find: {c.stdout[-300:]} {c.stderr[-200:]}')


@check
def spots_are_removed_and_recorded():
    lightcraft(); a = sky_photo(); S = [[u, v, .003] for u, v in DOTS]
    try: import numpy as np; from PIL import Image; import io
    except ImportError: raise Skip('numpy or Pillow is not installed')
    luma = lambda L: np.asarray(Image.open(io.BytesIO(call('/img?' + urllib.parse.urlencode(dict(id=a, size='lg', look=json.dumps(L))), raw=True))).convert('L'), float) / 255
    def dots(L):                # how many of the six dots still show: a pixel clearly darker than the sky round it, in the 1800 px preview
        l = luma(L); h, w = l.shape; wins = [l[int(v * h) - 6:int(v * h) + 7, int(u * w) - 6:int(u * w) + 7] for u, v in DOTS]
        return sum(x.min() < np.median(x) - .06 for x in wins), l
    ok(dots(dev())[0] == 6, 'the fixture\'s dots should show in the default develop')
    call('/api/edit', dict(ids=[a], look=dev(spots=S + [[2, -1, 9]]))); e = asset(a)['edit']
    ok(e['spots'][:6] == S and e['spots'][6] == [1, 0, .05], f'spots should be stored as [x, y, r], clamped: {e["spots"]}')
    call('/api/edit', dict(ids=[a], look=dev(spots=S))); n, clean = dots(dev(spots=S)); ok(n == 0, f'{n} of 6 dots are still there after removal')
    def dark(l): sky = l[:int(l.shape[0] * .45), l.shape[1] // 4:3 * l.shape[1] // 4]; return int((sky < np.median(sky) - .08).sum())
    t0, t1 = luma(dev({'finish.angle': 4})), luma(dev({'finish.angle': 4}, spots=S))
    ok(dark(t0) > 0 and dark(t1) == 0, f'spots should turn with the straighten angle: dark sky pixels {dark(t0)} -> {dark(t1)}')
    call('/api/preset', dict(name='带脏点', look=asset(a)['edit'])); p = next(p for p in call('/api/state')['presets'] if p['name'] == '带脏点'); call('/api/preset', dict(id=p['id'], delete=True))
    ok('spots' not in p['look'], 'a preset must not carry one photo\'s removed spots to another')
    os.environ.update(FILMLAB_HOME=str(T.dir / 'home'), FILMLAB_CACHE=str(T.dir / 'cache')); from lab import dxo
    m = dict(map=[.98, -30.5, .985, 12.25], size0=[7008, 4672], size1=[6842, 4576]); L = dev(spots=[[.5, .25, .004]]); D = json.loads(dxo.remap(json.dumps(L), m)); B = json.loads(dxo.remap(json.dumps(D), m, True))
    ok(abs(D['spots'][0][0] - (.98 * .5 * 7008 - 30.5) / 6842) < 1e-4 and abs(D['spots'][0][2] - .004 * .98 * 7008 / 6842) < 1e-5, f'a spot should move to the DxO frame: {D["spots"]}')
    ok(all(abs(x - y) < 2e-5 for x, y in zip(B['spots'][0], L['spots'][0])), f'there and back should be the same spot: {B["spots"]}')
    c = cli('spots', 'sky.png'); ok('去除：脏点 6 处' in c.stdout, f'filmlab spots should say what was removed: {c.stdout}')
    c = cli('spots', 'sky.png', '--clear'); ok('没有去除过' in c.stdout and not asset(a)['edit'].get('spots'), f'--clear: {c.stdout} {c.stderr}')
    c = cli('spots', 'sky.png', '--apply', 'all'); n = len(asset(a)['edit']['spots']); ok(c.returncode == 0 and 6 <= n <= 8 and f'{n} 处' in c.stdout, f'--apply all: {c.stdout} {c.stderr}')


@check
def entry_checks_rules_and_writes_a_record():
    lightcraft(); a, b = sky_photo(), T.ids['chart.png']; s = call('/api/state'); out = T.out / 'entry'
    ok([r['id'] for r in s['entry']][:2] == ['strict', 'loose'] and not s['entry'][0]['spots'] and s['entry'][1]['masks'], f'the two starting rule sets: {s["entry"]}')
    # every tool a look without a film can hold, a mask, spots and a crop: the record must name each one
    val = lambda i: [[0, 0], [.3, .2], [1, 1]] if i.get('kind') == 'curve' else i['options'][1][0] if i.get('kind') == 'choice' else True if i.get('kind') == 'bool' else round(i['min'] + .7 * (i['max'] - i['min']), 2)
    items = [i for g in s['schema'] for i in g['items'] if i.get('when') == 'v2' or i['path'] in ('finish.angle',)]
    L = dev({i['path']: val(i) for i in items}, masks=[dict(kind='radial', center=[.5, .5], rx=.3, ry=.3, adjust=dict(exposure=.5, clarity=20)), dict(kind='linear', start=[.5, 0], end=[.5, .5], on=False, adjust=dict(exposure=-1))],
            spots=[[u, v, .003] for u, v in DOTS[:2]], crop=[.1, .1, .7, .7])
    call('/api/edit', dict(ids=[a], look=L)); call('/api/edit', dict(ids=[b], look=dev({'light.exposure': .3, 'mixer.blue.sat': -18})))
    v = {p['name']: p['breaks'] for p in call(f'/api/entry?ids={a},{b}&rules=strict')['photos']}
    ok(len(v['sky.png']) == 3 and '2 处脏点' in v['sky.png'][0] and '1 个局部蒙版' in v['sky.png'][1] and '裁切' in v['sky.png'][2] and v['chart.png'] == [], f'strict should name spots, the one mask that is on, and the crop: {v}')
    ok(call(f'/api/entry?ids={a}&rules=loose')['photos'][0]['breaks'] == [], 'loose allows masks, spots and this crop')
    call('/api/entry', dict(ids=[a, b], rules='strict', out=str(out))); j = job('export')
    ok(not j['failed'] and [Path(f).name for f in j['files']] == ['chart.jpg'] and [r['name'] for r in j['refused']] == ['sky.png'], f'strict should export the clean photo and refuse the other: {j}')
    rec = (out / 'chart.txt').read_text(); import hashlib
    ok(hashlib.sha256((T.fix / 'chart.png').read_bytes()).hexdigest() in rec and 'chart.png' in rec and '曝光 +0.3' in rec and 'HSL 蓝 饱和度 −18' in rec and '结论：符合' in rec and '共 2 项' in rec, f'the record of a simple edit:\n{rec}')
    call('/api/entry', dict(ids=[a], rules=dict(id='我的', label='我的规则', spots=True, masks=True, film=False, crop_keep=.1, long_edge=400, quality=.9, name='{seq}_{name}'), out=str(out))); j = job('export')
    ok(not j['failed'] and not j['refused'] and Path(j['files'][0]).name == '001_sky.jpg', f'a rule set given as it is: {j}'); rec = Path(j['records'][0]).read_text(); p = read_jpg(j['files'][0])
    ok(max(p.w, p.h) == 400, f'the long edge comes from the rule set: {p.w}x{p.h}')
    missing = [i['path'] for i in items if re.sub(r'（.*?）', '', i['label']).strip() not in rec]
    ok(not missing and f'共 {len(items) + 4} 项' in rec and '局部蒙版 1 径向' in rec and '没有生效：已关闭' in rec and '裁切保留' in rec and '去除：脏点 2 处' in rec, f'the record should name every adjustment; missing {missing}:\n{rec[-900:]}')
    call('/api/entry', dict(ids=[a], rules='strict', out=str(out), force=True)); j = job('export'); ok(len(j['files']) == 1 and '不符合，仍然导出' in Path(j['records'][0]).read_text(), 'force exports and the record says what it breaks')
    call('/api/entry', dict(save=dict(id='我的', label='我的规则', spots=True, crop_keep=.3, long_edge=3000))); mine = next(r for r in call('/api/state')['entry'] if r['id'] == '我的')
    ok(mine['spots'] and not mine['masks'] and mine['long_edge'] == 3000 and '内置' in refused('/api/entry', dict(save=dict(id='strict'))), f'a rule set of one\'s own is kept, the built-in ones are not replaced: {mine}')
    c = cli('export', 'chart.png', '--entry', '我的', '--out', out); ok(c.returncode == 0 and 'chart-2.jpg' in c.stdout, f'filmlab export --entry: {c.stdout} {c.stderr}')
    call('/api/entry', dict(delete='我的')); ok(all(r['id'] != '我的' for r in call('/api/state')['entry']), 'the rule set should be gone')
    os.environ.update(FILMLAB_HOME=str(T.dir / 'home'), FILMLAB_CACHE=str(T.dir / 'cache')); from lab import entry
    for bad in (dict(v=2, film=None, p={}, glow=1), dict(v=2, film=None, p={'light.magic': 3})):
        try: entry.words(dict(meta='{}', path='x', orig='x'), bad); ok(False, f'words() named a look it cannot know: {bad}')
        except ValueError: pass


@check
def delivery_page_opens_from_disk():
    lightcraft(); a, b, c = sky_photo(), T.ids['chart.png'], T.ids['chart2.png']; out = T.out / '交付 页'
    s = call('/api/note', dict(id=a, title='天空 <一>', note='早上')); ok(next(x for x in s['assets'] if x['id'] == a)['title'] == '天空 <一>', 'a title typed for a photo should be in the state')
    call('/api/note', dict(id=a, note='')); ok('note' not in asset(a) and asset(a)['title'] == '天空 <一>', 'an emptied note goes, the title stays')
    call('/api/edit', dict(ids=[c], look=None)); call('/api/page', dict(ids=[a, b, c], out=str(out), title='测试交付')); j = job('page'); ok(not j['failed'] and j['index'] == str(out / 'index.html'), f'the page job: {j}')
    h = (out / 'index.html').read_text(); m = json.loads((out / 'manifest.json').read_text()); P = {p['name']: p for p in m['photos']}
    ok(not re.search(r'<script|<link|https?://|fetch\(|type="module"|@import', h), 'the page must hold everything itself: no script file, no link, nothing fetched')
    srcs = re.findall(r'src="([^"]+)"', h); ok(len(srcs) == 5 and all((out / urllib.parse.unquote(u)).is_file() for u in srcs), f'every picture of the page should be in the folder: {srcs}')
    ok('天空 &lt;一&gt;' in h and '测试交付' in h and '去除：脏点' in h and 'type="range"' in h, 'title (escaped), heading, what was removed and the before and after control should be on the page')
    x = P['sky.png']; A, B = read_jpg(out / urllib.parse.unquote(x['after'])), read_jpg(out / urllib.parse.unquote(x['before']))
    ok((A.w, A.h) == (B.w, B.h) == (x['w'], x['h']) and x['removed'] and x['title'] == '天空 <一>' and x['how'] == '手工修图' and len(x['sha256']) == 64, f'before and after are the same frame; the manifest says what was done: {A.w}x{A.h} {B.w}x{B.h} {x["how"]}')
    ok(P['chart2.png']['before'] is None and P['chart2.png']['how'] == '没有调整' and P['chart.png']['adjustments'], f'a photo without an edit has no before picture: {P["chart2.png"]}')
    rows = (out / 'manifest.csv').read_text(); ok(rows[0] == '\ufeff' and rows.count('\n') == 4 and 'sky.png' in rows, 'manifest.csv: a header and a row per photo, marked as UTF-8')
    ok('刚生成' in refused('/api/page', dict(open=str(T.fix / 'chart.png'))), 'only the page just made can be opened')
    q = cli('page', 'chart.png', '--out', T.out / 'page2', '--title', '一张'); ok(q.returncode == 0 and (T.out / 'page2' / 'index.html').is_file(), f'filmlab page: {q.stdout} {q.stderr}')
    call('/api/edit', dict(ids=[b, c], look=None)); call('/api/remove', dict(ids=[a])); T.ids.pop('sky.png')


@check
def removal():
    s = call('/api/remove', dict(ids=[T.ids['grey.png']])); ok(all(a['name'] != 'grey.png' for a in s['assets']) and len(s['assets']) == 3, 'the photo was not removed')
    ok((T.fix / 'grey.png').exists(), 'removing from the project touched the file')
    s = call('/api/project', dict(id=T.project, delete=True)); ok(all(p['id'] != T.project for p in s['projects']), 'the project was not removed')


@check
def an_interrupted_run_leaves_nothing():
    """the selftest itself, run again in a folder of its own: killed part way it removes its temporary folder and stops its daemon;
    with a failure it keeps the folder and prints where it is"""
    if os.environ.get('FILMLAB_SELFTEST_NESTED'): raise Skip('this is the run being tested')
    tmp = T.dir / 'nested'; tmp.mkdir(); env = {**os.environ, 'TMPDIR': str(tmp), 'FILMLAB_SELFTEST_NESTED': '1'}; me = [sys.executable, str(HERE / 'filmlab'), 'selftest']
    for sig in (signal.SIGTERM, signal.SIGINT):
        p = subprocess.Popen(me, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True); first = p.stdout.readline()        # the first line comes once the daemon is up
        made = list(tmp.iterdir()); ok(first.startswith('ok') and len(made) == 1, f'the nested run did not start: {first!r} {made}')
        pid = json.loads((made[0] / 'home' / 'daemon.json').read_text())['pid']; p.send_signal(sig); rest = p.stdout.read(); code = p.wait(30)
        ok(code != 0 and not list(tmp.iterdir()), f'after {sig.name} (exit {code}) the folder is still there: {list(tmp.iterdir())}')
        ok('removed' in rest.splitlines()[-1], f'after {sig.name} the last line does not say what happened: {rest[-200:]!r}')
        for _ in range(50):
            try: os.kill(pid, 0); time.sleep(.1)
            except OSError: break
        else: raise AssertionError(f'after {sig.name} the nested daemon {pid} is still running')
    r = subprocess.run(me + ['--only', 'no_such_check'], env=env, capture_output=True, text=True); made = list(tmp.iterdir()); last = r.stdout.strip().splitlines()[-1]
    ok(r.returncode == 1 and len(made) == 1 and str(made[0]) in last and (made[0] / 'daemon.log').exists(), f'a failed run should keep its folder and say where: exit {r.returncode}, {made}, {last!r}')


# ---- run ----------------------------------------------------------------------------------------

def fixtures():
    T.fix.mkdir(parents=True); (T.fix / 'sub').mkdir(); (T.dir / 'shots').mkdir(); c = chart()
    write_png(T.fix / 'chart.png', 300, 200, c); write_png(T.fix / 'chart2.png', 300, 200, c)
    write_png(T.fix / 'grey.png', 120, 80, bytes([110]) * (120 * 80 * 3)); write_png(T.fix / 'sub' / 'deep.png', 120, 80, bytes([60, 110, 160]) * (120 * 80))
    (T.fix / 'notes.txt').write_text('not a photo'); (T.dir / 'fakedxo.py').write_text(FAKE_DXO)
    (T.dir / 'camera').mkdir()
    # two Film Simulation LUTs of our own making, so the checks need none of Fujifilm's files: "PROVIA" gives its input back (the picture is then
    # the F-Log2 code values themselves), "ACROS" the mean of the three channels. Red changes fastest in a .cube.
    (T.dir / 'home' / 'luts').mkdir(parents=True); corners = [(r, g, b) for b in (0, 1) for g in (0, 1) for r in (0, 1)]
    (T.dir / 'home' / 'luts' / 'FLog2_to_PROVIA_2grid_selftest.cube').write_text('LUT_3D_SIZE 2\n' + ''.join(f'{r} {g} {b}\n' for r, g, b in corners))
    (T.dir / 'home' / 'luts' / 'FLog2_to_ACROS_2grid_selftest.cube').write_text('# comment\nTITLE "grey"\nLUT_3D_SIZE 2\n' + ''.join(f'{(r + g + b) / 3:.6f} ' * 3 + '\n' for r, g, b in corners))
    for n in ('hang.ARW', 'none.ARW'): (T.dir / 'camera' / n).write_bytes(b'not a real RAW: the denoise job only copies it')


def daemon():
    env = {**os.environ, 'FILMLAB_HOME': str(T.dir / 'home'), 'FILMLAB_CACHE': str(T.dir / 'cache'), 'SOLBE_FILM': str(BIN),
           'FILMLAB_DXO_CMD': f'{sys.executable} -B {T.dir / "fakedxo.py"}', 'FILMLAB_DXO_LIMIT': '2', 'FAKE_DXO_DNG': os.environ.get('FILMLAB_SELFTEST_DXO', DXO_DEFAULT)}       # never the real PureRAW
    proc = subprocess.Popen([sys.executable, str(HERE / 'filmlabd.py'), '--port', '8815', '--with-parent', str(os.getpid())], env=env, stdout=open(T.dir / 'daemon.log', 'w'), stderr=subprocess.STDOUT)
    info = T.dir / 'home' / 'daemon.json'
    for _ in range(150):
        time.sleep(.1)
        if proc.poll() is not None: break
        try:
            d = json.loads(info.read_text())
            if d['pid'] == proc.pid: urllib.request.urlopen(d['url'] + 'api/describe', timeout=2); T.url, T.port = d['url'].rstrip('/'), d['port']; return proc
        except (OSError, ValueError, KeyError): pass
    proc.kill(); sys.exit(f'filmlab selftest: the private daemon did not start:\n{(T.dir / "daemon.log").read_text()[-600:]}')


def swift_tests():
    env = dict(os.environ); xcode = '/Applications/Xcode.app/Contents/Developer'
    if 'DEVELOPER_DIR' not in env and Path(xcode).is_dir(): env['DEVELOPER_DIR'] = xcode     # xcode-select may point at the Command Line Tools
    r = subprocess.run(['swift', 'test'], cwd=PACKAGE, env=env, capture_output=True, text=True)
    last = [l.strip() for l in (r.stdout + r.stderr).splitlines() if 'Executed' in l or 'error:' in l][-3:]
    ok(r.returncode == 0, 'swift test failed: ' + ' | '.join(last)); return last[-1] if last else ''


def main(argv):
    if not BIN.exists(): print(f'FAIL  renderer: {BIN} is missing; build it first (see README)'); return 1
    T.dir = Path(tempfile.mkdtemp(prefix='filmlab-selftest-')); T.fix, T.out, T.shots = T.dir / 'fixtures', T.dir / 'out', itertools.count(1)
    failed, start, proc, stopped = 0, time.time(), None, None
    for sig in (signal.SIGTERM, signal.SIGHUP): signal.signal(sig, lambda *_: sys.exit(1))       # so the private daemon is stopped and the folder removed when the selftest is
    only = [w for w in (argv[argv.index('--only') + 1] if '--only' in argv[:-1] else '').split(',') if w]
    def run(name, fn):
        nonlocal failed
        t = time.time()
        try: note = fn(); print(f'ok    {name}  ({time.time() - t:.1f} s)' + (f'  {note}' if note else ''), flush=True)
        except Skip as e: print(f'skip  {name}: {e}', flush=True)
        except Exception as e: failed += 1; print(f'FAIL  {name}: {e if isinstance(e, AssertionError) else repr(e)}', flush=True)
    try:
        fixtures(); proc = daemon()
        for fn in CHECKS:
            if not only or any(w in fn.__name__ for w in only): run(fn.__name__, fn)
        for w in only:
            if not any(w in fn.__name__ for fn in CHECKS): failed += 1; print(f'FAIL  --only {w}: no check has that in its name', flush=True)
        if '--swift' in argv: run('swift_package_tests', swift_tests)
    except (KeyboardInterrupt, SystemExit) as e: stopped = e
    finally:
        if proc: proc.terminate(); proc.wait(10)
    took = f'{time.time() - start:.0f} s'
    if stopped is not None:                     # interrupted: nothing to look at, so nothing is left (unless --keep)
        if isinstance(stopped, SystemExit) and isinstance(stopped.code, str): print(stopped.code)          # the daemon that did not start: why
        if '--keep' in argv: print(f'interrupted after {took}; files are in {T.dir}')
        else: shutil.rmtree(T.dir, ignore_errors=True); print(f'interrupted after {took}; the temporary folder is removed')
        return 130 if isinstance(stopped, KeyboardInterrupt) else 1
    if failed or '--keep' in argv: print(f'{failed} failed, {took}; files are in {T.dir}')
    else: shutil.rmtree(T.dir, ignore_errors=True); print(f'all passed, {took}')
    return 1 if failed else 0
