# Trial scoring criteria (pre-registered)

Written before any scripted-trial recording exists. These rules are fixed.
Scores come from `analyse_live.py --cues <cues.json> [--hypr-events <hypr.log>]`.

## Clock alignment and reaction time

- A live-log frame wall time is `log['started'] + frame ts`.
- Expected accuracy: about one camera frame (frame gap p95, usually about 33 ms at
  30 fps), plus the time from logger init to the first camera frame (not stored).
  Report this accuracy with every result.
- Cue times are wall-clock Unix times saved by `trial_cues.py`.
- Every cue window is `[cue.start, min(cue.end + 2.0 s, next_cue.start)]`.
  The extra 2 s allows human reaction time after the cue appears. The window
  stops at the next cue start so a cue never scores the next cue's action. For
  the last cue the window ends at `cue.end + 2.0 s`. Events before `cue.start`
  are not counted for that cue. A contact run that starts in a cue window
  belongs to that cue.
- Cues do not overlap. A matched event is used by one cue only; if two cues are
  close, the earliest matching cue wins.

## Global definitions

- Touch-down: a frame with count > 0 after a frame with count == 0.
- Contact run: a maximal stretch with count > 0.
- SWIPE3 / SWIPE4 cue: expected n contacts whose first-300 ms centroid direction
  equals the cue direction (left/right/up/down).
- Bind-would-fire: the touch-down swipe direction matches an active Hyprland bind
  direction for that contact count. Report it for information; the bind list may
  change after the trial.
- Non-swipe time: total cue duration + 2 s reaction allowance for all cues whose
  type is not SWIPE3 or SWIPE4. Unintended n>=3 touch-downs per minute =
  n>=3 touch-downs in non-swipe windows that do not match any SWIPE cue, divided
  by non-swipe minutes. Report the count and the minutes (n).
- Rest/OUT baseline: any contact run in an OUT or RESTING OUT window is
  unintended by definition.

## Per cue type

### OUT / RESTING OUT
- Success = 0 contact runs in the window.
- Report each run: start offset, count, duration, and presses.
- Report unintended n>=3 touch-downs per minute of non-swipe time.

### ENTER (natural index, 2 fingers, 3 fingers, open hand)
- Success = at least one touch-down in the window whose first contact count equals
  the expected count, and no n>=3 contact if the expected count is < 3.
- Report: touch-downs, counts, libinput class (for n=2), swipe direction,
  bind-would-fire, and whether the expected count was reached.
- Report unintended n>=3 touch-downs per minute of non-swipe time.

### CLICK
- One cue expects exactly one press (click on) and one release in its window.
- Missed = no press in the window.
- Extra = more than one press in the window.
- Stray = any press outside any CLICK, DOUBLE-CLICK or DRAG window, or a press
  in an OUT/RESTING OUT/HOLD STILL/SCROLL/ENTER/SWIPE window.
- Report matched cues, missed, extra and total stray presses.

### DOUBLE-CLICK
- One cue expects two press/release pairs in its window.
- Missed = fewer than two presses; extra = more than two presses; also report
  whether the first press is released before the second starts.
- Stray rule is the same as CLICK.

### DRAG
- Each DRAG cue has a HOLD phase (`phases` entry with text containing "HOLD").
- Success = exactly one press in the cue window, exactly one release in the
  HOLD window (allow up to 2 s after hold end, capped at the next cue start:
  `[hold_start, min(hold_end + 2.0, next_cue.start)]`), and one contact run
  (no split).
- Report: presses, releases, release time vs HOLD, number of contact runs, and
  whether a count change inside the run split or restarted the drag.
- Failure if the release is outside the HOLD allowance, there is more than one
  press or release, or there are more than one contact run.

### SCROLL (2-finger up/down)
- Success = at least one run in the window with libinput class "scroll".
- Report fragments = number of contact runs in the window; 1 is good, >1 is a
  failed fragment count (the cue still counts as a scroll if any run is scroll).
- Report scroll direction (first-300 ms) and expected direction match.

### SWIPE3 (horizontal left/right)
- A swipe is matched to a cue if a contact run starting in the window has
  n_first == 3 and first-300 ms swipe direction equal to the cue direction.
- Success = one matched run, one contact run for that swipe (a swipe split into
  two runs is a failure: libinput ends a gesture on each re-touch), and at least
  one Hyprland workspace switch (one per `workspacev2>>id,name` line; use
  `workspace>>id` only if no `workspacev2>>` line is within 0.05 s) in the 2 s
  after the matched touch-down.
- Missed = no matching directional run in the window.
- Wrong direction = a run with n_first == 3 with a different swipe direction.
- Extra swipes = n_first >= 3 runs in non-swipe windows, or more than one n>=3
  run in a swipe window.
- Report runs per swipe (number of contact runs in the window) and workspace
  event time offset.
- Optional vertical SWIPE3 and SWIPE4 cues: same matching rule; report Hyprland
  events in the 2 s after touch-down, do not require a workspace event because
  the active bind may be a dispatcher or none.

### HOLD STILL (index 8 s, 3 fingers 8 s)
- Rest jitter = frame-to-frame displacement of the active-contact centroid in mm
  per frame, over consecutive frames with the same count > 0 and a tracked hand.
- Report p50, p95, max and n frames separately for each HOLD STILL cue, and
  pooled for the same contact count.
- No contact changes and no presses expected; report count changes and presses.

## Additions (pre-registered 2026-12-17 14:38 +0530)

Appended before any trial scoring; these rules add to the sections above.

### Hyprland event formats and workspace switch counting

- Event lines have the form `<epoch.3f> <event>>>...`: `activewindow>>class,title`,
  `activewindowv2>>address`, `workspace>>id` and `workspacev2>>id,name`.
- One workspace switch = one `workspacev2>>` line. A `workspace>>` line counts
  only when no `workspacev2>>` line is within 0.05 s of it (a pair is one switch,
  never two). The 8-line fixture has two `workspacev2>>` lines → 2 switches.
- `hypr_events.py` redacts titles by default: `activewindow>>class,title` becomes
  `activewindow>>class,<redacted>`; `--keep-titles` opts out. Hypr logs stay out
  of git (`recordings/` and `*.log` are ignored).

### Fragmentation metric

For SCROLL, DRAG, SWIPE3 (and SWIPE4 if present), and HOLD STILL cue windows:

- Contact runs per cue window = number of contact runs whose start is in the
  window.
- Extra-finger count = number of log frames in the cue window where the engine
  count exceeds the cue's intended maximum. Intended maximum = `expect.contacts`
  when present; otherwise DRAG 1, SCROLL 2, SWIPE3 3, SWIPE4 4.
- Report per cue type: n cues, runs per cue (mean, median, max), total
  extra-finger frames, and cues with any extra-finger frame.

### Hand tracked per cue window

For every cue window, record the chosen hand index and handedness label over the
window (frame counts per index/label). If the log has no hand identity fields,
report "not stored".

### Step 4 candidate rule

Step 4 found no "stay ON" rule below 10% error in both groups at the drop
frame. No candidate rule is registered for the trial. If one were registered,
it would be evaluated on the trial logs exactly as chosen on the existing data,
with no sweep on the trial data.

## Trial v2 (pre-registered 2026-12-17 16:04 +0530)

Written before any Trial v2 recording exists. These rules add to the sections above.
The original rules stay primary for the existing pairs (script_version 1). Trial v2
cue files have script_version 2.

### Script A2 (uncapped)

- Script A plus SWEEP and DISTRACTOR; no `--max-contacts` cap.
- SWEEP (x2): slowly from the left edge of the box to the right edge, then top to
  bottom. Cue type SWEEP, expect 1 contact.
- DISTRACTOR (x2): the other hand enters the box for 3 s while the working hand
  holds the pointer still, then leaves. Cue type DISTRACTOR, expect 1 contact.
- Score:
  - Unintended n>=3 touch-downs per minute across the whole script: all contact
    runs with n_first >= 3 in the script span `[first cue start, last cue end + 2 s]`,
    divided by the span minutes. A2 has no 3-finger cues, so every n>=3 touch-down
    is unintended. This metric is not applicable to script A (log max count 2) or
    script B (ENTER cues expect n>=3).
  - Hand-index switches: chosen-hand index switches between consecutive detected
    frames (same rule as `hand_identity`).
  - DISTRACTOR: cursor displacement in px, contact-centroid displacement in mm,
    contact lifts (count transitions from >0 to 0), and hand-index switches in the
    cue window.
  - SWEEP: cursor range as a % of monitor width and height (monitor size from
    `hyprctl monitors`).
  - HOLD STILL: cursor jitter in px (frame-to-frame cursor step) p50/p95/max.
  - Per cue: real cursor px displacement (first to last cursor sample in the cue
    window).
- Cursor log: `cursor_log.py` samples `hyprctl cursorpos` at about 20 Hz with
  wall-clock times into `cursor_<epoch>.csv`. It is read-only and never dispatches
  or sets anything. `run_trial.py` starts it with the other loggers and stops it in
  order.
- Launcher: before starting, print the active Hyprland gesture lines in the config.
  For A2, warn if lines 108-112 are active (a stray 3-finger swipe would switch
  workspace under the cue terminal). The launcher never edits the config.

### Script B2

- Keep script B cues (script_version 2).
- SWIPE3/SWIPE4 direction: net displacement direction over the n=3 (or n=4) run,
  from the first to the last frame with `count == n_first`; fourway direction if
  the net distance is >= 0.5 mm, else "none". This replaces the first-300 ms
  direction for Trial v2 only. The original first-300 ms score stays primary for
  script B.
- Workspace events: use a hypr log that covers the whole script. If the hypr log
  does not cover the 2 s after the matched touch-down, the workspace sub-criterion
  is "not evaluable", not fail.
- Do NOT compute "unintended n>=3 per minute" for B2 (its ENTER cues expect n>=3).

### Hand stickiness (pre-registered 2026-12-17 16:04 +0530)

- Keep the previously chosen hand as long as a hand within 0.25 ROI of its last
  centre is detected. Switch only after the chosen hand has been absent for 10
  consecutive frames.
- Implement as `HAND_STICKY` (default OFF) with `--sticky-hand`. Do not tune the
  0.25 or the 10 on any data.
- `hand_centres` is logged for both hands; the logged `hand_i` is the default
  rule's choice. The sticky rule can be replayed offline from `hand_centres` and
  compared with the logged default choice.

## Stray-press classification and candidate rules (pre-registered 2026-12-18 16:11 +0530)

Written before any feature table was computed for this amendment. Offline only;
no new recording. Existing logs: script A pair (`live_1797496288.npz` +
`cues_1797496302.json`) and script B pair (`live_1797496572.npz` +
`cues_1797496672.json`). The saved labels stay as they are.

### Press groups

A press is the frame where the engine `click` flag goes false -> true. Each
press belongs to one group:

- INTENDED: a press inside a CLICK, DOUBLE-CLICK or DRAG cue window, up to the
  number of presses the cue expects (`expect.presses`; CLICK 1, DOUBLE-CLICK 2,
  DRAG 1). Cue window = `[cue.start, min(cue.end + 2.0 s, next_cue.start)]`.
- EXTRA: a press in a CLICK, DOUBLE-CLICK or DRAG cue window beyond the cue's
  expected number of presses (later presses in the window).
- STRAY: a press in a POINTER, CLUTCH, HOLD STILL, ENTER, OUT, SCROLL, SWEEP,
  DISTRACTOR or SWIPE3/SWIPE4 window, or outside all cue windows.
- INTENDED BY PROTOCOL (separate group): `click` presses in the steady part of
  the guided pinch pose (pose `pinch`, pose index 5, `guided_1797348807`,
  `t` in `[1.0, 4.5]` s), and in all phased `campad_dyn_pinchdrag_r*.npz` clips
  (the 3 flat clips in the recordings folder and all sets that contain
  pinchdrag: `set_20261216_160026`, `set_20261216_163411`; 9 clips, replayed
  with the current engine because those clips do not store `click`).

### Features (at the press frame and over the 1.0 s before it)

- 2D pinch ratio: stored `pinch` at the press frame.
- 3D thumb-tip to index-tip distance in mm: Euclidean distance between world
  landmarks 4 and 8 at the press frame, multiplied by 1000.
- Index flag: `flags[0]` at the press frame.
- Index angle: `angles[0]` in degrees at the press frame.
- Index ratio: wrist-to-index-tip (landmark 8) / wrist-to-index-PIP (landmark 6)
  with the aspect correction, at the press frame.
- Armed (time since index flag last ON): press time minus the last time at or
  before the press frame with `flags[0] == True`; "none" if not ON in the 1.0 s
  lookback.
- Palm ratio: stored `palm` at the press frame.
- Hand speed: hand-centre speed at the press frame in ROI units/s, from the
  mean of the 21 image landmarks between the previous and current frame.
- Press duration: time from the press frame to the frame where `click` goes
  true -> false.
- Count history: contact count at the press frame, the maximum count in the
  1.0 s before the press, and the number of count changes in that 1.0 s.

### Candidate rules (no sweeps; only these values)

Each rule is an allow condition for a press: a press that fails the condition is
"blocked".

- R1: allow only if 3D thumb-index distance < 15 mm at the press frame.
- R1b: allow only if 3D thumb-index distance < 20 mm at the press frame.
- R2: allow only if armed (index flag ON within the previous 1000 ms,
  including the press frame).
- R3: allow only after the `click` (pinch) state has stayed true for 100 ms, or
  for 150 ms. Blocked = the click run lasts less than the dwell. Added click
  latency = time from the original press frame to the first frame at or after
  press + dwell while click is still true (p50 / min / max over emitted
  presses).
- R4: allow only if palm ratio >= 1.2 at the press frame.
- R1+R2: allow only if both R1 and R2 pass.

Report per candidate: STRAY blocked / total, EXTRA blocked / total, INTENDED
blocked / total, protocol group blocked / total, and the R3 latency. Report the
raw per-press feature table. n is small (about 10 stray vs about 8 intended in
the cue windows); this generates hypotheses and proves nothing. A 26 ms stray
press is still a click for the application, so press duration is not a measure
of harm.

## Trial v2 amendments (pre-registered 2026-12-18 16:15 +0530)

Written before any Trial v2 recording exists. Nothing below may be amended
after the first Trial v2 run. These rules apply to cue files with
`script_version >= 2`; script A and script B (`script_version 1`) keep their
original primary rules unless a secondary metric is named.

