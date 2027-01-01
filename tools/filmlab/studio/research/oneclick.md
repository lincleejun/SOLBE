# 一键出图: rules from the accepted work, and how close they get

2026-12-31. Builder of scenario S2. Everything below was run on a private daemon; `studio/oneclick_fit.py` reproduces the fit. Code: `lab/auto.py` (the rules are the table `RULES`), `web/auto.js`, `filmlab auto`.

## What it does per photo

1. **Understand** (no model): `filmlab-matte subject`, `person`, `sky` at once (0.5 to 0.8 s each), lightness of the default develop inside the subject matte, round it, and over the frame.
   Kind: 人物 when the person matte and the subject matte are in the same place; 风光 when there is no subject or it fills or leaves the frame; else 鸟兽. Right on 24 of 24 accepted photos. The person matte alone is wrong on birds: it saw "people" in 24 of 150 frames of a bird day (standing owls, rocks).
2. **Tone** from the table below, then the exposure is set by measuring the render (at most three rounds of about 30 ms).
3. **Crop** at the batch's ratio, **level** only on a straight sky edge.
4. **Check** (`lab/check.py` with the subject box), one **second try** that pulls back what warned, then **需要你看一眼** with the reason.

## The rules and where each number came from

(r) `recipes.json`, (v) the 24 accepted `versions.json`, (d) `decisions.md`, (p) `preference.md`, (fit) fitted on the 24 accepted finals.

| Rule | Value | From |
|---|---|---|
| Base, every photo | contrast 6, shadows 14, whites 10, blacks −10, vibrance 4 | (v) all 22 accepted colour versions |
| Blue hue | −30 | (fit) the default develop's blue sky is 4 to 7 a* toward magenta of the accepted finals; this belongs in the engine's baseline |
| 鸟兽 | curve and green / yellow HSL of `bird-even`; subject mask exposure +0.15, shadows 8, texture 15; ellipse round the subject (0.66 × 0.90 of the frame, or 3 × the subject), outside −0.3 EV | (r), (v) medians of the accepted animal masks |
| Subject 12 L darker than its surroundings | subject mask +0.25, shadows 14 | (r) `bird-busy`, (v) DSC9128 |
| Subject already brighter than L 45 | mask exposure at most +0.1 | (d 15) |
| White subject (median over 68, top over 85) | `bird-white`: whites 4, no surround; exposure down until its brightest 5% is under 90 | (r), (d 15) |
| 风光 | `land-mountain-clear`: clarity 9, dehaze 5, curve, blue −26 / aqua −15 saturation, vignette −8; sky −0.12 EV when the sky matte is sure | (r), 7 of 9 accepted landscapes |
| 人物 | `person-soft`: contrast 2, skin and green HSL, grading 215/4 and 42/4, subject +0.1 and shadows 8, surround −0.15 | (r), (v) |
| Highlights | 0 / −10 / −25 / −30 / −60 when the brightest 5% of the default develop is under 65 / 75 / 85 / 97 / above | (d 9); −60 from (v) DSC5416 |
| Exposure | 0, unless the frame is dim: raised until the brightest 5% of the result reaches L 42 (鸟兽, at most +1.5) or 75 (人物, at most +1.0). 风光 is never moved | (fit), (p 6), `tune.md` |
| The subject is never chased with the exposure | | (d 15, 23): that is what blew the feathers; the accepted finals leave dark birds dark |
| Crop, 鸟兽 | height = 0.38 + 0.56 × the subject's size, subject centred, never under 2000 px, every subject Vision found kept whole | (fit) within 0.04 on 8 of 10 accepted crops; (p 10) |
| Crop, 人物 | the largest crop of the ratio, top 0.13 of the frame above the person's box, feet before headroom | (v) three accepted people |
| Crop, 风光 | the largest crop of the ratio, centred | (v) |
| Level | the sky matte's lower edge, when it is one straight line over 80% of the width, 0.3° to 2.5° | (fit) |
| ISO 1600 and up | LightCraft noise reduction 20 / 25 | placeholder for DxO |
| Flag | a check that still warns after the second try (not noise, not detail); a subject under L 12 (bird or person); an animal that touches the frame edge; exposure at its limit; a crop that was refused | (fit) L 12: DSC00176, DSC05487, DSC05946 are 0 to 7, every other accepted subject 27 or more |

## Against the 24 accepted finals (16:9, no model)

Distance as in `pipeline.md`: mean CIE76 ΔE and ΔL on a 96 × 54 grid inside the accepted crop. The animals' finals were made from DxO DNGs, here from the ARW.

