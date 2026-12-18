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