### a) SWIPE3 / SWIPE4 direction

- Primary for Trial v2 stays the net displacement direction over the
  `count == n_first` run (Trial v2 panel above).
- Secondary metric 1, peak 500 ms window: over the frames of that run with
  `count == n_first`, take every contiguous frame window whose time span is at
  most 500 ms; take the centroid displacement from the first to the last frame
  of the window; the peak window is the one with the largest Euclidean
  displacement. Its direction is fourway (left/right/up/down) if that
  displacement is >= 0.5 mm, else "none".
- Secondary metric 2, libinput cumulative direction at SWIPE_BEGIN: from the
  first frame of the `count == n_first` run, accumulate centroid path length
  frame to frame; SWIPE_BEGIN is the first frame where cumulative path length
  reaches 2.0 mm; direction is fourway of the centroid displacement from the
  first frame to that SWIPE_BEGIN frame. "none" if 2.0 mm is never reached.
- Note: the run includes the raise and the lowering of the hand. In old cue 12
  the net direction turned downward (+12 mm y) as the hand lowered. For every
  SWIPE3/SWIPE4 run, report whether the count was still >= n_first during the
  lowering, defined as the frames of the run after the end of the peak 500 ms
  window (report the number of such frames and whether any has
  `count >= n_first`).
- Workspace events per swipe are scored as before.

### b) SCROLL

- For Trial v2, success = the net contact displacement direction over the cue
  window while `count == 2` equals the expected direction. Use the centroid of
  the two valid contacts from the first to the last frame in the cue window
  with `count == 2`; direction is fourway if the net displacement is >= 0.5 mm,
  else "none". A new run start in the window is not required (old cue 20
  continued a run from cue 19: that was a scoring artifact).
- Keep contact runs per cue window as the fragmentation metric.
- For `script_version 1` the original "a run in the window has libinput class
  scroll" rule stays primary; report the net-direction view as secondary.

### c) CLICK

- For Trial v2, success = exactly one press in the cue window and that press
  has an attributed release: a press is paired with the release that ends its
  own click run (the next click true -> false transition before any later
  press). The release need not be inside the same cue window.
- The previous rule ("one press and at least one release in the cue window") is
  a scoring artifact: old cue 12 got cue 11's release. Report the old rule as
  secondary.
- For `script_version 1` the old rule stays primary; report the attributed
  pairs as secondary.

### d) Per-cue window detection and rejection counts

For every cue window report:
- frames with `n_hands > 0` and `hand_i == -1` (a hand was detected but
  rejected by the ROI),
- frames with no detection (`n_hands == 0`; for old logs without `n_hands`,
  use `det == False` and mark the reject count "not stored"),
- frames with a contact (`count > 0`).

Old logs lacked `n_hands` and `hand_i`, so SCROLL cues 23 and 24 (0/121 and
0/120 frames detected) could not be explained. New logs store both fields.

### e) A2 default hand choice vs A2 with --sticky-hand

The comparison is on the DISTRACTOR cue windows only: n = 2 DISTRACTOR cues per
run (one A2 run with the default hand choice and one A2 run with
`--sticky-hand`). Report cursor displacement in px, contact-centroid
displacement in mm, contact lifts and hand-index switches in those windows.
This is a pilot (n = 2 cues per run), not a test.

## ROI replay study (pre-registered 2026-12-18 18:03 +0530)

Written before any session log with `raw_lm` / `raw_accepted` exists. This is an
offline study of the five 2026-12-18 logs' ROI-rejection pattern; it does not
change any engine, picker or ROI behaviour.

### Scope and input

- Input: live logs that contain `raw_lm` (21x2 float16 image coordinates of the
  best raw hand per frame) and `raw_accepted` (bool). The free-use session will
  be the first such log; old logs are refused with "no raw_lm".
- `raw_lm` stores only the best raw hand per frame. Frames with `n_hands == 2`
  are excluded from the replay and reported; two-hand effects cannot be
  replayed. The comparison is on the single-raw-hand frames.
- The mapping to pad coordinates is unchanged for all variants (positions clamp
  to the pad), so gain stays identical.

### Variants (only these)

- V0: current behaviour. A hand is accepted iff its centre lies inside the ROI
  plus `ROI_SLACK` (0.02 image units), as logged.
- V1: an already-tracked hand is rejected only if its centre is more than 0.05
  ROI units outside the ROI (ROI-normalised units; 0.05 ROI = 0.035 image
  units). Untracked frames use the V0 rule.
- V2: the same with 0.10 ROI units outside the ROI (0.07 image units).

"Already-tracked": a hand becomes tracked when a frame is accepted under the
variant; it stays tracked while a raw hand is detected, including while it is
rejected (drift out and back); it stops being tracked on a frame with no raw
hand. Untracked frames always use the V0 rule.

### Measurements (per log and per variant)

- Frames where a hand was detected but rejected (`n_hands > 0`, not accepted).
- The longest run of consecutive rejected frames.
- Contact lifts caused by rejection: a `count > 0 -> 0` transition at frame j
  where a rejected frame occurs in `[j - 3, j]`.
- Pointer displacement in mm at re-acceptance: for each frame accepted after a
  rejected frame, the distance between the contact centroid (pad units /
  `PAD_RES`, 20 px/mm) on the last contact frame before the rejection and the
  first contact frame at or after re-acceptance. Report count and maximum.
- Frames recovered by each variant: frames rejected by V0 and accepted by the
  variant.

### Validity check

Replay at V0 must reproduce the logged accepted flags (`raw_accepted`) on every
replayable frame and the accepted-frame count exactly (0 mismatches). If any
frame differs, the comparison is INVALID and no support is claimed.

### Support rule

A variant is "supported" only if it removes at least 50% of the contact lifts
caused by rejection (V0 lifts > 0) AND adds no measured pointer jump over
5 mm at re-acceptance. The jump condition is met when every measurable
re-acceptance jump is <= 5 mm; a variant with no re-acceptance event at all
adds no re-acceptance jump, so the condition is met. If re-acceptance events
exist but none has contact frames on both sides, the jump cannot be measured
and the condition is not met. Nothing is adopted automatically; the result is a
proposal.

Implementation: `replay_roi.py` reuses `campad.pick_hand()` / `campad.in_roi()`.

## ROI replay study amendment (pre-registered 2026-12-19 14:25 +0530)

Written before any session log with `raw_lm` / `raw_accepted` exists. This
amends the ROI replay study above. V0, V1 and V2 stay as written, with the
same measurements, validity check and support rule. No other variants and no
sweeps are added.

The two shift values below were chosen post-hoc from the five Trial v2 logs
(working-hand centre overshoot below the ROI in rejected frames: median
1.089/1.091 ROI, p95 1.194 ROI). These V3/V4 variants are therefore labelled
post-hoc.

### Additional variants (only these)

- V3: the same ROI size shifted down by 0.10 of the frame: ROI
  (0.15, 0.25, 0.85, 0.95). A hand is accepted iff its centre lies inside this
  shifted ROI plus `ROI_SLACK` (0.02 image units), the same rule as V0. No
  tracking margin is added.
- V4: the same with the ROI shifted down by 0.15 of the frame: ROI
  (0.15, 0.30, 0.85, 1.00), same acceptance rule as V3.

The ROI size is unchanged (0.70 of the frame height). The pad mapping shifts
down with the ROI, so gain stays identical.

`raw_lm` stores full-frame image coordinates (not cropped to the ROI), so a
shifted ROI can be replayed from it. Frames with no detected hand
(`n_hands == 0`) or no finite raw landmarks still cannot be recovered. No
existing log has `raw_lm`, so V3/V4 cannot yet be validated on real data.

## Lost-gap classes (pre-registered 2026-12-20 13:31 IST)

Written before any gap classification is computed. Descriptive only, five
Trial v2 logs (1257, 1453, 1732, 1919, 2107), no tuning.

- Scope: the six pointing cue types POINTER, CLICK, DRAG, HOLD STILL, CLUTCH
  and SCROLL. Cue window = `[start, min(end + 2 s, next cue start)]` in log
  time (`ts`; cue wall times minus the npz `started`), inclusive at both ends.
  Only frames inside a cue window count for that cue. A gap cannot cross a
  window boundary.
- Coordinates: `u` (x) 0..1 left to right, `v` (y) 0..1 top to bottom, image
  coordinates. Stored `lm` are image landmarks. Stored `hand_centres` are
  ROI-normalised; convert them with `u = 0.15 + 0.70 * u_roi` and
  `v = 0.15 + 0.70 * v_roi` (fixed ROI (0.15, 0.15, 0.85, 0.85)).
- Gap: a maximal run of at least 3 consecutive log rows with `n_hands = 0`
  inside one pointing cue window. `frames` = number of rows in the gap.
  Last-seen frame = nearest earlier frame in the same log with `n_hands > 0`
  (search back across window edges); first-seen frame = nearest later frame
  in the same log with `n_hands > 0` (search forward). Duration =
  `ts[first-seen] - ts[last-seen]`. If either frame is missing, class OTHER.
- Velocity at the last-seen frame: linear least-squares slope (per second) of
  the image hand-centre over the 5 most recent frames with `n_hands > 0` up to
  and including the last-seen frame (using `hand_centres` converted to image
  coordinates; if fewer than 2 usable frames, velocity = 0). Speed is the
  magnitude `hypot(vx, vy)` in image units/s.
- EXIT-BOTTOM / EXIT-TOP / EXIT-LEFT / EXIT-RIGHT, at the last-seen frame:
  - any of the 21 stored landmarks lies beyond that image edge (bottom
    `y > 1.0`, top `y < 0.0`, left `x < 0.0`, right `x > 1.0`), OR
  - the hand centre is within 0.08 of that edge (bottom `v >= 0.92`, top
    `v <= 0.08`, left `u <= 0.08`, right `u >= 0.92`) and moving toward it
    (bottom `vy > 0`, top `vy < 0`, left `vx < 0`, right `vx > 0`).
  If more than one edge matches, use the first that matches in the order
  BOTTOM, TOP, LEFT, RIGHT.
- VANISH-MID: not EXIT, and at the last-seen frame (a) all 21 stored
  landmarks are inside the image (`0 <= x <= 1` and `0 <= y <= 1`), (b) the
  hand centre is between 0.15 and 0.85 inclusive on both axes, and (c) hand
  speed is below the cue's median speed. Cue median speed = median of
  frame-to-frame image hand-centre speeds (image units/s) between consecutive
  frames with `n_hands > 0` inside that cue's window. If the last-seen frame
  has no stored landmarks (rejected frame, `lm` NaN) or the cue has fewer
  than 2 usable centre pairs, VANISH-MID cannot be assigned.
- OTHER: every gap not in an EXIT class or VANISH-MID.
- A gap is assigned to the cue phase that contains its first lost frame; if
  no phase contains it, the label is `(reaction tail / outside phases)`.
- For VANISH-MID gaps, also report the finger `flags`, contact `count` and
  `hand_score` at the last-seen frame, with `n/a` where the log stores no
  finite value (for example a rejected last-seen frame).

## Placement v2 pre-registration (2026-12-20 13:35 IST)

Written before building `calibrate.py --placement2` or `redetect.py`.
Offline-built, dry-run only, no touchpad, no tuning after data. One person,
one session, descriptive only. Image coordinates: x=u, y=v, 0..1, top to
bottom. Camera 640x480, existing HandLandmarker options. Every cell has a
green guide rectangle, a countdown and big on-screen text; `q` or Esc aborts
and saves partial data (`frames_partial.npz`). `n_hands > 0` counts frames
where MediaPipe detects at least one hand; rejected frames (`n_hands > 0` and
`hand_i == -1`) are reported separately as rejected % of scored frames.

### Cells and pass rules

1. **LOW HOLD**: 3 s get ready, then 8 s recording. Green guide rectangle at
   image v 0.90-1.00 (x 0.05-0.95). Ask for hand centre at image v 0.90-1.00,
   hold still. Scored frames = the 8 s recording. PASS = `n_hands > 0` in at
   least 95% of scored frames. Rejected % reported separately.
2. **RAISE FROM BELOW**: 5 reps. Each rep has 2 s GET READY BELOW (hand below
   the frame), 4 s RAISE AND HOLD (scored; raise into the box at natural
   speed and hold about 2 s), then 2 s LOWER OUT (not scored). Green guide
   rectangle = the ROI box (0.15, 0.15, 0.85, 0.85). For each rep, start at
   the first scored frame with `n_hands > 0` and hand-centre image v <= 0.85;
   a rep with no such frame fails. From that start to the end of the scored
   phase, no run of consecutive `n_hands == 0` frames with time from its
   first lost frame to its last lost frame above 0.2 s. PASS = at least 4 of
   5 reps pass. Rejected % reported separately over scored frames.
3. **NATURAL FLICKS**: 12 reps: 3 LEFT, 3 RIGHT, 3 UP, 3 DOWN. Each rep has
   2 s GET READY (hand low in the box), then 2 s RECORD (one natural-speed
   flick through the box, including the low region). Green guide rectangle =
   the ROI box (0.15, 0.15, 0.85, 0.85). Scored frames = the 2 s RECORD
   phases of all 12 reps, pooled. PASS = `n_hands > 0` in at least 95% of
   scored frames AND no run of consecutive `n_hands == 0` frames with time
   from its first lost frame to its last lost frame above 0.2 s. Rejected %
   reported separately.

### Video and redetect

- `--save-video` writes `placement2.avi` (640x480 MJPG, file mode 600) under
  `placement2_<epoch>/` outside the repo, plus `frames.npz` with one row per
  video frame: cell, rep, phase, scored, cell-relative time, `n_hands`,
  `hand_i`, score, landmarks and centres. The video stays local only; it can
  show the face and room. The user decides when it is deleted.
- `redetect.py` replays that video offline through the same HandLandmarker
  options with only `min_hand_detection_confidence` changed: 0.6 (current),
  0.4 and 0.3. It refuses to run without the video. Per cell it reports the
  number of scored frames with a hand at each threshold and the frames
  recovered (no hand at 0.6, hand at the lower threshold).
- A lower threshold counts as helping only if it recovers frames AND the user
  confirms by eye on a contact sheet (up to 12 recovered frames per cell per
  lower threshold, labelled with the video frame number) that a hand is
  really there. False positives are reported after that eye review; nothing
  is adopted automatically.

