# filmlab

A photo library and film darkroom for photographers, on top of `solbe-film`. Import folders, cull with stars and flags, develop each photo through a film stock with every parameter adjustable, finish it (shadows, highlights, contrast, black and white, vignette, straighten, crop), match the colour of a reference picture, save presets, export in batches, and tell an AI what to do in one sentence.

It is a daemon with clients. The daemon owns the library and does the work behind a local JSON API; the web page, the command line and any future app are clients of the same API, so they all see each other's changes.

```
tools/filmlab/
  filmlabd.py     the daemon's entry point; its code is in lab/
  lab/            schema.py   the slider table (one source for sliders, clamping and what the AI may set), built-in presets
                  store.py    paths, shared state, the database
                  looks.py    canonical looks, rendering through solbe-film, the preview cache
                  library.py  folder browser, import, the state clients get
                  export.py   batch export            match.py   追色
                  check.py    检查: the result measured against the photo before film, a verdict per rule
                  ai.py       the AI jobs             server.py  JSON API, events, /img, the page's files
                  cull.py     culling: camera previews as thumbnails, bursts, focus scores, proposals
  filmlab         command line client
  selftest.py     the checks behind `filmlab selftest`
  web/            web client, served by the daemon at /: plain ES modules, no build step
                  index.html  markup          style.css          main.js  start, event stream
                  core.js     page state S, DOM helpers, preview URLs, the API
                  library.js  图库 and the header       develop.js  open, edit, save, undo
                  stage.js    the picture: zoom, pan, compare, histogram      crop.js
                  tabs.js     tab-films.js (风格)  tab-adjust.js (调整, from the daemon's schema)  tab-ai.js (AI, chat)
                  dialogs.js  projects, folder browser, export       keys.js  keyboard       checks.js  检查
                  cull.js     图库 by burst, score bars, counts, culling keys        compare.js  frames side by side at 100%
```

```sh
cd ios/Packages/SpektrafilmCore && DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer swift build -c release   # once
tools/filmlab/filmlab open            # starts the daemon if needed and opens http://127.0.0.1:8795/
```

Needs macOS and Python 3. Chrome for the web page (crops use `object-view-box`), `exiftool` for EXIF, `numpy` and `Pillow` for colour matching and the checks, the `claude` CLI for the AI parts. Local only (127.0.0.1). Originals stay where they are and are never written to.

## Web page

**图库.** 导入 opens a folder browser: jump to a volume, click down into folders or type a path, then import the folder, or click photos (shift-click for a run) to import only those. Click, ⌘-click, shift-click to select; ⌘A selects what is shown. Filter by rating, flag, edited, text; sort by name, date, rating. `0`–`5` rate, `P` keep, `X` reject, `U` unflag. With a selection: paste an effect, apply a preset, 追色, AI 定片, clear, export. Double-click or Enter opens a photo in 修图.

**选片（连拍）.** A photo without an edit is shown by the camera's own picture (the JPEG inside the RAW), so thousands of thumbnails are there in seconds; an edited photo shows its result as before. After an import a job reads capture times, makes the thumbnails, finds the subject of every frame and measures how sharp it is; the toolbar shows `预览 812/2248` while it runs and the page stays usable.
- 按连拍 folds each burst into one stack showing its best frame, the count and the time span. A burst starts after a gap (间隔, 2 s by default) or when the picture clearly changes. Click a stack to open it: every frame has a bar (its sharpness on the subject against the best of the burst), the proposed frame says 最清晰, and frames are marked 没找到主体, 主体切边 or 偏虚. These are proposals; nothing is rejected for you.
- Keys, in the burst list and in the compare view alike: `←` `→` through the burst, `↑` `↓` or `N` / `Shift+N` to the next and previous burst, `P` keep, `X` reject, `U` clear, `0`–`5` stars, `K` keep this frame and reject the rest of the burst, `Shift+X` reject the whole burst (both go on to the next burst), `C` compare, `Esc` back. To keep two frames press `P` on both, then `N`.
- 对比 (`C`): the current frame on the left and the burst's sharpest other frames beside it (2, 3 or 4 panes), at 100% of the full-size JPEG the camera embedded, on the spot the camera focused on in most frames of the burst. All panes show the same place of the subject and move together when dragged or zoomed; `Z` or a double-click shows the whole frames. With two to four photos selected, those are compared. A label says when the full-size picture has replaced the preview.
- The header counts kept, rejected, undecided photos and undecided bursts (no frame kept and not all rejected). 旗标 → 未定的连拍 shows only those; 旗标 → 留用 and then 修图 goes on with the keepers.

