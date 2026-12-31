# Masks: where they come from and where to apply them

Research and prototype for findings F1 and F4, 2026-12-30. Everything below was run on this Mac (M4 Max, macOS 26.6.2) unless marked **[doc]** (read, not run). Scripts and outputs: `/private/tmp/claude-501/s/374900382055/scratchpad/agents/masks/` (`vmask.swift`, `mulmask.swift`, `run.py`, `lib.py`). Nothing was downloaded.

## Recommendation

1. **Subject (and background = 1 − subject): Apple Vision `VNGenerateForegroundInstanceMaskRequest`, run twice.** Pass 1 on a 2048 px copy of the whole frame finds the instance and its box. Pass 2 runs on a full-resolution crop of that box plus 20% margin. The model's mask is only 512 × 512 whatever the input, so pass 1 alone gives a blob on a bird that fills 2% of the frame; pass 2 gives the outline of wing tips and beak. It found the right subject on all four subject photos, with nothing to install.
2. **Person: `VNGeneratePersonSegmentationRequest` (`.accurate`), also on the pass-2 crop.** Its matte has partial values on loose hair; the foreground-instance mask draws a smooth line round the whole cloud of hair, so the background seen between strands is lit with the hair. Use it when Vision finds a person, else fall back to subject.
3. **Sky: no model on this machine gives a sky mask.** Use a linear gradient multiplied by a soft blue colour range. It held the Half Dome outline and left clouds alone, but it also takes blue haze on distant ridges. A real sky mask needs a model that is not on this machine (SAM 3 weights); that is the owner's decision.
4. **Edge: pull the mask inward, do not grow or guided-filter it.** `clip(2·blur(m, r) − 1, 0, 1)` with r ≈ 0.13% of the long edge (6 px at 4608, 8 px at 7008) for subject; half that for the person matte. The soft edge then ends at the model's outline and never reaches the background, which is what removes the bright rim. A guided filter on the photo made the rim worse on the ISO 3200 eagle (it follows noise).
5. **Where to apply: before the film for exposure, in the finishing stage for the rest.** Multiply the decoded linear buffer by `2^(ev · mask)` between RAW decode and the film (option c). On the eagle this gave the same picture as blending two renders (option b): same brightness, same grain, no seam, no rim. It needs one render where (b) needs two, so it is the one to build. Local saturation, contrast, shadows and highlights go through the same mask in the finishing stage (option a), kept small: exposure done there coarsens grain inside the mask (numbers below). Keep (b) in mind only for local changes of film parameters.
6. **Compute masks from the plain decode, not from the film render.** Use `--no-film` with fixed settings: metered exposure, as-shot white balance, no user exposure. The mask then does not depend on the look, so it is computed once per photo and survives every slider change. (My runs fed Vision that decode with one more 1/2.2 gamma on top by mistake, so brighter than it should be; the film render as input gave nearly the same masks, IoU 0.97–0.98.) On Half Dome the film render gave no instance at all and the brightened decode gave one.
7. **The eagle's body cannot be lit by any mask today.** See "Blocked" below; this is a decode and denoise problem, not a mask problem.

### What the stored edit should contain

No bitmaps in the database. A mask is a recipe; the bitmap is a cache.

```json
"masks": [
  {"on": "subject", "pick": [0.41, 0.62], "invert": false, "choke": 0.0013, "algo": "vision-fg-2pass/1",
   "adj": {"ev": 0.5, "finish.shadows": 0.2}},
  {"on": "person",  "choke": 0.0006, "algo": "vision-person-2pass/1", "adj": {"ev": 0.25}},
  {"on": "linear",  "p0": [0.5, 0.20], "p1": [0.5, 0.45], "range": "blue", "adj": {"ev": -0.5}},
  {"on": "radial",  "box": [0.2, 0.3, 0.7, 0.9], "feather": 1.0, "invert": true, "adj": {"ev": -0.3}}
]
```

- All coordinates are fractions of the uncropped, unstraightened frame. The pre-film multiply happens in that frame; the finishing stage must turn the mask with `finish.angle` before using it, and crop comes after.
- `pick` is a point inside the wanted instance (omit for "all instances"). Do not store Vision's instance index.
- `choke` and gradient positions are fractions of the long edge, so preview and export agree.
- `algo` names the method and its version. Cache key: file path + size + mtime + the mask recipe without `adj` + `algo` + macOS build. Cache one 8-bit PNG per mask (the pass-2 crop and its box are enough) under `~/.cache/filmlab/masks/`. A macOS update can change Vision's model; the build in the key makes that a recompute, and the edit should say so when the outline moved.
- Always run pass 1 at 2048 px. At 1024 px the small bird's mask changed (IoU 0.84 against 2048), so the size must be fixed, not "whatever the preview is".