## Eye ground-truth pre-registration (2026-12-20 18:36 IST)

Written before looking at any new tile. This is an offline eye-label check of
frames with no hand at 0.6 in the redetect replay. It does not change any
placement v2 pass rule.

Categories for a frame with no detection at 0.6:
- A: a hand is fully in view (no part of the hand is cut by an image edge).
- B: a hand is partly in view and cut by the bottom edge.
- C: no hand is in the image.
- D: unclear (cannot decide A, B or C from the tile; includes a hand partly
  visible only at another edge, or too blurred/dark/small to judge).

Sample: scored-phase frames in RAISE FROM BELOW and NATURAL FLICKS that have
no hand at 0.6 in the redetect replay and are NOT recovered at 0.3. From the
existing redetect report, RAISE has 152 lost at 0.6 and 19 recovered at 0.3,
so n = 133 lost-not-recovered; FLICKS has 80 lost at 0.6 and 8 recovered at
0.3, so n = 72 lost-not-recovered. Take a uniform random sample without
replacement of up to 40 frames per cell using fixed seed 20261220 (40 RAISE,
40 FLICKS). Add all 27 frames recovered at 0.3 (19 RAISE, 8 FLICKS). Total
107 tiles.

Tiles: raw 320x240 video frames, no skeleton and no overlay. The file name is
an index only (`t000.png` ...); the key file with frame numbers stays
separate. Save under `placement2_<epoch>/labels/` with folder mode 700. Label
by eye from the tiles only, before joining labels with engine output or
last-seen classes. Save the labels file and record its timestamp before the
first join. Report counts per category and cell, a confusion table against
the last-seen exit/mid-frame class, ambiguous tiles (do not guess), and the
7 RAISE frames recovered at 0.3 that were not on a contact sheet.

## Tracking and presence variant pre-registration (2026-12-20 18:54 IST)

Written before extending `redetect.py` or replaying any variant. Only the
three HandLandmarker confidence options change; same video, camera frame
size, timestamps and all other options stay fixed. No change to `campad.py`
constants. Offline only; report only.

Variants (detection / presence / tracking):
- V0: 0.6 / 0.5 / 0.5 (current)
- V1: 0.6 / 0.3 / 0.3
- V2: 0.4 / 0.3 / 0.3
- V3: 0.3 / 0.3 / 0.3

No other variants will be tried. Per cell and variant, report:
- frames with a hand in the scored phases (count and % of scored frames);
- RAISE FROM BELOW: reps passing and longest lost gap after the first scored
  frame with a hand and hand-centre image v <= 0.85. A rep passes if it
  reaches v <= 0.85 and has no lost run longer than 0.2 s after that first
  reach; PASS = at least 4 of 5 reps. Hand centre is the mean of the 21
  landmarks of the first detected hand;
- NATURAL FLICKS: pooled detection and longest lost gap;
- frames recovered (no hand at V0, hand at the variant) and frames lost
  (hand at V0, no hand at the variant) versus V0, and net = recovered - lost,
  over scored frames;
- index-tip jitter at rest in LOW HOLD: for consecutive scored LOW HOLD
  frames that both have a hand at that variant, Euclidean pixel step of
  index fingertip landmark 8 (x*640, y*480); report p50 and p95 in pixels and
  the number of pairs;
- contact sheets of up to 12 recovered frames per variant and cell (spread
  across the recovered list) for the false-positive eye check. Describe only
  what is visible on the sheets. Report any tile labelled with a frame number
  that has no real hand.

A variant counts as helping only if it strictly increases RAISE reps passing
or FLICKS pooled detection AND the eye check finds no false positives.

## LOW HOLD v2 pre-registration (2026-12-20 19:09 IST)

Written before changing `calibrate.py --placement2` or running LOW HOLD v2.
LOW HOLD v2 replaces the old LOW HOLD cell. RAISE FROM BELOW and NATURAL
FLICKS stay as they are, with their pass rules unchanged (>=4 of 5 reps;
>=95% pooled and no gap >0.2 s). Offline-built, dry-run only, no touchpad.

- LOW HOLD v2: 3 s GET_READY, then 8 s HOLD (scored). Target: wrist at or
  beyond the bottom edge (image v >= 0.95) while the fingertips stay in view
  (v <= 0.85). Green guide rectangle at image v 0.95-1.00 (x 0.05-0.95)
  marks the wrist zone.
- Per-frame wrist v = y of wrist landmark 0. Per-frame fingertip v = largest
  y among the five fingertip landmarks (4, 8, 12, 16, 20), i.e. the lowest
  fingertip on screen. Use the detected hand landmarks (accepted hand if
  accepted, else the best raw detected hand); if there is no hand, both are
  NaN.
- Preview shows a live readout of wrist v and fingertip v from the detected
  landmarks. It turns green when wrist v >= 0.95 AND fingertip v <= 0.85.
  When there is no detection, the preview says so.
- Valid test: median wrist v >= 0.95 AND median fingertip v <= 0.85 over
  scored frames with finite wrist/fingertip values. If there are no finite
  frames, the cell is not tested.
- PASS: valid test AND `n_hands > 0` in at least 95% of scored frames.
  FAIL: valid test AND `n_hands > 0` in less than 95% of scored frames.
  Otherwise the result is "not tested". Rejected frames (`n_hands > 0` and
  `hand_i == -1`) are reported separately.
- `--note TEXT` is saved in the npz metadata and printed in the report, so
  the lighting condition can be recorded.
- One run per lighting condition cannot separate small differences. In this
  run, lost flick frames were concentrated in 3 of 12 flicks (reps 1, 7, 11;
  the saved recorded data show all 96 lost flick frames there).

## False-positive control and descriptive checks (pre-registered 2026-12-21 19:11 IST)

Written before computing variant detections on negative controls or viewing
new tiles. Offline only; no placement v2 rule changes.

### Step 1a - negative controls

- Ground truth: the 35 `sample_lost` tiles labelled C (no hand in the
  image). For V0-V3, count the frames with a hand detection. A detection on a
  C frame is a false positive.
- Descriptive only (not ground truth): all frames in GET_READY and LOWER
  phases (hand is meant to be out), detections per variant and cell.

### Step 1b - unshown recovered frames

- For V1, V2, V3 and cells RAISE FROM BELOW and NATURAL FLICKS, take all
  recovered frames vs V0 that are not on the existing variant contact sheet.
  The existing sheet has the up-to-12 spread frames chosen by linspace, the
  same rule as `redetect._sheet_indices`.
- If more than 40 remain for one variant and cell, take a uniform random
  sample without replacement of 40 with fixed seed 20261221.
- Tiles: raw 320x240 video frames, no skeleton and no overlay, file names
  index only (`u000.png` ...), separate key, folder mode 700, files mode 600,
  under `placement2_<epoch>/fp_check/`.
- Label by eye from the tiles only: `real hand`, `part of a hand` (cut by an
  image edge), `not a hand`, or `unclear`. Save the labels file before joining
  labels with any engine output. Record the labels file timestamp and the
  first join timestamp.
- `not a hand` is a false positive. `unclear` does not confirm a hand.
- A variant counts as free of false positives only if every checked tile is
  `real hand` or `part of a hand` and the 35 negative-control frames give zero
  detections. Report recovered total, already shown, newly checked, unchecked,
  label counts and false positives per variant and cell.

## Visible-but-missed A frames (pre-registered 2026-12-21 19:11 IST)

Written before computing features for these frames or viewing them again.
Descriptive only; n is small; nothing is tuned.

- Frames: the 29 `sample_lost` tiles labelled A (still lost at 0.3) and the 9
  `recovered_03` tiles labelled A (recovered at 0.3).
- Detection for neighbours: single-threshold redetect replay at 0.3 in the
  same cell. Hand centre = mean of the 21 image landmarks of the first
  detected hand, in pixels (x*640, y*480). For a target frame f: previous
  detected frame = nearest frame before f in the same cell with a hand at
  0.3; next = nearest frame after f. Speed = centre displacement between prev
  and next divided by the frame count difference (px/frame) and by the time
  difference (px/s). Time since last detection = t(f) - t(prev); time until
  next = t(next) - t(f). If either side is missing, report n/a.
- Box image features: ROI box (0.15, 0.15, 0.85, 0.85) on the raw video frame
  (640x480 BGR -> grayscale). Laplacian variance = `cv2.Laplacian(gray,
  cv2.CV_64F).var()`. Luma contrast = p95 - p5 of the grayscale values in the
  box; also report mean luma. Compute at target frame f and at the prev and
  next detected frames; report all three.
- Tile description by eye from the existing 320x240 tiles: palm or back of
  hand; fingers up, curled, or pointing at the lens; orientation; blur; motion
  smear; any visible hand. Report counts and which features co-occur. State
  plainly that n is small, nothing is tuned, and co-occurrence is not cause.

## Preprocessing variants (pre-registered 2026-12-21 19:11 IST)

Written before applying preprocessing or replaying any variant. Same video,
frame order, timestamps and HandLandmarker options except the stated
confidence values. Nothing in `campad.py` changes. No other variants.

- P0 raw: no preprocessing; V0 thresholds 0.6/0.5/0.5.
- P1 gamma: each 8-bit channel of the BGR frame mapped by
  `out = round(255 * (in/255)^0.6)`; V0 thresholds.
- P2 CLAHE: BGR to LAB, `cv2.createCLAHE(clipLimit=2.0,
  tileGridSize=(8,8))` on the L channel, back to BGR; V0 thresholds.
- P2+V2: same CLAHE as P2; V2 thresholds 0.4/0.3/0.3.

Metrics per cell and variant: scored frames with a hand (count and %);
recovered and lost vs P0 over scored frames and net = recovered - lost;
RAISE reps passing (>=4 of 5; no lost gap >0.2 s after first hand-centre
v<=0.85) and longest gap per rep; FLICKS pooled detection and longest lost
gap; how many of the 38 A-labelled frames (29 `sample_lost` A + 9
`recovered_03` A) have a detection and how many are recovered vs P0;
detections on the 35 eye-C frames.

Per-frame preprocessing cost at 640x480: time the preprocessing function
alone on every video frame; report median and p95. If median or p95 is above
3 ms, the variant is infeasible for a 30 fps loop, and this is stated. Also
report full replay ms/frame for reference.

Eye check of recovered frames: for each preprocessing variant and cell with
recovered frames vs P0, make raw tiles (the video frame before preprocessing,
no skeleton or overlay) of ALL recovered frames not already on a sheet for
that variant and cell (up to 40; fixed seed 20261221 if more), index-only
file names, separate key, mode 700/600 under
`placement2_<epoch>/preproc_check/`. Label by eye (`real hand` / `part of a
hand` / `not a hand` / `unclear`) from tiles only and save labels before
joining with engine output. Record timestamps.

Helping rule, stated before computing: a preprocessing variant counts as
helping only if it raises FLICKS pooled detection by at least +3 percentage
points OR raises RAISE reps passing by at least +1 rep (from P0), AND the eye
check finds no false positives (all checked tiles real hand or part of a hand;
no not-a-hand and no unclear; the 35 eye-C frames give zero detections), AND
preprocessing cost p50 and p95 are both under 3 ms. Report only; do not change
`campad.py`.

## False-positive control redo (pre-registered 2026-12-21 19:55 IST)

Written before building the new tiles, before computing the recovered frame lists
for this check, and before viewing any of the new tiles. Offline only; no
placement v2 pass rule changes. This replaces the Step 1 check of 19:11 IST for
the blinded-batch requirement.

### Checks

- Check V2: recovered frames of V2 (0.4/0.3/0.3) vs V0 (0.6/0.5/0.5), cell
  RAISE FROM BELOW and cell NATURAL FLICKS.
- Check P2: recovered frames of P2 (CLAHE, V0 thresholds) vs P0 (raw, V0
  thresholds), same two cells.
- Check P2+V2: recovered frames of P2+V2 (CLAHE, V2 thresholds) vs P0, same two
  cells.
- Recovered = scored frame with no hand in the base variant and a hand in the
  checked variant. Pool the two cells and remove duplicate frame numbers.

### One shuffled batch per check session

The three checks share one batch so the labeller cannot tell which check a tile
belongs to. The batch contains:

(i) every recovered frame from the three checks above (union by frame number);
(ii) the 35 eye-C no-hand frames from `labels/labels.csv` (known negatives);
(iii) 35 known positives: scored frames with a hand at V0, sampled without
replacement with fixed seed 20261221 from the V0-detected scored frames of
RAISE FROM BELOW and NATURAL FLICKS.

Tiles are identical raw 320x240 video frames (no skeleton, no overlay), file
names are an index only (`x000.png` ...), the order is shuffled with fixed seed
20261221, and the key is kept in a separate file. Folder mode 700, file mode
600, under `placement2_<epoch>/fp_check2/`. The labeller sees only the tiles and
does not see the key.

### Labels, timing and join

- Labels per tile: `real hand`, `part of a hand`, `not a hand`, `unclear`.
  `not a hand` is a false positive. `unclear` does not confirm a hand.
- Save the labels file first and print its sha256 and mtime. The join is a
  separate command, run at least 60 s after the labels file mtime; the join
  script refuses to run when the labels file is newer than 60 s. The join prints
  the labels file sha256 and mtime again.
- False-positive rate = negative-control tiles labelled `not a hand` or
  `unclear` divided by 35. False-negative rate = known-positive tiles labelled
  `not a hand` or `unclear` divided by 35. Both rates are reported next to every
  recovered frame label.
- A check shows no false positives only if every recovered tile for that check
  is labelled `real hand` or `part of a hand`. Any negative tile that the
  labeller says looks like a hand is reported plainly.

## Prediction for the lighting run (pre-registered 2026-12-21 19:55 IST)

Written before analysing any front-lighting recording. Offline only.

- Hypothesis from the baseline video: visible-but-missed A frames are blurrier
  and are re-found slowly (lost-A box Laplacian variance median 31.8 vs 59-118
  for detected frames; median 0.58 s since the last detection).
- Prediction: with front lighting, box Laplacian variance and luma contrast
  rise, mean luma rises, and detection per cell rises by more than the Step 2
  noise floor (the frame difference between V0 replay on the original video and
  V0 replay on the video encoded one more time).
