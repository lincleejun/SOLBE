# Scenarios: what a wildlife photographer must be able to do with filmlab

The lead session plays a wildlife photographer who comes home with thousands of frames. Most must go out with one click, a few get careful work that should feel as capable as Lightroom, Capture One or Photoshop. Each scenario is tried with the tool as it is; where it cannot be done, the gap becomes a finding and a builder extends the tool. A scenario is done when the lead has run it end to end on real photos and looked at the result. The one-click paths must work with a small model (Haiku or Sonnet) or no model at all.

Real material: `/Volumes/Media/bird-todo/` (14,135 frames in dated folders; `2026-12-12` has 2,248 ARW in 158 bursts, about 14 frames per burst), the 24 accepted photos in `/Volumes/Media/fineart-jobs/_input/verify-24/` with their accepted finals in `/Volumes/Media/fineart-jobs/fast-24c/finals/`. All read only.

| # | Scenario | State |
|---|---|---|
| S1 | **Cull a day's shoot.** Import 2,248 frames, see them grouped by burst, get the sharpest frame of each burst proposed, compare neighbours at 100% on the eye, keep one or two per burst, reject the rest, in minutes not hours. | built 2026-12-31; round 2: proposals rank by detail at the AF point and on the subject times a pose factor (Vision attention saliency): on 35 hand-judged bursts, in the judge's list 13 to 21, wrong pose 7 to 1 (in-sample); soft-throughout mark catches 1 of 8; same-pose groups across bursts; not yet redone by the lead |
| S2 | **One click for the keepers.** Select the 150 keepers, one action: denoise where needed, a natural look that suits each photo, crop that gives the subject room, level, checks pass, export. No questions asked; a report of what it was unsure about. Runs on Haiku or Sonnet. | built 2026-12-31 (no model); redone in round 3: ΔE to the accepted finals 7.4 to 5.4, birds 7.4 to 4.8, both wrong ones fixed; open: loose crop for small birds in flight, vertical landscapes, no black and white (findings R5 to R8) |
| S3 | **Rescue a dark subject.** The backlit eagle: lift the bird, hold the sky, keep it from looking cut out, clean noise. Target: the accepted final of DSC00176. | works on a dark bird against a plain ground; 去枝条 (off by default) leaves a hard dark branch out of the matte, a soft half-transparent one and leaves are still lifted; the portrait's lost skin detail was the red channel clipping above +0.9 stops, now warned with the cure named; masks have handles; with a film a mask's exposure is applied before the film |
| S4 | **One look across a series.** Twelve frames of one scene: grade one, sync to the rest, each keeping its own crop and getting its own exposure nudge so the set matches. | built 2026-12-31 (`filmlab sync`, 同步到同组, 同步效果); run on 22 eagle frames (`evidence/round4-series-eagle.jpg`): 21 s, nudges 0 to +0.23 stops, so the nudge itself is only proven on made-up frames (selftest: +0.6 and +0.25 stops, and a frame past the one-stop limit is listed first); not yet run by the lead |
| S5 | **Reframe for delivery.** A small bird in a big frame: subject-aware crops at 3:2, 16:9, 4:5 and 1:1 in one go, each checked for a cut subject. | built 2026-12-31 (`filmlab reframe`, 出四种比例, export `--crops`); run on three eagle frames (`evidence/round4-reframe-eagle.jpg`): all four shapes hold the bird, 4:5 and 1:1 come out at the 2000 px floor; not yet run by the lead |
| S6 | **A black-and-white set.** Pick frames with strong shapes, high-key and low-key versions with a full range of tones, channel mix to separate the bird from the ground. | built 2026-12-31 (`filmlab bw`, 黑白三版, 出黑白三版): three versions per photo, mix found on the render; run on the ten frames of the owner's black-and-white verdicts (`evidence/round4-bw-ten.jpg`); the ranking does not predict those verdicts. Of the 30 versions, 8 end without a real white and say so (黑白 3, 高调 1, 低调 4), all but one on the three frames that have nothing light in them (crane on grey sky, orcas on the sea, eagle on a dark sky; the tenth-of-a-percent white head does not count), and the loon on bright water does not go low-key; not yet run by the lead |
| S7 | **Competition entry.** Global adjustments only, nothing removed, sRGB, long edge 4000, EXIF kept, and a written record of every adjustment per file. | built 2026-12-31 (rule sets, 投稿 in the export dialog, a .txt record per file); not yet run by the lead |
| S8 | **Clean a sky.** Find sensor dust and insects in a clear sky, show them, remove the chosen ones, say what was removed. | built 2026-12-31 (去脏点 tab, LightCraft's fill); clouds are offered when no sky is recognised; not yet run by the lead |
| S9 | **Three directions, pick one.** For a hero frame: natural, low-key and black and white side by side, keep one, without losing the others. | built 2026-12-31 (versions on a photo, side by side); not yet run by the lead |
| S10 | **A delivery page.** The finished set as a local page: before and after, titles, species from the photographer's own tools, ready to send. | built 2026-12-31 (交付页: a folder that opens from disk, before and after slider, manifest); titles are typed by hand; not yet run by the lead |

## S1 tried on `2026-12-12` (2,248 ARW)

What worked: import took seconds, the state for 2,248 photos is 866 KB and loads in 0.1 s, the grid redraws in 74 ms.

| # | Finding |
|---|---|
| C1 | Bursts are not grouped. The grid is 2,248 equal cells; the first screen is twenty near-identical frames of one bird. |
| C2 | Nothing ranks frames by sharpness, so each one has to be opened and zoomed. A full-size render is about 3 s per frame. |
| C3 | Thumbnails are made by developing each RAW (20 in 2.8 s, the whole shoot about 5 minutes of GPU). The camera's embedded preview is there in 0.03 s per frame (20 in 0.66 s, 1616 px). Culling does not need a developed picture. |
| C4 | No compare view: two or four frames side by side, zoomed to the same spot, moving together. |
| C5 | No fast keyboard flow: keep, reject, next burst, "keep this, reject the rest of the burst". |
| C6 | No way to see what a burst is about at a glance (count, time span, best frame). |

## State after wave 3 (2026-12-31)

In the tool now: LightCraft as the develop engine with solbe-film as decoder and optional film; masks (subject, person, background, sky, linear, radial, luminance) from the page, CLI and AI; DxO denoise as a background job with source switch and frame mapping; one decode baseline for a RAW and its DxO DNG; one-click output; culling by burst; checks; per-channel curve, HSL grid, grading wheels, number fields, clipping overlay, white-balance picker, versions, side by side; `filmlab selftest` (about 70 s) as the gate.

Open, by scenario:
- S1: no eye, blink or head-direction judgement; a burst that is soft throughout is not marked; one subject in one pose spread over several bursts; 14,000 frames would be slow in the flat grid.
- S2: birds darker than accepted; no room left in the direction the subject faces; never proposes black and white, low-key or high-key; flagged photos have no mark in the grid; DxO is offered, not woven in; not re-measured after the baseline and check recalibration.
- S3: twigs in front of a bird are lifted with it; skin loses texture under a person mask; linear and radial masks have no handles; with a film on, mask exposure coarsens grain.
- S4, S5, S6, S7, S8, S10: not built.
- Tool: white balance still takes half a second (needs a decoder that stays alive); the import dialog opens on the home folder with "include subfolders" ticked; an export with a missing photo hangs its job; every slider step is its own undo entry; DxO adds its output to an open Lightroom catalogue.