**修图.**
- 风格: your presets, ten built-in starting points and all 20 stocks, each rendered on this photo as a card. Name and save the current effect at the top; 追色 fits stock and settings to a reference picture.
- 调整: paper or scanner, then every slider in five groups: 拍摄 (exposure, white balance, colour and luminance noise reduction for RAW, diffusion filter), 胶片 (contrast, couplers, grain, halation), 印相, 扫描与锐化, and 成片微调 (shadows, highlights, contrast, saturation, black and white, vignette, straighten). Orange means changed; double-click a name for that stock's default.
- Histogram with clipping percentages at the top right. Under it, 检查: one chip per rule that found something (amber is a warning, red a problem); click a chip for what is wrong and what to try. Nothing found is one grey line.
- Wheel zooms at the pointer, drag pans, double-click toggles fit and 100%. Zoomed in, the full-size render is loaded so grain can be judged.
- 对比 shows a line with a round handle to drag; hold Space to see only the photo before film. For a RAW file that is a plain decode without the camera's own colour, so it looks flatter than the camera JPEG.
- 裁切 (`C`): drag the box and handles, pick a ratio, straighten with the slider, Enter to apply. The crop is applied to the finished image, so it never changes metering, colour balance or grain.
- ⌘Z undo, ⌘C / ⌘V copy and paste an effect (without the crop). Edits save themselves.

