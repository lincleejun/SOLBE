"""去脏点: sensor dust and insects in a clear sky, found, shown, and removed by LightCraft's own spot tool.

A look keeps what was removed as `spots`: [[x, y, r], ...], the centre as fractions of the photo as filmlab shows it uncropped
and unstraightened (the frame masks use; lab/dxo.py moves them when the source switches), r as a fraction of the long edge.
Nothing is generated or added: each spot is rebuilt by LightCraft from the pixels round it (its content-aware `fill`, which needs
no source, so the same recipe gives the same picture at preview and export size). The list is the photo's record of what was
removed; an export for a competition reads it (lab/entry.py).

Finding (find): candidates only, the photographer unticks stars, distant birds and texture. On the photo as it is edited, at full
size (the engine's frame; an insect is one or two pixels there and gone at 2000 px), as the owner's earlier pipeline did it
(fineart-retouch decisions 22 and 26): a difference of two blurs at two scales, small dots and soft dust, kept where it stands
well clear of the noise and texture round it, inside the sky when filmlab-matte is sure of one, or inside a region given."""
import hashlib, json
from pathlib import Path

from . import masks
from .store import CACHE

VERSION = 3                    # part of the cache key: raise it when find() changes
MOST = 80, 30                  # candidates per photo, small dots and soft dust; more than that is texture, not dust
TILE, COLS = 96, 10            # the sheet of zoomed candidates: one square each
# name; blur lo, hi (px at a 7000 px long edge); least depth (8-bit levels; measured on the spots the owner's pipeline healed: insects go down to 3,
# soft dust to 0.6 in a default develop); how many times above the noise round it, and above the texture; least and most radius (of the long edge); pooling
SCALES = (('小黑点', 1.2, 8, 2.5, 6, 3.5, .0016, .008, 1), ('软脏点', 9, 45, .5, 4.5, 2.5, .004, .02, 4))


def canon(spots):
    """the canonical list from anything a client sends: [[x, y, r], ...], clamped; at most 300"""
    try: return [[round(min(max(float(s[0]), 0), 1), 5), round(min(max(float(s[1]), 0), 1), 5), round(min(max(float(s[2]), .0004), .05), 5)] for s in spots[:300]]
    except (TypeError, ValueError, IndexError) as e: raise ValueError(f'脏点要写成 [[x, y, 半径], …]：{e}')


def settings(L):
    """the look's spots as LightCraft's own (engine.settings): one point each, content-aware fill"""
    return [dict(mode='fill', points=[dict(x=x, y=y)], size=r, feather=50, opacity=100) for x, y, r in L.get('spots') or []]


def say(L):
    """what was removed, in the owner's words (fineart-retouch rule 2: 去掉过脏点要写“去除：什么”); '' when nothing was"""
    n = len((L or {}).get('spots') or [])
    return f'去除：脏点 {n} 处' if n else ''


def blur(a, s):
    """a Gaussian blur of sigma s as three box blurs (numpy only), edges repeated"""
    import numpy as np
    w = max(int(round((12 * s * s / 3 + 1) ** .5)) | 1, 3); k = w // 2
    for _ in range(3):
        for ax in (0, 1):
            p = np.concatenate([np.repeat(a.take([0], ax), k + 1, ax), a, np.repeat(a.take([-1], ax), k, ax)], ax).cumsum(ax, dtype=np.float64)
            a = ((p.take(range(w, p.shape[ax]), ax) - p.take(range(0, p.shape[ax] - w), ax)) / w).astype(np.float32)
    return a


