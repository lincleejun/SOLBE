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

## Round 2 (2026-12-31): after the new engine (LightCraft develops, solbe-film decodes and is the optional film)

Evidence: `studio/evidence/engine2-accepted-vs-filmlab.jpg`. The lead looked at it: Half Dome and the portrait are now close to the accepted finals with no film (F3, F5, F6, F8 hold on these photos); tool changes re-render in about 20 ms.

| # | Finding | Photo |
|---|---|---|
| F12 | The eagle is flatter and greyer than accepted and its white head is dull. It needs the subject lifted and given contrast on its own, and the sky held. Masks exist in the engine and `filmlab-matte` makes the matte, but the page has no way to add one. | DSC00176 (DxO DNG) |
| F13 | Skin is darker and flatter than accepted; the accepted final lit the face through a mask. | _DSC5416 |
| F14 | Turning the shadow bias off for DxO DNGs brought the eagle's body back but made the whole frame flatter (ΔE 2.8 to 5.3 against accepted). The default baseline was fitted on three A7 IV files before that change. Sony ARW still clips its deepest shadows the same way. | DSC00176 |
| F15 | The "before" picture and the checks still compare against the flat decode, not the default develop, so every picture looks like a big improvement and 检查 measures against the wrong reference. | all |
| F16 | Masks, spot removal and the DxO denoise job have no page. Curve has no per-channel editing. White balance takes 0.3 to 0.5 s per change, everything else about 20 ms. | tool |

## Round 3 (2026-12-31): the earlier cases redone on the current tool

The owner asked for the bad spots of the past runs to be collected, fixed, and redone by the retoucher. One-click on the 24 accepted photos was run again (`studio/oneclick_fit.py --ratio 16:9`, sources the ARW files) and every sheet looked at: `studio/evidence/round3-oneclick-{animal,person,landscape}.jpg` (left accepted, right one-click).

| | n | ΔE wave 3 | ΔE now | mean abs ΔL wave 3 | now | crop overlap |
|---|---:|---:|---:|---:|---:|---:|
| all | 24 | 7.4 | 5.4 | 3.4 | 2.0 | 0.81 |
| 鸟兽 | 10 | 7.4 | 4.8 | 4.4 | 1.5 | 0.74 |
| 风光 | 9 | 6.7 | 5.5 | 2.6 | 2.3 | 0.87 |
| 人物 | 5 | 8.5 | 6.6 | 2.7 | 2.4 | 0.83 |

Closed in this round (redone, looked at):

| # | Was | Now |
|---|---|---|
| R1 | Birds darker and flatter than accepted (S2). The default develop is flatter than Lightroom's neutral frame, which every recipe number was written on. | A tone curve and saturation that stand in for that frame (`LR_TONE`, `LRN` in `lab/auto.py`); exposure solved inside the crop. Birds' lightness gap 4.4 to 1.5. |
| R2 | Night heron (DSC9128): bird too dark, greens too loud. The dark-subject rule fitted on this very photo stopped firing when the measuring frame changed (its limit of 75 was set on the flat decode). | Limit follows `white_top`; a "busy background" rule from the owner's bird-busy recipe (greens and yellows held back, background mask). ΔE 7.1 to 5.9. |
| R3 | The two photos judged "wrong" in wave 3. | Both fixed by R1 (DSC05487 grey-sky rule, DSC5380). |
| R4 | The one-click checks in `selftest` described the old masks and the old exposure rule. | Rewritten to the current behaviour; 65 s, all pass. |

Not a fault after all: the bald eagle's body (DSC00176). The accepted natural version p3 is as black as ours (body median L 3.7 against 3.0); the lit eagle is the low-key version p2. It stays flagged, which is right.

Open, ranked by what the sheets show:

| # | Finding | Photo |
|---|---|---|
| R5 | Crop too loose for a small bird in flight: ours 0.44 of the frame high, accepted 0.27 (overlap 0.35); the pair of ibis 0.47 against 0.37. Size alone does not separate them from the hummingbird (same size, accepted 0.47), so it needs "which way it flies" or the model. | DSC06685, DSC09857 |
| R6 | A vertical landscape is cut from the middle; accepted kept the sky and the far shore and cut the dark foreground. | DSC06053 |
| R7 | Black and white is never proposed; two accepted finals are black and white. | DSC06277, R0010329 |
| R8 | Blue sky behind a person is paler than accepted; the beach is cooler. | DSC5380, DSC6952 |
| R9 | DxO denoise writes into an open Lightroom catalogue; not triggered again until the owner decides. | tool |
| R10 | Process: agents' scratch folders filled the startup disk (57 GB) and stopped five builders; a failed selftest keeps its folder (25 were left). Builders now run one at a time, in the main checkout's test home. | process |
| R11 | Still open from the wave 3 list: S4 to S8 and S10 not built; export with a missing photo hangs; each slider step is one undo entry; import opens on the home folder with subfolders ticked; linear and radial masks have no handles. | tool |

### Round 3, second pass: 41 frames the rules never saw (`/Volumes/Media/bird-todo/2026-12-12`, every 56th)

