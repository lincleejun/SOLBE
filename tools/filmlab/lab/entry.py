"""投稿: an export for a competition. A rule set says what an entry may contain (removed spots, local masks, a film look, how tight a
crop) and how the file goes out (long edge, quality, file name; always sRGB JPEG, EXIF kept, no border). check() says what in an
edit breaks the rules; run() exports the photos that pass (all of them with force, the breach then stands in the record) and writes
a plain record beside each file: the original's name and checksum, the capture data, and every adjustment in words.

words() makes those words from the look itself and the schema's labels, and raises on a look key or a path it has no words for, so a
record cannot silently leave an adjustment out. lab/page.py uses the same words.

Rule sets are small JSON presets: the two in RULES, and the photographer's own as files in FILMLAB_HOME/entry/<name>.json."""
import hashlib, json, math, re, subprocess
from pathlib import Path

from . import masks, spots
from .schema import ANGLE, ITEMS, MASKS, SCANNERS, SCHEMA
from .store import FILMS, HOME, PAPERS, asset

RULES = dict(
    strict=dict(label='严格：只全局调整', spots=False, masks=False, film=False, crop_keep=.5, long_edge=4000, quality=.95, name='{name}'),
    loose=dict(label='宽松：允许局部调整和去脏点', spots=True, masks=True, film=True, crop_keep=.25, long_edge=4000, quality=.95, name='{name}'))
DIR = HOME / 'entry'
GROUP = {i['path']: g for g, items in SCHEMA for i in items}
PREFIX = {'混色 HSL': 'HSL ', '黑白混合': '黑白混合 ', '颜色分级': '分级 ', '胶片': '胶片 · ', '印相': '印相 · ', '扫描与锐化': '扫描 · ', '成片微调': '成片 · '}


def rule_of(r):
    """a rule set from its name or from a dict a client sends; unknown keys dropped, numbers clamped"""
    if isinstance(r, str):
        f = DIR / (re.sub(r'[/\\:\x00-\x1f]', '-', r) + '.json')
        if r in RULES: r = dict(RULES[r], id=r)
        elif f.is_file(): r = dict(json.loads(f.read_text()), id=r)
        else: raise ValueError(f'没有这套投稿规则：{r}。现有：{"、".join(x["id"] for x in rules())}')
    try: str(r.get('name') or '{name}').format(name='a', style='b', date='c', seq='d')
    except (KeyError, IndexError, ValueError): raise ValueError(f'文件名模板里只能用 {{name}} {{style}} {{date}} {{seq}}：{r.get("name")}')
    return dict(id=str(r.get('id') or r.get('label') or '自定')[:40], label=str(r.get('label') or r.get('id') or '自定')[:40], spots=bool(r.get('spots')), masks=bool(r.get('masks')), film=bool(r.get('film')),
                crop_keep=round(min(max(float(r.get('crop_keep', 0)), 0), 1), 3), long_edge=max(int(r.get('long_edge') or 0), 0), quality=min(max(float(r.get('quality') or .95), .3), 1), name=str(r.get('name') or '{name}'))


def rules(): return [rule_of(k) for k in RULES] + [rule_of(f.stem) for f in sorted(DIR.glob('*.json')) if f.stem not in RULES]


def save(r, delete=False):
    """keep the photographer's own rule set as a file (the same name replaces), or delete it; the built-in two stay as they are"""
    r = rule_of(r) if not delete else dict(id=str(r)); name = re.sub(r'[/\\:\x00-\x1f]', '-', r['id']).strip(' .')
    if not name or name in RULES: raise ValueError('内置的两套规则不能改，换个名字存')
    f = DIR / (name + '.json')
    if delete: f.unlink(missing_ok=True)
    else: DIR.mkdir(parents=True, exist_ok=True); f.write_text(json.dumps({k: v for k, v in r.items() if k != 'id'}, ensure_ascii=False, indent=1))


# ---- the edit in words ------------------------------------------------------------------------------

def num(v, signed=True):
    s = f'{v:+g}' if signed else f'{v:g}'
    return s.replace('-', '−')


def value(i, v):
    if i.get('kind') == 'curve': return f'{len(v)} 个点 ' + ' '.join(f'({x:g},{y:g})' for x, y in v)
    if i.get('kind') == 'bool': return '开' if v else '关'
    if i.get('kind') == 'choice': return str(next((o[1] for o in i['options'] if o[0] == v), v))
    return num(v, i.get('min', 0) < 0)


def keep(a, L):
    """the share of the original frame the finished picture keeps: the crop, and what straightening cut from the edges"""
    m = json.loads(a['meta'] or '{}'); w, h = float(m.get('w') or 3), float(m.get('h') or 2); t = math.radians(abs((L.get('p') or {}).get(ANGLE) or 0))
    c = L.get('crop') or [0, 0, 1, 1]; z = math.cos(t) + math.sin(t) * max(w / h, h / w)
    return c[2] * c[3] / (z * z)