| | n | ΔE one-click | ΔE default develop | mean abs ΔL | default | crop overlap (IoU) | flagged |
|---|---:|---:|---:|---:|---:|---:|---:|
| all | 24 | 7.3 | 9.5 | 2.9 | 4.9 | 0.81 | 4 |
| 鸟兽 | 10 | 7.4 | 8.6 | 4.5 | 4.8 | 0.74 | 3 |
| 风光 | 9 | 6.6 | 9.1 | 2.0 | 2.8 | 0.87 | 0 |
| 人物 | 5 | 8.2 | 12.2 | 1.5 | 8.6 | 0.83 | 1 |
| the 19 "natural" ones | 19 | 6.3 | 9.0 | 2.5 | 4.8 | 0.79 | 3 |

- Closer than the default develop on 21 of 24. The exposure is within 0.3 stops of the one that would match the final's lightness on 19, within 0.5 on 23 (DSC05487, accepted as high-key, is the one).
- Crop overlap at least 0.7 on 21, at least 0.5 on 23. Low: DSC06685 (0.35, accepted much tighter), DSC09857 (0.60, accepted off-centre for the flight direction), DSC06053 (0.67).
- Level: of the five accepted photos that were straightened one is found (DSC8809, −0.9° against −0.88°); the other four are left alone and the report says so. None of the other 19 is turned. A headland at 3.3° is refused by the 2.5° limit.
- Misses by design: two black-and-white finals, two low-key, one high-key.

Looked at every pair (`evidence/oneclick-animal.jpg`, `-landscape.jpg`, `-person.jpg`; accepted left, one-click right):

| | could go out as it is | acceptable, worse than accepted | wrong |
|---|---:|---:|---:|
| 鸟兽 (10) | 4 | 4 | 2 |
| 风光 (9) | 7 (two of them colour where black and white was accepted) | 2 | 0 |
| 人物 (5) | 2 | 3 | 0 |
| all | 13 | 9 | 2 |

