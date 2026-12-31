# Pipeline order: Apple decodes, the film is optional, LightCraft develops

2026-12-30. Decision of the engine builder, by measurement on the three round-1 photos. Everything below was run; nothing is taken from the earlier research without a re-run. LightCraft fork `c66014e6` + one commit, Sony A7 IV files, M4 Max.

## Decision

```
original ─ solbe-film (Apple's decoder: white balance, RAW noise reduction)
             ├ no film:  linear Display P3, half-float TIFF, +0.75 EV, highlights above 1 kept ┐ stage 1, cached
             └ film:     film → paper or scanner, 16-bit TIFF, as solbe-film makes it today    ┘ per file and size
         ─ LightCraft, one process kept alive: every develop tool, masks, straighten            stage 2, 15–60 ms
         ─ solbe-film --finish: crop, resize, border, encode                                    exports only
```

- **Order 2**, for every file: Apple's decoder first, LightCraft second. LightCraft never decodes a RAW in filmlab.
- **With a film**, the film runs in stage 1 on Apple's decode exactly as today; LightCraft then works on the developed picture as it does on a JPEG. Before the film: white balance, RAW noise reduction, the film's exposure. After it: everything else (tone, curve, HSL, grading, clarity, dehaze, masks, vignette, straighten). A mask on exposure is a dodge or burn on the print, not a change of the negative.
- **Without a film**, LightCraft gets scene light and gives its normal neutral rendering with all its tools on scene light.
- **One stored edit, one schema.** The tools are the same list in both cases; only the film's own parameters appear and disappear.
- **Cost in the LightCraft fork: 8 lines** (a float TIFF is read as scene light when `LIGHTCRAFT_SCENE_FLOAT_TIFF` is set), and since the tools round 15 more for `vignette.crop_frame`. In `solbe-film`, CLI code only: `--float` (a half-float TIFF writer, 15 lines) and `--finish` (crop, resize, border, encode and EXIF in Core Graphics, 35 lines).

## Evidence, by criterion

**1. Neutral result against the accepted finals.** Each recipe's own numbers from `versions.json`, no masks, at the accepted crop. Distance = mean CIE76 ΔE on a 96 × 54 grid; ΔL = difference of mean lightness. `evidence/pipeline-recipes.jpg`.