- Metrics per cell and condition: scored frames with a hand (count and %),
  RAISE FROM BELOW reps passing (>= 4 of 5) and longest lost gap per rep,
  NATURAL FLICKS pooled detection and longest lost gap, box Laplacian variance
  and luma contrast (p95 - p5) in ROI box (0.15, 0.15, 0.85, 0.85) for detected
  frames and for missed A-labelled frames, mean luma in the box, and effective
  fps (frames / time span, p50/p95/max frame gap).
- Compare the lighting run with the baseline only against the noise floor. One
  run per condition cannot separate small differences; this is stated with
  every result. Nothing is adopted.

## Camera control test (pre-registered 2026-12-21 20:04 IST)

Written before any camera control is changed. `v4l2-ctl` (v4l-utils) is not
installed, so no control value was read or changed. Apply nothing until the
values are read and the test is run by the user in front lighting.

- Read and save current values on `/dev/video0` (HP 5MP Camera, colour):
  `v4l2-ctl -d /dev/video0 --list-ctrls` and `--list-formats-ext`.
- Conditions, all in front lighting, one run each with
  `calibrate.py --placement2 --dry-run --save-video --note "<condition>"`:
  baseline (no control change), BLC on (`backlight_compensation=1`), BLC off
  (`backlight_compensation=0`), and short manual exposure (`auto_exposure=1`
  with `exposure_time_absolute` set to half of the current value; only if the
  current value is finite and the listed range allows it).
- Cells: RAISE FROM BELOW and NATURAL FLICKS. LOW HOLD v2 is reported too.
- Success rule: a control setting counts as helping only if, compared with the
  front-lighting baseline in the same session, it raises box Laplacian variance
  and luma contrast, and it passes RAISE FROM BELOW (>= 4 of 5 reps) or
  NATURAL FLICKS (>= 95% pooled and no lost gap > 0.2 s), and the recovered
  frames contain no false positives on frames with no hand (checked by eye),
  and the gain exceeds the Step 2 noise floor. One run per condition cannot
  separate small differences; a direction that is not clearly better on both
  cells is not adopted.
- Directions: BLC on vs off and short manual exposure vs auto exposure. The
  earlier BLC-off proposal is not assumed to help: BLC normally brightens a
  backlit subject, so BLC off can make the hand darker.
- Controls can persist until the camera is reset or replugged. Restore the
  saved values after every run with
  `v4l2-ctl -d /dev/video0 --set-ctrl=backlight_compensation=<orig>,auto_exposure=<orig>,exposure_time_absolute=<orig>,gain=<orig>,brightness=<orig>`.

## Independent labeller check (pre-registered 2026-12-22 16:44 IST)

Written before building `label_tiles.py` and before the user labels the tiles.
Offline only: no camera, no uinput, no pointer moves, no config change, nothing
deleted. The earlier eye labels stay as they are. This replaces the agent as
the labeller for the same 143 tiles.

### Batch and tool

- Batch: the same 143 raw 320x240 tiles from `placement2_1797754977/fp_check2/`
  (`x000.png` ... `x142.png`): 59 recovered frames for V2, P2 and P2+V2, the 35
  eye-C negatives and the 35 V0-detected positives.
- `label_tiles.py` shows the tiles one at a time in a cv2 window
  (`QT_QPA_PLATFORM=xcb`, as in `campad.py`), in a new shuffled order (fixed
  seed 20261222) with new index names (`y000.png` ...). Tiles are enlarged 3x.
  There is no overlay on the tile, no file name and no frame number. The window
  shows only "tile N of 143" and the key legend. A fresh key file (`key.csv`,
  new tile -> source tile -> frame, group, checks) stays separate and the tool
  never shows it. No label is shown to the labeller by the tool.
- Keys: `h` = real hand, `p` = only part of a hand, `n` = no hand, `u` =
  unclear, `b` = back one tile, `q` = save and quit. The labels file is saved
  after every tile with a temp file + rename, so nothing is lost on a crash.
  `--resume` continues from the first unlabelled tile. A fresh labels file is
  separate from the key file.
- Labels file: `labels.csv` (index, tile, label) in `fp_check3/` (folder mode
  700, files mode 600).

### Join rule and report items

- The join is a separate command, run at least 60 s after the labels file
  mtime. It refuses to run when the labels file is newer than 60 s. It prints
  the labels file sha256 and mtime at save and at join.
- False-positive rate = negative-control tiles labelled `h` or `p`, divided by
  35. False-negative rate = known-positive tiles labelled `n` or `u`, divided
  by 35. Both rates are printed next to every recovered-frame label.
- Report items: the user's false-positive rate on the 35 known negatives and
  false-negative rate on the 35 known positives; the agent-versus-user
  confusion matrix (h/p/n/u) over all 143; the user's labels on the recovered
  tiles per variant (V2, P2, P2+V2); the user's labels on frames 2318, 2317,
  367 and 368, and on the 11 negatives that the agent called hand-like; whether
  the user's labels agree with the earlier C labels.

## Camera control test amendment (pre-registered 2026-12-22 16:52 IST)

Written after a read-only `v4l2-ctl` listing and before any camera control is
changed. `v4l2-ctl` (v4l-utils 1.32.0) is installed. Read-only results on the
colour node `/dev/video0` (HP 5MP Camera): `--list-ctrls` has
`backlight_compensation` (int 0..1, default 0, value 0), `auto_exposure`
(menu 0..3, value 3 = Aperture Priority Mode), `exposure_time_absolute`
(int 40..10000, default 312, value 312, flags=inactive), `gain` 0..4 (value 0),
`brightness` -64..64 (value 0), `gamma` 72..500 (value 100).
`--list-formats-ext` lists MJPG 640x480 at 30 and 15 fps. `--list-devices` shows
colour nodes `/dev/video0`, `/dev/video1` and IR nodes `/dev/video2`,
`/dev/video3`.

- While `auto_exposure` is on, `exposure_time_absolute` is marked `inactive`.
  Its value (312) is not meaningful as the current exposure, so "half the
  current exposure" is not proposed.
- Short manual exposure condition: `auto_exposure=1` and
  `exposure_time_absolute = clamp(round(312 * 70 / L), 40, 10000)`, where L is
  the ROI-box mean luma measured in the front-lit baseline recording with auto
  exposure (target mean luma 70). The measured luma from the completed
  front-lit folder `placement2_1797937643` is L = 121.8, which gives 179. Use
  the L measured in the baseline of the same session. If the first manual
  frames show mean luma outside 50..120, report that and do not repeat the run;
  nothing is tuned after data.
- The two-direction BLC test (on vs off, and short manual exposure vs auto,
  against the same-session front-lit baseline, on RAISE FROM BELOW and NATURAL
  FLICKS) and its success rule stay as pre-registered on 2026-12-21 20:04 IST.
  Nothing is applied and no camera-control test is run now.

## Camera control test amendment (pre-registered 2026-12-22 17:18 IST)

Written before any camera control is changed. Offline only; nothing is applied
and no camera-control test is run now. This replaces the manual-exposure rule
of the 2026-12-22 16:52 IST amendment.

### Arms

- `backlight_compensation` is already 0 (off) in the baseline, so the "BLC
off" arm duplicates the baseline and is removed. Arms: baseline (BLC 0, auto
exposure), BLC 1 (`backlight_compensation=1`), and manual exposure.
- Read-only `v4l2-ctl -d /dev/video0 --get-ctrl=auto_exposure,exposure_time_absolute`
returns `auto_exposure: 3 (Aperture Priority Mode)` and
`exposure_time_absolute: 312`; `--list-ctrls` marks `exposure_time_absolute`
as `flags=inactive` with `min=40 max=10000 step=1 default=312`. The Linux
kernel camera-control documentation says `V4L2_CID_EXPOSURE_ABSOLUTE` is in
100 us units (1 = 1/10000 s, 10000 = 1 s), and uvcvideo maps UVC exposure in
the same 100 us units. So 312 = 31.2 ms and the range is 4 ms .. 1000 ms.
That value is still not the live exposure (the control is inactive while auto
exposure is on). The live exposure cannot be read while auto exposure is on:
`--get-ctrl` returns the inactive default, and this node lists Video Capture
only (no Metadata Capture in Device Caps), so a UVC metadata read is not
available either. The 16:52 IST formula
`clamp(round(312 * 70 / L), 40, 10000)` is removed.
- Manual exposure arms (order: `auto_exposure=1`, `gain=0`, then
`exposure_time_absolute`): short 40 (4 ms), medium 80 (8 ms), long 160 (16
ms). One run each, in front lighting.

### Rules

