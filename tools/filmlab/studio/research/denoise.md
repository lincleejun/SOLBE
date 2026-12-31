# Denoise for filmlab (finding F2)

Prototype study, 2026-12-30. Nothing here is built into the tool. Scripts and outputs: `/private/tmp/claude-501/s/374900382055/scratchpad/agents/denoise/` (`probe.swift`, `m.py`, `align.py`, `chroma.py`).

Built on 2026-12-31 as `lab/dxo.py` (recommendation 2 below; see the README, 高质量降噪). Measured then with the real application through the daemon: 16.3 s for the 14 MP eagle, 22.8 and 22.3 s for two 33 MP frames, one start of PureRAW per photo, including the copy, EXIF and laying the two frames over each other. What this note guessed about the frame was too simple: DxO does not only cut the frame, it scales the picture by up to 2% (factor 0.98 to 1.00 on 11 pairs), so the mapping is measured per photo.

## Recommendation

1. **Default, every RAW: turn on Apple's decoder noise reduction, which filmlab currently forces to 0.** Apple's own default for these files is luminance 0.34–0.50 (rises with ISO), colour 0.5, sharpness 1.0; filmlab sets all of them to 0, so it shows more noise than any other Apple-based viewer.
   - Colour NR on at every ISO (0.5 or higher). Measured at ISO 100, 500, 1250 and 3200: colour noise falls 5–40×, feather detail does not move, eye and feathers look the same at 100%.
   - Luminance NR 0.3 from ISO 800 up, 0 below. Do not go above 0.6; 1.0 smears the eagle's head into paint.
   - After the film stage with 135 grain on, the grain is larger than the sensor noise (table 3): 0.3 removes the blotchy colour mottle that NR 0 leaves under the grain, and 0.6 adds nothing visible. **Denoise alone will not give a clean sky while 135 grain is on a cropped frame; that part of F2 is really F9.**
   - Today `raw.noiseReduction` drives both amounts with one number. Until the Swift side splits it (two fields in `ProRAWDecodeParams`, lines 746–751 of `ProRAWDecoder.swift`), use the single value **0.3 at ISO >= 800** and 0 below. With the split: colour 0.5 always, luminance by ISO.
   - Cost: decode goes from 0.4 s to 0.6 s inside a 2.9 s full 33 MP film render. No GUI, no extra process.
2. **Optional high-quality path: DxO PureRAW, as a background job that swaps the photo's source to the DxO DNG.** It is in a different class: at ISO 3200 it shows the eagle's iris and feather strands where every Apple setting shows a soft head, and it is clearly sharper even at ISO 500. Offer it per photo or per selection ("高质量降噪"), and by the owner's earlier rule suggest it for animals and for ISO >= 1600.
3. **Nothing else is worth building.** `CINoiseReduction`, a chroma blur, and ffmpeg `nlmeans` are all worse than the decoder's own NR; lightcraft's denoiser cannot run here (no weights).

### How it fits the daemon

- `raw.noiseReduction` is already in `SCHEMA` (`filmlabd.py` line 45, default 0), goes into the `--params` file through `patch_file`, and is part of `render_key`, so cached previews are already keyed by it. `meta.iso` is already read at import (line 229).
- Add an ISO-derived default: when a look has no `raw.noiseReduction`, resolve it from `meta.iso` **before** `render_key`, so a later change of the rule cannot serve stale cache. The slider shows the resolved value; the user can still set 0.
- The "original" render (`command()` with no look) passes no `--params`, so the before-image stays noisy. Give it the same resolved value.
- DxO job: one at a time. The owner's note that DxO does not slow other work was measured against Lightroom, not against `solbe-film` Metal renders, so whether it can run outside the `gpu` semaphore is untested. Start it exactly as `prepare.denoise` in `~/workspace/personal/bird/BirdPipeline/prepare.py` does (`open -W -n -b <PureRAW> --args --as-lightroom-last-settings-plugin --lr-version=… --batch-file=…`), with `fineart.py`'s guards: refuse when PureRAW is already open, give up on a file after 70 s of silence, copy the RAW into a job folder first so the DNG never lands beside the original. Two side effects of that launch mode, from the code's own comments: it uses whatever settings PureRAW used last, and DxO's Lightroom import plug-in then adds the DNGs to the Lightroom catalog. Store the DNG path on the photo row; render from it when present.
- The DxO DNG must be cropped at decode. In filmlab's decode of three DxO DNGs (two 33 MP, one 14 MP) the outer row or column is at 10–55% brightness and the rim is back to level within 4–8 px on all four sides. findings.md says 18 px; cropping 18 px covers what I measured.
- The DNG is lens-corrected and 6938 px wide where the ARW is 7008 (content shifted by about −36, +3…12 px), so a crop saved as fractions moves slightly when the source is swapped.
- On a DxO DNG the decoder reports NR, sharpness and detail as unsupported, so the RAW 降噪 slider does nothing there. Hide or grey it.

### What the user sees

