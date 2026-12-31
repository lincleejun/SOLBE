# Retoucher's findings

Written by the retoucher (the lead session) while using filmlab on real work. Builders pick one finding each. A finding is closed only when the retoucher redoes the same photo and it holds up; a builder's own report does not close it.

Target: the owner's accepted finals in `/Volumes/Media/fineart-jobs/fast-24c/finals/` (read only), made from `/Volumes/Media/fineart-jobs/_input/verify-24/`. Taste rules: `~/.claude/skills/fineart-retouch/preference.md` (read only).

## What the accepted work used (47 accepted edits on 24 photos, counted from the recipes)

| Operation | Share | In filmlab today |
|---|---:|---|
| Shadows, highlights, contrast | 100% | yes (成片微调) |
| Whites, blacks | 100% | no |
| Tone curve | 100% | no |
| Subject mask (exposure, shadows, texture on the subject only) | 95% | no |
| Vibrance | 76% | yes |
| Colour grading (shadow / highlight tint) | 76% | no |
| HSL per colour | 72% | no |
| Clarity | 46% | no |
| Background mask (darken, desaturate) | 27% | no |
| Dehaze | 23% | no |
| Black and white with channel mix | 23% | bw only, no mix |
| Sky mask | 19% | no |
| Level the horizon | 21% | yes (拉直) |
| Linear gradient | 8% | no |
| Spot removal (dust, insects) | 6% | no |
| Denoise before editing (DxO), every animal RAW | all animals | no |

## Round 1 (2026-12-30): three photos fitted to their accepted finals with 追色

Evidence: `studio/evidence/round1-accepted-vs-filmlab.jpg` (left accepted, right filmlab; filmlab side is uncropped).

| # | Finding | Photo | What the accepted final has that filmlab cannot do |
|---|---|---|---|
| F1 | No subject mask | DSC00176 bald eagle, ISO 3200 | The eagle is lit: feather detail, white head, yellow feet, against a dark background. In filmlab it is a black shape; raising exposure lifts the background with it. |
| F2 | No denoise | DSC00176 | ISO 3200 noise is left in and film grain is added on top. The accepted final went through DxO first. |
| F3 | Shadows block up, no curve / blacks / whites | DSC05735 Half Dome | Foreground trees keep detail in the accepted final; in filmlab they go black. 阴影 at 0.3 is not enough and more flattens everything. |
| F4 | No sky or background mask | DSC05735, _DSC5416 | Sky is clean and held; background is quieter than the subject. |
| F5 | Highlights not recovered | _DSC5416 backlit portrait | The far hills and sky keep tone in the accepted final; filmlab's sky is blown. |
| F6 | No HSL | _DSC5416 | Greens and yellows are too strong and cannot be pulled back separately; skin goes warm with them. |
| F7 | 追色 reaches "distance 1.8" yet looks different | all three | It compares whole-frame statistics only, so a lit subject on a dark ground scores the same as a flat frame. |
| F8 | Film is mandatory | all | The accepted baseline is 70% "natural". There is no way to develop a photo without a film stock. |
| F9 | Grain shows in skies and flat areas at normal size | DSC00176, DSC05735 | 135 grain on a 33 MP frame is visible in the sky at fit size. |
| F10 | No checks | all | Nothing warns about blocked shadows, a subject that is too dark, a colour cast, noise, or softness before export. The owner's `measure.py` rules are not wired in. |
| F11 | Nothing guards against regressions | tool | No selftest. Every change so far was checked by hand. |

Known from earlier sessions, still open: DxO DNGs carry an 18 px faded edge; feathers are soft at 100% even without grain; the "before" image of a RAW is a flat decode, not the camera's look; each render is a new process (about 0.8 s), so sliders are not live.