The first pass was fitted and judged on the same 24 photos, so the rules were run on unseen frames and the sheet looked at. 0.77 s a photo (41 in 31 s, no model); 30 ready, 11 flagged. "背景杂乱" fired on none of them, "主体比周围暗" on 13.

| # | Finding | State |
|---|---|---|
| R12 | Burrowing owls in front of bright water came out buried: the "bright frame comes down" rule took 0.5 stops off, then the second try put 0.4 back. | fixed: that rule does not apply when the subject is darker than what surrounds it; redone on the same frames, the 24 unchanged (ΔE 5.4), a selftest assertion added |
| R13 | An owl that fills the frame and touches its lower edge is read as a landscape (DSC00963): exposure -0.59, the bird's lightness 27 to 11. The check flags it, the rule cannot tell it from a rock. This is the place for the small model. | fixed without a model: `filmlab-matte subject` now reports Vision's image classifier confidence for "animal" (frame or subject box, the larger); 0.000 to 0.002 on the three accepted landscapes with such a subject, 0.11 to 0.79 on seven such birds; limit 0.05. The same number stops the person matte from turning an owl (DSC00887) or a gull (DSC02408) into 人物 |
| R14 | Water turns a deeper blue than the default develop (chroma 22 to 24, lightness 48 to 41), and rocks under an owl go nearly black. It follows the accepted finals' contrast, but on these frames it is the owner's call; the colour check warns on 2 of 41. | open, owner to judge |
| R15 | The busy-background rule rests on one photo and never fired on the unseen 41, so it is unproven either way; no selftest covers it. | refitted: on nine frames of birds on sunlit grass (DSC02408 to DSC02468, DSC02447) it fired and turned the grass grey-olive, worse than without it. It now also needs the surroundings to be mixed (at least 15% on the lesser side of warm against cold: leaves against sky 25, grass 0 to 2). Fires on the night heron only, of 148 frames; still one photo of evidence. Selftest added |

### Round 3, third pass: the small tool faults (2026-12-31)

| # | Was | Now (redone in the page or by selftest) |
|---|---|---|
| R16 | An export that named a photo no longer in the project never ended: the job stayed "running" and every later export was refused. A file that had been moved failed with a raw errno. | Each such photo fails alone with a plain sentence, the rest are written, the job ends; selftest `export_with_a_photo_that_is_gone`. |
| R17 | Every step of a slider drag was its own undo entry. | Steps less than 0.7 s apart are one entry. Redone in the page: an 8-step drag is one entry, a later move its own, ⌘Z goes back drag by drag. |
| R18 | Import ticked "include subfolders" everywhere. | Ticked only where the folder has no photos of its own (redone: the shoot folder with 2,248 frames opens unticked, its parent ticked). The dialog reopens beside the last import also after picking single files. |

### Round 3, fourth pass: R5, R6, R7, R13, R15 (2026-12-31, one-click builder)

The 24 again (`oneclick_fit.py --ratio 16:9 --also bw`): ΔE 5.40 (was 5.43), crop overlap 0.84 (was 0.81; 鸟兽 0.74 to 0.80, 风光 0.87 to 0.89), 4 flagged as before, kinds 24 of 24. Sheets: `studio/evidence/oneclick-{animal,landscape,person}.jpg` (accepted, one-click, and the offered second version where there is one). Unseen: every 56th frame from the 29th (40 frames, a different offset from the second pass), plus 17 frames of grass and the 26 frames with a large or edge-touching subject.

| # | Was | Now |
|---|---|---|
| R13 | see above | DSC00963 and six more read as 鸟兽; no accepted landscape changes kind |
| R5 | puffin crop 0.44 of the frame high against 0.27, ibis 0.47 against 0.37 | where the frame away from the subject is even (`spread()` under 10: open water, empty sky) the subject fills 0.40 of the crop. Overlap 0.35 to 0.85 (DSC06685), 0.60 to 0.70 (DSC09857); the hummingbird (19) is unchanged. It only bites when the subject is under 0.2 of the frame: on 81 unseen frames 7 have an even ground and 3 of those come closer, by 0.02 to 0.05 of the frame's height (DSC01607, DSC02139, DSC02195), so the unseen frames say little; several unseen values sit on the limit (9.1, 9.3, 10.1). DSC09857 is still centred where accepted left room ahead of the birds |
| R6 | vertical landscape cut from the middle | a dark band along the bottom that ends in a hard step is cut where the crop spans the frame's height. DSC06053 overlap 0.67 to 0.86. Moving a horizontal crop up off a soft dark slope was tried and dropped (DSC01121 0.92 to 0.87). On scale-93's 22 new landscapes (4 vertical) it cut none: five have a dark band, none with a hard step. So it has one photo behind it and no misfire |
| R7 | black and white never proposed | `also: ["bw"]` (`filmlab auto --also bw`; the page asks for it): a landscape with little colour, a full range and not mostly dark gets a second version 黑白; the edit stays natural, the report says so, undo removes it. Offered on 2 of the 24, the two accepted as black and white; those versions are ΔE 4.4 and 3.7 from the accepted finals (the natural ones 9.0 and 7.2). Judged on the owner's other accepted batch (`scale-93`, 31 landscapes, 22 of them new to the rules, 16:9): offered on 8, all three accepted as black and white among them (DSC03615, DSC05463, R0010329), DSC06277 (accepted natural there, black and white in fast-24c), and four accepted in colour (DSC05123, DSC04065, _DSC7047, R0010020). So it finds the ones he took and is right about half the time. A chroma limit of 9 would drop three of the four wrong ones at 16:9 but loses two right ones at 3:2 (the number moves about 0.5 with the crop), so it stays 10. On those 31, 3 landscapes are read as 鸟兽 (DSC03747, DSC04203, DSC05415: a small "subject" in a scene), which is older than this round and open |
| R15 | see above | |