- ROI box (0.15, 0.15, 0.85, 0.85) mean luma of each run. If it is outside
50..120, report that and do not repeat the run; nothing is tuned after data.
- Cells: RAISE FROM BELOW and NATURAL FLICKS; LOW HOLD v2 is reported too
(validity: median wrist v >= 0.95, fingertip v <= 0.85; PASS/FAIL or "not
tested").
- Floors when reading any replay-based difference, stated together: (i)
repeat-replay and one re-encode noise: LOW HOLD 0, RAISE 5, FLICKS 2 frames;
(ii) the live-versus-replay gap on the baseline: LOW HOLD 0, RAISE 11, FLICKS
16 frames (27 total). Any replay-based difference is read against floor (ii).
- Two runs of one cell cannot separate small differences; one run per
condition is stated with every result.
- Wrapper `scripts/camera_test.sh` (proposed, not run): saves
`v4l2-ctl --list-ctrls` to a file, applies one setting, runs
`calibrate.py --placement2 --dry-run --save-video --note "..."`, and restores
the saved values in a trap on EXIT/INT/TERM, with `auto_exposure` back to its
original value (3). The restore is checked with a before/after
`--list-ctrls` diff.
- Nothing is adopted; `campad.py` does not change.

## Downstream engine replay check (pre-registered 2026-12-22 17:31 IST)

Written before any engine replay is computed. Offline only; report only.

- Engine: `campad.GestureEngine` with the current defaults (same pipeline as
  `campad.py`: `update(lm, t)` in frame order, `aspect = 640/480`). Feed the
  stored replay landmarks for the baseline `placement2_1797754977` V0 and V2
  detections (from the variant replay of `placement2.avi`), with `t = frame /
  30.0` s and `lm = None` on a frame with no detection.
- Cells: RAISE FROM BELOW and NATURAL FLICKS (scored frames), per cell and
  variant V0 and V2. Report: contact frames (`count > 0`), touch-downs (`count`
  > 0 after 0), count changes (`count` differs from the previous frame), and
  click frames (`click` true; any click in these cells is stray because there
  is no pinch cue).
- List every frame where V2 produced a click, a touch-down with `count >= 2`,
  or a count change that V0 did not.
- For the 14 V2 recovered tiles that the independent labeller called `part of a
  hand`: report the finger flags and the engine count at that frame.
- Nothing is adopted.

## FLICKS worsening analysis (pre-registered 2026-12-22 17:31 IST)

Written before computing any metric for this comparison. Offline only; report
only.

- Runs: lamp run `placement2_1797937643` vs baseline `placement2_1797754977`.
- Per-flick table, both runs, per direction (reps 1-3 LEFT, 4-6 RIGHT, 7-9 UP,
  10-12 DOWN, 3 flicks each): detection % (live `n_hands > 0` on scored FLICK
  frames) and longest lost gap (first to last lost frame, seconds; count).
- Hand motion, both runs, per flick: hand-centre path length (px, image centre
  of the 21 landmarks on frames with a hand) and mean speed (px/s) over
  consecutive detected frames, flick duration from the FLICK phase markers,
  and the fraction of the flick's frames with a hand. Report whether the lamp
  run was faster (medians and per-flick table) and whether detection is related
  to speed in either run (per-rep table; missed-frame speed vs detected-frame
  speed). No cause claim.
- Position: bright blob (>250) centres from the lighting features: new run
  x 257-321, y 177-250 (centre 289, 213.5 px); baseline x 148-233, y 244-365
  (centre 190.5, 304.5 px). For every missed flick frame in both runs: the
  last and the next detected hand centre (px), and the count of lamp-run missed
  frames with a hand centre within 60 px of the new blob centre, versus the
  same count for the baseline blob centre in the baseline run. This is not
  proof.
- Contact sheet: raw frames, no overlay, no skeleton: the 12 worst-missed
  frames of the lamp run and 6 from the baseline weak flicks. Describe only what
  is visible: lamp or window and where; hand overexposed, silhouetted or
  blurred; any part of a hand visible. Eye-label statements carry the 31%
  false-positive rate for hands. Saved under the run folder (mode 600), not
  committed.
- Summary: the lamp and the blind changed together, one run per condition, and
  the practice effect is not controlled. The pre-registered prediction
  (detection rises in every cell) held for RAISE and failed for FLICKS.

## Free-use session analysis (pre-registered 2026-12-22 17:31 IST)

Written before a free-use session exists. Offline only; report only. Log:
`run_trial.py --script FREE` (safe mode, `--max-contacts 2`, with marks).

- Detection / rejected / lost % over the whole log: `n_hands > 0` / (`n_hands >
  0` and `hand_i == -1`) / `n_hands == 0`, each divided by all frames.
- Gap classification: apply the Lost-gap classes (2026-12-20 13:31 IST) to the
  whole log (no cue windows): a gap is a maximal run of at least 3 consecutive
  `n_hands == 0` frames; last-seen = nearest earlier frame with `n_hands > 0`,
  first-seen = nearest later frame with `n_hands > 0`; velocity from the 5
  most recent detected frames; EXIT-BOTTOM/TOP/LEFT/RIGHT (a landmark beyond
  the edge, or centre within 0.08 of the edge and moving toward it), VANISH-MID
  (all landmarks inside, centre 0.15..0.85, speed below the log median speed),
  OTHER otherwise. Caveat: after a long gap the hand can move, so the last-seen
  position is unreliable; the class describes the last-seen frame, not proof.
- Contact lifts caused by rejection: count > 0 to 0 within 3 frames of a
  rejected frame (`n_hands > 0`, `hand_i == -1`). Report each lift frame.
- ROI replay V0-V4 on `raw_lm` with `replay_roi.py`: run the validity check
  first (V0 must match the logged accepted flags and counts exactly; otherwise
  INVALID and no support claimed). Report lifts removed or added per variant
  and whether any variant removes the rejection-caused lifts without a pointer
  jump > 5 mm (pre-registered limit in `replay_roi.py`).
- Stray presses per minute: free use has no cue windows, so report all presses
  (`click` false->true) per minute, and call a press stray when it falls in the
  3.0 s before a mark (marks are the user's report of an unwanted event); also
  report stray presses per minute.
- Contact runs shorter than 250 ms: number and list.
- Marks (`analyse_live.py --marks`): the events before each mark (3 s window),
  ranked, with n; and the number of marks.
- Hand height: image v of the wrist (landmark 0) and the index fingertip
  (landmark 8) on accepted-hand frames, median and fraction of frames with
  wrist v >= 0.95.
- fps and gaps: effective fps, frame gap p50/p95/max, count of gaps > 50 ms.
- Questions, stated now: (1) which event type precedes most marks; (2) whether
  ROI rejection or lost frames precede marks more often than their share of
  time; (3) whether any ROI variant would remove the lifts without a pointer
  jump > 5 mm.
- Commands to run afterwards:

```bash
.venv/bin/python run_trial.py --script FREE --minutes 10
# during the session, press the mark key (or run): scripts/campad-mark.sh
.venv/bin/python analyse_live.py ~/.local/share/campad/recordings/live_<epoch>.npz \\
  --marks ~/.local/share/campad/recordings/marks_<epoch>.txt \\
  --hypr-events ~/.local/share/campad/recordings/hypr_<epoch>.log \\
  --cursor ~/.local/share/campad/recordings/cursor_<epoch>.csv
.venv/bin/python replay_roi.py ~/.local/share/campad/recordings/live_<epoch>.npz
```

## Note on the lamp and the camera plan (2026-12-22 17:31 IST)

The front lamp raised hand-box sharpness about 4x (Laplacian variance 164 vs
39), so auto exposure probably chose shorter exposures. Lamp placement is a
bigger lever than the manual-exposure arms. The pre-registered camera plan is
unchanged. Nothing is applied and `scripts/camera_test.sh` is not run.

## Free-use A/B comparison (pre-registered 2026-12-23 00:07 IST)

Written before any free-use session exists. Offline only; report only.

- Sessions, one each, same seat, same light, same mark key (`scripts/campad-mark.sh`
  records one wall-clock timestamp per mark), same 10 minutes, same safe mode
  (`--max-contacts 2`, automatic for FREE):
  - FREE-A: current setup. `.venv/bin/python run_trial.py --script FREE
    --minutes 10 --note "FREE-A: current setup"`.
  - FREE-B: after the user tilts the screen forward until the `campad.py
    --dry-run --preview` readout is GREEN while the hand is held in the natural
    pointing and clicking position. `.venv/bin/python run_trial.py --script
    FREE --minutes 10 --note "FREE-B: screen tilted forward"`.
- The readout (display only; no engine, ROI or log change): wrist v = image y
  of landmark 0, tip v = image y of the index fingertip (landmark 8). GREEN:
  wrist v < 0.95 AND tip v < 0.90. RED: wrist v >= 0.95. AMBER: wrist v < 0.95
  and tip v >= 0.90. "no hand" when there is no accepted hand. A thin line marks
  v 0.95. The `--note` text is saved in the live log metadata (`note`) and
  printed at the end.
- Accepted frames = frames with `hand_i >= 0` (chosen hand); all frames = every
  log frame. Time from the log frame timestamps. Landmarks from the chosen
  accepted hand (`lm`). One session per condition, so all results are
  descriptive only.
- Primary metric: fraction of accepted frames with wrist v >= 0.95.
- Secondary metrics:
  - lost % = `n_hands == 0` / all frames; rejected % = (`n_hands > 0` and
    `hand_i == -1`) / all frames; also report their sum.
  - contact lifts caused by rejection: count > 0 to 0 (frame i with
    `count[i-1] > 0` and `count[i] == 0`) and a rejected frame at j with
    i-3 <= j <= i. Report the count and each lift frame.
  - marks per minute = marks in `marks_<epoch>.txt` / log duration in minutes.
  - stray presses per minute: a press is a `click` false->true frame. A press
    is stray when the pinch ratio (thumb-index distance / palm length) was not
    below `PINCH_ON` (0.24) on any frame in the 0.5 s before the press frame
    (frames with t in [t_press - 0.5, t_press)), i.e. the thumb and index were
    not close in that window. Report count / log minutes. (The 2026-12-22
    17:31 IST definition, presses in the 3 s before a mark, is reported
    separately.)
  - contact runs shorter than 250 ms: number and list.
  - wrist v and tip v medians over accepted frames.
- ROI replay V0-V4 on `raw_lm` (`replay_roi.py`) and the gap classification
  stay as pre-registered (2026-12-22 17:31 IST) for FREE-A and FREE-B
  separately. Validity first: V0 must match the logged accepted flags and
  counts exactly, otherwise INVALID and no support is claimed. If a session has
  no `raw_lm`, say so and claim nothing from the replay.
- Decision rule (chosen before the data): the physical change (screen tilted
  forward in FREE-B) counts as helping if the primary metric falls below 25%
  (it was 57% in the Trial v2 logs) AND (lost % + rejected %) in FREE-B does
  not rise above FREE-A AND marks per minute in FREE-B does not rise above
  FREE-A. Anything else is "not shown". One session per condition: a practice
  effect and a different task mix can all move these numbers; this comparison
  is descriptive and does not prove cause.
- Commands for the two sessions and the analysis of both:

```bash
# FREE-A (current setup)
.venv/bin/python run_trial.py --script FREE --minutes 10 --note "FREE-A: current setup"
# during each session, press the mark key (or run scripts/campad-mark.sh)

# check and set the screen tilt for FREE-B (stop the preview with q or Esc)
.venv/bin/python campad.py --dry-run --preview
# FREE-B (screen tilted forward until the readout is GREEN in the natural position)
.venv/bin/python run_trial.py --script FREE --minutes 10 --note "FREE-B: screen tilted forward"

# analysis, run once with the FREE-A <epoch> and once with the FREE-B <epoch>
.venv/bin/python analyse_live.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --marks ~/.local/share/campad/recordings/marks_<epoch>.txt \
  --hypr-events ~/.local/share/campad/recordings/hypr_<epoch>.log \
  --cursor ~/.local/share/campad/recordings/cursor_<epoch>.csv
.venv/bin/python replay_roi.py ~/.local/share/campad/recordings/live_<epoch>.npz
```

## Free-use A/B comparison amendment (pre-registered 2026-12-23 15:48 IST; final)

Written before any free-use session exists. This amendment replaces the
stray-press bullet and the primary metric of the 2026-12-23 00:07 IST section.
It is final: no rule in the FREE-A / FREE-B comparison may change after the
first session.

- Withdrawn: the stray-press definition "pinch ratio not below PINCH_ON on any
  frame in the 0.5 s before the press". It can never hold, because a press
  needs the pinch latch (two frames below PINCH_ON). It is the same flaw as the
  earlier "press without a recent pinch". No automatic definition of
  "unintended" exists. The only intent signals in free use are the user's marks
  and the user's own intended-click count.
- Press metrics (replace the stray-press bullet):
  - (a) presses total and per minute of the log duration; a press is a `click`
    false->true frame (the first frame counts as after false).
  - (b) share of presses within 3 s before a mark (presses in [mark - 3 s,
    mark] for any mark), and share of marks with at least one press in the
    3 s before the mark.
  - (c) the user's self-reported intended clicks N for the session (given
    after the session), entered as `analyse_live.py <live.npz>
    --intended-clicks N`, which prints N, the press count and the difference
    (presses - N); report the same numbers.
  - (d) per press, descriptive: duration (press frame to the frame where
    `click` falls, in ms from the log timestamps); index flag (`flags[0]`) at
    the press frame; whether the pinch latched while the count was 0; and
    hand-centre speed at the press frame. Speed = Euclidean step of the mean of
    the 21 landmarks (ROI-normalised with `campad.to_uv`) between consecutive
    accepted-hand frames divided by their time step, in ROI units/s; NaN when
    the previous frame has no accepted hand. The live log does not store the
    engine pinch state, so "the pinch latched while the count was 0" is read
    from a `campad.GestureEngine` replay on the logged accepted hand (`lm`,
    `None` on frames with `hand_i < 0`, `t = ts`): validity first, the replay
    must reproduce the logged `count`, `click` and `flags` on every frame;
    otherwise INVALID and say so. If the log has no `lm`, say so.
  - (e) presses shorter than 300 ms, and re-presses within 1 s (a press whose
    previous press released less than 1 s earlier).
- Primary metric (replaces the accepted-only definition): fraction of frames
  with a detected hand (`n_hands > 0`) and a finite raw wrist v where raw wrist
  v >= 0.95. Raw wrist v = image y of landmark 0 in `raw_lm` for accepted and
  rejected hands alike. Report the number of frames used. The accepted-only
  version (frames with `hand_i >= 0`, wrist v = `lm` landmark 0 y) is reported
  as a secondary metric. If a log has no `raw_lm`, say so and report only the
  accepted-only version, labelled as such. The 25% threshold, the lost % +
  rejected % condition, and the marks-per-minute condition are unchanged. Lost
  % and rejected % stay over all frames.

## Free-use A/B design repair (pre-registered 2026-12-23 16:02 IST; final)

Motivated by the exploratory log `live_1797962866_partial.npz` (seen), made
before any registered free-use session exists. This amendment changes the gate
and the secondary list of the free-use A/B comparison; everything else in the
2026-12-23 00:07 IST section and the 2026-12-23 15:48 IST amendment stays.

- Reason: the decision rule "helping if the primary metric falls below 25%"
  cannot discriminate if the free-use baseline is already near 5%, as the
  exploratory log suggests. That log (541 s, 16249 frames; exploratory, partial
  log, not session A, not blind) has primary metric 644/14019 = 4.6% (wrist v
  >= 0.95 over frames with a detected hand, raw_lm landmark 0) and accepted-only
  4.2%; median raw wrist v 0.696. The Trial v2 cue-script logs had 57.3%
  (accepted-only; they have no raw_lm).
- (a) Session A is run first and analysed first.
- (b) Gate: if A's primary metric is below 25%, the hypothesis "my daily-use
  hand sits too low in the image" is recorded as NOT SUPPORTED for free use,
  session B is skipped, and no screen-tilt change is needed for tracking
  reasons. If A's primary metric is 25% or more, session B runs under the
  original rule with the original conditions (same 10 minutes, safe mode, mark
  key, seat and light; FREE-B after the screen is tilted forward until the
  preview readout is GREEN in the natural pointing and clicking position).
- (c) Added to the secondary list: presses within 3 s of a mark; the user's
  self-reported intended click count N (and presses - N); and the wrist-v
  distribution (p5/median/p95) for the raw_lm primary set and the accepted-only
  set.
- (d) Everything else is unchanged: the primary metric definition and the
  accepted-only secondary, lost % and rejected % over all frames, contact lifts
  caused by rejection, marks per minute, contact runs shorter than 250 ms, wrist
  v and tip v medians, press metrics (a)-(e), ROI replay V0-V4 (validity first)
  and gap classification, one session per condition, descriptive only, no cause
  claim.
- Not decided by this design: practice effects, a different task mix between
  the sessions, and anything about one session per condition. If session B is
  skipped, there is no evidence about the screen tilt. The comparison is
  descriptive and does not prove cause.

Commands for session A and its analysis:

```bash
# session A (run first; mark the unwanted events with the mark key)
.venv/bin/python run_trial.py --script FREE --minutes 10 --note "FREE-A: current setup"

# analysis of session A (<epoch> from the run_trial output; N = self-reported intended clicks)
.venv/bin/python analyse_live.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --marks ~/.local/share/campad/recordings/marks_<epoch>.txt \
  --hypr-events ~/.local/share/campad/recordings/hypr_<epoch>.log \
  --cursor ~/.local/share/campad/recordings/cursor_<epoch>.csv \
  --intended-clicks <N>
.venv/bin/python replay_roi.py ~/.local/share/campad/recordings/live_<epoch>.npz
```

## Session A follow-up analysis (pre-registered 2026-12-23 22:21 IST; offline; report only)

Written before any of the numbers below are computed. Log: session A
`live_1798023753.npz` (FREE-A, complete, 18009 frames, duration 599.85 s),
except where the Dec 22 exploratory partial log `live_1797962866_partial.npz`
is named. Offline only; no code, config or engine change; report numbers only
(no tuning).

### Step 2a: activity split without marks

- Touch-down frame: frame i with `count[i] > 0` and (i == 0 or `count[i-1] == 0`).
  A contact run is a maximal consecutive run of frames with `count > 0`.
- Active period of a run: [ts[run_start] - 3.0 s, ts[run_end] + 3.0 s]. Merge
  two active periods when the next start minus the previous end is strictly
  less than 5.0 s. A frame is active when its ts lies in a merged active
  period; every other frame is idle.
- Report: frames and time (frames / effective fps, effective fps = (N-1)/dur)
  in active and idle periods; lost % (`n_hands == 0` / frames in the set),
  rejected % (`n_hands > 0` and `hand_i == -1` / frames in the set) and their
  sum in each set; frames with `n_hands > 0` and finite raw wrist v (landmark 0
  of `raw_lm`), count and % with raw wrist v >= 0.95 in active and in idle;
  where the lost frames are (active vs idle count and share of all lost
  frames).

### Step 2b: the 2823 rejected frames

- Rejected frame: `n_hands > 0` and `hand_i == -1`. Use `raw_lm` landmarks
  0..20 of the best raw hand; centre = mean of the 21 landmarks (camera
  x, y in 0..1). If any of the 21 landmarks is not finite, report the frame as
  no-raw_lm.
- Accepted box (campad ROI plus ROI_SLACK): x in [0.13, 0.87], y in
  [0.13, 0.87] in camera coordinates (ROI units u = (x - 0.15)/0.70, v =
  (y - 0.15)/0.70, so the box is [-0.02857, 1.02857] on both axes).
- Violated edge: LEFT if centre x < 0.13, RIGHT if x > 0.87, TOP if centre
  y < 0.13, BOTTOM if y > 0.87. A frame can violate two edges (corner):
  report each edge count separately and the exact combination counts. Amount
  beyond the slack edge in camera units (0.13 - x for LEFT, x - 0.87 for
  RIGHT, 0.13 - y for TOP, y - 0.87 for BOTTOM): per edge count, median, p95
  and max, and bins 0..0.02, >0.02..0.05, >0.05..0.10, >0.10..0.20, >0.20.
  Also report the count of rejected frames whose centre is inside the accepted
  box (not explained by a centre edge).
- Hand state at the frame before (`i-1`), from the log: `count[i-1]`,
  `flags[i-1]` (4-bit pattern) and class: fist = frame i-1 accepted
  (`hand_i >= 0`) with count 0 and all four flags false; open = frame i-1
  accepted with any flag true; pinch-latched = frame i-1 accepted with
  count > 0 and all four flags false; no-accepted-hand-before = i == 0 or
  `hand_i[i-1] < 0`. Report class counts and the count and flag patterns.
- Fist/open classification from `raw_lm` for every detected-hand frame with
  finite `raw_lm` (accepted and rejected): apply the engine's ON thresholds to
  that frame only, using the same geometry as `campad.GestureEngine._analyse`
  (x scaled by 640/480): finger j is extended when the 2D PIP bend angle
  (MCP-PIP-DIP) < ANGLE_ON (20 deg) and wrist->tip / wrist->pip ratio
  >= RATIO_FLOOR_ON (0.85). `fist` = no finger extended; `open` = at least
  one finger extended.
- Centre-minus-wrist offset = (mean landmark x - landmark 0 x, mean landmark y
  - landmark 0 y), camera units. Report median and p5/p95 of the x and y
  offset for fist vs open, for accepted and rejected frames separately, and
  for rejected frames split by raw wrist v >= 0.95 vs < 0.95. Hypothesis to
  test: for a fist the centre moves toward the wrist, so the y offset moves
  toward 0 (less negative; the centre is lower, nearer the bottom edge).
  Report the measured values; no tuning.

### Step 2c: all 91 contact lifts

- Lift frame: i with `count[i-1] > 0` and `count[i] == 0`.
- Cause, in this fixed priority order:
  1. a rejected frame at j with i-3 <= j <= i;
  2. else `n_hands[i] == 0`;
  3. else the hand is detected at frame i (`n_hands[i] > 0`) and all four
     flags at frame i are false (0000);
  4. else the GestureEngine replay (same replay as the session A analysis;
     valid only if click and flag mismatches are 0 and count mismatches are 0
     with the count capped at 2) shows pinched True at i-1 and False at i
     (pinch release);
  5. other.
- Per class report: count; median time to the next touch-down (next frame
  j > i with `count[j] > 0` and `count[j-1] == 0`, time ts[j] - ts[i], with
  the number of lifts that have a next touch-down; no next touch-down by log
  end is excluded from the median); lifts during a press = `click[i-1]` is
  true; lifts during a 2-contact run = the contact run ending at i-1 has max
  count 2 (also report count[i-1] == 2).

### Step 2d: the 13 OTHER gaps

- Take the gaps of >= 3 consecutive `n_hands == 0` frames and their class
  exactly as in the session A analysis (whole-log gap classification of
  trial_criteria.md 2026-12-22 17:31 IST, as implemented in analyse_A.py).
- For each OTHER gap report: start and end frame, frame count, duration
  (ts[first detected after] - ts[last detected before], s), last-seen centre
  (camera x,y as (0.15 + 0.70 * hand_centres of the chosen hand), and ROI u,v),
  wrist v (raw_lm landmark 0 y, and lm landmark 0 y if the last frame is
  accepted), hand state at the last-seen frame (`n_hands`, `hand_i`, count,
  flags) and speed (vx, vy, |v| in camera units/s from the last up-to-5
  detected frames, as in classify). Numbers only.

### Step 3: presses in session A (definitions)

- Press frame: `click` false -> true. Groups, fixed now: "touch-down from
  lifted" when `count[i-1] == 0` (the press starts at a new contact from zero
  contacts; `count[i] == 1` for a click); "inside a run" when
  `count[i-1] > 0`; "other" otherwise.
