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
                  ai.py       the AI jobs             server.py  JSON API, events, /img, the page's files
  filmlab         command line client
  selftest.py     the checks behind `filmlab selftest`
  web/            web client, served by the daemon at /: plain ES modules, no build step
                  index.html  markup          style.css          main.js  start, event stream
                  core.js     page state S, DOM helpers, preview URLs, the API
                  library.js  图库 and the header       develop.js  open, edit, save, undo
                  stage.js    the picture: zoom, pan, compare, histogram      crop.js
                  tabs.js     tab-films.js (风格)  tab-adjust.js (调整, from the daemon's schema)  tab-ai.js (AI, chat)
                  dialogs.js  projects, folder browser, export       keys.js  keyboard
```

```sh
cd ios/Packages/SpektrafilmCore && DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer swift build -c release   # once
(cd ../lightcraft && git checkout filmlab-engine && ~/.cargo/bin/cargo build --release -p lightcraft-cli)   # once, about a minute: filmlab's LightCraft fork
tools/filmlab/filmlab engine          # which engines are there
tools/filmlab/filmlab open            # starts the daemon if needed and opens http://127.0.0.1:8795/
```

The fork is a local clone of LightCraft in the folder beside this repository (`lightcraft/`, next to the repository's own folder), branch `filmlab-engine`: upstream `c66014e6` plus one commit that reads a float TIFF as scene light when `LIGHTCRAFT_SCENE_FLOAT_TIFF` is set. It is never pushed. Without LightCraft the daemon still runs and says what is missing; edits made before it (version 1: a film and 成片微调) render as they always did, new ones need it. `LIGHTCRAFT_CLI` points at a binary elsewhere. LightCraft is started by the daemon when first needed, kept alive, restarted if it dies; its settings folder is `lightcraft/` inside filmlab's own (`FILMLAB_HOME`), never the one of a LightCraft you use yourself.

## How a photo is rendered

Decided by measurement in `studio/research/pipeline.md`.

1. **Stage 1, `solbe-film`.** Apple's decoder reads the file (white balance and RAW noise reduction happen here). Without a film a RAW is handed on as scene light (a float TIFF, raised 0.75 EV); with a film it goes through the film and paper or scanner exactly as before. Cached per photo, size and stage 1 settings.
2. **Stage 2, LightCraft.** Every develop tool, the masks and the straighten angle, on scene light without a film and on the developed picture with one. 15 to 60 ms at 1800 px, so these sliders are live. A change to white balance, the film or a film parameter re-runs stage 1 (0.5 to 0.8 s).
3. **Export only:** `solbe-film --finish` cuts the crop out of LightCraft's full-size 16-bit result, resizes, adds the border, encodes and copies the camera's EXIF.

Needs macOS and Python 3. Chrome for the web page (crops use `object-view-box`), `exiftool` for EXIF, `numpy` and `Pillow` for colour matching, the `claude` CLI for the AI parts. Local only (127.0.0.1). Originals stay where they are and are never written to.

## Web page

**图库.** 导入 opens a folder browser: jump to a volume, click down into folders or type a path, then import the folder, or click photos (shift-click for a run) to import only those. Click, ⌘-click, shift-click to select; ⌘A selects what is shown. Filter by rating, flag, edited, text; sort by name, date, rating. `0`–`5` rate, `P` keep, `X` reject, `U` unflag. With a selection: paste an effect, apply a preset, 追色, AI 定片, clear, export. Double-click or Enter opens a photo in 修图.

**修图.**
- 风格: your presets, the built-in starting points (the first three use no film), a card for no film and all 20 stocks, each rendered on this photo as a card. Name and save the current effect at the top; 追色 fits a stock (or none) and the develop tools to a reference picture.
- 调整: 胶片 (none, or a stock with its paper or scanner), then the tools in collapsed groups: 拍摄 (white balance, RAW noise reduction), 光影 (exposure, contrast, highlights, shadows, whites, blacks), 曲线 (drag a point, click for a new one, double-click to remove), 颜色, 混色 HSL (8 colours × hue, saturation, luminance), 黑白混合, 颜色分级, 质感 (texture, clarity, dehaze), 细节 (sharpening, noise reduction), 暗角, 拉直. With a film on, its own groups appear (胶片, 印相, 扫描与锐化). A search box and 只看改过的 keep the list short. Orange means changed; double-click a name or a cell for the default. An edit from before LightCraft shows its old 成片微调 and a button to move it to the new engine.
- Histogram with clipping percentages at the top right.
- Wheel zooms at the pointer, drag pans, double-click toggles fit and 100%. Zoomed in, the full-size render is loaded so grain can be judged.
- 对比 shows a line with a round handle to drag; hold Space to see only the photo before your edit: the default develop without a film.
- 裁切 (`C`): drag the box and handles, pick a ratio, straighten with the slider, Enter to apply. The crop is applied to the finished image, so it never changes metering, colour balance or grain.
- ⌘Z undo, ⌘C / ⌘V copy and paste an effect (without the crop). Edits save themselves.

**导出.** Scope (selection, all edited, current filter), JPEG / TIFF / HEIC / PNG, quality, long edge, sRGB or Display P3, white border, folder. Names are `original__film-paper`, or `original__develop` without a film; an existing file is never overwritten.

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
filmlab export edited --long-edge 3000 --border 4 --out ~/Desktop/out
filmlab daemon status
```

PHOTOS is ids, file names or globs, or `all`, `edited`, `unedited`, `keep`, `rejected`, `stars>=N`, joined by commas. `--json` gives the raw answer.

## Selftest

```sh
tools/filmlab/filmlab selftest            # about 15 seconds; exit code 1 when a check fails
tools/filmlab/filmlab selftest --swift    # also runs the Swift package tests, about six minutes more
```

Run it before and after every change to the daemon, the page's API, `solbe-film` or the LightCraft fork. It starts its own daemon on a temporary library and cache (never yours), makes a few small PNG fixtures, and prints one line per check: the renderer's catalogue, the API round trip (import, edit, clamping, rate, presets, defaults, events, export, removal), pixel checks (the same look twice is identical, a cropped export equals that part of the whole, long edge, border, each finishing control moves the picture the right way), RAW previews (no coloured line in the first row, white balance, time), colour matching, and the develop engine: a version 1 look still renders pixel for pixel as `solbe-film` alone does, version 2 looks are stored canonically, each develop tool and each mask kind moves its part of the picture the right way, looks rendered at the same time do not mix, a film with nothing after it is the film's own picture, the export of a developed look, LightCraft is restarted after it is killed, a RAW without a film (and how long a tool change and a film change take), and a daemon without LightCraft. The checks that need LightCraft are skipped with one line each when it is not built. RAW checks use `FILMLAB_SELFTEST_RAW=/path/file.ARW` or two files on the owner's disk, and are skipped when there is none; colour matching is skipped without `numpy` and Pillow. The AI endpoints are not called. `--keep` leaves the temporary folder, which is also kept when something fails. New checks go into `selftest.py` as functions marked `@check`.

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
- `masks`: `linear` (`start`, `end`: full at start and beyond, gone at end), `radial` (`center`, `rx`, `ry`, `angle`, `feather`), `luminance` (`lo`, `hi`, `feather`), `object` (`matte`: an 8-bit binary PGM made elsewhere, white = selected, stretched over the uncropped photo; `feather`, `choke`). Each has `invert` and `adjust` (exposure, contrast, highlights, shadows, whites, blacks, temp, tint, texture, clarity, dehaze, saturation, sharpness, noise). All positions are fractions of the uncropped photo.
- `crop` is a fraction of the straightened frame, cut from the finished picture.
- A look without `"v"` is version 1, from before LightCraft: `{"film": "kodak_gold_200", "scan": false, "print": "kodak_portra_endura", "ev": 0.3, "mm": 35, "p": {"wb.temp": 300, "finish.shadows": 0.2}}`. It is rendered by `solbe-film` alone, as it always was. A new edit is version 2 unless its first patch uses a `finish.*` control.

## Where things are, and limits

- `~/Library/Application Support/filmlab/`: `filmlab.db` (projects, ratings, edits, presets, export settings), `daemon.json` (the running daemon), `daemon.log`. `FILMLAB_HOME` moves it.
- `~/.cache/filmlab/`: previews and the stage 1 hand-offs (`stage1/`, at most four full-size ones of 200 MB), safe to delete.
- Defaults that differ from the SOLBE app, both adjustable: Adaptation Surface is off (on, deep-blue skies turn purple) and slides use the drum scanner (the minilab scanners rebalance colour by image content).
- 追色 compares overall brightness and colour statistics, not places in the frame. It is fitted on the first photo and applied to the rest.
- White balance shift works on RAW files only, and it is Apple's decoder that does it, so moving it takes half a second where the develop tools take a few hundredths.
- The vignette is centred on the whole frame, not on the crop.
- Masks have no page yet: set them with `filmlab edit --masks` or the API.
- Not here: portrait retouching, sky replacement, generative fill, spot removal, tethered shooting.
