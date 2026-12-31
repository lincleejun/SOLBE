# filmlab

Open a folder of photos, try SOLBE's film looks on them in the browser, export the ones you pick. Local only (127.0.0.1); originals are never written to.

```sh
cd ios/Packages/SpektrafilmCore && DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer swift build -c release   # once
python3 tools/filmlab/filmlab.py serve /path/to/photos            # opens http://127.0.0.1:8795/
```

- Left: the photos. Middle: the look on the current photo; drag sideways to compare with the photo before film, hold Space to see only that. For a RAW file "before film" is a plain decode without the camera's own colour, so it looks flatter than the camera JPEG. Right: all 20 film stocks rendered on this photo, then paper, scanner, exposure, film format, grain.
- 选定这张 remembers the look for that photo (Enter does the same, arrow keys change photo). 套用到全部 gives the current look to every photo. 导出已选 writes full-size JPEGs to `~/Pictures/filmlab/<folder>/` (or `--out DIR`).
- AI 推荐 starts a headless `claude -p` that reads the small previews of the current photo and names three stocks with a reason each, plus one to avoid. If `~/.claude/skills/fineart-retouch/preference.md` exists it reads that first.
- Defaults differ from the SOLBE app in two places, both switchable: Adaptation Surface is off (on, deep-blue skies turn purple) and slides use the drum scanner (the minilab scanners auto-balance colour by image content).
- Previews are cached in `~/.cache/filmlab/`; delete it any time.

## For agents

Everything the page does is a JSON call. POST needs `Content-Type: application/json`.

| Call | Does |
|---|---|
| `GET /api/state` | folder, photos, films, papers, scanners, picks, export job, AI advice |
| `GET /img?photo=<index or name>&film=<id or orig>&size=sm\|lg[&print=&scan=1&scanner=&grain=0&surface=1&ev=0.3&mm=60]` | a JPEG preview, rendered on first request |
| `POST /api/open {"dir": "..."}` | switch folder |
| `POST /api/pick {"photo": 2, "look": {"film": "kodak_gold_200"}}` | pick; omit `look` to clear; `{"all": true, "look": {...}}` for every photo |
| `POST /api/export {"format": "jpg\|tiff\|heic", "out": "..."}` | export the picks in the background; poll `job` in the state |
| `POST /api/ai {"photo": 2}` | ask for advice on one photo (about 20 s) |
