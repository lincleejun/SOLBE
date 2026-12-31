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

## The tonal baseline, settled (2026-12-31, finding F14)

Measured on all 24 photos of `verify-24` (22 Sony ARW, 2 Ricoh DNG) and on the 11 of them that have a DxO DNG. Scripts and renders: `/private/tmp/claude-501/s/374900382055/scratchpad/agents/dxo/` (`m3.py`, `e4.py` to `e7.py`, `sheet.py`). Evidence: `evidence/baseline-default.jpg`, `evidence/baseline-lifted.jpg`.

**What the decoder's shadow bias does.** It subtracts a constant from the linear picture before exposure: 3 units on ARW, 5 on DNG, a unit being 0.0012 of white (0.0036 at 0 EV on an ARW). The float hand-off keeps what falls below as negative numbers, and LightCraft shows those as black whatever is done afterwards. On a well exposed frame that is nothing; on the eagle (2.6 EV under) the darkest 5% of the frame goes from 0.0062 to 0.0026.

**A RAW against its DxO DNG, both with the bias off** (11 pairs laid over each other, linear values by brightness band, middle of the frame): the DNG is the RAW times 1.04 to 1.12 (median 1.07) in every band, with no offset. The corners are brighter by up to 30% more, because DxO removes the lens's vignetting. So the two files are the same picture 0.1 EV apart, and everything else that F14 saw was the bias being on for one and off for the other: before this change the DNG's default develop was 3.9 L brighter and its darkest 5% 4.7 L higher (mean of 11 pairs, middle of the frame).

**The default develop against the owner's neutral references**, 1800 px. ΔL: mean lightness against the neutral. Darkest 5%: mean L of the pixels that are the darkest 5% of the neutral reference (the same pixels in every column). Black: share of those pixels under L 1. Detail and noise: standard deviation of L there in the 2 to 8 px band and under 1 px (in a shadow that is cut to black both read high, because noise stands against black: they are not a measure of quality on their own). Black after +2.5 EV: the same share when `light.exposure` is 2.5. ΔE to the accepted final: inside its crop, 96 × 54 grid, the final's own edits not applied, so only the differences between columns mean something.

