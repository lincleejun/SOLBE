"""The AI jobs: a headless `claude -p` recommends stocks or turns one sentence into operations (JOB['ai'])."""
import json, re, subprocess, threading
from pathlib import Path

from .export import export
from .library import state
from .looks import look_of, parallel, preview, set_edit
from .schema import ITEMS, LOOK_KEYS, MASKS, SCANNERS
from .store import FILMS, JOB, PAPERS, asset, bump, chat, db, export_settings, rate, row


def claude(prompt, timeout=420):
    r = subprocess.run(['claude', '-p', prompt, '--allowedTools', 'Read', '--model', 'sonnet'], capture_output=True, text=True, timeout=timeout)
    m = re.search(r'\{.*\}', r.stdout, re.S)
    if not m: raise RuntimeError('AI 没有返回可用的结果：' + (r.stdout or r.stderr)[-300:])
    return json.loads(m.group(0))


def taste():
    f = Path.home() / '.claude/skills/fineart-retouch/preference.md'
    return f'用户的偏好写在 {f}，先读它的第一、二节（颜色、明暗）再判断。' if f.exists() else ''


def knobs():
    """the parameters an AI plan may set, one line each, from the schema; the finishing controls from before LightCraft are left out"""
    def how(i):
        if 'min' in i: return f'，{i["min"]} 到 {i["max"]}'
        if i.get('kind') == 'bool': return '，true/false'
        if i.get('kind') == 'curve': return '，点的列表 [[x,y],…]，x、y 都在 0 到 1，[] 是直线'
        return '，可选 ' + '/'.join(str(o[0]) for o in i['options'])
    return [f'- {i["path"]}: {i["label"]}{how(i)}' + ('（有胶片才起作用）' if i.get('when') in ('film', 'print', 'scan') else '')
            for i in ITEMS.values() if i['path'] not in LOOK_KEYS and i.get('when') != 'v1']


def mask_knobs():
    """how an AI plan writes local adjustments, from the same table as the page's mask sliders"""
    where = dict(subject='主体（鸟、动物、物体，自动识别）', person='人物（自动识别）', background='背景（主体以外的全部）', sky='天空（自动识别；没把握时软件不会启用，并会告诉用户）',
                 linear='线性渐变，要写 "start":[x,y]（这里是全量）和 "end":[x,y]（到这里减为 0），坐标是整幅画面的 0 到 1，左上角是 [0,0]',
                 radial='径向，要写 "center":[x,y]、"rx"、"ry"（半径，占画面长边的比例）；加 "invert":true 就作用在椭圆外面', luminance='亮度范围，要写 "lo"、"hi"（0 到 1）')
    return (['look 里的 "masks" 是局部调整的列表，每项是 {"kind": "<类型>", "adjust": {"<项>": 值}}。类型：'] + [f'- {k}: {v}' for k, v in where.items()]
            + ['adjust 里可用的项：' + '；'.join(f'{i["key"]} {i["label"]} {i["min"]} 到 {i["max"]}' for i in MASKS['adjust']),
               'masks 给的是整个列表：要加一个或改一个，就把表里这张照片现有的 masks 原样带上再改；不提局部调整时不要写 masks 这个键。'
               f'{MASKS["exposure_note"]}主体和背景的曝光差超过 {MASKS["cutout_stops"]} 档容易像贴上去的，没有特别的理由不要超过。'])


def plan_masks(new, cur):
    """the mask list an AI plan sends, as one photo may take it: a pick point and a sky's confirmation belong to the photo they were
    made on, so they stay only where this photo's own masks (cur) already have them. A plan for several photos, or one that copies
    what it read in another row, cannot confirm a sky nobody looked at."""
    cur = cur or []; picks = [(m['kind'], m['pick']) for m in cur if m.get('pick')]; sure = any(m['kind'] == 'sky' and m.get('confirmed') for m in cur)
    return [{k: v for k, v in m.items() if not (k == 'pick' and (m.get('kind'), [round(float(x), 4) for x in v]) not in picks or k == 'confirmed' and not sure)} for m in new if isinstance(m, dict)]


def recommend(a):
    """which stocks suit this photo: a headless Claude reads the small previews"""
    looks = [look_of(dict(film=f['id'])) for f in FILMS if 'push' not in f['id']]
    parallel(lambda L: preview(a, L, 'sm'), looks + [None])
    files = '\n'.join(f'- {L["film"]}: {preview(a, L, "sm")}' for L in looks)
    r = claude(f'''这是同一张照片过不同胶片的小样。先 Read 对照图 {preview(a, None, "sm")}（没过胶片；RAW 的话是不带相机调色的平解码，本来就偏平偏灰，不要拿它当“好看”的标准），再 Read 下面每一张：
{files}
{taste()}
选出最适合这张照片的 3 个，按好到差排。判断标准：颜色还像真的（天空、水、皮肤、羽毛不变成假色），主体清楚，有味道而不是更闷。
只输出一行 JSON，不要别的字：{{"picks":[{{"film":"<上面的 id>","why":"<不超过 30 字，说这张图上看到了什么>"}}],"avoid":"<最不合适的一个 id>：<原因，不超过 20 字>"}}''')
    r['picks'] = [p for p in r.get('picks', []) if any(f['id'] == p.get('film') for f in FILMS)][:3]
    db().execute('UPDATE asset SET ai=? WHERE id=?', (json.dumps(r, ensure_ascii=False), a['id'])); db().commit()
    return r


