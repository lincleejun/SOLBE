"""Export: full-size renders into a folder, as a background job (JOB['export'])."""
import json, math, re, subprocess, threading, time
from pathlib import Path

from . import engine
from .looks import auto, command, develop, run
from .schema import ANGLE
from .store import BIN, CACHE, JOB, RAW, asset, bump, db


NAME = '{name}__{style}'                     # the default file name: the original's name and the film and paper (or "develop")


def export_name(a, L, fmt, out, twins, template=NAME, seq=1, tag=''):
    """the file an export goes to. template: {name} the original's name (with its extension when a.ARW sits beside a.JPG), {style} the
    film and paper or scanner ("develop" without a film, "original" for a file sent out as it is), {date} the day it was shot as
    YYYYMMDD, {seq} its place in this export as 001. An existing file is never overwritten: -2, -3 ... is added."""
    src = Path(a['orig'])                           # the photo's own name, whichever file it is rendered from
    stem = src.stem + (src.suffix.replace('.', '-').lower() if len(twins[src.stem.lower()]) > 1 else '')
    slug = 'original' if not L else 'develop' if not L['film'] else (L['film'] if L.get('sim') else L['film'] + '-' + (L['scanner'] if L['scan'] else L['print'])).replace('_', '-')
    date = re.sub(r'\D', '', str(json.loads(a['meta'] or '{}').get('date') or ''))[:8] or (time.strftime('%Y%m%d', time.localtime(src.stat().st_mtime)) if src.exists() else '')
    try: base = (template or NAME).format(name=stem, style=slug, date=date, seq=f'{seq:03d}')
    except (KeyError, IndexError, ValueError): raise ValueError(f'文件名模板里只能用 {{name}} {{style}} {{date}} {{seq}}：{template}')
    base = re.sub(r'[/\\:\x00-\x1f]', '-', base + tag).strip(' .') or stem
    f = out / f'{base}.{fmt}'; n = 2
    while f.exists(): f = out / f'{base}-{n}.{fmt}'; n += 1            # never overwrite an earlier export
    return f


def full_edge(a, L, o):
    """the long edge LightCraft should render the whole frame at so that the crop comes out o['long_edge'] long (0 = full size, also when
    that would enlarge): output sharpening has to happen at the final size, and solbe-film --finish only trims the last pixel after it"""
    m = json.loads(a['meta'] or '{}'); t = 2 * (auto(a).get('trim') or 0); w, h = float(m.get('w') or 0) - t, float(m.get('h') or 0) - t
    if not o.get('long_edge') or w <= 0 or h <= 0: return 0
    r = math.radians(abs(L['p'].get(ANGLE) or 0)); k = math.cos(r) + math.sin(r) * max(w / h, h / w); w, h = w / k, h / k          # the straightened frame
    c = L.get('crop') or [0, 0, 1, 1]; s = o['long_edge'] / max(c[2] * w, c[3] * h)
    return round(max(w, h) * s) + 1 if s < 1 else 0          # ponytail: the crop is then cut from a smaller frame, so the short side can round one pixel away from the unsharpened export's


def look(a):
    """what a photo goes out as: its edit; an unedited RAW as the page shows it, the default develop; None = the file as it is"""
    L = json.loads(a['edit'] or 'null')
    return dict(v=2, film=None, p={}) if not L and Path(a['path']).suffix.lower() in RAW and engine.available() else L


def one(a, L, f, o):
    """photo a with look L into file f; o: format's quality, long_edge, p3, border, sharpen. fit (lab/page.py): LightCraft renders no larger than needed"""
    extra = ['--quality', str(o['quality'])] + (['--out-long-edge', str(int(o['long_edge']))] if o.get('long_edge') else []) + (['--p3'] if o.get('p3') else []) + (['--border', str(o['border'])] if o.get('border') else [])
    if L and L.get('v') == 2:           # LightCraft develops the whole frame into a 16-bit TIFF; solbe-film cuts the crop out of it and encodes
        tmp = CACHE / 'export' / f'{a["id"]}-{threading.get_ident()}.tiff'; tmp.parent.mkdir(parents=True, exist_ok=True)
        try:
            sharp = dict(sharpen='screen', sharpenAmount=o['sharpen'], longEdge=full_edge(a, L, o)) if o.get('sharpen') else dict(longEdge=full_edge(a, L, o)) if o.get('fit') else {}        # LightCraft sharpens for the screen at the size that goes out
            develop(a, L, tmp, p3=bool(o.get('p3')), bitDepth=16, colorSpace='displayP3' if o.get('p3') else 'srgb', **sharp)
            run([str(BIN), str(tmp), '-o', str(f), '--finish', '--meta', a['orig'], *extra] + (['--crop', ','.join(map(str, L['crop']))] if L.get('crop') else []))
        finally: tmp.unlink(missing_ok=True)
    else: run(command(a['path'], f, L, extra=extra, auto=auto(a)))


def export(ids, o, after=None):
    """after(job): called when the files are written and before the job says it is done (lab/entry.py writes its records there)"""
    out = Path(o['out']).expanduser(); out.mkdir(parents=True, exist_ok=True)
    ids = list(dict.fromkeys(ids))                                     # a photo named twice is exported once
    job = JOB['export'] = dict(total=len(ids), done=0, failed=[], out=str(out), running=True, files=[], of={})          # of: photo id -> its file
    rows, twins = [], {}
    for i in ids:                       # a photo removed from the project since the page was drawn: it fails alone, the job must still end
        try: rows.append(asset(i))
        except ValueError as e: job['failed'].append(str(e)); job['done'] += 1
    # a.ARW beside a.JPG: both carry their extension, whether or not the other one is in this export, so a name always says which file it came from
    for p in {a['project_id'] for a in rows}:
        for r in db().execute('SELECT path FROM asset WHERE project_id=?', (p,)): twins.setdefault(Path(r['path']).stem.lower(), set()).add(Path(r['path']).suffix.lower())
    # o['crops']: a photo with named crops (lab/reframe.py) goes out once per crop, the shape in the file name; the edit itself is never touched
    todo = [(a, n, c) for a in rows for n, c in (json.loads(a['crops'] or '{}').items() if o.get('crops') and a['crops'] else [(None, None)])]; job['total'] += len(todo) - len(rows)
    for seq, (a, shape, box) in enumerate(todo, 1):
        try:
            if not Path(a['path']).is_file(): raise ValueError(f'找不到文件（移走了，或者硬盘没接上）：{a["path"]}')
            L = look(a)
            if shape: L = {**{k: v for k, v in (L or dict(v=2, film=None, p={})).items() if k != 'crop'}, **({} if box == [0, 0, 1, 1] else {'crop': box})}          # the edit with that crop, for this file only
            f = export_name(a, L, o['format'], out, twins, o.get('name'), seq, '__' + shape.replace(':', 'x') if shape else ''); one(a, L, f, o)
            job['files'].append(str(f)); job['of'].setdefault(a['id'], str(f))          # of: a photo's first file
        except Exception as e: job['failed'].append(f'{a["name"]}: {e}')
        job['done'] += 1; bump()
    try:
        if after: after(job)
    finally: job['running'] = False; bump()          # whatever after() does, the job ends


def reveal(path):
    """show an exported file in Finder; only a file of the last export"""
    if not JOB['export'] or path not in JOB['export']['files']: raise ValueError('只能显示刚导出的文件')
    subprocess.run(['open', '-R', path], check=False)