| Photo | ISO | Neutral: darkest 5% (L) | Bias as it was: ΔL, darkest 5%, black, detail / noise | Bias off: ΔL, darkest 5%, black, detail / noise | New baseline: ΔL, darkest 5%, black, detail / noise | Black after +2.5 EV: was / new | ΔE to the accepted final: was / off / new |
|---|---:|---:|---|---|---|---|---|
| DSC00176 | 3200 | 1.8 | +4.4, 3.1, 36%, 0.84 / 0.64 | +6.6, 8.5, 0%, 0.79 / 0.59 | +4.6, 3.7, 17%, 0.66 / 0.48 | 28% / 0% | 6.2 / 5.6 / 5.9 |
| DSC01121 | 200 | 1.7 | +0.9, 3.2, 8%, 0.55 / 0.64 | +3.1, 9.3, 0%, 0.49 / 0.55 | +1.6, 4.4, 0%, 0.42 / 0.51 | 1% / 0% | 8.2 / 9.4 / 7.9 |
| DSC01643 | 3200 | 1.6 | -1.7, 1.8, 36%, 0.48 / 0.48 | +0.4, 7.7, 0%, 0.55 / 0.55 | -1.1, 2.7, 8%, 0.35 / 0.35 | 20% / 0% | 9.9 / 11.1 / 8.8 |
| DSC04434 | 100 | 25.2 | -4.4, 29.1, 0%, 4.50 / 2.20 | -3.7, 31.1, 0%, 4.09 / 2.04 | -3.3, 29.5, 0%, 4.65 / 2.29 | 0% / 0% | 7.8 / 8.3 / 8.7 |
| DSC05487 | 500 | 7.6 | -6.5, 9.8, 27%, 5.48 / 3.76 | -5.6, 14.6, 0%, 4.76 / 3.30 | -5.4, 10.6, 5%, 5.35 / 3.80 | 20% / 0% | 16.4 / 16.0 / 15.4 |
| DSC05735 | 100 | 3.0 | -1.6, 6.0, 23%, 2.46 / 2.79 | -0.3, 11.3, 0%, 2.10 / 2.30 | -0.9, 6.3, 5%, 2.20 / 2.57 | 13% / 0% | 8.8 / 9.5 / 8.8 |
| DSC05946 | 100 | 0.3 | -2.7, 0.0, 100%, 0.01 / 0.01 | -0.9, 0.8, 82%, 0.10 / 0.14 | -1.9, 0.0, 100%, 0.03 / 0.04 | 100% / 98% | 11.4 / 11.6 / 11.5 |
| DSC06053 | 100 | 2.9 | -4.3, 5.0, 23%, 1.11 / 0.77 | -3.1, 10.5, 0%, 0.90 / 0.60 | -3.2, 5.7, 3%, 0.95 / 0.65 | 17% / 0% | 10.7 / 11.1 / 11.2 |
| DSC06116 | 100 | 30.3 | -2.5, 33.8, 0%, 1.21 / 1.84 | -1.8, 35.0, 0%, 1.14 / 1.72 | -1.6, 33.9, 0%, 1.29 / 1.94 | 0% / 0% | 8.4 / 9.0 / 8.8 |
| DSC06277 | 100 | 3.5 | +1.8, 7.9, 4%, 2.37 / 2.94 | +3.8, 13.2, 0%, 1.86 / 2.34 | +2.3, 8.4, 0%, 2.17 / 2.82 | 1% / 0% | 14.5 / 15.3 / 14.0 |
| DSC06685 | 1250 | 40.8 | -2.2, 40.6, 0%, 1.49 / 0.77 | -1.5, 41.5, 0%, 1.39 / 0.73 | -1.4, 41.2, 0%, 1.53 / 0.80 | 0% / 0% | 6.7 / 7.2 / 7.3 |
| DSC09195 | 3200 | 0.8 | +4.0, 0.2, 97%, 0.09 / 0.18 | +8.0, 5.4, 0%, 0.19 / 0.57 | +4.1, 1.5, 19%, 0.10 / 0.27 | 80% / 0% | 5.2 / 7.0 / 5.1 |
| DSC09857 | 3200 | 31.2 | +0.0, 32.0, 0%, 2.61 / 0.84 | +1.2, 33.4, 0%, 2.26 / 0.72 | +0.9, 32.7, 0%, 2.61 / 0.83 | 0% / 0% | 5.5 / 6.1 / 6.1 |
| _DSC2147 | 100 | 0.6 | -0.7, 0.2, 96%, 0.51 / 0.68 | +1.7, 3.2, 1%, 0.76 / 0.80 | +0.0, 0.7, 81%, 0.55 / 0.68 | 90% / 18% | 12.2 / 12.9 / 12.0 |
| _DSC2801 | 1250 | 22.8 | -2.7, 28.7, 0%, 1.51 / 0.81 | -2.0, 30.5, 0%, 1.29 / 0.69 | -1.8, 28.9, 0%, 1.51 / 0.81 | 0% / 0% | 8.3 / 8.9 / 8.5 |
| _DSC3245 | 500 | 25.3 | -1.9, 30.7, 0%, 2.63 / 1.26 | -1.2, 32.3, 0%, 2.37 / 1.16 | -1.0, 31.0, 0%, 2.70 / 1.30 | 0% / 0% | 7.9 / 8.4 / 8.6 |
| _DSC5380 | 100 | 15.6 | -3.9, 20.8, 9%, 3.70 / 1.89 | -3.2, 23.6, 0%, 3.26 / 1.65 | -2.9, 21.1, 2%, 3.74 / 1.89 | 6% / 0% | 14.5 / 14.5 / 14.1 |
| _DSC5416 | 100 | 30.7 | -3.2, 34.8, 0%, 2.95 / 2.26 | -2.8, 36.2, 0%, 2.78 / 2.15 | -2.2, 35.3, 0%, 3.06 / 2.33 | 0% / 0% | 11.3 / 11.8 / 12.1 |
| _DSC6952 | 100 | 15.0 | -7.1, 22.0, 0%, 2.15 / 0.94 | -6.4, 24.5, 0%, 1.93 / 0.85 | -6.2, 21.8, 0%, 2.25 / 0.98 | 0% / 0% | 16.7 / 16.4 / 15.9 |
| _DSC7179 | 100 | 0.5 | +0.9, 0.0, 100%, 0.09 / 0.16 | +3.6, 3.3, 0%, 0.36 / 0.36 | +1.4, 0.6, 89%, 0.15 / 0.19 | 99% / 1% | 4.3 / 5.9 / 4.3 |
| _DSC8809 | 100 | 1.1 | +5.0, 2.0, 27%, 0.51 / 0.79 | +8.8, 8.2, 0%, 0.55 / 0.82 | +5.6, 3.4, 1%, 0.41 / 0.61 | 9% / 0% | 9.2 / 11.8 / 8.7 |
| _DSC9128 | 500 | 6.8 | +0.5, 16.2, 0%, 1.32 / 0.60 | +1.8, 19.4, 0%, 1.10 / 0.48 | +1.0, 15.3, 0%, 1.37 / 0.59 | 0% / 0% | 12.6 / 12.7 / 11.6 |
| R0009941 | — | 1.1 | +1.3, 1.6, 50%, 0.55 / 0.38 | +2.9, 7.4, 0%, 0.50 / 0.37 | +2.0, 3.0, 0%, 0.43 / 0.31 | 9% / 0% | 11.2 / 12.2 / 11.1 |
| R0010329 | — | 15.3 | -0.8, 20.8, 7%, 4.12 / 4.38 | +1.5, 25.8, 0%, 3.32 / 3.20 | +1.2, 23.5, 0%, 3.84 / 3.83 | 5% / 0% | 11.5 / 12.3 / 11.9 |
| **mean of 24** | | 11.9 | -1.1 (mean of abs 2.7), 14.6, 27%, 1.80 / 1.33 | +0.5 (mean of abs 3.2), 18.2, 3%, 1.62 / 1.19 | -0.3 (mean of abs 2.4), 15.2, 14%, 1.76 / 1.29 | 21% / 5% | 10.0 / 10.6 / 9.9 |