## Candidates by photo

Time is for one request on a 2048 px JPEG: first call in a process / later calls. The whole tool (four requests, twice) takes 0.45 s as a new process. Pass 2 costs 30–290 ms, growing with the crop. Edge judged at 100% with the subject lifted +1.0 to +1.5 EV, above the owner's 1.0 risk line.

| Candidate | Time | Eagle (2% of frame, dark on dark) | Portrait, backlit hair | Small bird on branch (0.75%) | Hummingbird (0.7%) | Half Dome |
|---|---|---|---|---|---|---|
| Vision foreground instance, pass 1 only | 110 / 20 ms + matte 22 / 10 ms | right subject; blob outline, clear bright halo round head and wing | right subject incl. jacket; smooth line round the loose hair, background between strands is lit | takes the perch with the bird in the film render (IoU 0.56 with pass 2) | faint glow past the wing | film render: nothing found; plain decode: selects the mountain |
| Vision foreground instance, two passes, raw | + 30–290 ms | follows beak and wing tips; 1–2 px light rim on the wing | faint light band above the head at ±0.7 EV | bird only; thin rim on the head | clean, motion-blurred wing stays soft | not useful |
| same, pulled inward 0.13% | + numpy 1–2 s (prototype) | **no rim found**; head edge soft like the original | no band | **no rim** | clean | – |
| same, guided filter r 12 | | worse: glow round the head, mask follows noise | not tried | not tried | not tried | – |
| Vision person segmentation, accurate | 90 / 45 ms; 360 ms on the big crop | – (no person) | **best of those tried**: strands have partial values and the background between them stays dark; pulled inward, the outermost loose strands fall outside and dim with the background | – | – | – |
| Vision attention saliency | 27 / 10 ms | a 68 × 68 blob | blob on the face | blob | blob | blob on the dome |
| Vision objectness saliency | 11 / 3 ms | coarse blocky shape | coarse person shape | selects the branch, not the bird | coarse | nothing |
| lightcraft Subject heuristic **[doc]** | – | centre ellipse × local contrast by its own source; not a subject mask, not run | | | | |
| lightcraft Sky heuristic (ported to numpy, 20 lines) | 0.5 s | – | – | – | – | a soft band over the top 60%: darkens the dome and ridges with the sky |
| lightcraft `segment` crate (SAM 3) | not run | needs `facebook/sam3` weights; none in `~/Library/Application Support/LightCraft/models/` or the Hugging Face cache | | | | |
| Bright-or-blue, connected to the top, guided filter | 8 s numpy | – | – | – | – | leaks onto sunlit granite: patches on the dome go dark |
| Linear gradient × blue range | < 1 s numpy | – | – | – | – | dome outline clean, clouds stay white; distant blue ridges are taken too |
| Linear gradient alone | – | – | – | – | – | no edge artefact; the top of the dome darkens with the sky |

Other things checked: `VNDetectHorizonRequest` returns an angle, not a mask. Vision has no sky request in the macOS 26 SDK; the sky matte in ImageIO is auxiliary data that only iPhone files carry. `GenerateIterativeSegmentationRequest` (click or box to segment) is in the SDK but marked macOS 27 and needs a downloadable asset: not available here. The same input gave a bit-identical mask twice. Film render against plain decode as input: pass-2 IoU 0.97–0.98 on all four.

Evidence: `masks-eagle-source.jpg` (pass 1, pass 2 raw, pulled inward, guided; +1.5 EV, 200%), `masks-small-birds.jpg`, `masks-portrait-hair.jpg` (loose hair at 100%; top: foreground mask, person matte, person matte pulled inward; bottom: each with subject +0.7 and background −0.7 EV), `masks-sky.jpg`.

## Where to apply: the eagle, grain on, Portra 400

Mask: two-pass foreground, pulled inward 6 px. Grain is the standard deviation of luminance minus a 3 px blur. Sky next to the bird is 0.031 in every case, so no approach changes the background.