def applied(a, L):
    """the masks of the look that change the picture: not one switched off, not a subject that was not found, not a sky that is not used"""
    from .looks import trim_of
    out = []
    for m in L.get('masks') or []:
        if m.get('on') is False: continue
        if m['kind'] in masks.FOUND:
            try:
                if not masks.applies(m, masks.of_mask(a['path'], m, trim_of(a['path'], json.loads(a['meta'] or '{}')))): continue
            except (ValueError, RuntimeError, OSError): pass             # cannot tell: it counts
        out.append(m)
    return out


def words(a, L):
    """every adjustment of look L on photo a, one line each, in the order of the schema. Raises on anything it cannot name."""
    if not L: return []
    known = {'v', 'film', 'sim', 'scan', 'print', 'scanner', 'ev', 'mm', 'p', 'masks', 'crop', 'spots'}; out = []
    if set(L) - known: raise ValueError(f'记录里写不出这些内容：{sorted(set(L) - known)}（lab/entry.py words）')
    if L.get('film'):
        f = next((f['name'] for f in FILMS if f['id'] == L['film']), L['film'])
        out.append('胶片模拟 ' + f + ('' if L.get('sim') else ' · 扫描 ' + SCANNERS.get(L.get('scanner'), str(L.get('scanner'))) if L.get('scan') else ' → 相纸 ' + next((p['name'] for p in PAPERS if p['id'] == L.get('print')), str(L.get('print')))))
        if L.get('ev'): out.append('胶片曝光 ' + num(L['ev']))
        if L.get('mm', 35) != 35: out.append('片幅 ' + value(ITEMS['mm'], L['mm']))
    lost = [k for k in L.get('p') or {} if k not in ITEMS]
    if lost: raise ValueError(f'记录里写不出这些参数：{lost}（lab/schema.py 里没有）')
    for k in (k for k in ITEMS if k in (L.get('p') or {})):
        i = ITEMS[k]; out.append(PREFIX.get(GROUP[k], '') + re.sub(r'（.*?）', '', i['label']).strip() + ' ' + value(i, L['p'][k]))
    adj = {i['key']: i for i in MASKS['adjust']}; kinds = {k['kind']: k['label'] for k in MASKS['kinds']}; live = applied(a, L)
    for n, m in enumerate(L.get('masks') or [], 1):
        if set(m.get('adjust') or {}) - set(adj): raise ValueError(f'记录里写不出蒙版的这些调整：{sorted(set(m["adjust"]) - set(adj))}')
        where = ' '.join(f'{k} {m[k]}' for k in ('pick', 'start', 'end', 'center', 'rx', 'ry', 'angle', 'lo', 'hi', 'matte') if k in m)
        out.append(f'局部蒙版 {n} {m.get("name") or kinds[m["kind"]]}' + ('（反相）' if m.get('invert') else '') + (f'（{where}）' if where else '') + (f'，羽化 {num(m["feather"], False)}' if m.get('feather') else '')
                   + '：' + ('，'.join(re.sub(r'（.*?）', '', adj[k]['label']) + ' ' + num(v) for k, v in m['adjust'].items()) or '没有调整')
                   + ('' if m in live else '（没有生效：' + ('已关闭' if m.get('on') is False else '没有识别到，或天空没有启用') + '）'))
    if L.get('crop') or (L.get('p') or {}).get(ANGLE): out.append(f'裁切保留 {keep(a, L):.0%}' + (f'（框 {", ".join(f"{v:g}" for v in L["crop"])}）' if L.get('crop') else '（只有拉直切掉的边）'))
    if L.get('spots'): out.append(spots.say(L) + '（位置 ' + ' '.join(f'{x:.3f},{y:.3f}' for x, y, r in L['spots']) + '；都是用周围的像素补上的，没有生成或添加内容）')
    return out


def check(a, L, R):
    """what in look L breaks rule set R, in plain words; [] = it may be entered"""
    if not L: return []
    out = []; n = len(L.get('spots') or []); live = applied(a, L); k = keep(a, L)
    if n and not R['spots']: out.append(f'去除了 {n} 处脏点：这套规则不许去除画面里的任何东西')
    if live and not R['masks']: out.append(f'用了 {len(live)} 个局部蒙版（{"、".join(dict.fromkeys(next(x["label"] for x in MASKS["kinds"] if x["kind"] == m["kind"]) for m in live))}）：这套规则只许全局调整')
    if L.get('film') and not R['film']: out.append('用了胶片模拟：这套规则不许风格化的效果')
    if k < R['crop_keep'] - .005: out.append(f'裁切后只剩画面的 {k:.0%}：这套规则要求至少保留 {R["crop_keep"]:.0%}')
    return out