def detect(grey, where=None, framed=False, most=MOST):
    """grey: the picture's brightness, 2-D, 8-bit levels; where: a boolean array of the same shape, True where to look.
    -> [{x, y, r, kind, depth}] strongest first; x, y fractions of the picture, r of its long edge, depth in levels (negative = darker)"""
    import numpy as np
    H, W = grey.shape; long = max(W, H); k = long / 7000; out = []
    for n, (kind, lo, hi, least, CLEAR, TEXTURE, rmin, rmax, pool) in enumerate(SCALES):
        top = len(out) + most[n]
        g = grey[:H // pool * pool, :W // pool * pool].reshape(H // pool, pool, W // pool, pool).mean((1, 3)).astype(np.float32) if pool > 1 else grey.astype(np.float32)
        d = blur(g, lo * k / pool) - blur(g, hi * k / pool)
        # the noise and texture round each pixel: the median of |d| in blocks so large that a blob is a small part of one
        B = max(int(8 * hi * k / pool), 16); h, w = d.shape; hb, wb = max(h // B, 1), max(w // B, 1); q = np.abs(d[:hb * B:2, :wb * B:2]); b = q.shape[0] // hb
        rough = 1.4826 * np.median(q[:hb * b, :wb * b].reshape(hb, b, wb, b).transpose(0, 2, 1, 3).reshape(hb, wb, -1), axis=2)
        rough = np.pad(np.repeat(np.repeat(rough, B, 0), B, 1), ((0, max(h - hb * B, 0)), (0, max(w - wb * B, 0))), mode='edge')[:h, :w]
        # and next to a ridge, a branch or a cloud's edge nothing stands clear: the spread of d round the pixel, itself included
        score = np.abs(d) / np.maximum(np.maximum(CLEAR * rough, TEXTURE * np.sqrt(blur(d * d, 3 * hi * k / pool))), least)
        if kind == '软脏点' or where is None: score[d > 0] = 0      # a soft bright patch is a cloud; bright dots (stars, hot pixels) are only looked for in a sky or a region
        e = int(3 * lo * k / pool) + 2; score[:e] = score[-e:] = 0; score[:, :e] = score[:, -e:] = 0
        if where is not None: score[~where[::pool, ::pool][:score.shape[0], :score.shape[1]]] = 0
        # smooth areas only (a region the photographer framed is taken as it is): no rougher than three times the calmest tenth of the picture
        if not framed: score[rough > 3 * max(float(np.percentile(rough, 10)), least / 20)] = 0
        z = int((22 if pool == 1 else 90) * k / pool) + 1
        while len(out) < top:
            y, x = np.unravel_index(score.argmax(), score.shape)
            if score[y, x] <= 1: break
            y0, x0 = max(y - z, 0), max(x - z, 0); win = d[y0:y + z + 1, x0:x + z + 1] * np.sign(d[y, x]); score[y0:y + z + 1, x0:x + z + 1] = 0
            # the blob's own size: the pixels round the peak that reach half its depth
            deep = np.abs(d[y0:y + z + 1, x0:x + z + 1]) > abs(d[y, x]) / 2; yy, xx = np.ogrid[y0 - y:y0 - y + deep.shape[0], x0 - x:x0 - x + deep.shape[1]]
            r = (float((win > abs(d[y, x]) / 2).sum()) / np.pi) ** .5
            # a blob stands alone: a ridge, a branch or a cloud's edge goes on beyond it   ponytail: a count of strong pixels outside the blob; two insects closer than the window can hide each other
            # ... or runs on as a line (a blade of grass, a wire): something as deep much farther out than a blob of this area reaches
            if (deep & (xx * xx + yy * yy > (2 * r + 3) ** 2)).sum() > 1.5 * z or pool == 1 and (deep & (xx * xx + yy * yy > (2.5 * r + 3) ** 2) & (np.abs(xx) + np.abs(yy) > .8 * z)).any(): continue
            r *= pool
            u, v = (x + .5) * pool / W, (y + .5) * pool / H
            if any(abs(u - s['x']) * W < s['r'] * long and abs(v - s['y']) * H < s['r'] * long for s in out): continue         # the same blob at the other scale
            out.append(dict(x=round(u, 5), y=round(v, 5), r=round(min(max((2.5 * r + 3 * k) / long, rmin), rmax), 5),
                            kind=kind if d[y, x] < 0 else '亮点', depth=round(float(d[y, x]), 1)))
    return out


def find(a, L=None, region=None):
    """candidates on one photo (an asset): {spots: [{x, y, r, kind, depth}], where: sky | region | all, sheet, tile, cols, say}. Those the
    look's crop leaves out are dropped. region = [l, t, r, b] in the shown frame. Cached like the checks."""
    from .looks import preview, reference, trim_of
    try: import numpy as np; from PIL import Image, ImageFilter
    except ImportError: raise ValueError('找脏点用不了：需要 numpy 和 Pillow（pip3 install numpy pillow）')
    c = (L or {}).get('crop'); angle = ((L or {}).get('p') or {}).get('finish.angle') or 0
    # the picture as it is edited (a dehazed sky shows dust the default develop hides), but whole, upright and with its spots still in it: the frame the spots live in
    pic = preview(a, {**{k: v for k, v in L.items() if k not in ('crop', 'spots')}, 'p': {k: v for k, v in L['p'].items() if k != 'finish.angle'}}, 'full') if L and L.get('v') == 2 else reference(a, None, 'full')
    f = CACHE / 'spots' / (hashlib.sha1(f'{VERSION}|{pic.name}|{region}|{c}|{angle}'.encode()).hexdigest()[:20] + '.json')
    if f.exists(): return json.loads(f.read_text())
    Image.MAX_IMAGE_PIXELS = None; im = Image.open(pic).convert('RGB'); W, H = im.size; grey = np.asarray(im.convert('L'), np.float32); where = None; kind = 'all'
    if region:
        l, t, r, b = (min(max(float(v), 0), 1) for v in region); where = np.zeros((H, W), bool); where[int(t * H):int(b * H), int(l * W):int(r * W)] = True; kind = 'region'
    else:
        try: sky = masks.matte(a['path'], 'sky', trim=trim_of(a['path'], json.loads(a['meta'] or '{}')))
        except (ValueError, RuntimeError, OSError): sky = None
        if sky and sky['sure']:                 # the matte is a patch over sky['rect'] of the frame
            w, h, px = __import__('lab.engine', fromlist=['x']).matte_pixels(Path(sky['file'])); x0, y0, x1, y1 = (round(v * n) for v, n in zip(sky['rect'], (W, H, W, H)))
            m = Image.frombytes('L', (w, h), px[:w * h]).resize((max(x1 - x0, 1), max(y1 - y0, 1)), Image.BILINEAR); full = Image.new('L', (W, H)); full.paste(m, (x0, y0))
            where = np.asarray(full) > 200; kind = 'sky'
    S = detect(grey, where, kind == 'region')
    if c or angle:                              # only what the finished picture shows
        ar = W / H; c = c or [0, 0, 1, 1]; at = lambda s: masks.turned([s['x'], s['y'], s['x'], s['y']], angle, ar)[:2]
        S = [s for s in S if c[0] <= at(s)[0] <= c[0] + c[2] and c[1] <= at(s)[1] <= c[1] + c[3]]
    # the sheet: every candidate at 100% or closer, its contrast stretched round the patch's median so a faint spot shows
    sheet = Image.new('RGB', (COLS * TILE, max(-(-len(S) // COLS), 1) * TILE))
    for n, s in enumerate(S):
        z = max(round(3 * s['r'] * max(W, H)), TILE // 4); x, y = round(s['x'] * W), round(s['y'] * H)
        t = im.crop((x - z, y - z, x + z, y + z)).resize((TILE, TILE), Image.BILINEAR); q = np.asarray(t, np.float32)
        q = np.clip((q - np.asarray(t.filter(ImageFilter.GaussianBlur(TILE / 4)), np.float32)) * min(max(40 / abs(s['depth']), 3), 30) + np.median(q, (0, 1)), 0, 255)       # the sky's own gradient taken out
        sheet.paste(Image.fromarray(q.astype('uint8')), (n % COLS * TILE, n // COLS * TILE))
    f.parent.mkdir(parents=True, exist_ok=True); sheet.save(f.with_suffix('.jpg'), quality=88)
    words = dict(sky='在天空里找的', region='在框出的区域里找的', all='没有认出干净的天空，是在整幅画面的平滑处找的，误报会多一些')[kind]
    out = dict(spots=S, where=kind, sheet=f.stem, tile=TILE, cols=COLS,
               say=(f'{len(S)} 个候选，{words}。' + ('星星、远处的鸟、云的纹理不要去，取消勾选。' if S else '')) if S or kind != 'all' else '没有发现脏点。')
    f.write_text(json.dumps(out, ensure_ascii=False)); return out


def sheet(key):
    """the JPEG of a find()'s zoomed candidates"""
    f = CACHE / 'spots' / (Path(key).name + '.jpg')
    if not f.is_file(): raise ValueError('这张放大图不在了，重新找一次')
    return f.read_bytes()
