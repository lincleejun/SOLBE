# Scenarios: what a wildlife photographer must be able to do with filmlab

The lead session plays a wildlife photographer who comes home with thousands of frames. Most must go out with one click, a few get careful work that should feel as capable as Lightroom, Capture One or Photoshop. Each scenario is tried with the tool as it is; where it cannot be done, the gap becomes a finding and a builder extends the tool. A scenario is done when the lead has run it end to end on real photos and looked at the result. The one-click paths must work with a small model (Haiku or Sonnet) or no model at all.

Real material: `/Volumes/Media/bird-todo/` (14,135 frames in dated folders; `2026-12-12` has 2,248 ARW in 158 bursts, about 14 frames per burst), the 24 accepted photos in `/Volumes/Media/fineart-jobs/_input/verify-24/` with their accepted finals in `/Volumes/Media/fineart-jobs/fast-24c/finals/`. All read only.

| # | Scenario | State |
|---|---|---|
| S1 | **Cull a day's shoot.** Import 2,248 frames, see them grouped by burst, get the sharpest frame of each burst proposed, compare neighbours at 100% on the eye, keep one or two per burst, reject the rest, in minutes not hours. | tried 2026-12-31: cannot be done, see C1 to C6 |
| S2 | **One click for the keepers.** Select the 150 keepers, one action: denoise where needed, a natural look that suits each photo, crop that gives the subject room, level, checks pass, export. No questions asked; a report of what it was unsure about. Runs on Haiku or Sonnet. | waits for the new engine |
| S3 | **Rescue a dark subject.** The backlit eagle: lift the bird, hold the sky, keep it from looking cut out, clean noise. Target: the accepted final of DSC00176. | waits for masks in the engine |
| S4 | **One look across a series.** Twelve frames of one scene: grade one, sync to the rest, each keeping its own crop and getting its own exposure nudge so the set matches. | not tried |
| S5 | **Reframe for delivery.** A small bird in a big frame: subject-aware crops at 3:2, 16:9, 4:5 and 1:1 in one go, each checked for a cut subject. | not tried |
| S6 | **A black-and-white set.** Pick frames with strong shapes, high-key and low-key versions with a full range of tones, channel mix to separate the bird from the ground. | not tried |
| S7 | **Competition entry.** Global adjustments only, nothing removed, sRGB, long edge 4000, EXIF kept, and a written record of every adjustment per file. | not tried |
| S8 | **Clean a sky.** Find sensor dust and insects in a clear sky, show them, remove the chosen ones, say what was removed. | not tried |
| S9 | **Three directions, pick one.** For a hero frame: natural, low-key and black and white side by side, keep one, without losing the others. | not tried |
| S10 | **A delivery page.** The finished set as a local page: before and after, titles, species from the photographer's own tools, ready to send. | not tried |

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
