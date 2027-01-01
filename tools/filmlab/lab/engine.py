"""The develop engine: one LightCraft process kept alive (`lightcraft-cli mcp`, JSON-RPC over stdio) that applies the
develop tools of a version 2 look to the picture stage 1 made (looks.stage1). Nothing here knows about films.

The p paths of a look that start with one of LightCraft's settings sections are LightCraft's own keys and values:
they are nested into a partial settings document and merged onto a reset photo, so every render is the whole edit
and nothing carries from one request to the next. All calls go through one lock; a render at 1800 px takes
15-60 ms. Decided and measured in studio/research/pipeline.md."""
import base64, json, math, os, re, struct, subprocess, threading, time, zlib
from pathlib import Path

from . import spots
from .schema import ANGLE
from .store import BIN, HERE, HOME

# the fork: a clone of LightCraft beside this repository, branch filmlab-engine (it reads a float TIFF as scene light)
FORK = HERE.parents[2] / 'lightcraft'
LC = Path(os.environ.get('LIGHTCRAFT_CLI', FORK / 'target/release/lightcraft-cli'))
HOW = f'编译：cd {FORK} && git checkout filmlab-engine && ~/.cargo/bin/cargo build --release -p lightcraft-cli；装在别处就设环境变量 LIGHTCRAFT_CLI。'
FLAG = 'LIGHTCRAFT_SCENE_FLOAT_TIFF'      # the fork's first change: with it set, a float TIFF is scene light, not a finished picture
FRAME = 'crop_frame'                      # its second: vignette.crop_frame, the part of the frame the vignette is centred on (filmlab's crop)
CHECKED = {}


def problem(lc=LC):
    """None when LightCraft can be used, else what is wrong and how to build it: not there, or a build without the
    fork's changes (an upstream LightCraft would render every RAW without a film as a finished picture, and an older fork
    would centre the vignette on the whole frame instead of the crop: both quietly wrong)"""
    if not lc.is_file(): return f'没有找到 LightCraft：{lc}。不过胶片的显影和新的调整工具要用它（旧版的胶片效果不受影响）。{HOW}'
    key = (str(lc), lc.stat().st_mtime_ns)
    if key not in CHECKED: b = lc.read_bytes(); CHECKED[key] = [n for n in (FLAG, FRAME) if n.encode() not in b]        # ponytail: the names are looked for in the binary; render a test picture instead if that ever lies
    return None if not CHECKED[key] else f'{lc} 不是 filmlab 现在的 LightCraft fork（里面没有 {"、".join(CHECKED[key])}），用它显影会不对，所以不用。{HOW}'


# The tonal baseline of a RAW without a film, measured on the owner's 24 photos against his neutral references (studio/research/pipeline.md):
BASE_EV = 0.85          # Apple's linear decode sits this far under where LightCraft's tone map expects it
TOE = 0.009             # the black point of the hand-off, as a soft toe (solbe-film --toe): what Apple's shadow bias takes from an ARW, without the cut to exact black
DXO_EV = -0.1           # a DxO PureRAW DNG decodes 7% brighter than the RAW it was made from (median of 11 pairs, centre of the frame)
SECTIONS = ('light', 'curve', 'color', 'treatment', 'mixer', 'bw_mix', 'grading', 'effects', 'detail', 'vignette')
SEG_SIDE = 512          # grid of an object mask's matte, as LightCraft stores a segmentation


def available(): return problem() is None


def settings(L):
    """LightCraft's partial settings document for a version 2 look (without the straighten angle: see steps)"""
    s = {}
    for k, v in L['p'].items():
        if k.split('.')[0] in SECTIONS:
            d = s; *parents, leaf = k.split('.')
            for part in parents: d = d.setdefault(part, {})
            d[leaf] = v
    s['masks'] = [mask(m, n) for n, m in enumerate(L.get('masks') or [], 1)]
    s['spots'] = spots.settings(L)
    if vignetted(L): s['vignette']['crop_frame'] = L['crop']          # the vignette belongs to the crop, which is cut out of the whole frame afterwards
    return s


def vignetted(L):
    """the look's picture depends on its crop: only a vignette does (looks.render_key, and pic() in web/core.js)"""
    return bool(L and L.get('v') == 2 and L.get('crop') and L['p'].get('vignette.amount'))