def verdicts(ids, R):
    R = rule_of(R); out = []
    for i in ids:
        a = asset(i); out.append(dict(id=a['id'], name=a['name'], breaks=check(a, json.loads(a['edit'] or 'null'), R)))
    return dict(rules=R, photos=out)


def terms(R):
    """a rule set in words: the record carries the switches themselves, because the page can change them under a rule set's name"""
    yn = lambda b: '允许' if b else '不许'
    return f'去脏点{yn(R["spots"])}，局部蒙版{yn(R["masks"])}，胶片{yn(R["film"])}，裁切至少保留 {R["crop_keep"]:.0%}，长边 {R["long_edge"] or "原尺寸"}，JPEG 质量 {R["quality"]:g}'


# ---- the record and the export ------------------------------------------------------------------------

def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()


def capture(a):
    """the capture data of the original in one line"""
    m = json.loads(a['meta'] or '{}') if isinstance(a['meta'], str) else a['meta']; s = m.get('shutter')
    return ' · '.join(str(x) for x in (m.get('date'), m.get('camera'), m.get('lens'), m.get('mm') and f"{m['mm']:g}mm", m.get('f') and f"f/{m['f']:g}",
                                       s and (f'1/{round(1 / s)}s' if s < 1 else f'{s:g}s'), m.get('iso') and f"ISO {m['iso']}") if x)


def decode(a, L):
    """what the decoder does by itself to a RAW and the edit does not set: noise reduction by ISO (looks.auto); it is not an adjustment, so it stands apart"""
    from .looks import auto
    raw = {k: v for k, v in (auto(a).get('raw') or {}).items() if 'raw.' + k not in ((L or {}).get('p') or {}) and v}
    return ['解码时的默认处理（不是调整）：' + '，'.join(f'{dict(colorNoiseReduction="彩色降噪", luminanceNoiseReduction="亮度降噪").get(k, k)} {v:g}' for k, v in raw.items())] if raw else []


def record(a, L, R, f, breaks):
    """the plain record of one entered photo, as text"""
    src = Path(a['orig']); size = subprocess.run(['sips', '-g', 'pixelWidth', '-g', 'pixelHeight', '-g', 'space', '-g', 'profile', str(f)], capture_output=True, text=True).stdout
    g = lambda k: (re.search(k + r': (.+)', size) or [0, '?'])[1].strip(); W = words(a, L)
    return '\n'.join([
        '投稿记录（filmlab 生成）', '',
        f'规则：{R["label"]}（{terms(R)}）', '结论：' + ('符合' if not breaks else '不符合，仍然导出：' + '；'.join(breaks)), '',
        f'导出文件：{Path(f).name}', f'尺寸：{g("pixelWidth")} × {g("pixelHeight")}，JPEG 质量 {R["quality"]:g}，{g("profile")}，EXIF 保留，没有边框', '',
        f'原始文件：{src.name}', f'SHA-256：{sha256(src) if src.is_file() else "原始文件不在了"}', f'拍摄：{capture(a) or "没有拍摄数据"}',
        '显影来源：' + ('DxO PureRAW 降噪后的 DNG（由原始 RAW 生成，只做降噪和镜头校正）' if a['path'] != a['orig'] else '原始文件'), '',
        f'调整（共 {len(W)} 项）：' if W else '调整：没有（默认显影）', *('  ' + w for w in W), *decode(a, L), '',
        '没有做的：合成、换天、生成式填充、添加任何元素（filmlab 没有这些功能）。' + ('去除：没有。' if not (L or {}).get('spots') else spots.say(L) + '。'), ''])


def run(ids, R, V, out, force=False):
    """export for a competition: JOB['export'], with refused = [{name, breaks}] for the photos left out and records = the text files written.
    V = {id: check()}: made by the caller before the job starts, so a photo that is gone is refused there and the job is this run's from its first moment"""
    from .export import export, look
    go = [i for i in ids if force or not V[i]]
    def after(job):
        job['refused'] = [dict(name=asset(i)['name'], breaks=V[i]) for i in ids if i not in go]; job['records'] = []; job['entry'] = R['label']
        for i, f in job['of'].items():
            a = asset(i); t = Path(f).with_suffix('.txt')
            try: t.write_text(record(a, look(a), R, f, V[i])); job['records'].append(str(t))
            except Exception as e: job['failed'].append(f'{a["name"]} 的记录：{e}')
    export(go, dict(format='jpg', quality=R['quality'], long_edge=R['long_edge'], p3=False, border=0, sharpen='', name=R['name'], out=out), after)