- By default nothing new: high-ISO photos simply open cleaner, and the RAW 降噪 slider sits at 0.3 instead of 0.
- For DxO: a job in the existing event stream ("DxO 降噪 3/12", about 10–13 s per photo by the owner's notes). The photo stays usable with the Apple NR render meanwhile and re-renders when its DNG arrives. A small "DxO" badge on the thumbnail; a clear message when PureRAW is open or a file hung.
- PureRAW is a GUI app started with `open`; whether its window shows or takes focus I did not observe. It is a batch tool, not a silent library.

## Measures

All on the decoded picture before the film (`--no-film --no-auto-exposure`, 16-bit PNG, converted to linear light), so they are comparable between files of different brightness.
- **Y noise %**: std of luminance in a flat background patch after subtracting its 4 px Gaussian local mean, ÷ patch mean.
- **C noise %**: std of R−Y and B−Y (combined) after subtracting their 8 px local mean, ÷ mean luminance.
- **detail %**: energy between 0.5 and 4 px on a feather patch, minus the flat patch's energy in the same band (scaled as shot noise to the feather patch's brightness), ÷ patch mean. Higher is more real detail.
- **fine/med**: the owner's ratio (0.5–1.5 px band ÷ 1.5–4 px band on the feather patch). It counts noise as fine detail, so NR 0 "wins"; shown only for continuity.

## Table 1. Candidates on DSC00176 (bald eagle, ISO 3200, 14 MP crop-mode frame, 2.6 EV underexposed)