def mask(m, n):
    """a filmlab mask recipe as LightCraft's mask: one shape, its adjustments"""
    pt = lambda p: dict(x=p[0], y=p[1]); k = m['kind']; f = m.get('feather', 0)
    if k == 'linear': shape = dict(kind='linear', start=pt(m['start']), end=pt(m['end']))
    elif k == 'radial': shape = dict(kind='radial', center=pt(m['center']), rx=m['rx'], ry=m['ry'], angle=m.get('angle', 0), feather=f, invert=False)
    elif k == 'luminance': shape = dict(kind='luminanceRange', lo=m['lo'], hi=m['hi'], lo_feather=f / 100, hi_feather=f / 100)
    else:               # a matte of the whole photo, or (rect) of one part of it at a higher resolution: LightCraft's detail pass, nothing selected outside it
        seg = seg_of(m['matte'], m.get('choke', 0), m.get('rect'))
        shape = dict(kind='object', hint=[], edge=f, **(dict(detail=[seg]) if m.get('rect') else dict(seg=seg)))
    return dict(id=n, name=m.get('name') or f'蒙版 {n}', visible=True, invert=bool(m.get('invert')), adjust=SHOW if m.get('show') else m['adjust'], components=[dict(op='add', invert=False, shape=shape)])


SEGS = {}
# "显示蒙版": what the mask covers is painted red instead of getting its adjustments. The colour overlay alone leaves white feathers white,
# so warmth, magenta and saturation go with it, a little darker so that highlights take the colour
SHOW = dict(color_hue=0, color_sat=85, temp=100, tint=100, saturation=100, exposure=-.3)


def matte_pixels(f):
    """width, height and one byte per pixel of a matte file: a binary PGM (P5, 8-bit), or a greyscale PNG (8 or 16 bit,
    not interlaced) as filmlab-matte writes it"""
    b = f.read_bytes(); m = re.match(rb'P5\s+(\d+)\s+(\d+)\s+255\s', b)
    if m: return int(m.group(1)), int(m.group(2)), b[m.end():]
    if b[:8] != b'\x89PNG\r\n\x1a\n': raise ValueError(f'蒙版文件要是灰度 PNG 或 8 位的二进制 PGM（P5）：{f}')
    i, idat = 8, b''
    while i < len(b):
        n, kind = struct.unpack('>I4s', b[i:i + 8])
        if kind == b'IHDR': w, h, depth, colour, _, _, lace = struct.unpack('>IIBBBBB', b[i + 8:i + 8 + n])
        elif kind == b'IDAT': idat += b[i + 8:i + 8 + n]
        i += 12 + n
    if colour != 0 or depth not in (8, 16) or lace: raise ValueError(f'蒙版 PNG 要是 8 或 16 位灰度、非隔行：{f}')
    bpp = depth // 8; stride = w * bpp; raw = zlib.decompress(idat); prev = bytearray(stride); rows = []
    for y in range(h):                      # ponytail: PNG filters undone byte by byte, about a second per megapixel; ask filmlab-matte for --long-edge 1024
        kind = raw[y * (stride + 1)]; line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for x in range(stride if kind else 0):
            left, up, corner = line[x - bpp] if x >= bpp else 0, prev[x], prev[x - bpp] if x >= bpp else 0
            if kind == 4: q = left + up - corner; da, db, dc = abs(q - left), abs(q - up), abs(q - corner); add = left if da <= db and da <= dc else up if db <= dc else corner
            else: add = (left, up, (left + up) >> 1)[kind - 1]
            line[x] = (line[x] + add) & 255
        rows.append(bytes(line[::bpp])); prev = line
    return w, h, b''.join(rows)