| | +1 EV, white head | +2 EV, white head | +2 EV, dark body | At the outline (after ÷ before, +2 EV) |
|---|---|---|---|---|
| none | level 0.38, grain 0.032 | | level 0.057 | |
| (a) finishing stage | 0.53, grain 0.044 | 0.72, grain 0.059 | 0.108, a flat grey veil | 1.00 outside, rises to 1.88 over 12 px inside |
| (b) two renders, blended | 0.58, grain 0.033 | 0.75, grain 0.022 | 0.063 | 1.00–1.01 outside |
| (c) before the film | 0.575, grain 0.033 | 0.74, grain 0.024 | 0.073 | 1.00–1.01 outside |

- **No approach leaves a seam or a bright rim** with the pulled-in mask: the sky next to the outline is unchanged to within 1%, and I see none in the crops.
- **(a) changes the grain inside the mask.** On the head it grows 1.4× at +1 EV and 1.8× at +2 EV while the sky next to it stays at 0.031, so the head looks noisier than its surroundings. It also raises black to a flat grey with nothing in it. Use it for small moves only.
- **(b) and (c) give the same result** (mean difference 0.001 over the frame, 0.011 on the head at +2 EV). Grain gets finer as the head gets brighter, as film does. Both bring up the ISO 3200 noise in the body and in the feather band as red and magenta specks; that is F2, not the mask.
- Two renders with the same parameters are bit-identical, and the grain fields at 0 and +1 EV correlate 0.98. So blending (b) does not smooth the grain in the feather band; my worry about that was unfounded.
- (c) round trip: plain decode → 16-bit PNG → film matches RAW → film (mean difference 0.0005; identical with a zero mask). A whole-frame +1 EV done this way matches `--ev 1` to 0.006. My first version multiplied the display-encoded values and was about twice too strong; the numbers here are from the corrected one, which linearizes first.
- (b) and (c) lift everything in the mask equally: at +2 EV the white head is at 0.74 while the body has hardly moved. The owner's recipes already guard this ("white feathers must stay white"). The builder should weight the lift by darkness, or cap it where the decode is already bright. Not prototyped.
- Evidence: `masks-eagle-abc-grain.jpg` (top: head at +1 EV; bottom: wing at +2 EV; columns none, a, b, c; 200%).

## Blocked: the eagle's body (F1 on DSC00176)

`masks-eagle-black-body.jpg`. The accepted final shows feather detail in the body. In filmlab's decode there is none to lift:

- Original ARW at +4 EV: the body is red and green noise with no feather shapes. Lifting it gives red specks (bottom right of `masks-eagle-abc-grain.jpg`). This is F2 (denoise).
- DxO-denoised DNG (`fast-24c/dxo/`) at +4 and +6 EV through `solbe-film --no-film`: the body is exactly black while the sky is burnt out. `sips` on the same DNG shows faint body detail. So the solbe-film decode of this DNG clips the shadows to zero. This is a new finding and it has to be fixed before a subject mask can close F1 on this photo.
- With the mask as recommended, the head and beak do light up cleanly; the feet were not looked at closely.

## Not tested, and unsure

- Only five photos, one per case. No photo with two subjects, a subject cut by the frame edge, or a bird in flight against branches. `pick` (choosing one instance by a point) is designed, not run; every test photo had one instance.
- Backlit hair: on _DSC5416 the lit hair sits against dark hills, not against the bright ones, so the hardest case (dark hair on bright sky) was not seen.
- Option (c) went through a 16-bit display-encoded PNG, which clips below 0 and above 1. In the tool the multiply should be done on the float buffer in memory. Exposure only; local white balance before the film was not tried. On the DxO DNG, (c) was only run with the first, too-strong version; the body stayed black even so.
- Option (a) was done in numpy (gamma 2.2, multiply, re-encode), not with the Core Image filters of the finishing stage. Darkening a background in (a) was not measured; I expect grain to shrink there by the same rule.
- All timing of the edge step is numpy on 14–33 MP and is far too slow (1–8 s); in Core Image or Metal it is a blur. Not measured.
- The mask covers the sliver of sky between two wing feathers of the eagle, and it brightens with the bird (visible in the wing crops). Thin parts such as legs were not checked after pulling the mask inward. Nothing was judged at the owner's usual +0.25, only at +1.0 and above.
- Whether a mask made on one macOS version matches the next is unknown; hence the build in the cache key.
- lightcraft's Subject heuristic and its SAM 3 timings (3 s per photo on an M4 Pro, 35 ms per click) are from its source and `docs/ai-masks.md` **[doc]**.
- The owner has not seen any of these images. "No rim" is my reading at 100–200%, not his.
