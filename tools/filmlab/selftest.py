"""filmlab selftest: the regression gate. Run it as `filmlab selftest [--swift] [--keep]`.

It starts a private daemon in a temporary FILMLAB_HOME and FILMLAB_CACHE (never the owner's), makes a few
small PNG fixtures, runs every function marked @check from top to bottom and prints one line each. Exit code 1
when any check fails. Checks share the daemon and the library, so the order matters: add new ones at the end
of their section. --swift also runs the Swift package tests (about six minutes). --keep leaves the temporary
folder; it is also left when a check fails. The AI endpoints are never called.
"""
import http.client, itertools, json, os, re, shutil, signal, struct, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request, zlib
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
    call('/api/export', {**dict(ids=ids, out=str(T.out), format='png', quality=.94, long_edge=0, border=0, p3=False), **o}); j = job('export')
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
    ok(len(s['films']) == 20 and len(s['papers']) == 8 and len(s['builtins']) >= 10 and not s['projects'], f'fresh state is off: {len(s["films"])} films, {len(s["papers"])} papers, projects {s["projects"]}')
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
    ok(v['worst'] == 'ok' and v['subject'] == v['cutout'] == 'na' and all('需要主体框' in k['text'] for k in r if k['level'] == 'na'), f'a clean frame without a subject box: {v}')
    v, _, m = levels((base - 135) * 1.6); ok(v['black'] == 'warn' and m['black'] > 40 and v['white'] == 'ok', f'a crushed frame: {v}, black {m["black"]}')
    v, _, m = levels(np.where(base < 150, 13 + (base - 96) * .03, base)); ok(v['black'] == 'warn' and m['black'] < 1 and m['lost'] > 30, f'shadows blocked at paper black, above luma 2: {v}, black {m["black"]}, lost {m["lost"]}')
    v, _, m = levels(base * 2.2); ok(v['white'] == 'warn' and m['white'] > 40 and v['black'] == 'ok', f'a blown frame: {v}, white {m["white"]}')
    v, _, m = levels(base + np.array([0, 0, 60])); ok(v['cast'] == 'bad' and v['worst'] == 'bad', f'a strong blue cast: {v}, cast {m["cast"]}')
    v, _, m = levels(base * 1.3); ok(v['cast'] == 'ok', f'more of the same colour is not a cast: {v}, cast {m["cast"]}')
    v, _, m = levels(base * .2); ok(v['light'] == 'bad', f'a frame that fell to black: {v}, light {m["light"]}')
    v, _, m = levels(base + rng.normal(0, 16, base.shape[:2] + (1,))); ok(v['noise'] == 'warn' and v['sharp'] == 'ok', f'a noisy frame: {v}, noise {m["noise"]}')
    v, _, m = levels(np.asarray(O.resize((90, 60)).resize((360, 240)), float)); ok(v['sharp'] == 'warn', f'a soft frame: {v}, sharp {m["sharp"]}')
    box = [.4, .55, .6, .9]; lit = base.copy(); lit[132:216, 144:216] *= 8                   # the subject lifted three stops, nothing else
    v, _, m = levels(lit, box); ok(v['cutout'] == 'bad' and abs(m['sep'] - 3) < .4, f'a subject lifted three stops: {v}, sep {m.get("sep")}')
    v, _, m = levels(base * 1.04, box); ok(v['cutout'] == v['subject'] == 'ok' and v['worst'] == 'ok', f'a clean frame with a subject box: {v}')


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
# ---- 6. mattes (filmlab-matte), on their own: the daemon does not call it yet -------------------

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


# ---- 7. culling: camera previews, bursts, focus scores, proposals ---------------------------------

def frame(path, blur=0, bg=(40, 60, 90), at=(450, 300), when=None, turn=None):
    """a 900x600 JPEG of a speckled disc on a plain ground, blurred by so many pixels, with a capture time and an orientation in its EXIF"""
    import random
    from PIL import Image, ImageDraw, ImageFilter
    rnd = random.Random(5); im = Image.new('RGB', (900, 600), bg); d = ImageDraw.Draw(im); cx, cy = at; r = 110
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(215, 200, 170))
    for _ in range(900):                                    # fine detail inside the disc only
        x, y = rnd.randint(cx - r, cx + r), rnd.randint(cy - r, cy + r)
        if (x - cx) ** 2 + (y - cy) ** 2 < (r - 4) ** 2: d.rectangle([x, y, x + 2, y + 2], fill=(60, 50, 40))
    if blur: im = im.filter(ImageFilter.GaussianBlur(blur))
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
    r = cli('bursts'); ok(r.returncode == 0 and r.stdout.count('\n') == 4 and '最清晰 a2.jpg' in r.stdout and '留 1' in r.stdout, f'filmlab bursts: {r.stdout}{r.stderr}')
    ok(any(e['path'].startswith('/api/bursts') for e in call('/api/describe')['endpoints']), '/api/bursts is not described')
    call('/api/project', dict(id=T.project))
    return f'a2 {F["a2.jpg"]["rel"]}, a1 {F["a1.jpg"]["rel"]}, a4 {F["a4.jpg"]["rel"]}'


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


# ---- last: removal ------------------------------------------------------------------------------

@check
def removal():
    s = call('/api/remove', dict(ids=[T.ids['grey.png']])); ok(all(a['name'] != 'grey.png' for a in s['assets']) and len(s['assets']) == 3, 'the photo was not removed')
    ok((T.fix / 'grey.png').exists(), 'removing from the project touched the file')
    s = call('/api/project', dict(id=T.project, delete=True)); ok(all(p['id'] != T.project for p in s['projects']), 'the project was not removed')


# ---- run ----------------------------------------------------------------------------------------

def fixtures():
    T.fix.mkdir(parents=True); (T.fix / 'sub').mkdir(); (T.dir / 'shots').mkdir(); c = chart()
    write_png(T.fix / 'chart.png', 300, 200, c); write_png(T.fix / 'chart2.png', 300, 200, c)
    write_png(T.fix / 'grey.png', 120, 80, bytes([110]) * (120 * 80 * 3)); write_png(T.fix / 'sub' / 'deep.png', 120, 80, bytes([60, 110, 160]) * (120 * 80))
    (T.fix / 'notes.txt').write_text('not a photo')


def daemon():
    env = {**os.environ, 'FILMLAB_HOME': str(T.dir / 'home'), 'FILMLAB_CACHE': str(T.dir / 'cache'), 'SOLBE_FILM': str(BIN)}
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
    failed, start, proc = 0, time.time(), None
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))             # so the private daemon is stopped when the selftest is
    def run(name, fn):
        nonlocal failed
        t = time.time()
        try: note = fn(); print(f'ok    {name}  ({time.time() - t:.1f} s)' + (f'  {note}' if note else ''), flush=True)
        except Skip as e: print(f'skip  {name}: {e}', flush=True)
        except Exception as e: failed += 1; print(f'FAIL  {name}: {e if isinstance(e, AssertionError) else repr(e)}', flush=True)
    try:
        fixtures(); proc = daemon()
        for fn in CHECKS: run(fn.__name__, fn)
        if '--swift' in argv: run('swift_package_tests', swift_tests)
    finally:
        if proc: proc.terminate(); proc.wait(10)
    took = f'{time.time() - start:.0f} s'
    if failed or '--keep' in argv: print(f'{failed} failed, {took}; files are in {T.dir}')
    else: shutil.rmtree(T.dir, ignore_errors=True); print(f'all passed, {took}')
    return 1 if failed else 0
