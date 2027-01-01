"""生成交付页: the finished set as one folder that opens from disk with no server: index.html (everything inline: no script or style
is fetched, Chrome allows neither from file://), img/ with a finished and a before picture per photo, manifest.json and manifest.csv.
Each photo: the picture with a before and after slider, its title and note when the photographer typed them, the capture data, what
was done in a line (lab/entry.py words), the checks' verdict, whether it was 一键出图 or finished by hand, and what was removed.
The before picture is the photo's default develop through the same export path, turned and cropped like the edit, so the two line up.
Nothing is uploaded; JOB['page'] follows the work."""
import csv, html, io, json, re, subprocess, time
from pathlib import Path
from urllib.parse import quote

from . import engine, entry, spots
from .check import check
from .export import look, one
from .schema import ANGLE
from .store import JOB, asset, bump, db, kv

JOB.setdefault('page', None)
EDGE, QUALITY = 2000, .88          # the pictures of the page: long edge and JPEG quality
MODE = dict(auto='一键出图', hand='手工修图', both='一键出图后手工改过', none='没有调整')
LEVEL = dict(ok='检查通过', warn='检查有提醒', bad='检查出问题', err='没查成')


def note(i, title=None, text=None):
    """set the title and the note the photographer typed for a photo (asset.note = {title, note}); None leaves one as it is"""
    n = json.loads(asset(i)['note'] or '{}')
    n = {k: str(v).strip()[:200] for k, v in (('title', n.get('title') if title is None else title), ('note', n.get('note') if text is None else text)) if v and str(v).strip()}
    db().execute('UPDATE asset SET note=? WHERE id=?', (json.dumps(n, ensure_ascii=False) if n else None, int(i))); db().commit()


def how(a):
    """auto: the edit is what 一键出图 made; both: it was changed by hand since; hand; none"""
    L = json.loads(a['edit'] or 'null'); r = (kv(f'auto:{a["project_id"]}') or {}).get(str(a['id']))
    return 'none' if not L else 'hand' if not r else 'auto' if r.get('look') == L else 'both'


def make(ids, out, title=None):
    out = Path(out).expanduser(); (out / 'img').mkdir(parents=True, exist_ok=True); ids = list(dict.fromkeys(ids))
    job = JOB['page'] = dict(total=len(ids), done=0, failed=[], out=str(out), running=True, index=None); items = []; o = dict(quality=QUALITY, long_edge=EDGE, fit=True)
    for i in ids:
        try:
            a = asset(i); L = look(a); n = json.loads(a['note'] or '{}'); src = Path(a['orig'])
            stem = src.stem + ('' if sum(Path(asset(j)['orig']).stem == src.stem for j in ids) == 1 else '-' + src.suffix[1:].lower()); url = 'img/' + quote(stem)         # a.ARW beside a.JPG
            one(a, L, out / 'img' / f'{stem}.jpg', o); before = None
            if L and (L.get('p') or L.get('film') or L.get('masks') or L.get('spots')) and engine.available():           # something to compare with
                B = dict(v=2, film=None, p={ANGLE: L['p'][ANGLE]} if (L.get('p') or {}).get(ANGLE) else {}, **({'crop': L['crop']} if L.get('crop') else {}))
                one(a, B, out / 'img' / f'{stem}-0.jpg', o); before = url + '-0.jpg'
            c = check(i) if a['edit'] else dict(level='ok', rules=[]); size = subprocess.run(['sips', '-g', 'pixelWidth', '-g', 'pixelHeight', str(out / 'img' / f'{stem}.jpg')], capture_output=True, text=True).stdout.split()
            W = entry.words(a, L)
            items.append(dict(id=a['id'], name=a['name'], title=n.get('title', ''), note=n.get('note', ''), original=a['orig'], sha256=entry.sha256(a['orig']) if Path(a['orig']).is_file() else None,
                              capture=entry.capture(a), meta=json.loads(a['meta'] or '{}'), after=url + '.jpg', before=before, w=int(size[-3]), h=int(size[-1]), how=MODE[how(a)], denoised=a['path'] != a['orig'],
                              adjustments=W, removed=len((L or {}).get('spots') or []), check=LEVEL[c['level']], check_why=[f"{r['name']}：{r['text']}" for r in c['rules'] if r['level'] in ('bad', 'warn')] or ([c['say']] if c.get('say') and c['level'] == 'err' else []),
                              rating=a['rating'], look=L))
        except Exception as e: job['failed'].append(f'{i}: {e}')
        job['done'] += 1; bump()
    title = (title or '').strip() or out.name; made = time.strftime('%Y-%m-%d %H:%M')
    (out / 'manifest.json').write_text(json.dumps(dict(title=title, made=made, by='filmlab', photos=items), ensure_ascii=False, indent=1))
    s = io.StringIO(); w = csv.writer(s); w.writerow(['文件', '标题', '备注', '原片', 'SHA-256', '拍摄', '成片', '调整前', '宽', '高', '怎么修的', '降噪', '调整', '去除', '检查', '检查说明', '星级'])
    for x in items: w.writerow([x['name'], x['title'], x['note'], x['original'], x['sha256'], x['capture'], x['after'], x['before'] or '', x['w'], x['h'], x['how'], 'DxO' if x['denoised'] else '', '；'.join(x['adjustments']), x['removed'] or '', x['check'], '；'.join(x['check_why']), x['rating']])
    (out / 'manifest.csv').write_text('\ufeff' + s.getvalue())                      # the mark Excel needs to read it as UTF-8
    (out / 'index.html').write_text(page(title, made, items)); job.update(index=str(out / 'index.html'), running=False); bump()