- With the bias as it was, a quarter of the darkest 5% is black, and a fifth of it stays black after a lift of 2.5 EV (all of it on the four darkest frames). The neutral references are as dark there (L 0.3 to 3) but Lightroom can lift them.
- With the bias off nothing is black, and the darkest 5% sits 6.3 L above the neutral instead of 2.7: the grey, flat look of F14, on every dark photo and not only on DxO files.
- Looked at: `_DSC2147` (trees against the sky), `DSC09195` (hummingbird), `_DSC7179`, `DSC05946` and the eagle. Bias on: clean black silhouettes, and lifted they are flat black with coloured speckle at the edge. Bias off: a grey veil over the dark half of the frame. `DSC05946`'s darkest part is black in every version (nothing was recorded there).

**Decision.** One baseline for every RAW without a film: the bias off, and the same amount taken away as a soft toe in the hand-off, `Y → Y − t + t·exp(−Y / t)` on the mean of the channels with the channels scaled together (`solbe-film --toe`). Above about 3 t that is exactly what the bias did; below, tones are pressed together but stay in order and above zero.
- `TOE = 0.009` in the hand-off's units (0.005 at 0 EV, between Apple's 3 and 5 units): the darkest 5% lands where it was with the bias on (+3.3 L over the neutral against +2.7) with half the black, and 5% instead of 21% black after the lift. Tried: 0.0036, 0.005, 0.007 at 0 EV and the shape `Y²/(Y + t)`, which lets go of the bias's level too slowly.
- `BASE_EV` 0.75 → 0.85, fitted on the 24 neutral references: mean ΔL −1.5 → −0.3, median of |ΔL| 2.8 → 1.8 (0.95 overshoots). The accepted finals, which are darker than neutral by intent, would put it at 0.78; the neutral is the target for a default.
- `DXO_EV = −0.1` for a DxO DNG. After: the DNG's default develop is 0.3 L from the RAW's in the middle of the frame, its darkest 5% 0.4 L (11 pairs; the worst is 1.3 L).
- The accepted recipes again (the engine builder's translation, no subject masks, at the accepted crop, ΔE and ΔL against the final), at `BASE_EV` 0.75 and 0.85 with the toe: Half Dome 5.0 / −0.5 and 4.9 / +0.9; the portrait 8.4 / −2.4 and 8.6 / −1.2; the eagle's DxO DNG 4.8 / −1.6 and 4.6 / −0.1 (it was 2.8 / +0.9 with the bias on and a black body, 5.3 to 5.9 / +5.3 with it off); the eagle's ARW 3.8 / −1.8 and 3.5 / −0.4. So 0.85 is no worse on the recipes, and the DxO eagle is back in brightness but not all the way in ΔE.
- Unchanged on purpose: version 1 edits and everything through a film decode as before (bias on for ARW and camera DNG, off for DxO's DNG), so a film on a DxO DNG still starts from slightly more open shadows than the same film on its RAW.
- Costs: version 2 edits made before this open 0.1 EV brighter with slightly different deep shadows. Lifted by several stops, a shadow now shows its noise where it used to be black, and a DxO DNG's deepest shadows have less separation than with the bias simply off (second row of `baseline-lifted.jpg`).
- Not done: a toe that follows ISO or the measured noise floor; removing the RAW's vignetting to match DxO's.
## White balance stays in the decoder (2026-12-31, tools builder)

Asked: can LightCraft's white balance on the scene-light hand-off give what Apple's decoder gives, so that the slider is as fast as the other tools? Tolerance: mean ΔE76 at most 1.0 and p95 at most 2.0 over the slider's useful range. Method: the decoder's result for a shift, against LightCraft's `wb` (custom temp and tint, searched for the best match per photo and per shift, so a formula can only do worse) on the as-shot hand-off; 1800 px renders compared at 600 px.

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