def seg_of(path, choke=0, rect=None):
    """an external matte as LightCraft's stored segmentation: white = selected, any size, stretched over the uncropped
    photo, or over the part rect = [x0, y0, x1, y1] of it. choke -100...100 pulls the soft edge in (+) or lets it out (-)."""
    f = Path(path).expanduser()
    if not f.is_file(): raise ValueError(f'找不到蒙版文件：{f}')
    key = (str(f), f.stat().st_mtime_ns, choke, tuple(rect or ()))
    if key not in SEGS:
        w, h, px = matte_pixels(f)
        if not w or not h or len(px) < w * h: raise ValueError(f'蒙版文件不完整：{f}')
        # coverage -> logit in steps of 1/8, as lightcraft_develop::SegMask keeps it
        lut = bytes(max(-127, min(127, round(8 * (math.log(max(v, .5) / max(255 - v, .5)) - choke * .04)))) & 255 for v in range(256))
        side = w if w == h and w <= 1024 else SEG_SIDE             # a square matte LightCraft can hold (filmlab-matte --patch) is taken as it is
        if side != w or side != h:
            rows = (px[(y * h // side) * w:(y * h // side + 1) * w] for y in range(side)); xs = [x * w // side for x in range(side)]
            px = b''.join(bytes(r[x] for x in xs) for r in rows)
        z = zlib.compressobj(6, zlib.DEFLATED, -15)
        if len(SEGS) > 60: SEGS.clear()
        SEGS[key] = dict(side=side, data=base64.b64encode(z.compress(px[:side * side].translate(lut)) + z.flush()).decode(), **(dict(rect=list(rect)) if rect else {}))
    return SEGS[key]


class Engine:
    def __init__(self): self.lock, self.p, self.n, self.ids = threading.Lock(), None, 0, {}

    def start(self):
        if problem(): raise ValueError(problem())
        HOME.mkdir(parents=True, exist_ok=True)
        # its settings folder is filmlab's own, never the user's LightCraft; no library, so nothing is kept
        env = {**os.environ, 'LIGHTCRAFT_CONFIG_DIR': str(HOME / 'lightcraft'), FLAG: '1'}
        self.p = subprocess.Popen([str(LC), 'mcp', '--compact'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(HOME / 'lightcraft.log', 'a'), env=env, text=True)
        self.ids = {}
        self.rpc('initialize', dict(protocolVersion='2024-11-05', capabilities={}, clientInfo=dict(name='filmlab', version='1')))
        self.p.stdin.write(json.dumps(dict(jsonrpc='2.0', method='notifications/initialized')) + '\n'); self.p.stdin.flush()

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps(dict(jsonrpc='2.0', id=self.n, method=method, params=params)) + '\n'); self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line: raise BrokenPipeError('LightCraft 进程退出了')
            m = json.loads(line)
            if m.get('id') == self.n:
                if 'error' in m: raise RuntimeError(f'LightCraft: {m["error"].get("message", m["error"])}')
                return m['result']

    def tool(self, name, **args):
        r = self.rpc('tools/call', dict(name=name, arguments=args)); text = next((c['text'] for c in r.get('content', []) if c['type'] == 'text'), '')
        try: body = json.loads(text)
        except ValueError: body = text
        if r.get('isError'):
            bad = [x['error'] for x in body.get('results', []) if not x.get('ok')] if isinstance(body, dict) else []
            raise RuntimeError('LightCraft: ' + (bad[0] if bad else text[:300]))
        return body

    def render(self, tiff, L, out, **export):
        """develop the stage 1 picture `tiff` with look L into `out`; export is app.export's options (longEdge, quality, bitDepth, colorSpace)"""
        steps = [dict(id='develop.reset'), dict(id='develop.merge', params=dict(settings=settings(L)))]
        # straighten as finish.angle does: turn, then the largest frame of the same shape with no empty corner (LightCraft turns the other way)
        if L['p'].get(ANGLE): steps.append(dict(id='crop.straighten', params=dict(angle=-L['p'][ANGLE])))
        steps.append(dict(id='app.export', params=dict(path=str(out), conflict='overwrite', metadata='none', **export)))
        with self.lock:
            for again in (False, True):                 # a process that died is started once more; the photo ids die with it
                try:
                    if not self.p or self.p.poll() is not None or len(self.ids) > 400: self.stop(); self.start()     # ponytail: its catalogue only grows; a restart every 400 pictures bounds it
                    if str(tiff) not in self.ids:
                        r = self.tool('import', paths=[str(tiff)]); got = r.get('imported') or [d['existing'] for d in r.get('duplicates', [])]
                        if not got: raise RuntimeError(f'LightCraft 打不开 {tiff}: {r.get("failed")}')
                        self.ids[str(tiff)] = got[0]
                    return self.tool('command_batch', steps=[dict(id='library.select', params=dict(ids=[self.ids[str(tiff)]]))] + steps)
                except (BrokenPipeError, OSError) as e:
                    self.p = None
                    if again: raise RuntimeError(f'LightCraft 起不来：{e}。看 {HOME / "lightcraft.log"}')

    def stop(self):
        if self.p and self.p.poll() is None: self.p.stdin.close(); self.p.terminate()
        self.p = None


ENGINE = Engine()


def info():
    """which engines are here, for `filmlab engine` and /api/engine"""
    built = lambda f: time.strftime('%Y-%m-%d %H:%M', time.localtime(f.stat().st_mtime)) if f.is_file() else None
    lc = LC.is_file(); alive = bool(ENGINE.p and ENGINE.p.poll() is None); version = None
    if lc:
        try: version = subprocess.run([str(LC), '--version'], capture_output=True, text=True, timeout=10, env={**os.environ, 'LIGHTCRAFT_CONFIG_DIR': str(HOME / 'lightcraft')}).stdout.strip() or None
        except (OSError, subprocess.TimeoutExpired): pass
    return dict(film=dict(name='solbe-film', does='Apple 解码、胶片模拟、成片的裁切和编码', path=str(BIN), available=BIN.is_file(), built=built(BIN)),
                develop=dict(name='LightCraft', does='不过胶片的显影和全部调整工具', path=str(LC), available=available(), version=version, built=built(LC), running=alive,
                             pid=ENGINE.p.pid if alive else None, config=str(HOME / 'lightcraft'), base_ev=BASE_EV, toe=TOE, dxo_ev=DXO_EV, missing=problem()))
