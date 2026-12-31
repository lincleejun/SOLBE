# filmlab

A photo library and darkroom for photographers, on top of two engines: `solbe-film` (Apple's RAW decoder and the film simulation) and LightCraft (the develop tools). Import folders, cull with stars and flags, develop each photo with or without a film stock (exposure, whites and blacks, a point curve, HSL, colour grading, clarity, dehaze, masks, black and white, vignette, straighten, crop), match the colour of a reference picture, save presets, export in batches, and tell an AI what to do in one sentence.

It is a daemon with clients. The daemon owns the library and does the work behind a local JSON API; the web page, the command line and any future app are clients of the same API, so they all see each other's changes.

```
tools/filmlab/
  filmlabd.py     the daemon's entry point; its code is in lab/
  lab/            schema.py   the slider table (one source for sliders, clamping and what the AI may set), built-in presets
                  store.py    paths, shared state, the database
                  looks.py    canonical looks, stage 1 (decode, film), the preview cache
                  engine.py   LightCraft kept alive: the develop tools and masks of a version 2 look
                  masks.py    mask recipes, the mattes filmlab-matte makes for them, the two frames of a DxO DNG
                  library.py  folder browser, import, the state clients get
                  export.py   batch export            match.py   追色
                  check.py    检查: the result measured against the photo before film, a verdict per rule
                  dxo.py      高质量降噪: the DxO PureRAW job, the denoised DNG as a photo's source, crops and masks moved between the two frames
                  ai.py       the AI jobs             server.py  JSON API, events, /img, the page's files
                  auto.py     一键出图: rules from the accepted work, crop, level, check, report
                  cull.py     culling: camera previews as thumbnails, bursts, focus scores, proposals
  filmlab         command line client
  selftest.py     the checks behind `filmlab selftest`
  web/            web client, served by the daemon at /: plain ES modules, no build step
                  index.html  markup          style.css          main.js  start, event stream
                  core.js     page state S, DOM helpers, preview URLs, the API
                  library.js  图库 and the header       develop.js  open, edit, save, undo
                  stage.js    the picture: zoom, pan, compare, histogram      crop.js
                  tabs.js     tab-films.js (风格)  tab-adjust.js (调整, from the daemon's schema)  tab-masks.js (蒙版)  tab-ai.js (AI, chat)
                  dialogs.js  projects, folder browser, export       keys.js  keyboard       checks.js  检查
                  auto.js     一键出图: the button, progress, the report panel
                  cull.js     图库 by burst, score bars, counts, culling keys        compare.js  frames side by side at 100%
```

```sh
cd ios/Packages/SpektrafilmCore && DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer swift build -c release   # once
(cd ../lightcraft && git checkout filmlab-engine && ~/.cargo/bin/cargo build --release -p lightcraft-cli)   # once, about a minute: filmlab's LightCraft fork
tools/filmlab/filmlab engine          # which engines are there
tools/filmlab/filmlab open            # starts the daemon if needed and opens http://127.0.0.1:8795/
```

The fork is a local clone of LightCraft in the folder beside this repository (`lightcraft/`, next to the repository's own folder), branch `filmlab-engine`: upstream `c66014e6` plus one commit that reads a float TIFF as scene light when `LIGHTCRAFT_SCENE_FLOAT_TIFF` is set. It is never pushed. A LightCraft without that commit (the upstream one) is refused, because it would develop a RAW as a finished picture. Without LightCraft the daemon still runs and says what is missing; edits made before it (version 1: a film and 成片微调) render as they always did, new ones need it. `LIGHTCRAFT_CLI` points at a binary elsewhere. LightCraft is started by the daemon when first needed, kept alive, restarted if it dies; its settings folder is `lightcraft/` inside filmlab's own (`FILMLAB_HOME`), never the one of a LightCraft you use yourself.

## How a photo is rendered

Decided by measurement in `studio/research/pipeline.md`.

1. **Stage 1, `solbe-film`.** Apple's decoder reads the file (white balance and RAW noise reduction happen here). Without a film a RAW is handed on as scene light at filmlab's tonal baseline (a float TIFF, raised 0.85 EV, with a soft black point: see limits); with a film it goes through the film and paper or scanner exactly as before. Cached per photo, size and stage 1 settings.
2. **Stage 2, LightCraft.** Every develop tool, the masks and the straighten angle, on scene light without a film and on the developed picture with one. 15 to 60 ms at 1800 px, so these sliders are live. A change to white balance, the film or a film parameter re-runs stage 1 (0.5 to 0.8 s).
3. **Export only:** `solbe-film --finish` cuts the crop out of LightCraft's full-size 16-bit result, resizes, adds the border, encodes and copies the camera's EXIF.

Where both engines have a tool, one is used:

| Tool | Used | The other one |
|---|---|---|
| Exposure | LightCraft `light.exposure` | the film's own exposure `ev`, before the film, only with a film |
| White balance | Apple's decoder `wb.temp`, `wb.tint` (RAW only) | LightCraft's is not offered |
| Shadows, highlights, contrast, saturation, vibrance, black and white, vignette | LightCraft | `finish.*` (Core Image) only in version 1 edits; `raw.saturation`, `raw.vibrance` only with a film, before it |
| Noise reduction | both, at different stages: Apple's at decode (`raw.colorNoiseReduction`, `raw.luminanceNoiseReduction`, on by default), LightCraft's after it (`detail.nr_luminance`, `detail.nr_color`, off by default) | |
| Sharpening | LightCraft `detail.sharpen_*`, off by default, on top of what Apple's decode does | the scanner's unsharp mask, only with a film |
| Straighten | LightCraft | `solbe-film` turns the "before" picture of a version 1 edit |
| Crop, resize, border, encoding | `solbe-film --finish` | LightCraft's crop and export are not used |
| Grain, halation | the film | LightCraft's grain is not offered |

Needs macOS and Python 3. Chrome for the web page (crops use `object-view-box`), `exiftool` for EXIF, `numpy` and `Pillow` for colour matching and the checks, the `claude` CLI for the AI parts. Local only (127.0.0.1). Originals stay where they are and are never written to.

## Web page

**图库.** 导入 opens a folder browser: jump to a volume, click down into folders or type a path, then import the folder, or click photos (shift-click for a run) to import only those. Click, ⌘-click, shift-click to select; ⌘A selects what is shown. Filter by rating, flag, edited, text; sort by name, date, rating. `0`–`5` rate, `P` keep, `X` reject, `U` unflag. With a selection: 一键出图, paste an effect, apply a preset, 追色, AI 定片, clear, export. Double-click or Enter opens a photo in 修图.

**选片（连拍）.** A photo without an edit is shown by the camera's own picture (the JPEG inside the RAW), so thousands of thumbnails are there in seconds; an edited photo shows its result as before. After an import a job reads capture times, makes the thumbnails, finds the subject of every frame and measures how sharp it is; the toolbar shows `预览 812/2248` while it runs and the page stays usable.
- 按连拍 folds each burst into one stack showing its best frame, the count and the time span. A burst starts after a gap (间隔, 2 s by default) or when the picture clearly changes. Click a stack to open it: every frame has a bar (its sharpness on the subject against the best of the burst), the proposed frame says 最清晰, and frames are marked 没找到主体, 主体切边 or 偏虚. These are proposals; nothing is rejected for you.
- Keys, in the burst list and in the compare view alike: `←` `→` through the burst, `↑` `↓` or `N` / `Shift+N` to the next and previous burst, `P` keep, `X` reject, `U` clear, `0`–`5` stars, `K` keep this frame and reject the rest of the burst, `Shift+X` reject the whole burst (both go on to the next burst), `C` compare, `Esc` back. To keep two frames press `P` on both, then `N`.
- 对比 (`C`): the current frame on the left and the burst's sharpest other frames beside it (2, 3 or 4 panes), at 100% of the full-size JPEG the camera embedded, on the spot the camera focused on in most frames of the burst. All panes show the same place of the subject and move together when dragged or zoomed; `Z` or a double-click shows the whole frames. With two to four photos selected, those are compared. A label says when the full-size picture has replaced the preview.
- The header counts kept, rejected, undecided photos and undecided bursts (no frame kept and not all rejected). 旗标 → 未定的连拍 shows only those; 旗标 → 留用 and then 修图 goes on with the keepers.

**修图.**
- 风格: your presets, the built-in starting points (the first three use no film), a card for no film and all 20 stocks, each rendered on this photo as a card. Name and save the current effect at the top; 追色 fits a stock (or none) and the develop tools to a reference picture.
- 调整: 胶片 (none, or a stock with its paper or scanner), then the tools in collapsed groups: 拍摄 (white balance, RAW noise reduction), 光影 (exposure, contrast, highlights, shadows, whites, blacks), 曲线 (drag a point, click for a new one, double-click to remove), 颜色, 混色 HSL (8 colours × hue, saturation, luminance), 黑白混合, 颜色分级, 质感 (texture, clarity, dehaze), 细节 (sharpening, noise reduction), 暗角, 拉直. With a film on, its own groups appear (胶片, 印相, 扫描与锐化). A search box and 只看改过的 keep the list short. Orange means changed; double-click a name or a cell for the default. An edit from before LightCraft shows its old 成片微调 and a button to move it to the new engine.
- 蒙版: local adjustments. Buttons add a mask: 主体, 人物, 背景, 天空 (found in the photo, under a second the first time), 线性渐变 and 径向 (drag on the picture), 亮度范围. Each mask has an eye to switch it off, 显示蒙版 (what it covers painted red, on the real render, so it lines up with crop and straighten), 反相, 删除, and its own sliders: exposure, shadows, highlights, saturation, clarity, texture, sharpening first, the rest under 更多. 点选 and a click on the picture choose which subject; several found subjects are offered as buttons. What the matte tool is unsure of is said in plain words under the mask. A sky shows its confidence; below 80%, or with any warning, it is not applied until you have looked and pressed 启用, on that photo. Next to a subject's or background's exposure stands the owner's rule (subject mostly +0.25, to +0.75 when backlit on a simple background) and a warning once subject and background are more than a stop apart. One mask is unfolded at a time.
- Histogram with clipping percentages at the top right. Under it, 检查: one chip per rule that found something (amber is a warning, red a problem); click a chip for what is wrong and what to try. Nothing found is one grey line.
- Wheel zooms at the pointer, drag pans, double-click toggles fit and 100%. Zoomed in, the full-size render is loaded so grain can be judged.
- 对比 shows a line with a round handle to drag; hold Space to see only the photo before your edit: the default develop without a film.
- 裁切 (`C`): drag the box and handles, pick a ratio, straighten with the slider, Enter to apply. The crop is applied to the finished image, so it never changes metering, colour balance or grain.
- ⌘Z undo, ⌘C / ⌘V copy and paste an effect (without the crop). Edits save themselves. A pasted effect and a preset carry the masks that find their own place on each photo (subject, person, background without a pick point, sky, brightness range); a picked subject, a gradient or ellipse placed by hand and a matte file stay with their photo, and a sky has to pass its confidence again on the next one.

**一键出图.** Select the keepers, pick the ratio beside the button (3:2 unless you say otherwise; a vertical photo gets the inverse), click. For each photo, with no questions and no model: the subject is found (`filmlab-matte`), the photo is taken as 鸟兽, 人物 or 风光, a few tools are set from measurements of the default develop the way the owner's accepted batch did it (the shared base, the recipe of its kind, highlights from the histogram, a dim frame raised, a subject mask and quieter surroundings), it is cropped round the subject and levelled only when a straight horizon is found, the checks run, a photo with a warning gets one second try, and what still warns is listed under 需要你看一眼 with the reason. Progress shows on the button and in the panel (出图报告, top right of the grid), which lists the photos to look at first and what was done to each in one line; click a line to select the photo, double-click to open it. Everything it did is an ordinary edit. 全部撤销 in the panel, or ⌘Z right after opening a photo in 修图, brings back what the photo had before; a photo you changed by hand since is left as it is. Film is not part of it; `filmlab auto --style <preset>` lays a preset over the result. The rules, where each number came from, and how close it gets to the accepted finals are in `studio/research/oneclick.md`.

**高质量降噪.** DxO PureRAW, when it is installed, as a background job: 降噪 ISO 800 以上 in 图库 queues every camera RAW from ISO 800 that has no denoised DNG yet, DxO 降噪 in the selection bar queues the selection, and the button in 修图 the current photo. One photo at a time, about 16 s for a 14 MP frame and 22 s for 33 MP, while you go on working; the button shows the count. The RAW is copied into filmlab's own folder and the DNG is written there, never beside the original. When a DNG arrives the photo is rendered from it everywhere (previews, the picture before the edit, export, checks) and carries a DxO mark; its crop and masks are moved to the DNG's frame, which is lens-corrected, scaled by up to 2% and 48 px smaller at each edge. The button in 修图 (DxO ✓) switches back to the original and again to the DNG; undo does not reach across a switch. A file DxO says nothing about for 70 s is given up; DNG, JPEG and HEIF files are skipped. PureRAW must not be open already, it uses the settings it used last, and its Lightroom plug-in adds the DNGs to the Lightroom catalogue if Lightroom is running.

**检查.** Each edited photo is measured against the same photo before film, inside its crop: crushed blacks and blown highlights (counted as the histogram counts them), shadows pressed to near black that lost the texture they had (film on paper never reaches the histogram's black), overall brightness, whether the frame fell to black, colour cast, colour density, noise and grain in the flattest area, and detail kept (a relative number, not a verdict on focus). Subject brightness and 抠图感 take the subject's box from the photo's own subject, person or background mask, or else from what `filmlab-matte` finds by itself; they stay unchecked only when no subject is found. The limits for light, colour density and subject are the owner's (`fineart-retouch`); the cast rule uses his limits on a narrower measure (see limits below); clipping, blocked shadows, noise and detail are ours and only warn. `studio/calibrate_checks.py` replays them on his fast-24c job: none of the 24 accepted versions is flagged, 8 of the 23 dropped ones are. 机器只能拦明显的问题: a pass does not mean the photo is good. In 图库 a photo with a problem carries 有问题 (hover for the reason) and 效果 → 有问题 filters them. The export dialog says how many of the chosen photos have a problem and exports anyway if you say so. Not checked: a tilted horizon, skin.

**导出.** Scope (selection, all edited, current filter), JPEG / TIFF / HEIC / PNG, quality, long edge, sRGB or Display P3, white border, folder. Names are `original__film-paper`, or `original__develop` without a film; `a.ARW` beside `a.JPG` in the project become `a-arw__…` and `a-jpg__…`; an existing file is never overwritten.

**AI.** A conversation, in the AI tab of 修图 and behind the AI 助手 button in 图库. Say what you want (“太闷了，提亮一点” then “再暖一点，换成黑白看看”); each turn builds on the last. A headless `claude -p` gets the earlier turns and the photo table, looks at the previews, and answers with a list of operations (edit, clear, rate, select, export). The daemon checks every value against the same table that drives the sliders, then runs them. In 修图 it acts on the current photo and each turn is one ⌘Z step; in 图库 on the selection, or the whole project when nothing is selected. The thread is kept per project by the daemon. If `~/.claude/skills/fineart-retouch/preference.md` exists the AI reads it first.

## Command line

`tools/filmlab/filmlab --help` lists everything. The daemon is started when a command needs it.

```sh
filmlab import ~/Pictures/trip --new
filmlab ls stars>=4
filmlab edit all --preset 暖调日常
filmlab edit _DSC5416.ARW --film none --set light.exposure=-0.4 --set light.highlights=-75 --set mixer.green.sat=-20 --set finish.angle=-1.2
filmlab edit _DSC5416.ARW --set 'curve.master=[[0,0],[0.2,0.165],[0.5,0.5],[0.8,0.83],[1,0.99]]' --masks '[{"kind":"radial","center":[0.5,0.5],"rx":0.6,"ry":0.7,"invert":true,"feather":100,"adjust":{"exposure":-0.15}}]'
filmlab edit DSC05735.ARW --film kodak_portra_160 --ev 0.3 --set light.shadows=25
filmlab mask DSC00176.ARW add subject --set exposure=0.3 --set shadows=20      # also person, background, sky, linear, radial, luminance
filmlab mask DSC00176.ARW add background --set exposure=-0.12 --set saturation=-18 --set clarity=-12
filmlab mask DSC00176.ARW list            # then: remove N | clear | set N --set exposure=0.4 [--off | --on] [--force for a sky the tool is not sure of]
filmlab matte DSC00176.ARW                # what filmlab-matte finds: instances, boxes, warnings (subject, person or sky)
filmlab knobs                             # every path --set takes
filmlab bursts                          # one line per burst: time, span, frames, the proposed frame and its marks
filmlab cull --propose --keep 2         # what would be kept; changes nothing
filmlab cull --apply-proposals          # flags the proposed frame of every burst without a kept frame; rejects nothing unless --reject-rest
filmlab match keep --ref ~/Desktop/reference.jpg
filmlab auto keep --ratio 16:9 --export ~/Desktop/out      # 一键出图; finished ones in the folder, the ones to look at under 需要看一眼; --undo takes it back
filmlab auto keep --stock                                  # the AI picks a film stock for each photo (what `filmlab auto` used to do)
filmlab ai "把有鸟的照片标成留用"
filmlab denoise --wait && filmlab denoise --status     # DxO PureRAW on every RAW from ISO 800; `filmlab denoise PHOTOS`, `--original` and `--dxo` switch the source
filmlab check edited && filmlab export edited --long-edge 3000 --border 4 --out ~/Desktop/out    # check exits 1 when a photo has a problem, 2 when one could not be checked
filmlab daemon status
```

PHOTOS is ids, file names or globs, or `all`, `edited`, `unedited`, `keep`, `rejected`, `stars>=N`, `iso>=N`, `denoised`, joined by commas. `--json` gives the raw answer.

## Selftest

```sh
tools/filmlab/filmlab selftest            # about 25 seconds; exit code 1 when a check fails
tools/filmlab/filmlab selftest --swift    # also runs the Swift package tests, about six minutes more
```

Run it before and after every change to the daemon, the page's API, `solbe-film` or the LightCraft fork. It starts its own daemon on a temporary library and cache (never yours; started with `--with-parent`, so it exits by itself even when the selftest is killed), makes a few small PNG fixtures, and prints one line per check: the renderer's catalogue, the API round trip (import, edit, clamping, rate, presets, defaults, events, export, removal), pixel checks (the same look twice is identical, a cropped export equals that part of the whole, long edge, border, each finishing control moves the picture the right way), RAW previews (no coloured line in the first row, white balance, time), colour matching, culling on ten generated JPEGs with capture times (thumbnails without a develop, a frame stored on its side, bursts by time and by change of scene, the sharp frame proposed, proposals that never reject unless told to, the command line) plus the embedded pictures of a real ARW when one is at hand, the checks, the mattes, masks (recipes are stored canonically and travel by one rule, each of the 14 mask adjustments moves its side of a picture only, a subject and a background mask made by the daemon land on a disc, also straightened, 显示蒙版, a pick that finds nothing, a sky that is not sure stays off until confirmed, a DxO DNG's matte lines up with the trimmed frame, the checks find the subject, `filmlab mask` and `filmlab matte`), and the develop engine: a version 1 look still renders pixel for pixel as `solbe-film` alone does, version 2 looks are stored canonically, each develop tool and each mask kind moves its part of the picture the right way, looks rendered at the same time do not mix, a film with nothing after it is the film's own picture, the export of a developed look, LightCraft is restarted after it is killed, a RAW without a film (and how long a tool change and a film change take), and a daemon without LightCraft. The checks that need LightCraft are skipped with one line each when it is not built. RAW checks use `FILMLAB_SELFTEST_RAW=/path/file.ARW` or two files on the owner's disk, and are skipped when there is none; colour matching is skipped without `numpy` and Pillow. The AI endpoints are not called. `--keep` leaves the temporary folder, which is also kept when something fails. New checks go into `selftest.py` as functions marked `@check`. Also the denoise job with a stand-in for PureRAW (skipped, failed and hung files; the DNG becomes the source; a cropped and straightened export from the DNG lies on the one from the RAW; back on the original the edit is what it was), and the tonal baseline (a RAW and its DxO DNG open alike, the darkest part holds tone when lifted, a version 1 edit of a RAW is still `solbe-film` alone). The real PureRAW is never started.

## Mattes: `filmlab-matte`

A command in the same Swift package; the daemon runs it for subject, person, background and sky masks (`lab/masks.py`) and it can be used alone. One photo in (RAW, DNG, HIF, HEIC, JPEG, PNG, TIFF), one greyscale PNG out, white where the mask applies, and a JSON description on stdout. Apple Vision and Core Image only.

```sh
M=ios/Packages/SpektrafilmCore/.build/release/filmlab-matte
$M subject in.ARW                                  # no -o: only the JSON, with every instance and its box
$M subject in.ARW -o m.png --pick 0.41,0.62        # the instance under that point; --all for every instance
$M subject in.ARW -o bg.png --invert               # background
$M person  in.ARW -o m.png --long-edge 0 --bits 16 # full resolution, 16 bit
$M sky     in.ARW -o m.png                         # read "confidence" and "warnings" before using it
```

- `subject`: Vision's foreground instance mask in two passes, the first on a 2048 px copy to find the instances, the second on a full-resolution crop round each chosen one for the outline. Without `--pick` the most salient instance is chosen (`score` is its share of the frame's attention saliency).
- `person`: Vision's person matte (accurate), again on a full-resolution crop. It has partial values on loose hair and leaves the background between strands alone; the outermost strands fall outside. It is not combined with the foreground mask, which lights the background between strands.
- `sky`: no model on this machine knows a sky, so this is a heuristic on the 2048 px copy: the smooth region connected to the top edge, bounded by tone edges, with what it encloses filled and subjects taken out. It is right on a plain sky over a clear horizon. It runs onto ridges, water or out-of-focus hills where no edge separates them from the sky; it stops at cloud edges, so a cloudy sky is cut into pieces and sky under a cloud layer is left out; sky behind branches is left out; a sky that does not reach the top edge is not found; a frame that is smooth all over gives exit 2. `confidence` says how clear the boundary is, not whether the region is a sky: it is the share of the lower boundary with a clear tone step, scaled down when part of the matte hangs on a soft change of tone (`sky.steady_share`), misses half the top edge, fills the frame or is darker than the rest of the frame. A smooth wall or blurred water at the top of the frame can still score 1, so show the matte to the person before applying it, whatever the number; treat any warning as "do not apply unseen".
- `--choke f` pulls the edge inward by f of the long edge so the soft edge ends at the outline (default 0.0013 for subject, 0.0006 for person, 0 for sky; negative grows), `--feather f` blurs it, `--invert` is applied last. `--long-edge N` (default 2048, 0 for native) only resamples the result: the matte is always computed from a plain decode at fixed sizes, never from the edit.
- Each instance has a `point` that lies on it (the one nearest the middle of its box): pass it to `--pick` to choose that instance. The middle of the box itself can be off a bird in flight.
- Coordinates and boxes (`[x0, y0, x1, y1]`) are fractions of the upright, uncropped, unstraightened frame, origin top left; the frame has the pixel size `solbe-film` gives.
- `--patch N` writes only the part round what was found (the chosen instances' boxes and a margin; the whole frame for a sky), stretched to N × N, and says which part in `output.rect`; `box` and `coverage` stay those of the whole frame. A bird that fills 2% of the frame keeps its full-resolution outline in a 1024 px file. It does not go with `--invert`. `-o x.pgm` writes a binary PGM. The daemon asks for `--patch 1024 -o ….pgm` and hands the patch to LightCraft as a detail segmentation of that rectangle.
- Exit 0 with a matte; 2 when nothing was found (JSON with warnings, no file); 1 on errors, with one line on stderr. A cache key for a matte: file path, size, mtime, kind, pick or all, choke, feather, invert, long edge, and `algorithm` and `macos_build` from the JSON. The daemon's cache (`FILMLAB_CACHE/mattes/`, a `.pgm` and the tool's `.json` per matte) uses that key with its fixed patch size and the tool's own build time; feather and invert are left to the engine, so a background is the same file as the subject mask with the same pick or `all` (a background takes every subject by default, a subject mask the most salient one: two files when there are several).

## API

`GET /api/describe` returns the endpoints, a sample look and the slider schema as JSON. `GET /api/events` is a server-sent event stream of `{rev, job}`; a client reloads the state when `rev` moves. POST needs `Content-Type: application/json` and returns the new state. Other front ends on `localhost` or `127.0.0.1` may call it across ports.

A look (the stored edit, one small JSON per photo), version 2:

```json
{"v": 2, "film": null,
 "p": {"wb.temp": 150, "light.exposure": -0.4, "light.highlights": -75, "mixer.green.sat": -20, "grading.shadows.hue": 215, "grading.shadows.sat": 4,
       "curve.master": [[0, 0], [0.2, 0.165], [0.5, 0.5], [0.8, 0.83], [1, 0.99]], "finish.angle": -1.2},
 "masks": [{"kind": "subject", "pick": [0.427, 0.632], "invert": false, "feather": 0, "choke": 0.0013, "algo": "vision-fg-2pass/1", "adjust": {"exposure": 0.4, "contrast": 35, "texture": 25}},
           {"kind": "background", "all": true, "invert": false, "feather": 0, "choke": 0.0013, "algo": "vision-fg-2pass/1", "adjust": {"exposure": -0.2, "saturation": 12}},
           {"kind": "radial", "center": [0.5, 0.5], "rx": 0.6, "ry": 0.7, "angle": 0, "feather": 100, "invert": true, "adjust": {"exposure": -0.15}}],
 "crop": [0.05, 0.22, 0.91, 0.77]}
```

- `film` is `null` or a stock; with a stock the look also has `scan`, `print` or `scanner`, `ev` (the film's exposure) and `mm`, as before.
- `p` holds the schema paths. The develop tools are a subset of LightCraft's own settings document, flattened: `light.exposure` is `light.exposure` there, in its units, so nothing is translated and a new tool is one line in `lab/schema.py`. `wb.*` and `raw.*` go to Apple's decoder; the other paths are the film's parameters; `finish.angle` straightens.
- `masks`: recipes, never bitmaps. `subject` and `person` (optional `pick`: a point inside the wanted one, or `all`: every one found; neither = the most salient), `background` (what no subject covers: the subject's matte, inverted), `sky` (`confirmed`: the photographer looked at it on this photo; without it a sky is applied only at confidence 0.8 or more and without a warning), each with `choke` (how far the soft edge is pulled inside the outline, a fraction of the long edge; the matte tool's defaults) and `algo` (the method and its version). `linear` (`start`, `end`: full at start and beyond, gone at end), `radial` (`center`, `rx`, `ry` as fractions of the long edge, `angle`), `luminance` (`lo`, `hi`), `object` (`matte`: a greyscale PNG or a binary PGM made elsewhere, white = selected, stretched over the uncropped photo or over `rect`; `choke` −100…100). Every mask has `invert`, `feather` (for the found kinds and `object` −100…100: below 0 a harder edge), `on` (only when false: switched off, values kept), an optional `name`, and `adjust`: exposure, contrast, highlights, shadows, whites, blacks, saturation, temp, tint, texture, clarity, dehaze, sharpness, noise, in LightCraft's units (the table is `masks` in `/api/state` and `/api/describe`; it also drives the page's sliders and what the AI is told). All positions are fractions of the photo as shown, uncropped and unstraightened; for a DxO DNG that is the trimmed frame, and the daemon converts to and from the matte tool's untrimmed one. The engine turns masks with the straighten angle.
- `GET /api/matte?id=&kind=&pick=x,y|all=1` is what the matte tool found (box, instances, coverage, confidence, `sure`, warnings in plain words); `GET /img?…&show=N` paints mask N red instead of applying it.
- `crop` is a fraction of the straightened frame, cut from the finished picture.
- Copying an effect or saving a preset leaves out the crop and every mask that belongs to one photo: a picked subject, `linear`, `radial`, `object`. Found masks without a pick, and `luminance`, go along; `confirmed` does not.
- A look without `"v"` is version 1, from before LightCraft: `{"film": "kodak_gold_200", "scan": false, "print": "kodak_portra_endura", "ev": 0.3, "mm": 35, "p": {"wb.temp": 300, "finish.shadows": 0.2}}`. It is rendered by `solbe-film` alone, as it always was. A new edit is version 2 unless its first patch uses a `finish.*` control. A whole look laid over an edit (a preset, a pasted effect; the patch says `"v": 1` for an old one) gives an edit of that look's version. The AI knows only the version 2 tools: when it changes a version 1 edit it moves it to version 2 and says so.

## Where things are, and limits

- `~/Library/Application Support/filmlab/`: `filmlab.db` (projects, ratings, edits, presets, export settings), `daemon.json` (the running daemon), `daemon.log`. `FILMLAB_HOME` moves it.
- `~/.cache/filmlab/`: previews and the stage 1 hand-offs (`stage1/`, at most four full-size ones of 200 MB), safe to delete.
- Defaults that differ from the SOLBE app, both adjustable: Adaptation Surface is off (on, deep-blue skies turn purple) and slides use the drum scanner (the minilab scanners rebalance colour by image content).
- 追色 compares overall brightness and colour statistics, not places in the frame. It is fitted on the first photo and applied to the rest; it replaces the edit (the crop stays), so the distance it reports is that of the picture it leaves.
- White balance shift works on RAW files only, and it is Apple's decoder that does it, so moving it takes half a second where the develop tools take a few hundredths.
- 检查 compares with the photo before film. For a RAW that is the flat decode, darker and paler than the scene, so the cast rule counts only a change of hue (the owner's rule also counts more of the same hue) and brighter-than-before is never a warning. `filmlab export` prints the photos with a problem and exports them anyway; `--no-check` skips the check.
- RAW noise reduction is on unless the edit sets it: colour 0.5 always, luminance 0.3 from ISO 800 (0 below), decided per photo when it is rendered and never written into the edit, a preset or a pasted effect. The image before film gets the same. 亮度降噪 stops at 0.6. An edit saved with the old single `raw.noiseReduction` keeps that value for both. On a DxO DNG the decoder has no noise reduction, so the sliders do nothing there.
- A DNG (not a JPEG or TIFF) whose EXIF `Software` says DxO is cut by 48 px on every edge right after decode (`solbe-film --trim`), in previews, the image before film and exports alike: DxO leaves a black wedge there. A crop is a fraction of that trimmed frame. Importing a folder again refreshes what the files say about themselves; when that turns the trim on for a photo that already has a crop, the crop is recalculated to frame the same pixels.
- Apple's decoder subtracts a "shadow bias" before exposure (3 on Sony ARW, 5 on DNG, each unit about 0.12% of white), and what falls below it is exact black at any exposure: on the owner's 24 photos a quarter of the darkest 5% of the frame, and still a fifth after a lift of 2.5 EV. Without a film filmlab turns it off for every RAW and takes the same amount away as a soft toe (`solbe-film --toe`, `TOE` in `lab/engine.py`): above the toe the picture is what the bias gave, below it the tones are pressed together and stay apart, so a lifted shadow has something in it. The price: lifted far, those shadows show their noise where there used to be black. A DxO DNG is developed 0.1 EV lower than other RAW files, so that a photo and its denoised version open alike (0.3 L apart in the middle of the frame on 11 pairs; DxO also removes the lens's vignetting, so its corners are brighter). With a film, and in version 1 edits, the decoder is as it was: Apple's bias on, except for a linear DNG with zero black (DxO). Measured in `studio/research/pipeline.md`.
- A photo's denoised DNG and the frame mapping are kept with the photo in `filmlab.db`; the DNGs are in `dxo/<photo id>/` inside filmlab's folder (40 to 100 MB each) and stay there when a photo is removed from a project. The mapping is measured by laying the two decodes over each other (needs `numpy` and Pillow; without them, or on a picture with nothing to hold on to, the DNG's frame is taken as centred, which can be 1% off). A subject, person, background or sky mask is found again in the source in use; a mask from a matte file keeps its file and moves the part of the frame it lies over. An edit that is on its way while its photo's DNG arrives is moved to the DNG's frame by the daemon (the page sends the key it knew the photo by).
- Culling. The subject comes from `filmlab-matte subject` run on the embedded preview (about 40 ms a frame, eight at a time); with several instances the one under the camera's AF point (Sony `FocusLocation`) is taken. The score is Laplacian energy in 32 px blocks inside the subject box of the full-size embedded JPEG, the mean of the best eighth of the blocks: a relative number, only comparable inside one burst. It knows nothing about eyes, heads turned away or blinks, and a frame with more contrasty plumage in view can outscore one that is equally sharp. A frame where no subject was found is measured round the AF point and counts at half its score, one whose subject touches the frame edge at 0.7. 偏虚 means under 60% of the upper quartile of the burst's scores (so one outlier does not mark the rest), which also means a burst that is soft throughout has no such mark; the bar is always against the best frame. Files without embedded JPEGs (HIF, DNG, 16-bit TIFF and PNG, a trimmed DxO frame) fall back to the plain decode for thumbnails and scores, which is slower. Without `numpy` and Pillow there are no scores and bursts are cut by time only.
- The vignette is centred on the whole frame, not on the crop.
- Masks. A mask's exposure is applied by LightCraft before its tone map: on scene light without a film, on the film's finished picture with one. With a film it is a dodge on the print, so grain inside the mask grows with the lift (Portra 400 at 135 on the eagle's head: +7% at +0.25 stops, +15% at +0.5, +30% at +1, the sky beside it unchanged); nothing lifts a masked area before the film yet. Through a mask `blacks` and `shadows` are weak on a finished picture (a JPEG, or after a film). A subject's matte takes twigs in front of the bird with it and can drop a dark tail; the sky is a heuristic. With several subjects chosen (`all`) the one 1024 px patch covers them all, so each outline is coarser. Linear and radial masks are placed by one drag and placed again by another: there are no handles on the picture. A mask's order in the list does not matter; their adjustments add up.
- 一键出图 does not know which way a subject faces (it centres it), does not see a subject Vision misses (a third bird can be cut by the crop), finds a horizon only when the sky's lower edge is one straight line (one of the five accepted photos that were levelled), does not denoise with DxO yet (LightCraft's noise reduction from ISO 1600), and never makes a photo black and white or high-key. A subject that is a black shape is flagged, not rescued.
- Not here: portrait retouching, sky replacement, generative fill, spot removal, tethered shooting.