**检查.** Each edited photo is measured against the same photo before film, inside its crop: crushed blacks and blown highlights (counted as the histogram counts them), shadows pressed to near black that lost the texture they had (film on paper never reaches the histogram's black), overall brightness, whether the frame fell to black, colour cast, colour density, noise and grain in the flattest area, and detail kept (a relative number, not a verdict on focus). Subject brightness and 抠图感 need a subject box, which only the API and the command line take for now. The limits for light, colour density and subject are the owner's (`fineart-retouch`); the cast rule uses his limits on a narrower measure (see limits below); clipping, blocked shadows, noise and detail are ours and only warn. `studio/calibrate_checks.py` replays them on his fast-24c job: none of the 24 accepted versions is flagged, 8 of the 23 dropped ones are. 机器只能拦明显的问题: a pass does not mean the photo is good. In 图库 a photo with a problem carries 有问题 (hover for the reason) and 效果 → 有问题 filters them. The export dialog says how many of the chosen photos have a problem and exports anyway if you say so. Not checked: a tilted horizon, skin.

**导出.** Scope (selection, all edited, current filter), JPEG / TIFF / HEIC / PNG, quality, long edge, sRGB or Display P3, white border, folder. Names are `original__film-paper`; `a.ARW` beside `a.JPG` in the project become `a-arw__…` and `a-jpg__…`; an existing file is never overwritten.

**AI.** A conversation, in the AI tab of 修图 and behind the AI 助手 button in 图库. Say what you want (“太闷了，提亮一点” then “再暖一点，换成黑白看看”); each turn builds on the last. A headless `claude -p` gets the earlier turns and the photo table, looks at the previews, and answers with a list of operations (edit, clear, rate, select, export). The daemon checks every value against the same table that drives the sliders, then runs them. In 修图 it acts on the current photo and each turn is one ⌘Z step; in 图库 on the selection, or the whole project when nothing is selected. The thread is kept per project by the daemon. If `~/.claude/skills/fineart-retouch/preference.md` exists the AI reads it first.

## Command line

`tools/filmlab/filmlab --help` lists everything. The daemon is started when a command needs it.

```sh
filmlab import ~/Pictures/trip --new
filmlab ls stars>=4
filmlab edit all --preset 暖调日常
filmlab edit _DSC5416.ARW --film kodak_portra_160 --ev 0.3 --set finish.shadows=0.3 --set finish.angle=-1.2
filmlab bursts                          # one line per burst: time, span, frames, the proposed frame and its marks
filmlab cull --propose --keep 2         # what would be kept; changes nothing
filmlab cull --apply-proposals          # flags the proposed frame of every burst without a kept frame; rejects nothing unless --reject-rest
filmlab match keep --ref ~/Desktop/reference.jpg
filmlab ai "把有鸟的照片标成留用"
filmlab check edited && filmlab export edited --long-edge 3000 --border 4 --out ~/Desktop/out    # check exits 1 when a photo has a problem, 2 when one could not be checked
filmlab daemon status
```

PHOTOS is ids, file names or globs, or `all`, `edited`, `unedited`, `keep`, `rejected`, `stars>=N`, joined by commas. `--json` gives the raw answer.

## Selftest

```sh
tools/filmlab/filmlab selftest            # about 25 seconds; exit code 1 when a check fails
tools/filmlab/filmlab selftest --swift    # also runs the Swift package tests, about six minutes more
```

Run it before and after every change to the daemon, the page's API or `solbe-film`. It starts its own daemon on a temporary library and cache (never yours; started with `--with-parent`, so it exits by itself even when the selftest is killed), makes a few small PNG fixtures, and prints one line per check: the renderer's catalogue, the API round trip (import, edit, clamping, rate, presets, defaults, events, export, removal), pixel checks (the same look twice is identical, a cropped export equals that part of the whole, long edge, border, each finishing control moves the picture the right way), RAW previews (no coloured line in the first row, white balance, time), colour matching, and culling on ten generated JPEGs with capture times (thumbnails without a develop, a frame stored on its side, bursts by time and by change of scene, the sharp frame proposed, proposals that never reject unless told to, the command line) plus the embedded pictures of a real ARW when one is at hand. RAW checks use `FILMLAB_SELFTEST_RAW=/path/file.ARW` or two files on the owner's disk, and are skipped when there is none; colour matching is skipped without `numpy` and Pillow. The AI endpoints are not called. `--keep` leaves the temporary folder, which is also kept when something fails. New checks go into `selftest.py` as functions marked `@check`.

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

A look: `{"film": "kodak_gold_200", "scan": false, "print": "kodak_portra_endura", "scanner": "drum", "ev": 0.3, "mm": 35, "p": {"wb.temp": 300, "finish.shadows": 0.2}, "crop": [x, y, w, h]}`.

## Where things are, and limits

- `~/Library/Application Support/filmlab/`: `filmlab.db` (projects, ratings, edits, presets, export settings), `daemon.json` (the running daemon), `daemon.log`. `FILMLAB_HOME` moves it.
- `~/.cache/filmlab/`: previews, safe to delete.
- Defaults that differ from the SOLBE app, both adjustable: Adaptation Surface is off (on, deep-blue skies turn purple) and slides use the drum scanner (the minilab scanners rebalance colour by image content).
- 追色 compares overall brightness and colour statistics, not places in the frame. It is fitted on the first photo and applied to the rest.
- White balance shift works on RAW files only.
- 检查 compares with the photo before film. For a RAW that is the flat decode, darker and paler than the scene, so the cast rule counts only a change of hue (the owner's rule also counts more of the same hue) and brighter-than-before is never a warning. `filmlab export` prints the photos with a problem and exports them anyway; `--no-check` skips the check.
- RAW noise reduction is on unless the edit sets it: colour 0.5 always, luminance 0.3 from ISO 800 (0 below), decided per photo when it is rendered and never written into the edit, a preset or a pasted effect. The image before film gets the same. 亮度降噪 stops at 0.6. An edit saved with the old single `raw.noiseReduction` keeps that value for both. On a DxO DNG the decoder has no noise reduction, so the sliders do nothing there.
- A DNG (not a JPEG or TIFF) whose EXIF `Software` says DxO is cut by 48 px on every edge right after decode (`solbe-film --trim`), in previews, the image before film and exports alike: DxO leaves a black wedge there. A crop is a fraction of that trimmed frame. Importing a folder again refreshes what the files say about themselves; when that turns the trim on for a photo that already has a crop, the crop is recalculated to frame the same pixels.
- Apple's decoder subtracts a "shadow bias" (0.3% of white on Sony ARW, 0.5% on DNG) before exposure. For a linear DNG with zero black (DxO) it is turned off, or the deepest shadows are exact black at any exposure; other RAW files keep Apple's default. `--params {"raw": {"shadowBias": 0}}` sets it by hand.
- Culling. The subject comes from `filmlab-matte subject` run on the embedded preview (about 40 ms a frame, eight at a time); with several instances the one under the camera's AF point (Sony `FocusLocation`) is taken. The score is Laplacian energy in 32 px blocks inside the subject box of the full-size embedded JPEG, the mean of the best eighth of the blocks: a relative number, only comparable inside one burst. It knows nothing about eyes, heads turned away or blinks, and a frame with more contrasty plumage in view can outscore one that is equally sharp. A frame where no subject was found is measured round the AF point and counts at half its score, one whose subject touches the frame edge at 0.7. 偏虚 means under 60% of the upper quartile of the burst's scores (so one outlier does not mark the rest), which also means a burst that is soft throughout has no such mark; the bar is always against the best frame. Files without embedded JPEGs (HIF, DNG, 16-bit TIFF and PNG, a trimmed DxO frame) fall back to the plain decode for thumbnails and scores, which is slower. Without `numpy` and Pillow there are no scores and bursts are cut by time only.
- Not here: portrait retouching, sky replacement, generative fill, local masks, tethered shooting.