- Compare with the Dec 22 partial log on the same denominators: two-hand share
  of all frames (`n_hands == 2` / all frames), press groups (same rule) with
  group share of presses, and chosen hand at the press frame (`hand_i` and
  `hand_label` counts), plus per press group: duration, index flag ON,
  `n_hands` and chosen-hand label.
- Presses within +/-0.5 s of a cursor step over 100 px: a press is counted
  when a step > 100 px in `cursor_<epoch>.csv` (between consecutive cursor
  samples, Euclidean px) has its later sample's wall time within 0.5 s
  inclusive of the press wall time (`started` + ts).

### Step 4: cursor steps over 100 px (definitions)

- Cursor step: change between consecutive samples of the cursor CSV; step
  size in px (Euclidean); step time = wall time of the later sample; log time
  = wall time - `started` of the matching live log.
- Priority classification, fixed now:
  1. contact-driven: a campad log frame within +/-0.10 s of the step time has
     `count > 0`;
  2. else coincident with a Hyprland event: any non-comment line in
     `hypr_<epoch>.log` has |event wall time - step wall time| <= 0.5 s;
  3. else unexplained.
- For the two 2011 px steps around 40.9 s in the Dec 22 partial log, show the
  cursor rows in 40.8-41.05 s, the campad frames in that span (ts, count,
  click, `hand_i`, `n_hands`, contact positions) and the Hyprland events in
  that span.
- Read-only `hyprctl getoption` values for `cursor:warp_on_change_workspace`,
  `cursor:persistent_warps`, `cursor:no_warps`, `input:follow_mouse`.
- For session A's steps over 100 px: same classification (contact-driven /
  Hyprland event within +/-0.5 s / unexplained) and presses within +/-0.5 s
  (as in Step 3).

## Cursor-step classification v2 (pre-registered 2026-12-24 16:40 IST; offline; report only)

Written before any v2 number is computed. Logs: Dec 22 partial
`live_1797962866_partial.npz` with `cursor_1797962866.csv` and
`hypr_1797962866.log`; session A `live_1798023753.npz` with
`cursor_1798023752.csv` and `hypr_1798023752.log`. The old rule (contact-driven
when a frame within 0.10 s had count > 0) is replaced; no tuning.

- Cursor step: two consecutive cursor samples (wall time, x, y); step time t =
  wall time of the later sample; log time tl = t - `started`; step size in px
  (Euclidean).
- Window: log frames with ts in [tl - 0.10, tl + 0.10] s.
- Contact displacement d: use the `contacts` array of frames with `count > 0`
  in the window (pad units; `PAD_RES` = 20 units per mm). For each contact
  slot j (0..MAX_CONTACTS-1) with finite x,y on at least two frames in the
  window, d_j in mm = Euclidean distance between its first and its last finite
  position in the window divided by 20. d = max over slots; d = 0 when no slot
  has two finite frames.
- Measured default gain g = 10.4 px/mm; allow up to 2.0x for acceleration, so
  g_max = 20.8 px/mm.
- Contact-driven: d * 20.8 >= 0.50 * step size. Report the same test with
  g = 10.4 as well.
- Else Hyprland-event-driven: a non-comment line in `hypr_<epoch>.log` has
  event log time (event epoch - `started`) within +/-0.5 s of tl.
- Else unexplained. Priority fixed: contact-driven, then Hyprland event, then
  unexplained.
- Apply to both logs; count steps over 100 px per class and compare with the
  old rule for information only.
- Dec 22 trace, frames 1220-1235: per frame contact x,y in pad units and mm,
  displacement from the previous frame in mm, implied px at 10.4 and 20.8
  px/mm, click, logged and replayed pinch state, pinch ratio, count, flags,
  hand centre; and every cursor sample within +/-0.2 s of 40.905 s. Engine
  replay as in the session A analysis: `GestureEngine(640/480)` on accepted
  `lm`, `None` on frames with `hand_i < 0`, `t = ts`, count capped at 2;
  validity first (must match logged count and click on every frame). Report
  candidates for the 2,011 px step and what data would separate them.

## Session C, task-structured (pre-registered 2026-12-24 16:44 IST; before building)

Purpose: an intent signal that does not depend on tracking and does not rely on
the user's memory. One session, about 8 minutes (4 blocks, 465 s of cue time).
Safe mode `--max-contacts 2`; the same loggers as FREE (`hypr_events.py`,
`cursor_log.py`, `campad.py --log --log-events --ready-file`); the mark key is
active; empty workspace; other hand out of frame. Cue files have
`script_version` 3. Each cue text is shown on screen as a large banner and
sent with `notify-send`.

Blocks in order:

- `T1 CLICK`, 120 s: "Click on purpose, about 20 times, anywhere on an empty
  workspace. Count your clicks." At the end of the block, `trial_cues.py`
  prompts in the terminal: "How many clicks did you make on purpose?" and
  saves the typed number with a timestamp in the cue JSON (60 s to answer;
  "no answer" otherwise).
- `T2 NO-CLICK`, 120 s: "Move the pointer and scroll with two fingers. Do NOT
  click." Any press in T2 is unintended by definition.
- `T3 NATURAL`, 180 s: "Use the computer as usual with the camera pointer.
  Press the mark key when something unwanted happens."
- `T4 REST`, 45 s: "Hands off, in your lap, out of the frame." Any contact or
  press in T4 is phantom by definition.

Block window = [cue start, min(cue end + 2.0 s, next cue start)] as for cues.
Press = a `click` false->true frame (the first frame counts as after false).

Metrics, fixed now:

- presses in T1 versus N (the typed number; if "no answer", N is not known and
  presses - N is not computable);
- presses per minute in T2 and T4 with the block window in minutes; per press:
  duration (press frame to the frame where `click` falls, ms), index flag
  (`flags[0]`) at the press frame, whether the pinch latched at a touch-down
  from count 0 (engine replay as below), and hand state (`n_hands`, `hand_i`,
  `count`, `flags`);
- touch-downs in T4 (`count > 0` after `count == 0`);
- contact lifts per minute in T2 (`count > 0` to `count == 0`);
- detection / rejected / lost % per block (detected = `n_hands > 0` and
  `hand_i >= 0`; rejected = `n_hands > 0` and `hand_i == -1`; lost = `n_hands ==
  0`; over frames in the block window);
- marks in T3: marks in `marks_<epoch>.txt` with wall time in the T3 block
  window; ranked event types before each mark (existing marks timeline, 3.0 s
  window) with n; and the mark notification target file (`marks_<epoch>.txt`
  or `marks_fallback.txt`) as printed by the mark script.

Press details and pinch latch: replay `campad.GestureEngine(640/480)` on the
logged accepted hand (`lm`, `None` where `hand_i < 0`, `t = ts`). Validity
first: the replay must reproduce the logged `click` and `flags` on every frame
and the logged `count` with count capped at 2 on every frame; otherwise
INVALID and the latch value is not shown. Latch frame = last frame where the
replayed pinch went False -> True at or before the press frame; latched at a
touch-down from count 0 = latch frame exists and logged `count` at that frame
is 0.

Candidate rule, evaluated ONLY by offline replay on session C and adopted by
nobody automatically: `PINCH_ARMED_S` (default 0 = off). When
`PINCH_ARMED_S > 0`, a pinch may start while the engine active contact count
is 0 only if the index finger flag `flags[0]` was ON at some analysed frame
with timestamp in [t - PINCH_ARMED_S, t]. A pinch start while count > 0 keeps
the existing rules. Evaluate `PINCH_ARMED_S = 1.0` against the default 0 with
`replay_armed.py` on the session C log and cue JSON. Presses for the rule =
`click` false->true frames in the replay inside the block windows. The rule
counts as supported only if (a) it removes at least 80% of the default-replay
presses in T2 + T4 pooled (removed = default count - armed count), and (b) it
loses at most 10% of N in T1, with at least 1 press of tolerance (lost =
default T1 presses - armed T1 presses; allowed loss = max(1, 0.10 * N)); N
must be known (not "no answer") and N > 0. One session of about 8 minutes is
thin; the result is descriptive, not proof.

Commands for the session and its analysis:

```bash
.venv/bin/python run_trial.py --script TASKS --note "SESSION-C: task-structured"
.venv/bin/python analyse_live.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json \
  --marks ~/.local/share/campad/recordings/marks_<epoch>.txt \
  --hypr-events ~/.local/share/campad/recordings/hypr_<epoch>.log \
  --cursor ~/.local/share/campad/recordings/cursor_<epoch>.csv
.venv/bin/python replay_armed.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json --seconds 1.0
```

## Press duration rule (pre-registered 2026-12-24 17:18 IST; offline, replay only)

Written before any per-press table, candidate replay or code change is computed.
Hypothesis (built after seeing session C, so it is a hypothesis only): unintended
presses are short. Session C: T1 47 presses vs typed N 40, p50 268 ms; T2 stray
presses 64, 365 and 2364 ms (the 2364 ms one is not short); T3 presses 31, 400
and 3927 ms. n is small.

- Press = click false -> true frame (the first frame counts as after false).
  Press duration = time from the press frame to the first frame where click is
  false (ms). Blocks and windows as in session C (block window = [cue start,
  min(cue end + 2.0 s, next cue start)]).
- Per press in session C, all blocks: duration, block, started from lifted
  (count at the previous frame == 0; else "inside run"), index flag flags[0] at
  the press frame, latch state (replayed pinch False -> True frame at or before
  the press; latched at count-0 touch-down if logged count there is 0), release
  cause at the first frame where click is false, fixed priority: hand lost
  (n_hands == 0), contact lifted (count == 0), count changed, other finger flag
  ON, pinch ratio > PINCH_OFF, other.
- Likely candidates for the 7 T1 excess presses (N is a typed count, so this is
  inferred): the 7 T1 presses with the shortest duration (ties: earlier time).
- Candidate rule PINCH_MIN_HOLD_S (default 0 = off), only values 0.12, 0.20 and
  0.30 s, no sweep: the click is emitted (BTN_LEFT down) only after the pinch
  has been true for at least PINCH_MIN_HOLD_S seconds; a pinch released earlier
  produces no click. Added click latency = new press frame time minus the
  default press frame time for the same press (ms), matched to the nearest
  default press at or before the new press within 0.6 s; unmatched default
  presses are removed. The delay applies to every intended click; a drag start
  is delayed by the same amount. The click-release behaviour (no press at all,
  or a stuck press) is stated from the code and tested.
- Validity first: at PINCH_MIN_HOLD_S = 0 the replay must reproduce the logged
  count (capped at 2), click and flags on every frame (0 mismatches), the same
  check as replay_armed.py. If not valid, no claim for that log.
