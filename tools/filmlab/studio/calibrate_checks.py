"""Replay filmlab's check rules (lab/check.py) on the owner's 24 accepted finals of fast-24c against their neutral frames,
with his crops and subject boxes. Reads only. A rule that flags accepted work is wrong for this owner: loosen it.
usage: python3 tools/filmlab/studio/calibrate_checks.py [--raw]      --raw prints every photo's numbers"""
import json, sys
from collections import Counter
from pathlib import Path
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path.home() / '.claude/skills/fineart-retouch'))
from lab.check import measure, judge, worst
from measure import fit
J = Path('/Volumes/Media/fineart-jobs/fast-24c'); box = json.loads((J / 'boxes.json').read_text()); old = json.loads((J / 'check.json').read_text())
flags = Counter(); tot = Counter(); n = 0; rows = []
for p in json.loads((J / 'manifest.json').read_text()):
    v = next(v for v in p['versions'] if v['verdict'] == '留'); name = f"{p['id']}__{v['version']}"
    O = Image.open(p['baseline']).convert('RGB'); R = Image.open(J / 'finals' / (name + '.jpg')).convert('RGB'); w, h = O.size
    c = fit(v['crop'], w, h, R=R.width / R.height) if v.get('crop') else (0, 0, 1, 1)
    O = O.crop((int(c[0] * w), int(c[1] * h), int(c[2] * w), int(c[3] * h)))
    b = (box.get(p['id']) or {}).get('box') if p['group'] != 'landscape' else None
    if b: b = [(b[i] - c[i % 2]) / (c[2 + i % 2] - c[i % 2]) for i in range(4)]
    m = measure(O, R, b); K = judge(m); n += 1; om = old[name]['measure']
    for r in K:
        tot[r['id']] += r['level'] != 'na'
        if r['level'] in ('warn', 'bad'): flags[r['id'], r['level']] += 1
    rows.append((name, p['group'], worst(K), m, om))
    if '--raw' in sys.argv:
        print(f"{name[9:]:<16}{p['group'][:4]:<5}{worst(K):<5} " + ' '.join(f"{k}={m[k]:.2f}" for k in ('black0', 'black', 'white0', 'white', 'stops', 'light', 'cast', 'dense', 'noise0', 'noise', 'sharp', 'sub_L', 'sub_up', 'sep') if k in m)
              + f"   | fineart check.json: light={om['light']} cast={om['cast']} sep={om.get('sep')}")
        for r in K:
            if r['level'] in ('warn', 'bad'): print('     ', r['level'], r['name'], r['text'])
print(f'\n{n} accepted finals')
for id in ('black', 'white', 'tone', 'light', 'cast', 'dense', 'noise', 'sharp', 'subject', 'cutout'):
    print(f"{id:<8} checked {tot[id]:>2}  warn {flags[id, 'warn']:>2}  bad {flags[id, 'bad']:>2}")
print('worst per photo:', dict(Counter(r[2] for r in rows)))
