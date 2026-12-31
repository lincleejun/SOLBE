"""Replay filmlab's check rules (lab/check.py) on the owner's fast-24c job: the 24 versions he accepted and the 23 that were
dropped, each against its neutral frame (the job's own default develop, which is what filmlab's reference now is too),
with the job's crops and subject boxes. Reads only. It replays the rules on the job's files: it does not render with filmlab.
A rule that flags accepted work is wrong for this owner: loosen it. The dropped ones show how little the rules see.
usage: python3 tools/filmlab/studio/calibrate_checks.py [--raw]      --raw prints every version's numbers"""
import json, sys
from collections import Counter
from pathlib import Path
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.check import measure, judge, worst


def fit(box, w, h, inset=.012, R=None):
    """the job's crop convention (the 3:2 / 2:3 fit of fineart-retouch's measure.py, copied: nothing is imported from the skill)"""
    l, t, r, b = box; R = R or (1.5 if (r - l) * w >= (b - t) * h else 2 / 3)
    cx, cy, cw, ch = (l + r) / 2 * w, (t + b) / 2 * h, (r - l) * w, (b - t) * h
    if cw / ch > R: ch = cw / R
    else: cw = ch * R
    k = min(1, w * (1 - 2 * inset) / cw, h * (1 - 2 * inset) / ch); cw *= k; ch *= k
    x = min(max(cx - cw / 2, inset * w), w - inset * w - cw); y = min(max(cy - ch / 2, inset * h), h - inset * h - ch)
    return x / w, y / h, (x + cw) / w, (y + ch) / h


J = Path('/Volumes/Media/fineart-jobs/fast-24c'); box = json.loads((J / 'boxes.json').read_text()); old = json.loads((J / 'check.json').read_text())
kept = {f"{p['id']}__{v['version']}": v['verdict'] == '留' for p in json.loads((J / 'manifest.json').read_text()) for v in p['versions']}
RULES = ('black', 'white', 'tone', 'light', 'cast', 'dense', 'noise', 'sharp', 'subject', 'cutout'); flags, tot, worsts, theirs = Counter(), Counter(), Counter(), Counter()
for v in json.loads((J / 'versions.json').read_text()):
    name, k = v['name'], kept[v['name']]; O = Image.open(v['baseline']).convert('RGB'); R = Image.open(v['render']).convert('RGB'); w, h = O.size
    c = fit(v['crop'], w, h, R=R.width / R.height) if v.get('crop') else (0, 0, 1, 1)          # the job's crop convention; its small straightening turn is not redone here
    O = O.crop((int(c[0] * w), int(c[1] * h), int(c[2] * w), int(c[3] * h)))
    b = (box.get(v['photo']) or {}).get('box') if v['group'] != 'landscape' else None
    if b: b = [(b[i] - c[i % 2]) / (c[2 + i % 2] - c[i % 2]) for i in range(4)]
    m = measure(O, R, b); K = judge(m); worsts[k, worst(K)] += 1; theirs[k, old[name]['result']] += 1
    for r in K:
        tot[k, r['id']] += r['level'] != 'na'
        if r['level'] in ('warn', 'bad'): flags[k, r['id'], r['level']] += 1
    if '--raw' in sys.argv:
        print(f"{'kept' if k else 'drop'} {name[9:]:<14}{v['group'][:4]:<5}{worst(K):<5} " + ' '.join(f"{x}={m[x]:.2f}" for x in ('black0', 'black', 'lost', 'white0', 'white', 'stops', 'light', 'cast', 'dense', 'noise0', 'noise', 'sharp', 'sub_L', 'sub_up', 'sep') if x in m)
              + f"   | fineart: {old[name]['result']} light={old[name]['measure']['light']} cast={old[name]['measure']['cast']} sep={old[name]['measure'].get('sep')}")
        for r in K:
            if r['level'] in ('warn', 'bad'): print('       ', r['level'], r['name'], r['text'])
for k, what in ((True, 'accepted'), (False, 'dropped')):
    print(f"\n{sum(n for (kk, _), n in worsts.items() if kk == k)} {what} versions: worst verdict {dict((lv, n) for (kk, lv), n in worsts.items() if kk == k)}; fineart's own check said {dict((lv, n) for (kk, lv), n in theirs.items() if kk == k)}")
    for id in RULES: print(f"  {id:<8} checked {tot[k, id]:>2}  warn {flags[k, id, 'warn']:>2}  bad {flags[k, id, 'bad']:>2}")