- Pre-registered support rule (session C TASKS cues): a value counts as
  supported only if (a) removed = default T2+T4 presses - new T2+T4 presses is
  at least 50% of default T2+T4 presses, AND (b) new T1 presses >= 0.90 * N - 1
  (one press of tolerance; N = 40 typed, threshold 35), AND the added click
  latency is reported. If N is missing or 0, (b) fails.
- Also report from session C: T1, T2 and T3 presses shorter than each of 0.12,
  0.20 and 0.30 s.
- Same replay on the Dec 22 partial log (live_1797962866_partial.npz, cap 2) and
  session A (live_1798023753.npz, cap 2), descriptive only: they have no
  intended counts, so only validity, default vs new press counts, removed and
  latency are reported.
- Nothing is adopted automatically.

## Session D, repeat of session C (pre-registered 2026-12-24 17:24 IST; before the run)

Written before session D exists and before `--libinput-log` is added to
run_trial.py. Session D is a repeat of session C, built only; nothing is
adopted.

- Launcher and cues: no new scripts. `run_trial.py --script TASKS
  --libinput-log ~/libinput_sessionD.txt --note "SESSION-D: task-structured
  repeat"`. Safe mode `--max-contacts 2`, same loggers as FREE, mark key
  active, empty workspace, other hand out of frame. Cue file script_version 3;
  blocks T1 CLICK 120 s, T2 NO-CLICK 120 s, T3 NATURAL 180 s, T4 REST 45 s; N
  prompt at the end of T1 (typed number saved with a timestamp, or "no
  answer").
- `--libinput-log PATH` is optional (default off). run_trial.py never runs
  sudo: it prints the exact command `sudo libinput debug-events > PATH 2>&1`
  for the user to run in another terminal before the session, and checks at
  the end that the file exists and grew (size at end > size at start, or the
  file did not exist before). If not, the launcher reports MISSING or did not
  grow and exits non-zero.
- Primary question: does session C's pattern repeat? Descriptive only, same
  definitions and block windows as session C: T1 presses vs N; T2 and T4
  presses per minute; T4 contacts and touch-downs; detection / rejected / lost
  % per block; T3 marks. "Pattern repeats" is reported as: T1 presses - N > 0,
  T2 presses > 0, and at least one T4 contact or press. No pass/fail test
  beyond this descriptive statement.
- Rule check: replay `PINCH_MIN_HOLD_S` on session D with `replay_min_hold.py`
  and the same three values (0.12, 0.20, 0.30 s), no sweep, validity first
  (default replay must reproduce logged count capped at 2, click and flags on
  every frame). The same support rule as the press-duration study applies: (a)
  removed = default T2+T4 presses - new T2+T4 presses >= 50% of default T2+T4
  presses, and (b) new T1 presses >= 0.90 * N - 1 (one press tolerance), and
  the added click latency is reported. Report for each value whether it passes
  on D and whether it also passed on C; the phrase "supported on two
  sessions" is used only if the same value passes the rule on both C and D.
  No value or rule changes. Nothing is adopted automatically.
- Analysis commands for session D (replace <epoch> with the epoch from
  run_trial output):

```bash
.venv/bin/python analyse_live.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json \
  --marks ~/.local/share/campad/recordings/marks_<epoch>.txt \
  --hypr-events ~/.local/share/campad/recordings/hypr_<epoch>.log \
  --cursor ~/.local/share/campad/recordings/cursor_<epoch>.csv
.venv/bin/python replay_armed.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json --seconds 1.0
.venv/bin/python replay_min_hold.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json
```

## Pinch ratio at the trigger frames (pre-registered 2026-12-24 17:33 IST;
offline, descriptive)

Written before the pinch-ratio values are computed. No tuning; nothing is a test.

- Press = click false -> true frame of the default replay (replayed `click` must
  equal logged `click`, count capped at 2, flags equal; otherwise no claim).
  Press block = session C block window that contains the press time.
- Trigger pinch for a press = the last frame L <= the press frame where the
  replayed pinch went False -> True. The two trigger frames are L-1 and L: the
  two consecutive analysed frames where the pinch start condition held, with L
  the frame where `pinch_frames` reaches 2 and `pinched` turns True. If L-1 is
  not a frame (L = 0) or not an analysed frame, the value is n/a.
- Pinch ratio = the logged `pinch` array value (2D thumb-tip to index-tip / palm
  length) at that frame. Per press report: ratio at L-1, ratio at L, the minimum
  of the two (min trigger ratio), and the minimum pinch ratio during the press
  (minimum of logged `pinch` over frames from the press frame up to and
  including the last frame with `click` True, that is the frame before the
  first frame where click is False).
- Report by block for session C: T1 (n=47), T2 (n=6), T3 (n=15), T4 (n=0);
  median, p5 and p95 of the min trigger ratio and of the minimum pinch ratio
  during the press (for n < 2, report values only). Table per press for T2 and
  for the T1 shortest seven presses (the seven from the 17:18 press-duration
  study, shortest click duration: t = 49.566, 49.398, 39.570, 49.730, 49.198,
  19.784, 74.012 s).
- Descriptive extras, same definitions: every press in the Dec 22 partial log
  (live_1797962866_partial.npz, cap 2) and in session A (live_1798023753.npz,
  cap 2), all presses pooled (no blocks): median, p5, p95 of both values.
- T2 has 6 presses and nothing here is a test.

## Two candidates R5 and RP3 (pre-registered 2026-12-24 17:35 IST; offline, replay only)

Written before any R5 or RP3 replay is computed. Values fixed now, no sweeps.
One session can show no more than "worth testing again"; nothing is adopted.

- R5: `PINCH_ON = 0.20`, `PINCH_OFF` unchanged at 0.35. (0.20 was written on
  2026-12-18 from an older table; session C is new data.)
- RP3: `PINCH_RELEASE_FRAMES = 3` (existing option, default 1);
  `PINCH_OTHERS_MIN` as it is now (1).
- Validity first for every replay: at the default settings the replay must
  reproduce the logged count (capped at 2), click and flags on every frame
  (0 mismatches), the same check as replay_armed.py. If not valid, no claim.
- Press = click false -> true frame of the replay; release frame = first frame
  after the press where click is false. Block windows as in session C.
- R5 metrics and support rule (session C TASKS cues): default and R5 T1 presses,
  T2 presses, T4 presses; removed = default T2+T4 presses - new T2+T4 presses.
  R5 is supported only if it removes at least 50% of the default T2+T4 presses
  (removed / default T2+T4 >= 0.50) AND keeps at least 90% of the N = 40 T1
  presses: T1 presses >= 35 (0.90 * N - 1; one press of tolerance below that,
  34, is NOT allowed beyond this threshold).
- RP3 metrics and support rule (session C TASKS cues):
  - Re-press: a press p whose previous press q has release frame Rq with
    0 <= t[p] - t[Rq] < 0.5 s. Count over the whole log (all blocks pooled),
    consecutive press pairs only. RP3 must make re-presses fall by at least
    70%: default > 0 and (default - new) / default >= 0.70.
  - T1 presses must stay in the range N - 2 .. N + 3 (for N = 40: 38..43
    inclusive).
  - Added release latency must be reported in ms (median, p95): match each new
    press to the nearest default press at or before it within 0.6 s; for the
    pair, latency = new release time - default release time. Report over all
    matched pairs and over T1 pairs.
  - No T1 press lasting over 500 ms (default replay click duration > 500 ms)
    may be cut or split: for each such default press, take the new presses
    whose press frame time lies in [default press time, default release time +
    0.10 s]. It passes if exactly one new press is there, its click duration
    is at least 500 ms, and its release time is not earlier than the default
    release time minus 0.10 s. Zero new presses or a new duration below
    500 ms (or an earlier release) = cut; more than one new press = split.
  - RP3 is supported only if all four conditions hold (and the latency is
    reported).
- Report the 49.15-49.75 s burst (the four presses at 49.198, 49.398, 49.566
  and 49.730 s) before and after for both candidates: press time, click
  duration, pinch-state duration; whether each press is kept or removed.
- Descriptive on the Dec 22 partial log (live_1797962866_partial.npz, cap 2) and
  session A (live_1798023753.npz, cap 2), no TASKS cues: validity, default vs
  new press counts and removed (R5); default vs new press counts, re-presses
  (whole log, gap < 0.5 s) before/after, release latency (median, p95), and any
  default press > 500 ms cut or split, noted per log. No support verdicts there.
- Nothing is adopted automatically.

## Session D amendment: R5 and RP3 out-of-sample (pre-registered 2026-12-24 17:37 IST; before session D is run)

Written after the session C R5/RP3 replay was computed and before session D
exists. This adds R5 and RP3 to the session D pre-registration above. Session D
is still the same repeat of session C (same launcher, cues, block windows, safe
mode, N prompt). No value, metric or rule is changed between C and D.

- Candidate values (same as in the R5/RP3 pre-registration): R5 is
  `PINCH_ON = 0.20` with `PINCH_OFF = 0.35` unchanged; RP3 is
  `PINCH_RELEASE_FRAMES = 3` with `PINCH_OTHERS_MIN` unchanged (1).
- Evaluation: `replay_r5_rp3.py` on the session D log with the session D cue
  JSON, cap 2; validity first (default replay must reproduce logged count
  capped at 2, click and flags on every frame; 0 mismatches).
- Metrics and support rules on session D are exactly the step 3 rules:
  - R5: supported only if it removes at least 50% of the default T2+T4 presses
    (removed / default T2+T4 >= 0.50) AND T1 presses >= 0.90 * N - 1 (35 when
    N = 40; one press below that threshold is not allowed).
  - RP3: supported only if (i) re-presses with gap < 0.5 s (whole log, gap =
    press time - previous release time) fall by at least 70%, (ii) T1 presses
    stay in N-2 .. N+3, (iii) the added release latency is reported in ms
    (median, p95), and (iv) no T1 press over 500 ms (default replay) is cut or
    split (same match window [default press time, default release time +
    0.10 s]: exactly one new press, duration >= 500 ms, release not earlier
    than default release - 0.10 s).
- PINCH_MIN_HOLD_S values 0.12, 0.20 and 0.30 s stay as registered above, with
  the same rule and no changes.
- "Supported on two sessions" is stated only if the same candidate (same name,
  same value, same metric, same support rule, nothing changed between C and D)
  passes on session C and on session D. On session C, R5 met its pre-registered
  rule (one session; not adopted) and RP3 did not. If a candidate passes on D
  but not on C, report the D result as descriptive on one session, not
  "supported on two sessions". One session can show no more than "worth testing
  again"; nothing is adopted automatically.
- Analysis commands for session D: same as the session D block above, plus:

```bash
.venv/bin/python replay_r5_rp3.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json
```

## CLICK_FOLLOWS_PINCH pre-registration (2026-12-24 22:12 IST; before building)

Written before any code change or replay for this candidate.

Evidence from session C step 1: 36 of 47 T1 releases happened after the pinch
had ended; clicks outlived their pinch by up to 236 ms (T1) and 300 ms (T2);
one 2,899 ms press (t = 64.354 s) spans two pinches.

a) Every path in `GestureEngine.update` that returns the held last output
(`self.last_out`), and whether it carries click = True (it carries the last
click value, so if the last output had click True, the path keeps click True):
- hand not tracked (`lm is None`), `self.lost < LOST_FRAMES` and `self.active`:
  brief dropout hold; carries the held click value (True if last output was a
  click).
- hand lost (`lm is None`), `self.lost >= LOST_FRAMES`, `self.active` and
  `t - self.last_add_t < MIN_CONTACT_S`: too-young hold; carries the held
  click value.
- `PREFIX_ONLY` reject path: carries the held click value (default off).
- count debounce while undecided (`self.cand != self.active` and
  `self.cand_frames < need`, not `TRACK_WHILE_UNDECIDED` or no active): carries
  the held click value.
- `MIN_CONTACT_S` deferral (`self.cand < self.active` and
  `t - self.last_add_t < MIN_CONTACT_S`): carries the held click value.
- `TOUCHDOWN_GATE` / `INDEX_REQUIRED_TOUCHDOWN` / `TOUCHDOWN_SETTLE`
  deferrals when active == 0: carry the held click value (normally False when
  active == 0).
All these held paths can keep click True after the pinch state is False.

b) Candidate CLICK_FOLLOWS_PINCH: a module constant in `campad.py`, default
False. When True, in the current frame with a tracked hand (`lm is not None`)
and `self.pinched` False, click is False at once, even if contacts are being
held. The hand-loss hold (`lm is None`, hand not detected) is unchanged, so a
drag is not dropped by a tracking gap. Contact positions and counts are
unchanged. The held click must not come back later from a stale
`self.last_out`: when the candidate masks click to False on a tracked-hand
frame, it stores that False as the last output.

c) Registered evaluation, replay only. Validity first at default: the replay
must reproduce the logged count (capped at --cap 2), click and flags exactly
on every frame. Metrics and conditions:
- (i) click outlives pinch by at most 1 frame in at least 95% of presses with
  a tracked hand. Definitions: a default press is a click-True run
  [press frame, release frame R) where R is the first click-False frame after
  the run (or the last frame + 1); E is the first frame after the last
  pinch-True frame of that press (pinch state from replay); outlive frames =
  max(0, R_new - E) using the candidate's first click-False frame after the
  press start; a press is "with a tracked hand" when every frame from the
  press frame through the default release frame R inclusive has `lm is not
  None` (hand detected). Presses with a hand-loss frame are reported
  separately and are not in the 95% denominator.
- (ii) no press is removed: candidate press count is at least the default
  press count in the whole log (a drop is a bug); per-block counts reported.
- (iii) report presses split in two (previously merged): a default press run
  that becomes two or more candidate click runs (click False for at least one
  frame, then click True again before the default release), with time and gap
  (example: the 64.354 s press); and whether T1 presses stay within
  N-2 .. N+3, with the count.
- (iv) no default press longer than 500 ms (press frame to release frame) is
  split by a brief pinch gap.
- (v) T2 + T4 presses unchanged (per-block counts equal default). This is a
  release-timing fix, not a stray-press cure.
Run on session C (with TASKS cues, cap 2), the Dec 22 partial log (cap 2) and
session A (cap 2).

d) Unit tests: pinch ends while the count debounce is pending (click False
same frame); hand lost (unchanged); pinch ends during MIN_CONTACT_S (click
False, contact held); a long drag (no split). Nothing is adopted.

