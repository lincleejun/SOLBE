"""Export: full-size renders into a folder, as a background job (JOB['export'])."""
import json
from pathlib import Path

from .looks import auto, command, run
from .store import JOB, asset, bump


def export_name(a, L, fmt, out, twins):
    src = Path(a['path'])
    stem = src.stem + (src.suffix.replace('.', '-').lower() if twins[src.stem] > 1 else '')
    slug = (L['film'] + '-' + (L['scanner'] if L['scan'] else L['print'])).replace('_', '-') if L else 'original'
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
            run(command(a['path'], f, L, extra=extra, auto=auto(a))); job['files'].append(str(f))
        except Exception as e: job['failed'].append(f'{a["name"]}: {e}')
        job['done'] += 1; bump()
    job['running'] = False; bump()
