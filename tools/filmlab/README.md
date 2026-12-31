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
                  library.py  folder browser, import, the state clients get
                  export.py   batch export            match.py   追色
                  check.py    检查: the result measured against the photo before film, a verdict per rule
                  dxo.py      高质量降噪: the DxO PureRAW job, the denoised DNG as a photo's source, crops and masks moved between the two frames
                  ai.py       the AI jobs             server.py  JSON API, events, /img, the page's files
  filmlab         command line client
  selftest.py     the checks behind `filmlab selftest`
  web/            web client, served by the daemon at /: plain ES modules, no build step
                  index.html  markup          style.css          main.js  start, event stream
                  core.js     page state S, DOM helpers, preview URLs, the API
                  library.js  图库 and the header       develop.js  open, edit, save, undo
                  stage.js    the picture: zoom, pan, compare, histogram      crop.js
                  tabs.js     tab-films.js (风格)  tab-adjust.js (调整, from the daemon's schema)  tab-ai.js (AI, chat)
                  dialogs.js  projects, folder browser, export       keys.js  keyboard       checks.js  检查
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

**图库.** 导入 opens a folder browser: jump to a volume, click down into folders or type a path, then import the folder, or click photos (shift-click for a run) to import only those. Click, ⌘-click, shift-click to select; ⌘A selects what is shown. Filter by rating, flag, edited, text; sort by name, date, rating. `0`–`5` rate, `P` keep, `X` reject, `U` unflag. With a selection: paste an effect, apply a preset, 追色, AI 定片, clear, export. Double-click or Enter opens a photo in 修图.

**修图.**
- 风格: your presets, the built-in starting points (the first three use no film), a card for no film and all 20 stocks, each rendered on this photo as a card. Name and save the current effect at the top; 追色 fits a stock (or none) and the develop tools to a reference picture.
- 调整: 胶片 (none, or a stock with its paper or scanner), then the tools in collapsed groups: 拍摄 (white balance, RAW noise reduction), 光影 (exposure, contrast, highlights, shadows, whites, blacks), 曲线 (drag a point, click for a new one, double-click to remove), 颜色, 混色 HSL (8 colours × hue, saturation, luminance), 黑白混合, 颜色分级, 质感 (texture, clarity, dehaze), 细节 (sharpening, noise reduction), 暗角, 拉直. With a film on, its own groups appear (胶片, 印相, 扫描与锐化). A search box and 只看改过的 keep the list short. Orange means changed; double-click a name or a cell for the default. An edit from before LightCraft shows its old 成片微调 and a button to move it to the new engine.
- Histogram with clipping percentages at the top right. Under it, 检查: one chip per rule that found something (amber is a warning, red a problem); click a chip for what is wrong and what to try. Nothing found is one grey line.
- Wheel zooms at the pointer, drag pans, double-click toggles fit and 100%. Zoomed in, the full-size render is loaded so grain can be judged.
- 对比 shows a line with a round handle to drag; hold Space to see only the photo before your edit: the default develop without a film.
- 裁切 (`C`): drag the box and handles, pick a ratio, straighten with the slider, Enter to apply. The crop is applied to the finished image, so it never changes metering, colour balance or grain.
- ⌘Z undo, ⌘C / ⌘V copy and paste an effect (without the crop). Edits save themselves.

**高质量降噪.** DxO PureRAW, when it is installed, as a background job: 降噪 ISO 800 以上 in 图库 queues every camera RAW from ISO 800 that has no denoised DNG yet, DxO 降噪 in the selection bar queues the selection, and the button in 修图 the current photo. One photo at a time, about 16 s for a 14 MP frame and 22 s for 33 MP, while you go on working; the button shows the count. The RAW is copied into filmlab's own folder and the DNG is written there, never beside the original. When a DNG arrives the photo is rendered from it everywhere (previews, the picture before the edit, export, checks) and carries a DxO mark; its crop and masks are moved to the DNG's frame, which is lens-corrected, scaled by up to 2% and 48 px smaller at each edge. The button in 修图 (DxO ✓) switches back to the original and again to the DNG; undo does not reach across a switch. A file DxO says nothing about for 70 s is given up; DNG, JPEG and HEIF files are skipped. PureRAW must not be open already, it uses the settings it used last, and its Lightroom plug-in adds the DNGs to the Lightroom catalogue if Lightroom is running.

**检查.** Each edited photo is measured against the same photo before film, inside its crop: crushed blacks and blown highlights (counted as the histogram counts them), shadows pressed to near black that lost the texture they had (film on paper never reaches the histogram's black), overall brightness, whether the frame fell to black, colour cast, colour density, noise and grain in the flattest area, and detail kept (a relative number, not a verdict on focus). Subject brightness and 抠图感 need a subject box, which only the API and the command line take for now. The limits for light, colour density and subject are the owner's (`fineart-retouch`); the cast rule uses his limits on a narrower measure (see limits below); clipping, blocked shadows, noise and detail are ours and only warn. `studio/calibrate_checks.py` replays them on his fast-24c job: none of the 24 accepted versions is flagged, 8 of the 23 dropped ones are. 机器只能拦明显的问题: a pass does not mean the photo is good. In 图库 a photo with a problem carries 有问题 (hover for the reason) and 效果 → 有问题 filters them. The export dialog says how many of the chosen photos have a problem and exports anyway if you say so. Not checked: a tilted horizon, skin.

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
filmlab knobs                             # every path --set takes
filmlab match keep --ref ~/Desktop/reference.jpg
filmlab ai "把有鸟的照片标成留用"
filmlab denoise --wait && filmlab denoise --status     # DxO PureRAW on every RAW from ISO 800; `filmlab denoise PHOTOS`, `--original` and `--dxo` switch the source
filmlab check edited && filmlab export edited --long-edge 3000 --border 4 --out ~/Desktop/out    # check exits 1 when a photo has a problem, 2 when one could not be checked
filmlab daemon status
```

PHOTOS is ids, file names or globs, or `all`, `edited`, `unedited`, `keep`, `rejected`, `stars>=N`, `iso>=N`, `denoised`, joined by commas. `--json` gives the raw answer.

## Selftest

```sh
tools/filmlab/filmlab selftest            # about 15 seconds; exit code 1 when a check fails
tools/filmlab/filmlab selftest --swift    # also runs the Swift package tests, about six minutes more
```

Run it before and after every change to the daemon, the page's API, `solbe-film` or the LightCraft fork. It starts its own daemon on a temporary library and cache (never yours; started with `--with-parent`, so it exits by itself even when the selftest is killed), makes a few small PNG fixtures, and prints one line per check: the renderer's catalogue, the API round trip (import, edit, clamping, rate, presets, defaults, events, export, removal), pixel checks (the same look twice is identical, a cropped export equals that part of the whole, long edge, border, each finishing control moves the picture the right way), RAW previews (no coloured line in the first row, white balance, time), colour matching, the checks, the mattes, and the develop engine: a version 1 look still renders pixel for pixel as `solbe-film` alone does, version 2 looks are stored canonically, each develop tool and each mask kind moves its part of the picture the right way, looks rendered at the same time do not mix, a film with nothing after it is the film's own picture, the export of a developed look, LightCraft is restarted after it is killed, a RAW without a film (and how long a tool change and a film change take), a daemon without LightCraft, the denoise job with a stand-in for PureRAW (skipped, failed and hung files; the DNG becomes the source; a cropped and straightened export from the DNG lies on the one from the RAW; back on the original the edit is what it was), and the tonal baseline (a RAW and its DxO DNG open alike, the darkest part holds tone when lifted, a version 1 edit of a RAW is still `solbe-film` alone). The real PureRAW is never started. The checks that need LightCraft are skipped with one line each when it is not built. RAW checks use `FILMLAB_SELFTEST_RAW=/path/file.ARW` or two files on the owner's disk, and are skipped when there is none; colour matching is skipped without `numpy` and Pillow. The AI endpoints are not called. `--keep` leaves the temporary folder, which is also kept when something fails. New checks go into `selftest.py` as functions marked `@check`.

## Mattes: `filmlab-matte`

A standalone command in the same Swift package (the daemon does not call it yet). One photo in (RAW, DNG, HIF, HEIC, JPEG, PNG, TIFF), one greyscale PNG out, white where the mask applies, and a JSON description on stdout. Apple Vision and Core Image only.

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
- Coordinates and boxes (`[x0, y0, x1, y1]`) are fractions of the upright, uncropped, unstraightened frame, origin top left; the frame has the pixel size `solbe-film` gives.
- Exit 0 with a matte; 2 when nothing was found (JSON with warnings, no file); 1 on errors, with one line on stderr. A cache key for a matte: file path, size, mtime, kind, pick or all, choke, feather, invert, long edge, and `algorithm` and `macos_build` from the JSON.

## API

`GET /api/describe` returns the endpoints, a sample look and the slider schema as JSON. `GET /api/events` is a server-sent event stream of `{rev, job}`; a client reloads the state when `rev` moves. POST needs `Content-Type: application/json` and returns the new state. Other front ends on `localhost` or `127.0.0.1` may call it across ports.

A look (the stored edit, one small JSON per photo), version 2:

```json
{"v": 2, "film": null,
 "p": {"wb.temp": 150, "light.exposure": -0.4, "light.highlights": -75, "mixer.green.sat": -20, "grading.shadows.hue": 215, "grading.shadows.sat": 4,
       "curve.master": [[0, 0], [0.2, 0.165], [0.5, 0.5], [0.8, 0.83], [1, 0.99]], "finish.angle": -1.2},
 "masks": [{"kind": "radial", "center": [0.5, 0.5], "rx": 0.6, "ry": 0.7, "angle": 0, "feather": 100, "invert": true, "adjust": {"exposure": -0.15}}],
 "crop": [0.05, 0.22, 0.91, 0.77]}
```

- `film` is `null` or a stock; with a stock the look also has `scan`, `print` or `scanner`, `ev` (the film's exposure) and `mm`, as before.
- `p` holds the schema paths. The develop tools are a subset of LightCraft's own settings document, flattened: `light.exposure` is `light.exposure` there, in its units, so nothing is translated and a new tool is one line in `lab/schema.py`. `wb.*` and `raw.*` go to Apple's decoder; the other paths are the film's parameters; `finish.angle` straightens.
- `masks`: `linear` (`start`, `end`: full at start and beyond, gone at end), `radial` (`center`, `rx`, `ry`, `angle`, `feather`), `luminance` (`lo`, `hi`, `feather`), `object` (`matte`: a greyscale PNG as `filmlab-matte` writes it, or a binary PGM, white = selected, stretched over the uncropped photo; `feather`, `choke`). Each has `invert` and `adjust` (exposure, contrast, highlights, shadows, whites, blacks, temp, tint, texture, clarity, dehaze, saturation, sharpness, noise). All positions are fractions of the uncropped photo.
- `crop` is a fraction of the straightened frame, cut from the finished picture.
- Copying an effect or saving a preset leaves out the crop and `object` masks (a matte belongs to its photo).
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
- A photo's denoised DNG and the frame mapping are kept with the photo in `filmlab.db`; the DNGs are in `dxo/<photo id>/` inside filmlab's folder (40 to 100 MB each) and stay there when a photo is removed from a project. The mapping is measured by laying the two decodes over each other (needs `numpy` and Pillow; without them, or on a picture with nothing to hold on to, the DNG's frame is taken as centred, which can be 1% off). A mask drawn from a matte file is sampled again for the other frame into `dxo/mattes/`. An edit that is on its way while its photo's DNG arrives is moved to the DNG's frame by the daemon (the page sends the key it knew the photo by).
- The vignette is centred on the whole frame, not on the crop.
- Masks have no page yet: set them with `filmlab edit --masks` or the API. A matte from `filmlab-matte` works as an `object` mask when its file is given; the daemon does not make mattes itself yet, and for a DxO DNG the matte is of the untrimmed frame, 1% larger than the one filmlab shows.
- Not here: portrait retouching, sky replacement, generative fill, spot removal, tethered shooting.
