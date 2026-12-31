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
PACKAGE = HERE.parents[1] / 'ios/Packages/SpektrafilmCore'
BIN = Path(os.environ.get('SOLBE_FILM', PACKAGE / '.build/release/solbe-film'))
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
    ok(len(d['endpoints']) >= 15 and d['schema'] == s['schema'], 'describe and state disagree on the schema')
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
    call('/api/edit', dict(ids=[i], look=dict(film='fujifilm_velvia_100', crop=[0, 0, 1, 1])))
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
    warm = shot(a['id'], look({'wb.temp': 1500})); rb = lambda x: mean(x.channel(0)) / max(mean(x.channel(2)), 1e-6)
    ok(rb(warm) > rb(p) * 1.03, f'{name}: wb.temp +1500 should be warmer, red/blue went {rb(p):.3f} -> {rb(warm):.3f}')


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


# ---- 6. the develop engine: LightCraft after solbe-film ------------------------------------------

def lightcraft():
    """the engine report; a check that needs LightCraft is skipped with one clear line when it is not built"""
    e = call('/api/engine')['develop']
    if not e['available']: raise Skip(f'LightCraft is not built at {e["path"]} (`filmlab engine` says how to build it)')
    return e


def legacy_render(src, dst, L):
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
         '--params', f, *(['--crop', ','.join(map(str, L['crop']))] if L.get('crop') else []))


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
    call('/api/edit', dict(ids=[a], look=dict(v=2, film=FILM, p={'light.shadows': 20, 'finish.shadows': .3})))
    e = asset(a)['edit']; ok(e['v'] == 2 and e['print'] == 'kodak_portra_endura' and e['ev'] == 0 and e['p'] == {'light.shadows': 20, 'settings.apply_hanatos2025_adaptation_surface': False}, f'a version 2 look with a film: {e}')
    # a patch: a new edit is version 2, the old finishing controls keep version 1, and "no film" moves an old edit to version 2
    call('/api/edit', dict(ids=[a, b], look=None)); call('/api/edit', dict(ids=[a], patch=dict(p={'light.contrast': 10}))); call('/api/edit', dict(ids=[b], patch=dict(film=FILM, p={'finish.shadows': .2})))
    ea, eb = asset(a)['edit'], asset(b)['edit']
    ok(ea == dict(v=2, film=None, p={'light.contrast': 10}), f'a first patch without a film should make a version 2 look: {ea}'); ok('v' not in eb and eb['p']['finish.shadows'] == .2, f'a first patch with an old finishing control should stay version 1: {eb}')
    call('/api/edit', dict(ids=[b], patch=dict(film=None))); eb = asset(b)['edit']; ok(eb == dict(v=2, film=None, p={}), f'"no film" on a version 1 edit: {eb}')
    call('/api/edit', dict(ids=[a], patch=dict(film='kodak_gold_200'))); ea = asset(a)['edit']; ok(ea['v'] == 2 and ea['film'] == 'kodak_gold_200' and ea['p']['light.contrast'] == 10, f'a film patched onto a version 2 edit: {ea}')
    d = call('/api/defaults?look=' + urllib.parse.quote(json.dumps(dev())))
    ok(d['light.exposure'] == 0 and d['curve.master'] == [] and d['treatment'] == 'color' and d['grading.blending'] == 50 and d['film_render.density_curve_gamma'] is None, f'defaults of a look without a film: {d}')
    s = call('/api/state'); paths = {i['path'] for g in s['schema'] for i in g['items']}; hsl = [i for g in s['schema'] for i in g['items'] if i['path'].startswith('mixer.')]
    ok(len(hsl) == 24 and all(i.get('row') and i.get('col') and i['when'] == 'v2' for i in hsl), 'the HSL grid should be 8 colours x 3 in the schema')
    ok({'light.whites', 'light.blacks', 'curve.master', 'grading.shadows.hue', 'grading.balance', 'effects.clarity', 'effects.dehaze', 'bw_mix.red', 'detail.sharpen_amount', 'detail.nr_luminance', 'vignette.amount'} <= paths, 'a develop tool is missing from the schema')
    ok(s['builtins'][0]['look'] == dict(v=2, film=None, p={}) and all(x['look']['v'] == 2 for x in s['builtins']), 'the built-in starting points should be version 2, the first one without a film')
    knobs = '\n'.join(call('/api/describe')['ai_knobs'])            # what the AI prompt lists: built from the schema, without the old finishing controls
    ok(all(k in knobs for k in ('light.exposure', 'mixer.green.sat', 'curve.master', 'grading.highlights.hue', 'wb.temp', 'finish.angle')) and 'finish.contrast' not in knobs, 'the AI\'s parameter list does not follow the schema')
    call('/api/edit', dict(ids=[a, b], look=None))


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
                 curve={'curve.master': [[0, 0], [.5, .7], [1, 1]]}, blue={'mixer.blue.sat': -100}, redlum={'mixer.red.lum': -100}, greenhue={'mixer.green.hue': 100},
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
    q = dev({'vignette.amount': -60, 'finish.angle': 3, 'light.contrast': 20}, masks=[dict(kind='radial', center=[.4, .4], rx=.3, ry=.3, invert=True, adjust=dict(exposure=-.5))])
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
        down = shot(i, dev({'light.exposure': -2})); ok(mean(down.luma()) < m - .05, 'exposure -2 should darken the default develop')
        url = lambda q: '/img?' + urllib.parse.urlencode(dict(id=i, size='lg', look=json.dumps(q)))
        t = time.time(); call(url(dev()), raw=True); cold = time.time() - t; times = []
        for k in range(1, 6): t = time.time(); call(url(dev({'light.shadows': 10 * k, 'mixer.blue.sat': -5 * k, 'curve.master': [[0, 0], [.5, .5 + .02 * k], [1, 1]]})), raw=True); times.append(time.time() - t)
        ok(max(times) < .5, f'a tool change at 1800 px took {max(times):.2f} s; it should be well under half a second')
        t = time.time(); call(url(dict(v=2, film=FILM, p={'light.shadows': 10})), raw=True); film_s = time.time() - t
    finally: call('/api/project', dict(id=T.project))
    return f'1800 px: first {cold:.2f} s, tool change {sorted(times)[2] * 1000:.0f} ms, film change {film_s:.2f} s'


@check
def daemon_runs_without_lightcraft():
    """a second daemon that cannot find LightCraft: it starts, says what is missing, and version 1 edits still render"""
    home = T.dir / 'nolc'; env = {**os.environ, 'FILMLAB_HOME': str(home / 'home'), 'FILMLAB_CACHE': str(home / 'cache'), 'SOLBE_FILM': str(BIN), 'LIGHTCRAFT_CLI': str(home / 'no-lightcraft-cli')}
    proc = subprocess.Popen([sys.executable, str(HERE / 'filmlabd.py'), '--port', '8840'], env=env, stdout=open(T.dir / 'nolc.log', 'w'), stderr=subprocess.STDOUT); mine = T.url, T.port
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
    proc = subprocess.Popen([sys.executable, str(HERE / 'filmlabd.py'), '--port', '8815'], env=env, stdout=open(T.dir / 'daemon.log', 'w'), stderr=subprocess.STDOUT)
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