- Wrong: DSC00176 (the eagle's body is a black shape) and DSC05487 (a black bird on a dull grey sky where the accepted final is high-key). Both are dark subjects against a plain sky at ISO 500 to 3200, where the accepted work lifted the bird out of a denoised DNG or changed the key. Both are flagged, with DSC09857 (same kind, acceptable) and DSC05946 (a person in shade, acceptable). So 4 of 24 are flagged: the 2 wrong ones and 2 of the 9 worse ones; the other 7 worse ones pass as finished.
- Worse: birds a little darker than accepted (DSC2801, DSC9128), a looser crop (DSC06685), faces in shade not filled (DSC05946, DSC5416), a sky still slightly toward violet (DSC5380, DSC09857), a dusk darker than accepted (DSC01121), a dark foreground kept (DSC06053).

## The small model: measured, not kept as a default

Two finished candidates side by side (640 px each), the model answers A or B; the left and right sides alternate. Candidate B was the rules' result 0.4 stops brighter or darker (toward median L 43), or the subject lifted through its mask when it is a black shape. Run on all 24:

| | calls | s per photo | picked B | closer to accepted | further | mean ΔE |
|---|---:|---:|---:|---:|---:|---:|
| rules only | 0 | 0.95 cold | | | | 7.27 |
| Haiku | 24 | 7.4 | 10 | 2 | 6 | 7.59 |
| Sonnet | 24 | 9.6 | 12 | 3 | 5 | 7.41 |

Both models prefer the brighter picture nearly every time. So the batch runs without a model. `--model haiku` (or `model` in the API) asks it only for photos that are flagged, and a photo it chose for stays flagged: run once on the 24, 4 calls, 8.6 s for the batch (7.5 s for each of the four), all four took the lifted subject. 53 model calls were spent in all (one probe, 24, 24, 4).

## 150 frames not tuned on

Every fifteenth ARW of `/Volumes/Media/bird-todo/2026-12-12/` (2,248 files, one day), 3:2, no model, cold caches, files on the external disk:

- **142 s for 150 photos to tone, crop and check them: 0.95 s per photo** (four at a time; 2.9 s of work per photo at the median, most of it the three mattes and two decodes). **With the full-size JPEG export: 403 s, 2.7 s per photo.** The owner's old pipeline: about 20 s per photo. A first run with an earlier version of the rules took 117 s without export.
- Flagged then: 5 (four grebes whose body is black, one sparrow whose breast is brighter than accepted birds). Failed: 0. 146 鸟兽, 4 风光 (flocks). With the edge rule added afterwards: **18 of 150** (13 birds that touch the frame edge, the same 5).
- Twenty looked at (`evidence/oneclick-unseen-20-of-150.jpg`, default develop left, one-click right): 17 could go out, 2 are acceptable with a weak crop (DSC00595 behind a blurred rock, DSC00385 tight on the right), 1 is wrong: DSC00490, where Vision found two of three birds and the crop cuts the third. The matte said its subject touches the frame edge; such frames (13 of 150) are now flagged, this one among them.
- Two exports looked at 100%: no edge or halo from the 512 px subject matte; the crops are small parts of a 600 mm frame and are soft, as the default develop is. Noise and sharpness were not judged beyond that.

## What the other pieces need to offer

- **Masks (`lab/masks.py`)**: for an asset and a kind (`subject`, `person`, `sky`), the matte file and what `filmlab-matte` prints (`box`, `coverage`, `instances` with `box`, `area`, `touches_edge`, `confidence` and `warnings` for the sky). `auto.matte()` is the one place that calls it. Mattes are kept under `FILMLAB_HOME/mattes`, not the cache, because edits point at them.
- **Denoise (`lab/dxo.py`)**: a call that takes an asset and returns the denoised DNG's path or `None` (and whether it is worth it for this ISO), so `auto.denoise()` can swap the file before the tone is measured. Today that hook only turns on LightCraft's noise reduction.
- A face box would let the person recipe light a face in shade, which is where the people fall short.

## Open

- The engine's blue (see the table) should be fixed in the baseline, not by a hue shift here.
- Which way a bird faces is not known, so "room in the direction it looks" is not done.
- The check's reference is still the flat decode (F15), so its tone and clipping rules are loose for a RAW.
- A black-and-white bird (grebe) is flagged as "almost black" like the eagle; the statistics cannot tell them apart.
- People's crops are not checked for joints (no pose here); the crop keeps the whole person box or, when the person leaves the frame at the bottom, the head and headroom.
- A flagged photo has no mark on its grid cell and the export dialog does not warn about it; only the report panel and `filmlab auto` say so. `--export` puts them in their own folder.
- An open page ignores the daemon's events after the daemon is restarted, until the new `rev` passes the old one (seen while testing; not part of this work).

# Round 2 (2026-12-31, second builder)

## Before any change: the fit again

The same rules on the tool as it is after wave 3 (shadows hold detail, `BASE_EV` 0.85, checks against the default develop), `studio/oneclick_fit.py --ratio 16:9 --sweep`, sources the ARW files:

| | n | ΔE one-click | ΔE default develop | mean abs ΔL | default | crop overlap | flagged |
|---|---:|---:|---:|---:|---:|---:|---:|
| all | 24 | 7.4 | 9.5 | 3.4 | 5.2 | 0.81 | 5 |
| 鸟兽 | 10 | 7.4 | 8.5 | 4.4 | 5.0 | 0.74 | 3 |
| 风光 | 9 | 6.7 | 9.1 | 2.6 | 3.6 | 0.87 | 0 |
| 人物 | 5 | 8.5 | 12.1 | 2.7 | 8.4 | 0.83 | 2 |
| natural | 19 | 6.5 | 9.0 | 3.0 | 5.1 | 0.79 | 4 |

Flagged: DSC00176, DSC05487, DSC09857 (black subject), DSC05946 (person in shade), and new: DSC5380 (the subject rule's "太亮" at L 48, a person raised +0.98). The second try fired on 3 (DSC01643, DSC7179, DSC8809), each time "阴影再提、黑色回 0".

Lightness (CIE L) at 5%, 50% and 95% of the frame inside the accepted crop, mean over the 24: accepted final 10.6 / 38.4 / 72.1, Lightroom's neutral frame 13.3 / 40.0 / 68.4, filmlab's default develop 17.0 / 40.2 / 63.6, one-click 14.9 / 39.6 / 65.0. The middle is right; both ends are short. That is what "darker and flatter" is.

## Round 3 rules (same day)

After the tone work (`LR_TONE`, `LRN`, exposure inside the crop: ΔE 7.4 to 5.4), five rules were added or refitted; the numbers and the frames are in `studio/findings.md`, "Round 3, fourth pass". In `RULES`: `animal_sure` (Vision's classifier tells a bird that fills the frame from a rock), `even` (closer crop on open water or an empty sky), `foreground()` (a vertical landscape's dark foreground), `bw` (black and white as a second version), `busy` (now only for mixed surroundings). `oneclick_fit.py --also bw` prints what is offered and how far it is from the accepted final.