| Candidate | Y noise | C noise | fine/med | detail | Time | 100% crop, my judgement |
|---|---|---|---|---|---|---|
| Apple NR 0 (filmlab today) | 9.69 | 27.3 | 1.16 | 4.21 | decode 0.4 s (33 MP) | Coloured speckle everywhere; red and magenta dots in the black body after film |
| Apple NR 0.3 | 5.91 | 2.61 | 0.92 | 4.88 | +0.2 s | Colour speckle gone, fine even grain left, head soft but honest |
| Apple NR 0.6 | 4.65 | 0.89 | 0.83 | 4.77 | +0.2 s | Slightly smoother and softer than 0.3; not plastic |
| Apple NR 1.0 | 0.36 | 0.18 | 0.41 | 4.25 | +0.2 s | **Fail**: watercolour, eye is a blob |
| Apple colour 1, luminance 0 | 7.06 | 1.25 | 1.01 | 4.84 | same | Grainy like film, no colour noise, nothing lost |
| Apple colour 1, luminance 0.3 | 5.86 | 1.05 | 0.92 | 4.82 | same | Best Apple setting; same look as 0.3 with cleaner colour |
| Apple's own defaults (lum 0.50, col 0.5, sharpness 1) | 7.60 | 1.47 | 1.21 | 5.28 | same | Sharpening brings the noise back up |
| Same, decoder version 7 (lum 0.5, col 1) | 6.35 | 1.22 | 0.92 | 5.00 | same | No better than version 8 (5.05 / 0.91 / 0.86 / 4.78) |
| `CINoiseReduction` 0.02 after decode | 5.19 | 17.5 | 0.60 | 4.08 | about decode time | Blurs luminance, leaves colour blotches. Worse than the decoder |
| Chroma Gaussian 8 px after decode (torch, MPS) | 9.84 | 1.80 | 1.15 | 3.97 | 0.3–0.8 s (14 MP) | Equals Apple colour NR. Useful only for files the decoder cannot denoise (JPEG, TIFF) |
| ffmpeg `nlmeans` s=3 | 1.86 | 8.71 | 0.36 | 3.99 | 9.4 s CPU (14 MP) | **Fail**: plastic, colour blotches remain |
| Apple colour 1 + `nlmeans` s=3 | 1.37 | 1.07 | 0.34 | 3.84 | +5 s | **Fail**: smooth and waxy, feather edges melt |
| ffmpeg `vaguedenoiser`, `bm3d` | 5.65 / no effect | 20.0 | 0.74 | 4.34 | 4–8 s | Not competitive at the settings tried |
| **DxO PureRAW 6 DNG** (existing file) | 2.49 | 0.29 | 0.52 | **6.70** | 10.5–12.5 s per photo (owner's notes) + 2.3 s render | Clean sky, iris and pupil visible, feather strands on the neck. The only one that passes "eyes and feathers clear at 100%" on this photo |
| lightcraft `denoise` | — | — | — | — | docs: 15 ms per 512 tile on GPU | Not run: no weights on this machine, none bundled, the one offered model (RawNIND) is GPL-3.0 |

## Table 2. Other photos (Y noise / C noise / detail)

| Photo | ISO | NR 0 | NR 0.3 | NR 0.6 | DxO |
|---|---|---|---|---|---|
| DSC01643 tanager, 33 MP | 3200 | 3.09 / 9.45 / 5.86 | 1.94 / 0.95 / 5.91 | 1.52 / 0.28 / 5.78 | 0.93 / 0.23 / 14.8 |
| DSC09195 hummingbird, dark, 33 MP | 3200 | 17.3 / 52.7 / 14.6 | 11.1 / 4.74 / 14.6 | 8.88 / 2.19 / 14.4 | 4.23 / 0.96 / 25.5 |
| _DSC2801 phoebe | 1250 | 2.88 / 8.32 / 12.3 | 1.78 / 1.29 / 12.4 | 1.47 / 0.65 / 12.4 | 0.72 / 0.28 / 20.4 |
| _DSC3245 killdeer (background is blurred grass, so noise is overstated) | 500 | 2.55 / 5.46 / 5.53 | 2.09 / 2.39 / 5.51 | 1.76 / 1.23 / 5.47 | 1.02 / 0.47 / 9.07 |
| DSC04434 gull, colour NR only | 100 | 0.83 / 2.09 / 3.03 | colour 1: 0.72 / 0.16 / 3.03 | | |

Apple NR up to 0.6 never lowered measured feather detail by more than 2%; in the crops 0.6 is a little softer on the tanager's face, 0.3 is not. DxO's detail figure is 1.6–2.5× higher on every photo. That gap is not only denoise: DxO also applies lens-specific sharpening, while filmlab sets the decoder's sharpness and detail to 0.

## Table 3. After the film (eagle, Portra 400 → Endura, 135, auto exposure +2.58 EV as the daemon renders it), measured on the output

| | grain on: Y / C noise | grain off: Y / C noise | 100% crop |
|---|---|---|---|
| NR 0 | 13.2 / 36.5 | 6.15 / 17.9 | Grain plus blotchy colour mottle; red dots in the black body |
| NR 0.3 | 12.6 / 32.5 | 4.56 / 2.60 | Even grain, no mottle; head soft |
| NR 0.6 | 12.3 / 32.5 | 3.58 / 1.75 | Same as 0.3 under grain |
| DxO DNG | 11.6 / 31.8 | 1.42 / 0.73 | Just as grainy with grain on; eye and neck feathers still read through it |
| DxO DNG, 645 format | 8.37 / 22.6 | — | |

The 135 grain alone is about 11.6 / 32 on this 14 MP frame, twice the sensor noise of the undenoised file. Evidence: `studio/evidence/denoise-eagle-decode.jpg` (before film), `denoise-eagle-film-grain.jpg` (this table), `denoise-other-birds.jpg` (table 2).

## Other things found

- **RAW 9 is not available here.** On macOS 26.6 `CIRAWFilter.supportedDecoderVersions` is `7, 8` for ARW and `6.dng, 7.dng, 8.dng` for DNG. The code's RAW 9 path (Neural Engine demosaic and denoise) is gated on macOS 27; it could change this picture and should be re-measured then.
- **Sharpening is zeroed on purpose, without a stated reason.** `prepareRAWFilterCIImage` sets `sharpnessAmount` and `detailAmount` to 0 for every render decode, unchanged since the first commit; the film pipeline has its own scanner sharpening. Turning Apple's sharpness to 1 on the tanager raised detail 5.89 → 7.99 and Y noise 1.92 → 3.01 and still looked far softer than DxO. Soft feathers are a separate problem from noise.
- **The DxO DNG of the eagle decodes with a pure black body in filmlab**: 99% of pixels in a 200 px body patch are exactly 0 (38% in the ARW at NR 0, where faint shoulder feathers are visible when pushed). This may be part of finding F1. Decoder versions 6.dng, 7.dng and 8.dng all give the same zeros, so it is probably in the file or in how its black level is read, not one decoder version; I could not read the DNG's raw samples to settle it.
- The decoder's lens correction is on by default for ARW and filmlab leaves it on.
- A decoded 16-bit PNG fed back into `solbe-film` does not give exactly the direct result (Y noise 0.90 against 0.70 without grain), so a post-decode filter as a separate step would also change colour handling slightly.

## Not tested, and unsure

- **DxO was not run.** Its time (10.5 s, later 12.5 s per photo, one at a time, Neural Engine), the hang on one file, and that it runs beside other renders are from `decisions.md` entries 2, 3, 32, 36, not from me. I only decoded existing DNGs.
- No file above ISO 3200, no camera other than the ILCE-7M4, no ProRAW or compressed-RAW. The ISO 800 threshold sits between my measured points (500 and 1250) and is a judgement. Noise followed exposure more than ISO (two ISO 3200 files: 3.1% and 17.3%), so a rule based on measured noise would be better than one based on ISO.
- The detail measure's noise correction assumes shot noise and is only a guide after strong NR; I ranked by the crops where numbers and crops disagreed (`nlmeans`).
- The first render of a DxO DNG took 13.8 s (cold read of a 103 MB file from the external volume), 2.3 s after that.
- Timings are single warm runs on an otherwise busy machine. `CINoiseReduction` time could not be separated from PNG writing in my probe.
- Whether white balance shift (`wb.*`) still works on the DxO linear DNG was not checked.
- Lightroom's and Photoshop's AI Denoise and DxO PhotoLab 9 are installed but have no command line I could use without driving a GUI; not tested.
- ffmpeg `bm3d` and `nlmeans` were tried at one or two settings each, in display-encoded space; a tuned run might do better, but both are 5–20 s per 33 MP on CPU.
