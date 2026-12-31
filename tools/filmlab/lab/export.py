"""Export: full-size renders into a folder, as a background job (JOB['export'])."""
import json
from pathlib import Path

from .looks import command, develop, run
from .store import BIN, CACHE, JOB, asset, bump


def export_name(a, L, fmt, out, twins):
    src = Path(a['path'])
    stem = src.stem + (src.suffix.replace('.', '-').lower() if twins[src.stem] > 1 else '')
    slug = 'original' if not L else 'develop' if not L['film'] else (L['film'] + '-' + (L['scanner'] if L['scan'] else L['print'])).replace('_', '-')
    f = out / f'{stem}__{slug}.{fmt}'; n = 2
    while f.exists(): f = out / f'{stem}__{slug}-{n}.{fmt}'; n += 1            # never overwrite an earlier export
    return f


def export(ids, o):
    out = Path(o['out']).expanduser(); out.mkdir(parents=True, exist_ok=True)
    job = JOB['export'] = dict(total=len(ids), done=0, failed=[], out=str(out), running=True, files=[])
    rows = [asset(i) for i in ids]; twins = {}
    for a in rows: twins[Path(a['path']).stem] = twins.get(Path(a['path']).stem, 0) + 1
    for a in rows:
        try:
            L = json.loads(a['edit'] or 'null'); f = export_name(a, L, o['format'], out, twins)
            extra = ['--quality', str(o['quality'])] + (['--out-long-edge', str(int(o['long_edge']))] if o.get('long_edge') else []) + (['--p3'] if o.get('p3') else []) + (['--border', str(o['border'])] if o.get('border') else [])
            if L and L.get('v') == 2:           # LightCraft develops the whole frame into a 16-bit TIFF; solbe-film cuts the crop out of it and encodes
                tmp = CACHE / 'export' / f'{a["id"]}.tiff'; tmp.parent.mkdir(parents=True, exist_ok=True)
                try:
                    develop(a, L, tmp, p3=bool(o.get('p3')), bitDepth=16, colorSpace='displayP3' if o.get('p3') else 'srgb')
                    run([str(BIN), str(tmp), '-o', str(f), '--finish', '--meta', a['path'], *extra] + (['--crop', ','.join(map(str, L['crop']))] if L.get('crop') else []))
                finally: tmp.unlink(missing_ok=True)
            else: run(command(a['path'], f, L, extra=extra))
            job['files'].append(str(f))
        except Exception as e: job['failed'].append(f'{a["name"]}: {e}')
        job['done'] += 1; bump()
    job['running'] = False; bump()