## Session D amendment: T5 DOUBLE-CLICK added; RP3 dropped (pre-registered 2026-12-24 22:20 IST; before T5 code is built and before session D is run)

Written after session C and after the CLICK_FOLLOWS_PINCH replay was computed,
before T5 code exists and before session D is run. Final for session D.

a) Session D script: T1-T4 stay exactly as registered and in the same order.
T5 is appended after T4:
- Cue type `T5 DOUBLE-CLICK`; plan length 70 s = a 10 s GET READY phase
  followed by a 60 s DOUBLE-CLICK phase. Text: "Double-click 10 times: two
  quick clicks each, about 3 s between doubles. Count your doubles." At the
  end `trial_cues.py` prompts "How many double-clicks did you make?" with the
  same typed-N mechanism as T1, 60 s to answer.
- The T5 task window for press counts is the 60 s DOUBLE-CLICK phase, plus the
  usual 2 s reaction at the end; the 10 s GET READY phase is not in the T5
  press window.
- TASKS script version 4.
- Intended presses in T5 = 2 x N5, where N5 is the typed number from the
  prompt. N5 is typed, not truth. If the prompt has no valid answer, 2 x N5,
  extra and missing presses cannot be computed.
- Session plan length: T1 120 + T2 120 + T3 180 + T4 45 + T5 70 = 535 s of
  cue time; plus up to 60 s for the T1 prompt and up to 60 s for the T5
  prompt (maximum 655 s).

b) T5 metrics (stated now): presses versus 2 x N5; pairs versus N5; extra and
missing presses; press durations; per-press pinch trigger ratio. Definitions:
- pair: two consecutive T5 presses whose press times (click ON frame) are
  less than 0.6 s apart; greedy pairing from the earliest unpaired press (a
  press is in at most one pair). Pairs compared with N5.
- extra = max(0, pressed - 2*N5); missing = max(0, 2*N5 - pressed).
- press duration = press frame to the first click-False frame after the run
  (ms).
- pinch trigger ratio: per press, trigger frames L-1 and L where L is the last
  pinch latch frame (replayed pinch False -> True) at or before the press
  frame; min trigger ratio = min of the logged `pinch` at L-1 and L (same
  definition as session C step 2). Report per press and as summary
  (p50/p95/min/max).
- Evaluation by replay on T5: default, R5 (`PINCH_ON = 0.20`, `PINCH_OFF =
  0.35`), `PINCH_MIN_HOLD_S` (0.12, 0.20, 0.30), CLICK_FOLLOWS_PINCH (True).
  Validity first at default: the replay must reproduce the logged count
  (capped at 2), click and flags exactly.

c) Support rules added BEFORE D (written after session C; labelled so):
- R5 on session D: base rule unchanged (removes >= 50% of default T2+T4
  presses; T1 >= 0.90*N - 1) AND new T5 rule: keeps at least 90% of intended
  T5 presses with one press of tolerance: T5 new presses >= 0.90*(2*N5) - 1.
  If N5 is missing, the T5 condition fails.
- PINCH_MIN_HOLD_S values 0.12, 0.20, 0.30 on session D: base rule unchanged
  AND the same T5 rule (T5 new presses >= 0.90*(2*N5) - 1; missing N5 fails).
- CLICK_FOLLOWS_PINCH on session D: the Step 2 rules (valid; click outlives
  pinch by <= 1 frame in >= 95% of tracked-hand presses; no press removed; no
  press > 500 ms split; T2+T4 unchanged; splits and T1 range reported) AND T5
  rule: must not lose any T5 press (T5 new presses >= default T5 presses) and
  must not lower the pair count (T5 new pairs >= default T5 pairs). If there
  is no T5 cue, the T5 rule is not applicable.
- RP3 is dropped from further testing; it is not evaluated on session D.

d) All earlier rules and values stay as registered (R5 0.20; min-hold 0.12,
0.20, 0.30; support rules for T1, T2, T4; T1-T4 windows and order; safe mode;
the typed-N prompt). "Supported on two sessions" only if the same candidate
(same value, same metric, same rule, nothing changed between C and D) passes
on C and on D. R5 has no T5 data for C, so R5 can be at most "supported on D,
passed C". One session can show no more than "worth testing again"; nothing
is adopted automatically.

e) Code to update: `trial_cues.py` (TASKS script version 4, T5 cue and
prompt), `run_trial.py` (verify TASKS still passes the right flags; total
session length printed), `analyse_live.py` scoring for T5, and the replay
tools (`replay_armed.py`, `replay_min_hold.py`, `replay_r5_rp3.py` with R5
only, `replay_click_follows.py`, and a new `replay_t5.py` for the T5 metrics).
Fake-clock tests for T5 and the typed-N prompt (typed, empty, timeout).
The typed N is not truth. Commands are printed for the user.

## Lost-hand in click blocks study (pre-registered 2026-12-25 13:35 IST)

Written before any number below is computed. Offline only, logs only, no video
exists for sessions C and D. Report only; no cause is claimed.

### Scope and windows

- Session D log `live_1798132042.npz` + `cues_1798132042.json`; session C log
  `live_1798111760.npz` + `cues_1798111760.json`.
- Blocks: D T1, T2, T3, T5 and C T1, T2, T3. A block window is the cue window
  `[cue.start, cue.end]` in log time; for T5 (DOUBLE-CLICK) it is the
  DOUBLE-CLICK phase only (`480.06-540.07 s` log time), so GET READY is
  excluded. Frames are the log frames with `ts` in the window, inclusive at
  both ends.
- Detected frame: `det == True` (the chosen hand passed `pick_hand`, the same
  field `analyse_live.py` uses). Lost frame: `det == False`.
- Lost run: a maximal run of consecutive lost frames inside one block window.
  Duration = `ts` of the last lost frame minus `ts` of the first lost frame.
  Gap = same run measured from the nearest earlier detected frame to the
  nearest later detected frame in the whole log (may cross the window edge).
- Time thirds within each block window: first 20 s, the remaining middle,
  last 20 s (by `ts` relative to the window start). For T5 (60 s) that is
  20/20/20 s.
- Around presses: frames with `ts` within 0.5 s of a campad press frame
  (wall press = `started + ts`, so press log time = press wall - started),
  plus or minus 0.5 s inclusive; compared with frames of the same block
  outside all such +-0.5 s windows. Presses are all campad presses in the
  block, intended or not.
- Hand state at the last-seen frame (nearest detected frame before the lost
  run, in the whole log) and first-seen frame (nearest detected frame after
  the run): stored `pinch` ratio, stored `flags` (I/M/R/P), wrist v (y of
  landmark 0 of `lm`) and tip v (y of landmark 8 of `lm`). If either frame is
  missing or has no finite landmarks: `n/a`.
- Gap start class at the last-seen frame: PINCH if `pinch <= 0.24`
  (`PINCH_ON`) at the last-seen frame or at any of the 3 preceding detected
  frames within 0.3 s; else NO-PINCH. Hand direction: linear least-squares
  slope of wrist v over the 5 most recent detected frames up to and including
  the last-seen frame; RISING if slope < -0.05 /s (wrist v decreasing),
  LOWERING if slope > +0.05 /s, else STILL. A gap can be both PINCH and
  RISING/LOWERING (reported separately).
- Wrist v and tip v distributions: over detected frames in each block window,
  p5 / p50 / p95, session D versus C.
- Hypotheses listed: hand out of the image between clicks; pinch pose hard
  to detect; evening versus daylight light (D at 22:37 IST, C at about 17:00
  IST); camera exposure or autofocus change; something else. For each
  hypothesis: what data would separate it. No claim of a cause.

## Click-pose placement test (pre-registered 2026-12-25 13:36 IST)

Written before extending `calibrate.py --placement2` or `redetect.py`.
Offline-built, dry-run only, no touchpad, no tuning after data. One person,
descriptive only. Image coordinates x=u, y=v, 0..1, top to bottom. Camera
640x480, existing HandLandmarker options. Every cell has a green guide
rectangle, a countdown and big on-screen text; `q` or Esc aborts and saves
partial data. `n_hands > 0` counts frames where MediaPipe detects at least
one hand; rejected frames (`n_hands > 0` and `hand_i == -1`) are reported
separately as rejected % of scored frames. Detection = `n_hands > 0` in
scored frames. PASS rule for every new cell = detection >= 95% of scored
frames.

### New cells (added after the existing placement2 cells; existing cells and
their pass rules stay unchanged)

1. **OPEN HAND HOLD**: 3 s GET READY, then 8 s recording. Palm toward the
   camera, fingers up, hand in the normal working position inside the ROI
   box. Scored = the 8 s recording.
2. **INDEX UP HOLD**: 3 s GET READY, then 8 s recording. Index finger up,
   other fingers relaxed, hand in the working position. Scored = 8 s.
3. **PINCH HOLD**: 3 s GET READY, then 8 s recording. Thumb and index tips
   touching, other fingers relaxed, hand in the working position. Scored = 8 s.
4. **CLICK x10**: 3 s GET READY, then 40 s recording. One click about every
   3 s (10 clicks), hand staying raised in the working position. Scored =
   40 s.
5. **PINCH HOLD (drift)**: the same as cell 3, again at the end: 3 s GET
   READY, then 8 s recording. Scored = 8 s. Used as a drift check against
   cell 3.

Total new time: 11+11+11+43+11 = 87 s, plus the existing three cells
(3+8 + 5*(2+4+2) + 12*(2+2) = 11 + 40 + 48 = 99 s), so the whole
`--placement2` run is about 186 s (3 min 6 s) plus start-up.

### Per-cell report

For every cell (existing and new): scored frames, detection %, rejected %,
wrist v p5/p50/p95 and tip v p5/p50/p95 over detected frames, number of
frames with a landmark outside the image (x or y outside 0..1), MediaPipe
hand score p50/p5 over detected frames, mean luma of the ROI box, box
sharpness (Laplacian variance of the ROI box) and box contrast (p95 - p5 of
grey values in the ROI box). The light measures are computed from the raw
camera frames when `--save-video` is used (the saved video has the same
frames); without a video they are `n/a`. Landmark outside the image: any of
the 21 landmarks has x < 0 or x > 1 or y < 0 or y > 1; wrist and tip v are
then still reported as stored.

### Video, redetect, and limits

- `--save-video` keeps the same `placement2.avi` + `frames.npz` format so
  `redetect.py` keeps working on the new video (the new cells have new cell
  indices; redetect reports per cell index and does not assume three cells).
- An evening-light run (lamp or room light) cannot be compared with the
  daylight placement2 runs; the note field records the light condition.

## Click-pose placement run blind check (pre-registered 2026-12-25 14:00 IST)

Written before building the blind batch for `placement2_1798186708` (note
"evening, lamp on") and before viewing any of its tiles. Same rules as the
2026-12-21 19:55 IST false-positive control redo and the 2026-12-22 16:44 IST
independent labeller check.

- Checks: recovered scored frames vs the 0.6 replay at 0.4 and at 0.3, pooled
  over all 8 cells and deduplicated by frame number (union).
- One shuffled batch: (i) every recovered frame from the union; (ii) 35 known
  no-hand frames: frames in the RAISE FROM BELOW GET_READY phases where the
  instruction is "hand BELOW the frame" and the live log has `n_hands == 0`,
  sampled without replacement with fixed seed 20261225; (iii) 35 known hand
  frames: scored frames of RAISE FROM BELOW and NATURAL FLICKS with
  `n_hands > 0` in the live log, not in the recovered union, sampled without
  replacement with fixed seed 20261225.
- Raw 320x240 video frames, no skeleton and no overlay. Source batch
  `placement2_1798186708/fp_check4/` (`x000.png` ..., separate key.csv, folder
  mode 700, files mode 600, order shuffled with seed 20261225). `label_tiles.py
  --batch .../fp_check4 --out .../fp_check5` builds a new shuffled order
  (`y000.png` ..., seed 20261222) with a separate key in `fp_check5/`.
- Labels: `real hand`, `part of a hand`, `not a hand`, `unclear`. The labels
  file is saved first and its sha256 and mtime printed. The join
  (`placement2_1798186708/analysis/fp_join.py`) is a separate command and
  refuses to run until the labels file mtime is at least 60 s old; it prints
  the labels file sha256 and mtime again.
- False-positive rate = negative-control tiles labelled `real hand` or `part of
  a hand` divided by 35. False-negative rate = known-positive tiles labelled
  `not a hand` or `unclear` divided by 35. Both rates are printed next to every
  recovered-frame label.
- A check shows no false positives only if every recovered tile for that check
  is labelled `real hand` or `part of a hand`. Any negative tile labelled
  hand-like is reported plainly. Report the user labels on all recovered tiles
  per check and per cell.

## Click-from-rest placement cells (pre-registered 2026-12-25 14:16 IST)

Written before changing `calibrate.py --placement2` or running these cells.
Offline-built, dry-run only, no touchpad, no tuning after data. One person,
descriptive only. Existing cells 1-8 and their pass rules stay unchanged. The
two new cells are appended as cells 9 and 10, with the same per-cell report,
PASS rule (detection `n_hands > 0` in at least 95% of scored frames), rejected
% reported separately, and video/redetect rules as the click-pose placement
test above.

9. **REST HOLD**: 3 s GET READY, then 8 s recording. Hand at the user's
   natural resting position, in a natural working posture. Scored = the 8 s
   recording. PASS = detection >= 95%.
10. **CLICK FROM REST x10**: 3 s GET READY, then 40 s recording. One click
    about every 3 s (10 clicks). Between clicks the hand returns to the
    user's natural resting position, in a natural working posture, and is
    raised only for each click. Scored = the 40 s recording. PASS =
    detection >= 95%.

Total run time becomes 186 + 11 + 43 = 240 s (4 min 0 s), plus start-up.

Purpose (descriptive, no cause claim): cheapest separating test for the
click-pose result (CLICK x10 held raised, 100% detection) versus sessions C
and D (98-100% detection within 0.5 s of a press, 4-50% elsewhere). If
detection is high in REST HOLD and CLICK FROM REST, the resting position
alone does not explain the C/D loss; if REST HOLD is lost and CLICK FROM REST
is lower than CLICK x10, the rest position is implicated. One run in evening
light is not comparable with daylight runs. No rule is changed or adopted.