def auto(ids):
    """recommend for each photo and apply the first pick; three at a time"""
    job = JOB['ai'] = dict(kind='auto', total=len(ids), done=0, failed=[], running=True, say='')
    sem = threading.Semaphore(3)
    def one(i):
        with sem:
            try:
                r = recommend(asset(i))
                if r['picks']: set_edit([i], patch=dict(film=r['picks'][0]['film']))
            except Exception as e: job['failed'].append(f'{i}: {e}')
            job['done'] += 1; bump()
    parallel(one, ids)
    job['say'] = f'给 {len(ids) - len(job["failed"])} 张照片各选了一种胶片' + (f'，{len(job["failed"])} 张没成：{job["failed"][0]}' if job['failed'] else '')
    chat(asset(ids[0])['project_id'], 'ai', job['say'])
    job['running'] = False; bump()


def instruct(text, ids, project):
    """turn one sentence into a list of operations, check them, run them"""
    job = JOB['ai'] = dict(kind='command', total=1, done=0, failed=[], running=True, say='', select=None)
    earlier = chat(project)[-8:]; chat(project, 'user', text); bump()
    try:
        rows = [row(asset(i)) for i in ids] if ids else state(project)['assets']
        look_at = {a['id'] for a in rows[:48]}
        shots = {}
        def shoot(a): shots[a['id']] = str(preview(asset(a['id']), a['edit'], 'sm'))
        parallel(shoot, [a for a in rows if a['id'] in look_at])
        table = '\n'.join(json.dumps(dict(id=a['id'], name=a['name'], date=a['meta'].get('date'), camera=a['meta'].get('camera'), mm=a['meta'].get('mm'),
                          iso=a['meta'].get('iso'), rating=a['rating'], flag=a['flag'], film=(a['edit'] or {}).get('film'), p=(a['edit'] or {}).get('p') or None,
                          masks=(a['edit'] or {}).get('masks') or None,
                          preview=shots.get(a['id'])), ensure_ascii=False) for a in rows[:400])
        told = '\n'.join(('用户：' if m['role'] == 'user' else '你：') + m['text'] for m in earlier)
        r = claude(f'''你在操作一个修图软件，和用户是连续对话。照片先显影再调整，胶片是可选的一步风格（film 为 null 就是不过胶片，用户没提胶片就不要加）。{"之前几轮：" + chr(10) + told + chr(10) if told else ""}用户现在说：「{text}」
像“再暖一点”“还是太暗”“撤回刚才的”这类话是接着上一步说的，照着表里现在的 film 和 p 往下改，不要从头来。范围只有一张时，先 Read 它的 preview 看清楚再动手。
范围是{"用户选中的照片" if ids else "当前项目的全部照片"}，每行一张（preview 是它现在的小图，需要看内容时才 Read）：
{table}

可用胶片：{", ".join(f["id"] + ("(反转片)" if f["positive"] else "") for f in FILMS)}
相纸：{", ".join(p["id"] for p in PAPERS)}；扫描仪：{", ".join(SCANNERS)}
look 的写法：{{"film": "..." 或 null, "ev": 0.3（胶片的曝光，有胶片才有）, "mm": 35, "scan": false, "print": "...", "scanner": "...", "p": {{"<参数路径>": 值}}, "masks": [..]（局部调整，写法在下面）}}，只写要改的键，其余保持原样。
p 里可用的参数路径：
{chr(10).join(knobs())}
{chr(10).join(mask_knobs())}
{taste()}
把这句话变成操作，只输出一行 JSON，不要别的字：
{{"say": "<一两句话告诉用户你做了什么、为什么>", "ops": [
  {{"op": "edit", "ids": [..], "look": {{..}}}},          给这些照片改效果；还没有效果的照片不写 film 就是不过胶片
  {{"op": "clear", "ids": [..]}},                          去掉效果
  {{"op": "rate", "ids": [..], "rating": 0-5, "flag": 1|0|-1}},   评星、留用(1)、淘汰(-1)，两个键可以只写一个
  {{"op": "select", "ids": [..]}},                        在界面上选中这些照片
  {{"op": "export", "ids": [..]}}                         按当前导出设置导出
]}}
只用上面出现过的 id。用户没要求的不要做。看不出来或做不到，就让 ops 为空并在 say 里说明。''')
        known = {a['id'] for a in rows}; done = []
        for op in r.get('ops', []):
            ids_ = [int(i) for i in op.get('ids', []) if int(i) in known]
            if not ids_: continue
            if op['op'] == 'edit':
                old = [i for i in ids_ if (e := json.loads(asset(i)['edit'] or 'null')) and e.get('v') != 2]        # the AI only knows the version 2 tools
                look = {**(op.get('look') or {}), 'v': 2}
                if isinstance(look.get('masks'), list):
                    for i in ids_: set_edit([i], patch={**look, 'masks': plan_masks(look['masks'], (json.loads(asset(i)['edit'] or 'null') or {}).get('masks'))})
                else: set_edit(ids_, patch=look)
                done.append(f'改效果 {len(ids_)} 张')
                if old: done.append(f'其中 {len(old)} 张是旧版效果，已换到新引擎，原来“成片微调”里的数值没有带过来')
            elif op['op'] == 'clear': set_edit(ids_, None); done.append(f'去掉效果 {len(ids_)} 张')
            elif op['op'] == 'rate': rate(ids_, op.get('rating'), op.get('flag')); done.append(f'评级 {len(ids_)} 张')
            elif op['op'] == 'select': job['select'] = ids_; done.append(f'选中 {len(ids_)} 张')
            elif op['op'] == 'export':
                threading.Thread(target=export, args=(ids_, export_settings()), daemon=True).start(); done.append(f'导出 {len(ids_)} 张')
        job['say'] = (r.get('say') or '') + ('（' + '，'.join(done) + '）' if done else '（没有改动）')
    except Exception as e: job['failed'].append(str(e)); job['say'] = f'没做成：{e}'
    chat(project, 'ai', job['say'])
    job['done'] = 1; job['running'] = False; bump()