def page(title, made, items):
    e = html.escape; fig = []
    for x in items:
        short = '，'.join(re.sub(r' \d+ 个点 .*', '', w) for w in x['adjustments'][:6]) + (f' 等 {len(x["adjustments"])} 项' if len(x['adjustments']) > 6 else '') if x['adjustments'] else '默认显影，没有调整'
        tags = [f'<span class="t {"w" if "提醒" in x["check"] else "b" if "问题" in x["check"] or "没查" in x["check"] else ""}" title="{e("；".join(x["check_why"]))}">{e(x["check"])}</span>', f'<span class="t">{e(x["how"])}</span>']
        if x['denoised']: tags.append('<span class="t">DxO 降噪</span>')
        if x['removed']: tags.append(f'<span class="t w">去除：脏点 {x["removed"]} 处</span>')
        pic = f'<img class="a" src="{x["after"]}" width="{x["w"]}" height="{x["h"]}" loading="lazy" alt="{e(x["title"] or x["name"])}">'
        if x['before']: pic += f'<img class="b" src="{x["before"]}" loading="lazy" alt="调整前"><i></i><span class="l">调整前</span><span class="r">成片</span><input type="range" min="0" max="100" value="0" aria-label="拖动对比调整前后" oninput="this.parentNode.style.setProperty(\'--p\',this.value+\'%\')">'
        fig.append(f'<figure id="p{x["id"]}"><div class="pic" style="aspect-ratio:{x["w"]}/{x["h"]};width:min(100%,88vh*{x["w"] / x["h"]:.4f})">{pic}</div><figcaption>'
                   + (f'<h2>{e(x["title"])}</h2>' if x['title'] else '') + (f'<p class="n">{e(x["note"])}</p>' if x['note'] else '')
                   + f'<p class="c">{e(x["name"])} · {e(x["capture"])}</p><p class="d">{e(short)}</p>'
                   + (f'<p class="d w">{e("；".join(x["check_why"]))}</p>' if x['check_why'] else '') + f'<p>{"".join(tags)}</p>'
                   + (f'<details><summary>全部调整</summary><ul>{"".join("<li>" + e(w) + "</li>" for w in x["adjustments"])}</ul></details>' if len(x['adjustments']) > 6 else '') + '</figcaption></figure>')
    return f'''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title>
<style>
:root{{color-scheme:dark;--bg:#111110;--ink:#e8e3d9;--dim:#8f897d;--line:#2a2824;--amber:#e0a458;--bad:#e0605a}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 -apple-system,"PingFang SC","Helvetica Neue",sans-serif}}
header{{max-width:1200px;margin:0 auto;padding:44px 20px 8px}}h1{{font-size:26px;font-weight:600;margin:0}}header p{{color:var(--dim);margin:6px 0 0}}
main{{max-width:1200px;margin:0 auto;padding:0 20px 80px}}figure{{margin:44px 0 0}}
.pic{{position:relative;margin:0 auto;background:#000;overflow:hidden;--p:0%}}
.pic img{{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;display:block}}
.pic .b{{clip-path:inset(0 calc(100% - var(--p)) 0 0)}}
.pic i{{position:absolute;top:0;bottom:0;left:var(--p);width:2px;margin-left:-1px;background:#fff;opacity:.85;pointer-events:none}}
.pic input{{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:ew-resize}}
.pic span{{position:absolute;top:10px;padding:1px 8px;border-radius:4px;background:#000a;color:#fff;font-size:12px;pointer-events:none}}.pic .l{{left:10px}}.pic .r{{right:10px}}
figcaption{{padding:12px 2px 0}}h2{{font-size:19px;font-weight:600;margin:0 0 2px}}figcaption p{{margin:3px 0}}.n{{color:var(--ink)}}.c,.d{{color:var(--dim);font-size:13.5px}}.d.w{{color:var(--amber)}}
.t{{display:inline-block;margin:4px 6px 0 0;padding:0 9px;border:1px solid var(--line);border-radius:10px;font-size:12.5px;color:var(--dim)}}.t.w{{color:var(--amber);border-color:#5c4a2c}}.t.b{{color:var(--bad);border-color:#5c2f2c}}
details{{color:var(--dim);font-size:13px;margin-top:6px}}summary{{cursor:pointer}}ul{{margin:6px 0 0;padding-left:20px}}
footer{{max-width:1200px;margin:0 auto;padding:0 20px 40px;color:var(--dim);font-size:12.5px}}
@media(max-width:640px){{header{{padding:24px 12px 4px}}main{{padding:0 0 60px}}figure{{margin-top:28px}}figcaption{{padding:10px 12px 0}}footer{{padding:0 12px 30px}}h1{{font-size:21px}}}}
</style>
<header><h1>{e(title)}</h1><p>{len(items)} 张 · {e(made)} · 在画面上左右拖动看调整前后</p></header>
<main>
{chr(10).join(fig)}
</main>
<footer>filmlab 生成。同一文件夹里的 manifest.json 和 manifest.csv 记着每张的原片、校验值和全部调整。没有合成、没有生成式内容；去除过脏点的照片已标出。</footer>
</html>
'''


def open_(path):
    """open the page of the last job in the browser"""
    if not JOB['page'] or path != JOB['page'].get('index'): raise ValueError('只能打开刚生成的交付页')
    subprocess.run(['open', path], check=False)
