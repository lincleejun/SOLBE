# Engine evaluation: solbe-film and LightCraft on the same photos

2026-12-30. Evaluator's facts for the owner's decision. Nothing was integrated. LightCraft checkout `c66014e6` (0.11.0, upstream 2026-10-22), built unmodified into a scratch target; `git status` there is still clean. Marks: **[run]** = I ran it and looked at or measured the output, **[src]** = read in source or docs only.

## Short answer

**Yes for the global work, no for the two things the animal photos depend on.**

- LightCraft, headless, today, does every global operation in the accepted recipes: whites, blacks, point curve, HSL, colour grading, clarity, dehaze, B&W mix, vignette, crop, linear / radial / luminance masks, spot removal, and a develop path with no film. The accepted recipes are already in that vocabulary (`versions.json` holds `Exposure2012`, `ToneCurvePV2012`, `HueAdjustmentGreen` …), and they map one to one onto LightCraft settings. [run]
- With the recipe's own numbers the portrait is close to the accepted final; Half Dome needs a different exposure and blue handling (LightCraft's default look is brighter with a paler sky) and then is close. Sharpness at 100% equals or beats the accepted files at ISO 100. [run]
- **Subject mask (95% of accepted edits): not usable.** Without the SAM 3 weights (3.4 GB, Meta's SAM License, not installed, no default download mirror) `subject` / `background` are a saliency heuristic. On the eagle it selected a halo around the bird and left the bird out. `sky` is a heuristic too and spills onto bright granite. [run] An external matte can be injected, see below. [run]
- **Denoise (every animal RAW): not good enough.** On three ISO 3200–4000 ARWs LightCraft's decode is 1.5–2.6 times noisier than Apple's at matched brightness, the lifted eagle turns grey-purple, and the manual noise sliders either leave it or smear it. AI Denoise needs a model that is not installed. Fed the DxO DNG instead, LightCraft matches the accepted eagle. [run]
- Sony HIF does not open (4:2:2 HEIF unsupported, even in the optional HEIF build). [run] The lens-profile switch did nothing on these files; LightCraft applies Sony's embedded corrections on two other bodies only, not the A7 IV. [run, src]
- It is fast and it stays alive: 0.14–0.17 s per 1800 px render in a persistent process, 0.55 s for a 33 MP JPEG. [run]

## Operations: findings table × both engines

| Operation (share of accepted edits) | solbe-film today | LightCraft today |
|---|---|---|
| Shadows, highlights, contrast (100%) | works (Core Image, on the finished picture) [src] | works, on scene light [run] |
| Whites, blacks (100%) | missing | works [run] |
| Tone curve (100%) | missing | works: point curve per channel + parametric [run] |
| Subject mask (95%) | missing | **heuristic unusable** [run]; real one needs SAM 3 weights [src]; external matte via `seg` works [run] |
| Vibrance (76%) | works | works [run] |
| Colour grading (76%) | missing | works: shadows / mids / highlights / global wheels [run] |
| HSL per colour (72%) | missing | works: 8 bands + point colour [run] |
| Clarity (46%) | missing | works, also texture [run] |
| Background mask (27%) | missing | inverse of the subject heuristic, same problem [run] |
| Dehaze (23%) | missing | works [run] |
| B&W with channel mix (23%) | bw only | works: 8-band mix [run] |
| Sky mask (19%) | missing | partly: heuristic, spills onto bright rock; `linear ∩ sky` was usable on Half Dome [run] |
| Level the horizon (21%) | works | works (`crop.set angle`); `crop.autoStraighten` found no lines on Half Dome [run] |
| Linear gradient (8%) | missing | works; also radial, luminance range, colour range, brush, add / subtract / intersect [run] |
| Spot removal (6%) | missing | works: `spot.add` heal / clone / fill; fill removed a small cloud cleanly [run]. `spot.findDust` added 60 "dust" spots on an ISO 100 landscape: most likely false positives [run] |
| Denoise before editing (all animals) | none of its own; Apple's decode is cleaner at its defaults [run]; a `raw.noiseReduction` parameter exists, default 0 [run: `--dump-params`] | noisier decode; manual sliders: weak at 50, smeared at 100 [run]; AI Denoise: no model installed, refused [run] |
| Develop without film (F8) | only `--no-film`, a diagnostic decode without a tone curve | this is what it is [run] |
| Highlight recovery (F5) | finish `highlights` only | exposure −1 with `highlights` and `whites` at −100 brings the far hills from 206 to 146 with tone kept [run] |
| Lens corrections | no control; on the 28 mm frame its geometry equals the camera JPEG's at all four corners (0 px at 1800 px) [run] | same geometry as the camera JPEG and solbe-film on that frame [run]. `optics.lens_profile` on vs off: 0.0 on the Tamron 28-200, 0.1–0.2 / 255 on Sony 200-600, 70-200 GM II, Ricoh [run]. Sony's embedded distortion table is applied on the A7R IVA and A7CR only; shading and CA are decoded, never applied [src]. A lensfun database can be supplied with `LIGHTCRAFT_LENSFUN_DIR` [src, not tested] |
| Film stocks, print, scan, grain, halation | works (20 stocks) | four profiles in a "Film" group and a grain slider [run: `profiles.list`]; looks, not a film simulation |

The solbe-film column is the findings table plus `main.swift`; I did not re-test its existing tools. The portrait's sky is clipped in the RAW itself (flat grey with zero variation at −3 EV in both engines; 10.7% of the default render is at 255), so no engine recovers it; the accepted crop removes it. [run]

## Headless use [run unless marked]

- `lightcraft-cli render IN -o OUT --set light.exposure=0.5 --settings edit.json --size 1800 --opt colorSpace=displayP3 --opt bitDepth=16`: one RAW plus adjustments to one file. `--set` takes numbers only; masks, curves, spots, crop go through `--settings` (a partial settings JSON, a `.lcpreset`, or a Lightroom XMP preset [src]) or through commands.
- `lightcraft-cli run --import IN CMD key=value … --script -`: 371 commands (`develop.merge`, `develop.curve`, `mask.add`, `mask.adjust`, `spot.add`, `crop.set`, `app.export` …), one JSON line each with `ms`. It reads the whole script before starting [src], so it is a batch, not a live channel.
- `lightcraft-cli mcp [FILES]`: JSON-RPC over stdio, one process kept alive, hand-written, no async runtime [src]. 17 helper tools with `--compact`; `command_run {id, params}` reaches every command. This is what a daemon would hold open. The GUI can also be driven on a loopback port (`lightcraft --control 7980`) [src, not run: no GUI was started].
- State: `LIGHTCRAFT_CONFIG_DIR` moves the settings folder (used for every run here; `~/Library/Application Support/LightCraft` and `~/Pictures/LightCraft Library` are untouched). Without `--library` nothing is persisted.
- Output, run: sRGB JPEG and PNG, 16-bit TIFF in sRGB and Display P3 (profile embedded), 32-bit float linear Rec. 2020 TIFF, 16-bit float linear DNG, long edge or full size. Listed in the help, not run: WebP, AVIF, JPEG XL, PSD, Adobe RGB, ProPhoto, 10-bit AVIF, short edge / percent / megapixels.
- Stored edit: `develop.get` returns the whole edit as about 4 KB of JSON (27 sections, masks and spots included). Round trip: that JSON saved to a file and given to a new process with `render --settings` produced a pixel-identical image (curve, crop, intersect mask, spot; max difference 0); merging it twice leaves one mask, so it replaces. `--opt format=original` writes an XMP sidecar next to a copy.
- Build: `cargo build --release --locked -p lightcraft-cli`, 1 min 10 s, no network needed (all crates were in the local cache), 62 MB binary. Depends on a git crate `storytold/craft-libs` and pulls in the egui UI crate even for the CLI [src].

## Files [run]

| File | Result |
|---|---|
| Sony A7 IV ARW, lossless compressed (all 22 in `verify-24`) | decodes from sensor data (sharper than the embedded JPEG; no `previewOnly`) |
| A7 IV ARW, lossy compressed (3 from `/Volumes/Media/bird`) and uncompressed (2) | decode |
| Ricoh GR IIIx DNG (2) | decode |
| DxO linear DNG (2) | decode; dark curved edge visible at the frame border on one |
| Sony HIF `DSC04767.HIF` | default build: "HEIC/HEIF support isn't included"; `--features heif` build: "4:2:2 and 4:4:4 HEIF images … can't be decoded yet" |
| Phone HEIC (OnePlus) | opens only in the `--features heif` build (not default, HEVC patents) |

## Speed, DSC05735.ARW, 33 MP, M4 Max [run]

| | 1800 px | full size |
|---|---:|---:|
| LightCraft, new process each time, default edit | 0.19–0.20 s (0.59 s the first time the file was read) | 0.6 s JPEG, 1.4 s 16-bit TIFF |
| LightCraft, inside one `run` process, with clarity + dehaze + 2 masks + NR | 0.17–0.20 s | 1.3–1.5 s JPEG, 2.8 s 16-bit TIFF |
| LightCraft, kept alive (MCP), light edit, after a slider change | 0.14–0.17 s | 0.55 s JPEG |
| solbe-film `--no-film` | 0.45–0.53 s | 0.8 s |
| solbe-film with film | 0.8 s | 2.9 s |

## Pictures

- `evidence/engine-neutral.jpg`: solbe-film `--no-film --no-auto-exposure` | LightCraft default | camera JPEG. solbe-film's is Apple's linear decode, dark and without a curve. LightCraft's has a tone curve and sits between it and the camera JPEG in brightness, but its skies are paler and greyer than both (Half Dome). Geometry is the same in all three. Skin and foliage look real in both. Neither is a finished "natural" picture.
- `evidence/engine-eagle.jpg` (F1, F2): accepted | LightCraft from the ARW | LightCraft from the DxO DNG, with 100% crops. From the DxO DNG with the recipe's numbers plus a `radial ∩ luminance` mask on the bird (+0.9 EV, shadows +40) it is the accepted picture: feather detail, white head, yellow beak; the head is a little warmer. From the ARW it fails: speckled, the body grey-purple, the beak soft, at NR 80 / 90.
- `evidence/engine-eagle-noise.jpg`: a flat patch at 100% from three high-ISO ARWs, LightCraft | LightCraft NR 50 / 50 | solbe-film, sharpening off, brightness matched. High-pass sd, R / G / B: eagle ISO 3200 (crop mode) 30.5 / 6.8 / 11.3 against Apple's 11.6 / 5.2 / 5.2; phoebe ISO 4000 30.2 / 12.9 / 20.7 against 18.0 / 7.5 / 7.7; thrush ISO 3200 17.0 / 10.9 / 14.3 against 10.2 / 5.9 / 7.0. NR 50 closes about a third of the gap; NR 100 flattens it (2.2) and smears detail. LightCraft's noise is fine per-pixel colour speckle, worst in red; the DxO DNG measured 1.1.
- `evidence/engine-heuristic-masks.jpg`: `subject`, `sky`, `background` each pushed +2.5 to +3 EV. The eagle is outside its own subject mask.
- `evidence/engine-halfdome-portrait.jpg` (F3, F4, F5, F6): accepted | LightCraft. Half Dome with the recipe's numbers came out clearly too bright with a washed sky; tuned (exposure −0.75, highlights −50, shadows +35, blue saturation +20 / luminance −15, dehaze 12, `linear ∩ sky` −0.5 EV) the foreground trees keep detail and the sky holds. Still different: rock is cooler than the accepted warm granite and valley shadows are bluer. Portrait with the recipe's numbers plus two radial masks: far hills hold, greens are pulled back without moving skin; skin is a touch redder and more contrasty than accepted.
- `evidence/engine-100pct.jpg`: 100% crops, accepted | LightCraft. Rock detail slightly crisper in LightCraft, hair equal.
- `evidence/engine-handoff.jpg`: option (b), below.

## How the two could fit together

**(a) solbe-film only, add the missing tools (Core Image / Vision).**
- Daemon calls: as today. Stored edit: today's look plus new keys.
- Cost: every "missing" row above has to be written: whites / blacks / curve / HSL / grading are small Core Image or LUT work; clarity, dehaze, spot removal and a real denoise are each a piece of image processing; masks need Vision (person and saliency are built in, sky and animals less so) and a compositing step. A neutral develop path needs a tone curve and look that does not exist yet (`--no-film` is a diagnostic). Each tool then has to match what the accepted recipes mean by the same number.
- Keeps: one engine, Apple's decode (cleaner at ISO 3200–4000, opens HIF), GPLv3 with no new dependency. Stays macOS only and 0.8 s per render unless made persistent.
- Measured support: Apple's decode is the cleaner starting point for animals (red-channel noise 1.7–2.6 times lower on three files).

**(b) LightCraft develops, solbe-film is an optional film stage after it.**
- Daemon calls: a kept-alive `lightcraft-cli mcp` for develop; for film, LightCraft exports a float TIFF and `solbe-film that.tif --film …` runs as today.
- Stored edit: `{develop: <LightCraft settings JSON, about 4 KB>, film: <today's look> | null}`. The three recipes I converted mapped field for field (`py/lc.py: crs_to_steps`); the other 44 use the same fields.
- Hand-off, measured: a 32-bit float linear Rec. 2020 TIFF with `develop.hdr enabled` + `hdr=true` carries highlights above 1.0 (max 6.96, 12.7% of pixels above 1.0) and solbe-film reads them: at −3 EV the sky decodes to 0.875 from the HDR TIFF against 0.389 from the SDR one. Through the **linear DNG the same highlights came out clipped at 1.0** (0.388; I did not find out which side clips), so use TIFF. [run]
- Catch: the TIFF is not scene light. LightCraft has already applied its look and tone curve, brighter than Apple's decode. Fed as is, film comes out washed; with exposure −1.4 in LightCraft (found by eye) the film result is close to solbe-film's direct one (`engine-handoff.jpg`), a little cooler and more contrasty. A clean version needs a pre-tone-curve export from LightCraft, which the CLI does not offer; the pipeline is scene-linear Rec. 2020 inside [src], so it is a change to LightCraft's code (allowed: MIT / Apache code may go into this GPLv3 fork).
- Cost in time: full size about 2.2 s for the float TIFF + 2 s for solbe-film to read and develop it, against 2.9 s today; previews 0.2 s + 0.8 s.
- What breaks: the subject mask and denoise gaps come along. Both have a measured way round: a matte made elsewhere (Vision, or filmlab's own) goes in as `mask.add {kind: "object", seg: {side, data}}` (288 × 288 logits, deflate, base64) and rendered correctly with no model [run]; denoise can stay "DxO DNG in", which LightCraft opens. HIF still needs Apple's decoder. Two engines to keep in step; LightCraft is alpha and upstream has not moved since October.

**(c) LightCraft only.**
- Daemon calls and stored edit as in (b), without the film half.
- Loses the film simulation, which is what filmlab is. Loses Apple's decode: noisier high-ISO files, no HIF. Gains cross-platform and one fast engine.
- Licence: fine in this direction; nothing of solbe-film's GPL code may go back upstream.

## What I could not do, and why

- **SAM 3 masks (Object / Describe) and AI Denoise**: the weights are not installed and I was told not to download any. Both are judged from source and docs only. They are the two features that would change the answer for animal photos.
- **Lens profiles from a lensfun database**: no database on this machine; not downloaded. Vignetting and CA were not compared between the engines, only geometry.
- **GUI control channel** (`lightcraft --control`): not started, to stay away from the owner's catalog.
- **The Lightroom XMP preset route** (`--settings x.xmp`): I mapped the recipes to settings JSON by hand instead; the XMP reader exists [src] and calls itself a best-effort approximation.
- The accepted finals were rendered by another raw converter, so "same numbers" was never expected to give the same pixels; I tuned by eye for a few minutes per photo, not to convergence. The eagle's recipe white balance (11352 K) was left at as-shot.
- Timings are single runs on a warm file cache unless marked; no memory measurements.

Scratch (scripts, all renders, both builds): `/private/tmp/claude-501/s/374900382055/scratchpad/agents/engine/` (`py/lc.py` drives the CLI, `py/sheet.py` makes the colour-managed sheets, `py/ftiff.py` reads float TIFF).