Also: a colour warning (not a problem) no longer makes the second try strip the colour work; on DSC09857 that took the result away from accepted (ΔE 4.8 to 5.4).

Notes for whoever merges: R13 needs the Swift package built again (`filmlab-matte` without `animal` in its JSON gives the old behaviour without a word). The classifier adds 15 to 19 ms to every `filmlab-matte subject` call (0.21 to 0.23 s on an embedded preview), culling included. Evidence: `round3-kind-r13.jpg` (the 26 large or edge-touching subjects as one-click leaves them), `round3-busy-grass.jpg` (default, without the busy rule, with it as it was), `round3-unseen-40b.jpg` (the 40 unseen frames). Checked in the page with real clicks: one-click on DSC06277, the amber line in the report, 黑白under 风格, switching to it, 全部撤销 taking it away. R14 was not touched: it is the owner's call.

### Round 4 (2026-12-31): the lead runs wave 4's pieces on `/Volumes/Media/bird/Bald Eagle` (1,570 frames)

| # | Finding | State |
|---|---|---|
| R19 | `filmlab sync DSC00176.ARW` right after the import took 516 frames for one series, 508 failed, 477 s: the culling pass was not done, and a frame without a signature read as "the same view". | fixed: the series is refused while the pass runs, and an unknown frame is not the same view. Redone after the pass: 430 frames, which is right (one sitting of 10 minutes, 418 within the limit of the reference itself), 10 s. |
| R20 | Of those 429 synced frames 143 are flagged; not yet looked at why. A sync of hundreds from the command line starts without saying how many. | open |
| R21 | 黑白三版 on the eagle: none of the three versions reaches a real white (54, 77, 37), as its report says. | open |
| R22 | 交付裁切 on DSC00172 gives all four shapes; 4:5 and 1:1 sit on the 2000 px floor. Not yet looked at as pictures. | open |

### Round 5 (2026-12-31): 609 pipeline picks cut to 100 and retouched (two cards, about 6,000 frames, BirdCM picks)

How: the exported JPEGs judged, nothing rendered for the 609. Sharpness measured on the bird; haiku ranks sheets of 8 within a species (10 agents, about 90 s each, 115 of 609 called unusable, 350 on the shortlist); opus picks by species group (6 agents); the lead looks at every pick after one-click. The owner's rule arrived mid-way: no dives, no face or eye that cannot be seen, and a species with a handful of frames is probably misidentified.

| # | Finding | State |
|---|---|---|
| R23 | The opus picks kept dives, backs of heads and closed eyes as "action" and "expression": 30 of the first 100 went out under the owner's rule. The rule has to be in the first brief, as a hard gate before any ranking. | done by hand; not in the tool |
| R24 | One-click on a white bird that fills the frame (Snowy Egret, 5 frames): exposure −0.45 to −0.56, the egret comes out grey; and "裁切会切到主体，没有裁切" leaves the frame 3:2. Set by hand: exposure +0.05 and a full-width 16:9 band that keeps the head. | open |
| R25 | A dark bird against grey sky (hawk in flight, starling, Acorn Woodpecker, Hooded Mergansers): one-click says "主体几乎是黑的" and stops. Subject mask exposure +0.6 to +1.3, shadows +20 to +35 gave feathers without a visible halo at 1400 px. 21 of 100 carried that flag; most were black ducks that are right as they are. | open: the flag cannot tell a black bird from an underexposed one |
| R26 | `filmlab export` keeps the last `--long-edge`: after previews at 1400 the "full size" export came out 1400 px wide without a word. `--long-edge 0` is the way back. | open |
| R27 | A small bird is cropped to the 2000 px floor measured on a full frame; on an APS-C frame (4,512 px wide) a hand crop of 0.30 gives 1,354 px. The CLI takes any crop without saying how many pixels are left. | open |
| R28 | `render --size lg` shows the frame without the crop; only export shows it. | open |
| R29 | Classifier labels with one frame each: Yellow-billed Loon and Great Crested Grebe are Common Loons, Neotropic Cormorant is a Double-crested, Velvet Scoter, Common Scoter and Pigeon Guillemot are diving Surf Scoters (probable), Pacific Loon and Long-tailed Duck cannot be told from the frame. None is in the 100. | reported to the owner |