| Photo | LightCraft decodes (order 1's first stage; what the engine research had) | Apple decodes → LightCraft (order 2) |
|---|---:|---:|
| DSC05735 Half Dome | ΔE 15.2, ΔL +14.4 | **ΔE 5.0, ΔL +0.6** |
| _DSC5416 portrait | **ΔE 6.5**, ΔL +4.3 | ΔE 8.5, ΔL −1.3 |
| DSC00176 eagle, DxO DNG (before the merge, see below) | ΔE 9.0, ΔL +7.7 | **ΔE 2.8, ΔL +0.9** |

- Order 2 needs one constant: Apple's linear decode sits 0.75 EV under where LightCraft's tone map expects it. With +0.75 EV all three land within 1.3 L of the accepted finals with the recipes' numbers untouched (at 0, +0.5 and +1.0 EV Half Dome is ΔL −9.2, −2.8, +4.1). The constant was fitted on these three A7 IV files (two ARW, one DxO DNG); another camera may want another value. It is `BASE_EV` in `lab/engine.py`.
- LightCraft's own decode fits a tone curve to each file's embedded JPEG, so its error is not a constant (+14, +4, +8): Half Dome comes out bright with a pale sky, which is what the engine research had to tune away by hand.
- Looked at (`evidence/pipeline-neutral.jpg`, defaults only): order 2's sky is a real blue, a little deeper than the camera's; skin and foliage look real. The portrait is the one photo where LightCraft's own decode is closer; its remaining difference in order 2 is the subject mask and local contrast, not brightness.

**2. High ISO.** Order 2 uses the decode filmlab uses today, so it cannot be worse. Eagle ARW, ISO 3200, full size, same recipe, flat sky patch at 100%, high-pass sd R / G / B: LightCraft decode 31.6 / 9.5 / 12.3, Apple → LightCraft 18.0 / 6.9 / 6.7 (`evidence/pipeline-noise.jpg`). For the accepted eagle the answer is still the DxO DNG, which goes through the same path (third row of the first sheet).

**3. Sony HIF and HEIC.** `DSC05735.HIF` → `solbe-film --no-film` → 16-bit TIFF → LightCraft as a finished picture: ΔE 0.5 against `sips`' conversion of the same file, and the tools move it. No fork code. LightCraft itself cannot open HIF.

**4. Speed**, 1800 px, warm (the half second holds for LightCraft's tools; white balance, RAW noise reduction and the film are stage 1), one `lightcraft-cli mcp` process, each number = merge the whole settings document + render + JPEG:

| | time |
|---|---:|
| Tool change (exposure, shadows, clarity, curve, HSL) | 15–25 ms; dehaze 56 ms |
| Another photo whose stage 1 is cached | 25 ms |
| Stage 1 without film (also a white-balance change) | 0.45–0.6 s |
| Stage 1 with film (a film or film-parameter change) | 0.8 s, as today; 0.65–1.0 s through the daemon with LightCraft's pass |
| Full size 33 MP: stage 1 / tool change / 16-bit TIFF out / `--finish` to JPEG | 0.75 s / 0.22 s / 1.1 s / 0.9 s |

LightCraft's memory stayed near 200 MB over 30 photos at 1800 px and reached 2.2 GB with one full-size frame loaded.

**5. The film still looks like film.** A film TIFF passed through LightCraft with neutral settings differs from the input by at most 1 level of 255 (PNG, 1800 px). So "film on, nothing else touched" is `solbe-film` alone. `evidence/pipeline-film.jpg`.

**6. Fork code.** Order 2: the 8 lines above. Order 1 needs a scene-linear export before the tone map: I built it as a throwaway (a tap in `finish_with` behind an environment variable, 8 lines, not kept) and a real one has to be threaded through the output depth, the GPU renderer and the export options.

## What was rejected

**Order 1: LightCraft decodes, film after.** Prototyped with the pre-tone tap above.
- Loses criterion 1 on two of three photos and criterion 2 on every high-ISO file, because its first stage is LightCraft's decode.
- `solbe-film` meters RAW files; on LightCraft's TIFF it meters nothing ("metered EV +0.00"), so the film came out 12 L too dark on Half Dome, 9 L too bright on the portrait and 35 L too dark on the eagle. With the exposure matched by hand per photo (+0.75, −0.5, +2.75 EV) it is within ΔE 1.9–3.0 of `solbe-film` alone: close, but the metering would have to be rebuilt on the hand-off.
- The tools after the film would still need a second LightCraft pass on the film's output, so it is three stages against two.
- What it would give that order 2 does not: masks and highlight recovery on scene light before the film. Not worth the above.

**A mix: LightCraft decodes by default, Apple for HIF and high ISO.** Two decoders mean two colours for the same camera (first table), a switch by ISO that changes a photo's look, and white balance in two units. Order 2 alone already covers every file.

**LightCraft's white balance.** Kept Apple's (`wb.temp`, `wb.tint`: a shift from as-shot, in the camera's own colour, before the film in both modes, and version 1 presets carry over). Price: a white-balance change re-runs stage 1 (0.6 s) instead of 30 ms. LightCraft's can imitate it (ΔE 1.0 at best) but on another scale (+1000 K at the decoder ≈ 6500 → 7300 in LightCraft) and after the film. RAW files only, as today.

**The Core Image finishing stage** (`finish.shadows`, `highlights`, `contrast`, `saturation`, `vibrance`, `bw`, `vignette`). Replaced by LightCraft's tools for new edits; kept only so version 1 edits render as before.

**LightCraft's crop.** LightCraft only straightens (its largest inscribed frame is the same zoom as `finish.angle`: 1.127 at 5° on 3:2 in both). The crop stays a cut from the finished picture by `solbe-film --finish`, so a preview and an export are the same pixels. The vignette is the one tool that has to know the crop: it is centred on it, as in the recipes, through `vignette.crop_frame`, the fork's second commit (15 lines; LightCraft still renders the whole frame). Checked for the rest: film grain, halation and diffusion are made on the whole frame in stage 1 and a crop enlarges them as it would on a negative; masks are placed on the uncropped photo; LightCraft's own grain is not offered.

## After the merge with `filmlab` (RAW decode changes by another builder)

The numbers above were measured before `filmlab` turned Apple's shadow bias off for DxO's linear DNGs (it kept the eagle's body from going to exact black). With it off the eagle's DNG renders flatter and greyer through this pipeline: recipe numbers, 1800 px, ΔE 5.9 and ΔL +5.3 against the accepted final; with Apple's default bias (`raw.shadowBias` 5) ΔE 3.0 and ΔL +1.0, but the body is exact black again and a subject mask has nothing to lift. Lowering the baseline for that file to +0.5 EV with the bias off gives ΔE 4.0, ΔL +1.8. Not settled here: it is a choice between a truer neutral and recoverable shadows for DxO files, and it belongs with the decode. The two ARW files are unchanged (ΔL +0.1 and −2.0 through the daemon). The side-by-side in `evidence/engine2-accepted-vs-filmlab.jpg` is the merged code.

## White balance stays in the decoder (2026-12-31, tools builder)

Asked: can LightCraft's white balance on the scene-light hand-off give what Apple's decoder gives, so that the slider is as fast as the other tools? Tolerance fixed before measuring: mean ΔE76 at most 1.0 and p95 at most 2.0 over the slider's useful range. Method: the decoder's result for a shift, against LightCraft's `wb` (custom temp and tint, searched for the best match per photo and per shift, so a formula can only do worse) on the as-shot hand-off; 1800 px renders compared at 600 px.

| Decoder shift | Daylight bird DSC04434 | Shade portrait _DSC5380 | Sunset _DSC8809 |
|---|---|---|---|
| −1500 K | mean 2.74, p95 3.92, max 7.5 | 3.76, 4.08, 7.1 | 1.06, 1.50, 4.0 |
| −500 K | 0.85, 1.09, 2.2 | 0.97, 1.39, 2.3 | 0.52, 0.90, 1.6 |
| +500 K | 0.74, 1.01, 1.9 | 0.79, 0.99, 1.9 | 0.47, 0.90, 1.6 |
| +1500 K | 1.61, 2.16, 7.5 | 1.90, 2.45, 4.2 | 0.71, 1.16, 3.5 |
| tint −20 | 0.31, 0.77, 2.3 | 0.61, 1.16, 2.4 | 0.59, 1.46, 2.5 |
| tint +20 | 0.36, 0.77, 2.4 | 0.76, 1.06, 3.0 | 0.61, 1.51, 2.1 |
| +1000 K, tint +15 | 1.24, 1.58, 3.6 | 1.24, 1.54, 3.6 | 0.75, 1.30, 3.0 |

- **No.** Small shifts pass, ±1500 K fails on two of three photos and +1000 K with tint fails on two. The best-matching LightCraft values also differ per photo (decoder tint −20 is LightCraft −19.5, −21 and −28.5), so no one formula maps the slider.
- With a film the white balance has to stay before the film anyway, so a move would have covered only looks without one, and the same stored `wb.temp` would have rendered differently with and without a film.
- Where the half second goes: a `solbe-film` run with a new white balance takes 0.46 s at 440 px, 0.52 s at 1800 px and 0.43 s at 64 px. It is the process start and the open of the RAW, not the pixels. A `solbe-film` that stays alive with the RAW open would make it fast without changing the picture; not built here.
- The picker (`W`) asks the same decoder: `solbe-film in.ARW --neutral-at x,y` sets `CIRAWFilter.neutralLocation` at five points round the spot and reports the mean temperature and tint beside the as-shot ones. Picked spots come out within 1.5 to 6 levels of neutral in the default develop (four photos, also straightened by ±10°).

## Not measured, and known gaps

- One camera body. Ricoh DNG, phone HEIC and other cameras were not compared against accepted finals.
- LightCraft's lens corrections are not used; Apple's decoder applies its own.
- Sharpening: Apple's decode comes with its default sharpening and LightCraft's is off by default for a TIFF. 100% sharpness against the accepted finals was not re-measured here.
- The portrait's sky is clipped in the RAW (flat 3.44 in every channel at any decode exposure); no order recovers it.
