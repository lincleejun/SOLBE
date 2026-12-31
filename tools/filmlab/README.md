# filmlab

A local photo library and film darkroom in the browser, on top of `solbe-film`. Import folders into projects, rate and flag, develop each photo through a film stock with every parameter adjustable, crop, save presets, export in batches, and tell an AI what to do in one sentence. Local only (127.0.0.1). Originals stay where they are and are never written to.

```sh
cd ios/Packages/SpektrafilmCore && DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer swift build -c release   # once
python3 tools/filmlab/filmlab.py serve            # opens http://127.0.0.1:8795/ ; add a folder path to import it on start
```

Needs macOS, Chrome (the page uses `object-view-box` for crops), `exiftool` for EXIF, and the `claude` CLI for the AI parts.

## Library (图库)

- 导入 opens a folder browser inside the page: jump to a volume, click down into folders, or type a path, then 导入这个文件夹. Click photos in the list (shift-click for a run) to import only those. A project is a list of paths; 移出项目 and 删除项目 never touch files.
- Click, ⌘-click, shift-click to select; ⌘A selects what is shown. Filter by rating, flag, edited, text; sort by name, date, rating.
- `0`–`5` rate, `P` keep, `X` reject, `U` unflag. Double-click or Enter opens a photo in 修图.
- With a selection: paste an effect, apply a preset, AI 定片 (the AI picks a stock for each photo), clear, export.

## Develop (修图)

- 胶片: all 20 stocks rendered on this photo. 调整: paper or scanner, then every slider (exposure, white balance, diffusion filter, film contrast, couplers, grain, halation, print exposure and filtration, scanner tone, sharpening). Orange means changed; double-click a name to go back to that stock's default.
- Wheel zooms at the pointer, drag pans, double-click toggles fit and 100%. Zoomed in, the full-size render is loaded so grain can be judged.
- 对比 shows a line with a round handle to drag; hold Space to see only the photo before film. For a RAW file that is a plain decode without the camera's own colour, so it looks flatter than the camera JPEG.
- 裁切 (`C`): drag the box and its handles, pick a ratio, Enter to apply. The crop is applied to the finished image, so it never changes metering, colour balance or grain.
- ⌘Z undo, ⌘C / ⌘V copy and paste an effect (without the crop), 预设 saves the current effect by name.
- Edits save themselves a moment after each change.

## AI

- The bar at the top takes one sentence, for example “把逆光的几张提亮半档，换 Portra 160” or “给最好的 5 张打 5 星并选中”. A headless `claude -p` gets the photo table, may look at the small previews, and answers with a list of operations (edit, clear, rate, select, export). The server checks every value against the same table that drives the sliders, then runs them. With photos selected it acts on those only.
- AI 推荐 in the AI tab names three stocks for the current photo with a reason each.
- If `~/.claude/skills/fineart-retouch/preference.md` exists the AI reads it first.

## Where things are

- `~/Library/Application Support/filmlab/filmlab.db`: projects, ratings, edits, presets, export settings.
- `~/.cache/filmlab/`: previews, safe to delete.
- Defaults that differ from the SOLBE app, both adjustable: Adaptation Surface is off (on, deep-blue skies turn purple) and slides use the drum scanner (the minilab scanners rebalance colour by image content).
- No portrait retouching: the engine does film, not skin or shape.

## For agents

Everything the page does is a JSON call. POST needs `Content-Type: application/json` and returns the new state.

| Call | Does |
|---|---|
| `GET /api/state[?project=]` | projects, assets (id, path, meta, rating, flag, edit, ai), presets, films, papers, scanners, slider schema, jobs, export settings |
| `GET /img?id=&size=sm\|lg\|full&look=edit\|orig\|<JSON look>` | a JPEG preview, uncropped, rendered on first request |
| `GET /api/defaults?look=<JSON>` | each schema path's default for that film and paper or scanner |
| `GET /api/ls?path=` | subfolders of a folder and how many photos sit in it, for the folder browser |
| `POST /api/import {"paths": [...]}` | add photos; `"new": true` makes a project |
| `POST /api/project {"name"}` / `{"id"}` / `{"id","name"}` / `{"id","delete":true}` | new, open, rename, delete |
| `POST /api/edit {"ids": [...], "look": {...}\|null}` or `{"ids", "patch": {...}}` | replace or clear the edit, or merge keys onto each photo's own edit |
| `POST /api/rate {"ids", "rating": 0-5, "flag": 1\|0\|-1}` | rate and flag |
| `POST /api/preset {"name", "look"}` / `{"id","delete":true}` | save or delete a preset |
| `POST /api/export {"ids", "format": "jpg\|tiff\|heic\|png", "quality", "long_edge", "p3", "out"}` | export in the background; poll `job.export` |
| `POST /api/ai/command {"text", "ids"}`, `/api/ai/auto {"ids"}`, `/api/ai/recommend {"id"}` | the AI features; poll `job.ai` for the first two |

A look: `{"film": "kodak_gold_200", "scan": false, "print": "kodak_portra_endura", "scanner": "drum", "ev": 0.3, "mm": 35, "p": {"wb.temp": 300, "film_render.halation.halation_amount": 2}, "crop": [x, y, w, h]}`. The paths allowed in `p` are in `schema`.
