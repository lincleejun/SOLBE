"""Export: full-size renders into a folder, as a background job (JOB['export'])."""
import json
from pathlib import Path

from . import engine
from .looks import auto, command, develop, run
from .store import BIN, CACHE, JOB, RAW, asset, bump, db


def export_name(a, L, fmt, out, twins):
    src = Path(a['path'])
    stem = src.stem + (src.suffix.replace('.', '-').lower() if len(twins[src.stem.lower()]) > 1 else '')
    slug = 'original' if not L else 'develop' if not L['film'] else (L['film'] + '-' + (L['scanner'] if L['scan'] else L['print'])).replace('_', '-')
    f = out / f'{stem}__{slug}.{fmt}'; n = 2
    while f.exists(): f = out / f'{stem}__{slug}-{n}.{fmt}'; n += 1            # never overwrite an earlier export
    return f


def export(ids, o):
    out = Path(o['out']).expanduser(); out.mkdir(parents=True, exist_ok=True)
    ids = list(dict.fromkeys(ids))                                     # a photo named twice is exported once
    job = JOB['export'] = dict(total=len(ids), done=0, failed=[], out=str(out), running=True, files=[])
    rows = [asset(i) for i in ids]; twins = {}
    # a.ARW beside a.JPG: both carry their extension, whether or not the other one is in this export, so a name always says which file it came from
    for p in {a['project_id'] for a in rows}:
        for r in db().execute('SELECT path FROM asset WHERE project_id=?', (p,)): twins.setdefault(Path(r['path']).stem.lower(), set()).add(Path(r['path']).suffix.lower())
    for a in rows:
        try:
            L = json.loads(a['edit'] or 'null')
            if not L and Path(a['path']).suffix.lower() in RAW and engine.available(): L = dict(v=2, film=None, p={})        # an unedited RAW goes out as the page shows it: the default develop
            f = export_name(a, L, o['format'], out, twins)
            extra = ['--quality', str(o['quality'])] + (['--out-long-edge', str(int(o['long_edge']))] if o.get('long_edge') else []) + (['--p3'] if o.get('p3') else []) + (['--border', str(o['border'])] if o.get('border') else [])
            if L and L.get('v') == 2:           # LightCraft develops the whole frame into a 16-bit TIFF; solbe-film cuts the crop out of it and encodes
                tmp = CACHE / 'export' / f'{a["id"]}.tiff'; tmp.parent.mkdir(parents=True, exist_ok=True)
                try:
                    develop(a, L, tmp, p3=bool(o.get('p3')), bitDepth=16, colorSpace='displayP3' if o.get('p3') else 'srgb')
                    run([str(BIN), str(tmp), '-o', str(f), '--finish', '--meta', a['path'], *extra] + (['--crop', ','.join(map(str, L['crop']))] if L.get('crop') else []))
                finally: tmp.unlink(missing_ok=True)
            else: run(command(a['path'], f, L, extra=extra, auto=auto(a)))
            job['files'].append(str(f))
        except Exception as e: job['failed'].append(f'{a["name"]}: {e}')
        job['done'] += 1; bump()
    job['running'] = False; bump()
