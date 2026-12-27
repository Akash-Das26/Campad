# campad research log

Note (2026-12-27): script paths in this log are as of the time of writing; since 2026-12-27 the tools live in tools/ and the tests in tests/.

Measurements, sessions, tool details and tuning notes for
[campad](../README.md). Moved line for line from README.md (2026-12-25).

## State of the project, detailed (2026-12-25)

This tool turns a webcam hand into a virtual touchpad. It is a prototype, not a
replacement for a touchpad. Use it in safe mode.

**What works.**
- Pointer move with one index finger, two-finger scroll, pinch click and drag,
  and 3/4-finger swipes through Hyprland binds.
- Safe daily mode starts campad with `--max-contacts 2` (pointer, click,
  scroll; the 3/4-finger binds cannot fire): `campad-toggle.sh` or
  `run_trial.py --script FREE --minutes 10`.
- The mark key writes unwanted-event timestamps
  (`scripts/campad-mark.sh`).
- Pointer and scroll mode: `campad.py --no-click` (or `run_trial.py
  --no-click`, or the `campad-pointer` unit example) sets `PINCH_CLICK = False`:
  click is always False, so stray camera clicks cannot happen by construction.
  The pinch state is still computed and logged; contacts, counts, scroll and
  pointer behaviour are bit-identical to the default on the session C and D
  logs. Click with the physical touchpad or the keyboard. See "Pointer and
  scroll mode".
- Offline tools: `analyse_live.py` scores FREE/TASKS logs and marks;
  `replay_armed.py`, `replay_min_hold.py`, `replay_r5_rp3.py` (R5 only),
  `replay_click_follows.py` and `replay_t5.py` replay the engine on a saved
  log; `gain_probe.py` measures pointer gain.
- Sensitivity 0.3 is applied in `~/.config/hypr/UserConfigs/UserSettings.conf`
  lines 19-20; measured gain is about 1.6-1.8x the default (17-19 px/mm vs
  9-10).
- Three logs with the current logger exist: session A (free use), session C
  and session D (task-structured). Their replay checks are valid.

**What does not work (evidence so far).**
- "Hand sits too low" is not supported for free use (session A gate 17.51% <
  25%).
- Clicks are noisy. In session C T1 had 47 presses for N = 40 typed clicks;
  T2 had 6 presses in 120 s when no click was asked; T3 had 15 presses. In
  session D T1 had 20 presses for N = 20 (typed; matches event20 20, not
  truth; C T1 typed 40 vs 47 event20); T2 had 8 presses in 120 s; T4 had
  no contact; T5 had 5 presses and 0 pairs (N5 = 20 typed matches no device,
  so T5 is not scored against the typed number). The
  armed rule `PINCH_ARMED_S` is not supported on C or D (C: removed 1 of 6
  T2+T4 presses and would cost 20 T1 presses; D: removed 3 of 8 T2+T4
  presses and cost 18 T1 presses) and stays 0. The index flag is not a
  usable discriminator for intended clicks (C: 5 of 47 T1 presses had it ON;
  D: 1 of 20).
- `PINCH_MIN_HOLD_S` is not supported on session C or D. On C, values 0.12,
  0.20 and 0.30 s kept only 30, 20 and 15 of the 47 T1 presses (threshold 35)
  and removed 1, 2 and 3 of 6 T2+T4 presses (17%, 33%, 50%). On D they kept
  17, 6 and 3 of the 20 T1 presses (threshold 17), removed 3, 4 and 5 of 8
  T2+T4 presses (37.5%, 50%, 62.5%), and all failed the T5 rule (5, 5 and 3
  presses against threshold 35). It stays 0 (off).
- Tracking is lossy: session C detection 61.3% (T1), 84.2% (T2), 53.5% (T3),
  1.6% (T4, expected hands off); session D detection 19.5% (T1), 88.5% (T2),
  78.5% (T3), 5.0% (T4), 22.7% (T5). In the click blocks the hand was detected
  around presses (D T1 100%, T2 96.1%, T3 97.6%, T5 100% of frames within
  +-0.5 s) and lost between them; most gaps start with the hand lowering or
  still, not after a pinch (see "Lost hand in click blocks"). Cause unknown.
  The click-pose placement test was run on 2026-12-25 evening (lamp on):
  all five new cells 100% detection; LOW HOLD 87.6%, RAISE FROM BELOW 88.2%
  (pre-registered raise rule 5/5 reps), NATURAL FLICKS 67.8%. Lower thresholds
  recover 21 scored frames; the user's blind labels find 19 of 21 are hands
  (`part of a hand`), 2 of 21 (cell 3, at 0.4 only) are `not a hand`, and the
  pre-registered negative set has 7 of 35 `part of a hand` tiles (20.0% FPR by
  the rule; viewing the tiles shows fingers entering from the bottom edge in
  all 7, missed by the live detector). No detection result changes.
- Most big cursor steps are not campad: in session C 43 of 46 in-block steps
  over 100 px coincided with the real touchpad (event9). In session D, of 67
  steps over 100 px, 54 had real-touchpad (event9) events within ±0.2 s, 9
  had event20 (campad) events, and 4 had no pointer event. These numbers come
  from the libinput files read before the user deleted them; the libinput
  files for C and D are deleted, and only the trimmed pointer-only D file
  `sessionD_window_pointer_only.txt` remains (mode 600, outside git).
- R5 (`PINCH_ON = 0.20`) met its pre-registered rule on session C only, and
  only at the bar: T1 47 -> 38 (threshold 35), T2+T4 6 -> 3 (50.0%; one press
  different would fail). T1 47 -> 38 against N = 40 removes 9 presses, so some
  intended presses are probably lost. On session D, R5 met the base rule (T1
  20 -> 20, threshold 17; T2+T4 8 -> 4, removed 4 = 50.0%) but failed the T5
  rule added before the run (5 T5 presses against threshold 35, because N5 =
  20 typed). So R5 is NOT SUPPORTED on session D and not "supported on two
  sessions". `PINCH_ON` stays 0.24. RP3 (`PINCH_RELEASE_FRAMES = 3`) is NOT
  SUPPORTED on C (re-presses 30 -> 28, 6.7%, need 70%; T1 46 outside 38-43;
  one long T1 press cut) and is dropped from further testing; it was not
  evaluated on D. Nothing is adopted.
- CLICK_FOLLOWS_PINCH (default False) is not supported on session C: 100% of
  tracked-hand presses had click outlive pinch by <= 1 frame and no press was
  removed; T2/T4 were unchanged; but it split the 2,899 ms press at 64.354 s
  (100 ms pinch gap) and T1 went 47 -> 48 (outside N-2..N+3 = 38..43). On
  session D it had 53/53 tracked-hand presses outlive pinch 0 frames, no
  press removed, T2/T4 unchanged, no T5 press lost, pair count not lower; but
  criterion (iv) failed: 1 of 15 presses > 500 ms was split (631.4 ms at
  339.865 s, T3). Criterion (iv) counts any split of a > 500 ms press; it
  cannot tell an intended split (two presses the default merged, as T5 was
  meant to test) from an unintended split (a drag broken by a pinch flicker).
  Two splits occurred, both in T3 and both pinch flickers; 0 in T5. So it is
  not supported on C or D. It is also not supported on the Dec 22 partial
  and session A (descriptive only: 9 and 1 splits).
- Candidate pinch fixes stay off except `INDEX_REQUIRED_TOUCHDOWN`.

**What is unmeasured.**
- True intent per press; N and N5 are typed counts and the sessions are
  single runs. T5 had no pairs, and session D T3 marks are missing.
- Other lighting, camera positions, a second hand or a second person.
- Long free use, drag accuracy, and swipe reliability in daily use.
- Whether the sensitivity 0.3 jitter cost is acceptable: T2 rest cursor p95
  5.21 px against a 1.80 px scaled estimate; one short session, no HOLD
  STILL block.
- The lost earlier recording set; some old numbers cannot be re-checked.

**Safe-mode recommendation.** Run with `--max-contacts 2` (the toggle script
default) so a stray 3/4-finger pose cannot switch workspaces. Keep
`PINCH_ARMED_S = 0` and `PINCH_MIN_HOLD_S = 0`. Keep the mark key nearby.

**How to run.** For daily use, start campad with `campad-toggle.sh` or the
systemd units (see the README). `run_trial.py` is for experiments and scripted
sessions.

```bash
.venv/bin/python campad.py --dry-run --preview     # tracking only, no uinput
.venv/bin/python campad.py --max-contacts 2        # safe daily mode
.venv/bin/python run_trial.py --script FREE --minutes 10
.venv/bin/python run_trial.py --script TASKS --note "task-structured" \
  --libinput-log ~/libinput_log.txt                 # prints the sudo command for you
```
See the README "Usage" section and "Session C" and "Session D" below for cues
and analysis commands.

**How to revert the sensitivity line.** In
`~/.config/hypr/UserConfigs/UserSettings.conf`, remove or comment line 20
(`device[campad-virtual-touchpad]:sensitivity = 0.3`; keep the
`tap-to-click = false` line above it), then run `hyprctl reload` and restart
campad. A backup is `UserSettings.conf.bak-20261224` in the same folder.

**This tool is not a replacement for a touchpad.** It is a camera-based
prototype with lossy tracking and noisy clicks. Keep the real touchpad for
normal work.

## How it works

OpenCV grabs webcam frames and MediaPipe's Tasks API `HandLandmarker` finds the 21
hand landmarks. A small gesture engine counts extended fingers and turns each
fingertip into a touch contact, then feeds those contacts to a virtual multitouch
device created with `uinput` (python-evdev). Because that device advertises the same
evdev capabilities as a real touchpad, libinput treats it as one — so pointer
acceleration, two-finger scrolling, pinch zoom and your compositor's 3/4-finger
gestures all work without campad knowing anything about them.

Live logging: `--log` writes every frame (timestamps, 2D and world landmarks,
flags, angles, pinch ratio, palm ratio, engine count, click, contact positions, and
the engine constants as metadata; no images) to
`~/.local/share/campad/recordings/live_<epoch>.npz`. Each frame also stores hand
identity for the chosen hand: `n_hands` (hands detected), `hand_i` (chosen hand
index, -1 if none), `hand_label` (handedness label) and `hand_score` (handedness
confidence), plus `hand_centres` (ROI-normalised centres of both detected hands,
`[u0, v0, u1, v1]`, NaN for a missing hand, in detection order). Old logs without
these fields still load; `analyse_live.py` reports them when present and says
"not stored" for old logs. `campad.py` line-buffers stdout when it is not a TTY,
and `--ready-file PATH` creates PATH when the camera loop starts. Frames go into preallocated
numpy buffers. The periodic flush every 10 s runs on a background thread without
the load-back check, so the camera loop does not wait for the write; the save at
exit is synchronous and does the load-back check. Saves use the same
temp-file/rename and partial-file rules as the recorders. `--log-events` prints
only count changes, presses and releases with timestamps. `--note TEXT` stores
a setup note in the live log metadata (`note`; empty string by default) and
prints `note: TEXT` at exit. `--preview` draws the hand-height readout
described below (display only).

```bash
.venv/bin/python campad.py --dry-run --log --log-events
.venv/bin/python analyse_live.py            # newest live_*.npz (offline only)
.venv/bin/python analyse_live.py <live.npz> --hypr-events <hypr.log>
.venv/bin/python analyse_live.py <live.npz> --marks <marks.txt> --intended-clicks N
```

`--max-contacts N` (default 4) caps the contacts sent to uinput. Use
`--max-contacts 2` to test pointer, click, drag and scroll with the 3/4-finger
binds unreachable.

`--detect-conf`, `--presence-conf` and `--tracking-conf` (defaults 0.6, 0.5 and
0.5) set the three HandLandmarker confidence values. `run_trial.py` accepts the
same flags and passes them to `campad.py`. The three values are saved in the
live log metadata (`detect_conf`, `presence_conf`, `tracking_conf`). No
preprocessing is added to `campad.py`. V2 (0.4/0.3/0.3) is an opt-in flag, not
recommended. On the independent labeller's labels all 41 recovered V2 tiles
are hand-like (27 real hand, 14 part of a hand, 0 not a hand, 0 unclear), while
V2 raised RAISE reps from 2/5 to 3/5 and its FLICKS gain (+1.8 points) stayed
below the pre-registered +3 points. 12 of the 14 "part of a hand" recoveries
have landmarks beyond the bottom edge. In the engine replay those frames gave
count 4 with all four flags ON (9 frames), and V2 added 3 touch-downs with
count 4 and 3 click frames compared with V0. Nothing is adopted; the defaults
stay 0.6/0.5/0.5.

**Preview hand-height readout (display only).** `campad.py --preview` (also with
`--dry-run`) draws a live readout `wrist v 0.93 / tip v 0.55` from the chosen
hand landmarks: wrist v = image y of landmark 0, tip v = image y of the index
fingertip (landmark 8). It is GREEN when wrist v < 0.95 and tip v < 0.90, RED
when wrist v >= 0.95, AMBER when the wrist is in view but tip v >= 0.90, AMBER
`outside box` when a raw hand is detected but the ROI rejects it (`lm` None,
`raw_lm` present), and the light-grey text `no hand` only when nothing is
detected. A thin line marks image v 0.95. It changes no engine, ROI or log
behaviour; `test_smoke.py` runs the readout through `main()` with a fake camera
and detector (accepted and rejected hands) and checks that the live log arrays
and stdout are identical with the readout on and off. On rejected-hand frames
the preview shows `outside box` while the engine count can still be held
briefly (LOST_FRAMES).

**Safe daily mode.** The toggle script and `systemd/campad.service.example`
start campad with `--max-contacts 2` by default ("safe mode: pointer, click,
scroll": 3/4-finger Hyprland binds cannot fire). `campad-toggle.sh --full`
starts `campad-full.service` (full mode, up to 4 contacts).

Read-only Hyprland event logger: `hypr_events.py` connects to `.socket2.sock`,
never sends a command, and writes wall-clock timestamps (`<epoch.3f> <event>`)
to `~/.local/share/campad/recordings/hypr_<epoch>.log`. Window titles in
`activewindow>>class,title` lines are replaced by `<redacted>` by default (the
class before the comma is kept); `--redact-titles` is the default and
`--keep-titles` opts out. Hypr logs can contain window titles, so they never go
in the repo: `.gitignore` ignores `recordings/` and `*.log` (and all recording
files such as `*.npz` and `cues_*.json`). `analyse_live.py --hypr-events <file>`
lists the events in the 2 s after each n>=3 touch-down. Event formats are
`activewindow>>class,title`, `activewindowv2>>address`, `workspace>>id` and
`workspacev2>>id,name`. One workspace switch is counted per `workspacev2>>` line;
a `workspace>>` line is counted only when no `workspacev2>>` line is within
0.05 s, so a pair is never double-counted (the 8-line fixture with two
`workspacev2>>` lines gives 2 switches). Clock alignment is
`log['started'] + frame ts`; accuracy is about one frame (frame gap p95) plus
the unrecorded delay from logger start to the first camera frame.

**Scripted trials.** Scoring rules are fixed in `trial_criteria.md` before any
trial data exists. `trial_cues.py` prints each cue large, one cue at a time,
with a once-per-second countdown line (`TIME LEFT: N s | CUE TEXT`), sends a
short `notify-send` when available, and saves wall-clock cue times to
`~/.local/share/campad/recordings/cues_<epoch>.json`. It refuses to start
unless the ready file exists or a `campad.py --log` process is running
(`--force` overrides). It writes the cue JSON at start, after each cue and on
Ctrl-C; an interrupted file has `"partial": true`. Trial scoring reports
contact-run fragmentation, extra-finger frames and the tracked hand identity
for each cue window.

One command per script starts `hypr_events.py`, starts `campad.py` with `--log`
and a ready file, waits up to 25 s for the ready file (it aborts cleanly if it
never appears), runs `trial_cues.py`, stops campad first and then
`hypr_events.py`, and checks that the live log, cue JSON and Hyprland log exist
and are complete. It runs no analysis.

```bash
.venv/bin/python run_trial.py --script A
.venv/bin/python run_trial.py --script A2
.venv/bin/python run_trial.py --script B
.venv/bin/python run_trial.py --script B2
.venv/bin/python run_trial.py --script FREE --minutes 10 --note "baseline"
.venv/bin/python run_trial.py --script TASKS --note "SESSION-C: task-structured"
# optional: --no-hypr, --no-cursor, --sticky-hand, --hypr-config PATH
# script B/B2: --with-4finger --with-vertical
```

For FREE mode, `--note TEXT` passes a setup note to `campad.py --note`, which
stores it in the live log metadata key `note`; the launcher prints
`run_trial: note: TEXT` at the end. `--note` is accepted only with `--script
FREE` (other scripts give a usage error).

Script A passes `--max-contacts 2`; script A2 is uncapped (no
`--max-contacts`); script B/B2 use the default 4 contacts. The launcher prints
the active Hyprland gesture lines before starting and warns for A2 if lines
108-112 are active (it never edits the config). It starts `hypr_events.py`,
`cursor_log.py` and `campad.py`, stops campad first, then cursor_log, then
hypr_events, and fails if a file is missing or partial. `campad.py` line-buffers stdout when it is not a TTY, and
`--ready-file PATH` creates PATH when the camera loop starts.

Manual protocol (three terminals): start `hypr_events.py` first, then
`campad.py --log --log-events --ready-file ~/.local/share/campad/recordings/campad.ready`,
wait for "campad running", then
`trial_cues.py --script A --ready-file ~/.local/share/campad/recordings/campad.ready`.
Stop `campad.py` with Ctrl-C first, then stop `hypr_events.py` with Ctrl-C.
Run `analyse_live.py` after both files are saved:

```bash
.venv/bin/python analyse_live.py ~/.local/share/campad/recordings/live_<epoch>.npz \
    --cues ~/.local/share/campad/recordings/cues_<epoch>.json \
    --hypr-events ~/.local/share/campad/recordings/hypr_<epoch>.log
```

Protocol: stand about arm's length from the camera with the palm facing it and
the hand inside the ROI box. Keep the other hand out of the frame. Start on an
empty workspace. Follow the cue text; the script moves to the next cue by
itself. Cue windows allow 2 s reaction time and stop at the next cue start.

### Trial v2 protocol (pre-registered 2026-12-17 16:04 +0530)

The full rules are in `trial_criteria.md`. Trial v2 cue files store
`script_version: 2`; the original first-300 ms SWIPE3 scoring stays primary for
script B, and the net-displacement rule is the pre-registered Trial v2 rule.

- `cursor_log.py` is read-only: it samples `hyprctl cursorpos` at about 20 Hz
  with wall-clock times into `cursor_<epoch>.csv` in the recordings folder. It
  never dispatches or sets anything. `run_trial.py` starts it with the other
  loggers and stops it after campad.
- `analyse_live.py --cursor <cursor.csv>` reports, per cue, the real cursor
  pixel displacement. HOLD STILL gets pixel jitter p50/p95/max; SWEEP gets the
  cursor range as a % of monitor width/height (monitor size from
  `hyprctl monitors`); DISTRACTOR gets cursor displacement, contact-centroid
  displacement, contact lifts and hand-index switches.
- `--script A2`: script A plus SWEEP (left edge to right edge, then top to
  bottom, x2) and DISTRACTOR (other hand enters the box for 3 s while the
  working hand holds still, then leaves, x2). A2 is uncapped, so the
  whole-script "unintended n>=3 touch-downs per minute" metric is valid. It is
  marked "not applicable" for A (log max count 2) and B/B2 (ENTER cues expect
  n>=3).
- `--script B2`: script B cues with net-displacement SWIPE3 scoring; the
  Hyprland log must cover the whole script. If the hypr log ends before the 2 s
  after a matched touch-down, the workspace sub-criterion is "not evaluable",
  not fail. The workspace log now writes a `# stopped <epoch>` marker.
- Hand stickiness: pre-registered rule (keep the chosen hand while a hand is
  within 0.25 ROI of its last centre; switch only after 10 consecutive absent
  frames). `HAND_STICKY` is default OFF; `campad.py --sticky-hand` and
  `run_trial.py --sticky-hand` enable it. `hand_centres` is logged, so the rule
  can be replayed with `campad.replay_sticky_hand`. The existing logs have no
  `hand_centres` field (the latest `live_1797499967.npz` predates it), so the
  replay comparison needs a new Trial v2 log.

**Trial v2 amendments (pre-registered 2026-12-18 16:15 +0530).** The rules are
now final: nothing may be amended after the first Trial v2 run. The additions in
`trial_criteria.md` are: (a) SWIPE3 secondary metrics (peak 500 ms window
direction, libinput cumulative direction at SWIPE_BEGIN = 2.0 mm path, and
whether count stayed >= n_first during the lowering after the peak window);
(b) SCROLL success = net centroid direction over frames with count 2 in the cue
window (not a new run start), keeping runs per cue as fragmentation;
(c) CLICK success = exactly one press and its attributed release (the release
that ends its own click run); the old rule is reported as secondary;
(d) per-cue window counts of contact frames, no-detection frames and detected
but ROI-rejected frames (`n_hands > 0, hand_i == -1`), with old logs marked
"not stored" for rejects; (e) A2 default vs A2 `--sticky-hand` is compared only
on the n = 2 DISTRACTOR cues per run (a pilot, not a test). Step 2 found no
stray-press candidate that met the pre-registered bar, so no new press rule was
implemented.

**R5 check (post-hoc and exploratory, not pre-registered).** The `PINCH_ON = 0.20`
replay called R5 was suggested for an amendment but never pre-registered. No
Trial v2 rule includes it. Every R5 result is post-hoc and exploratory. The
trials and the default configuration keep `PINCH_ON = 0.24`; R5 is not adopted
and no R5 code change is made. The offline replay (post-hoc) removed one stray
press in each A2 run, delayed some presses, broke the sticky A2 DRAG at cue 16,
and had no effect on B2. These results do not change any pre-registered score.

**Scorer corrections after Trial v2 (post-hoc reporting only).** `load_cues()` now
keeps `script_version`, so `analyse_live.py --cues` applies the Trial v2 rules to
script_version 2 files. A HOLD STILL cue with zero contact frames is now reported
"not evaluable", not pass. Old vs new (post-hoc): in `live_1797591257`, HOLD STILL
cues 5 and 6 had 0 contact frames and were pass under the old rule; both are now
not evaluable. The other 9 HOLD STILL cues across the five runs did not change.

Trial v2 runbook (run in this order; do not run any trial before the
pre-registration is final):

1. A2 baseline (default hand choice): `.venv/bin/python run_trial.py --script A2`
   - 29 cues, 185 s (3.1 min); about 3.5 min with start and stop.
   - Writes new `live_<epoch>.npz`, `cues_<epoch>.json` (script_version 2),
     `hypr_<epoch>.log` and `cursor_<epoch>.csv` in the recordings folder.
     A `live_*_partial.npz` may be left; it is not the complete log.
2. A2 with sticky hand: `.venv/bin/python run_trial.py --script A2 --sticky-hand`
   - Same 29 cues, 185 s; about 3.5 min. Same four files with new epochs; the
     live log records `hand_centres` and the chosen hand uses the sticky rule.
3. B2: `.venv/bin/python run_trial.py --script B2`
   - 15 cues, 84 s (1.4 min); about 2 min with start and stop.
   - Same four files with new epochs (`cues_<epoch>.json` has script_version 2).
     The Hyprland log must cover the whole script; `run_trial.py` starts it
     first and stops it last.

After each run, score it with:

```bash
.venv/bin/python analyse_live.py <live.npz> --cues <cues.json> \
    --hypr-events <hypr.log> --cursor <cursor.csv>
```

```bash
.venv/bin/python run_trial.py --script A2
.venv/bin/python run_trial.py --script A2 --sticky-hand
.venv/bin/python run_trial.py --script B2
# post-hoc net SWIPE3 view of an old script B cue file: add --swipe-net
```

Offline tests (run with `-W error::ResourceWarning`):

```bash
.venv/bin/python -W error::ResourceWarning -m unittest test_placement \
    test_foreshorten test_no_overwrite test_candidates test_live_log \
    test_analyse_live test_smoke test_hypr_events test_trial_cues \
    test_trial_score test_run_trial test_cursor_log test_replay_roi \
    test_calib_placement test_gain_probe test_compile_all test_campad_mark \
    test_replay_armed test_replay_min_hold test_replay_r5_rp3 \
    test_replay_click_follows test_replay_t5 test_check_diff_sane
```

The repo ships `scripts/check_diff_sane.sh [COMMIT]` (default `HEAD`). It
compares the commit with its first parent. It fails when a tracked text file
loses more than 20% of its lines or more than 200 lines, or when a documentation
file has fewer than its minimum number of top-level `##` headings: `README.md`
7, `docs/research-log.md` 5 (when the file exists in the commit). It only reads
git. To run it before a push, add a pre-push hook like:
```sh
#!/bin/sh
sh "$(git rev-parse --show-toplevel)/scripts/check_diff_sane.sh" HEAD || exit 1
```
On 2026-12-25 commit `ddd6c96` lost 1580 lines of `README.md` (an edit call
dropped 1352 lines inside "Calibration tooling"); the next commit `964f8eb`
restored it. The script fails `ddd6c96` and passes `964f8eb` and `5fd2cf1`.

## Hyprland configuration

Check your version first:

```bash
hyprctl version
```

**Hyprland 0.54 and older** (hyprlang):

```ini
gesture = 3, horizontal, workspace
```

**Hyprland 0.55 and newer** (Lua):

```lua
hl.gesture({ fingers = 3, direction = "horizontal", action = "workspace" })
```

The touchpad also responds to the usual libinput defaults (two-finger scroll,
tap-to-click if you enable it, natural scrolling) through your normal
`input:touchpad` settings.

## Tuning

The constants live at the top of `campad.py`.

| Constant                     | What it does                                                                    |
| ---------------------------- | ------------------------------------------------------------------------------- |
| `ROI`                        | Camera region mapped to the whole pad. Smaller box = faster pointer.            |
| `PAD_W_MM`, `PAD_H_MM`       | Physical size of the virtual pad; libinput scales speed and gesture thresholds by it. |
| `PAD_RES`                    | Units per mm for the evdev axes.                                                |
| `PAD_MARGIN`                 | Keeps contacts away from the pad edges (palm-rejection zones).                  |
| `SPREAD_GAIN`                | Exaggerates finger spacing so libinput sees touchpad-like 2/3/4-finger spreads. |
| `ANGLE_ON`, `ANGLE_OFF`      | PIP bend angle (degrees) that turns a finger extended at ≤ on, curled at ≥ off. |
| `RATIO_FLOOR_ON`, `_OFF`     | Wrist→tip ÷ wrist→PIP floor, a weak veto against a closed fist.                 |
| `IDX_MIN`                    | How curled the index may be and still start a pinch.                            |
| `STABLE_FRAMES`              | Frames a new finger count must persist before it is applied.                    |
| `MIN_CONTACT_S`              | Shortest life of a contact; its lift is deferred this long (kills taps).         |
| `LOST_FRAMES`                | Frames without a hand before all contacts are lifted.                           |
| `PINCH_ON`, `PINCH_OFF`      | Thumb→index distance (÷ palm length) that starts / ends a pinch.                |
| `PINCH_HOLD_S`               | Freezes the pointer briefly around a pinch so a click does not drift.           |
| `PINCH_QUIET_S`              | The pad must sit at ≤ 1 contact this long before a pinch may start.             |
| `FORESHORTEN_GATE`, `FORESHORTEN_MIN` | Off by default. When on, a pinch may not start while 2D palm length ÷ palm width is below the minimum (blocks a strongly tilted hand). |
| `TOUCHDOWN_GATE`, `TOUCHDOWN_RATIO_MIN` | Off by default. When on, no touch-down from 0 contacts, and no pinch start, while 2D palm length ÷ width is below the minimum (hand edge-on). It also blocks pointing at the lens. |
| `PINCH_RELEASE_FRAMES`, `PINCH_OTHERS_MIN` | Release persistence. Default 1 / 1 = release at once when pinch > `PINCH_OFF` or any other finger is ON. With N and 2, a release needs N release frames in a row and 2 other fingers ON. |
| `SWIPE_LATCH`, `SWIPE_LATCH_FRAMES`, `SWIPE_MOVE_SPEED` | Off by default. When on, while 3 or more contacts are active and the hand moves faster than the speed, a ±1 count change must persist the latch frames before it is applied. |
| `INDEX_REQUIRED_TOUCHDOWN`   | On by default. A touch-down from 0 contacts needs the index finger flag ON (or the pinch latch), so ring + pinky flags alone cannot touch down. |
| `PREFIX_ONLY`                | Off by default. When on, outside a pinch count > 0 only when the ON flags form a contiguous prefix from the index (I, IM, IMR, IMRP); any other pattern holds the previous output. |
| `TOUCHDOWN_SETTLE`, `TOUCHDOWN_SETTLE_SPEED`, `TOUCHDOWN_SETTLE_S` | Off by default. When on, a touch-down from 0 contacts also needs the hand-centre speed to stay below the speed (ROI units/s, default 0.20) for the settle time (default 0.15 s). |
| `SETTLE_MIN_CONTACTS` | With `TOUCHDOWN_SETTLE` on, the settle gate applies only when the new count is at least this (default 1 = current behaviour; 3 leaves pointer and 2-finger scroll untouched). |
| `HAND_STICKY`, `HAND_STICKY_RADIUS`, `HAND_STICKY_ABSENT_FRAMES` | Off by default. When on (`--sticky-hand`), keep the previously chosen hand while a hand is within 0.25 ROI of its last centre; switch only after 10 consecutive absent frames. |
| `ONE_EURO`                   | One-euro filter tuning: smooths jitter at rest, stays responsive when moving.    |
| `CAM_W`, `CAM_H`, `CAM_FPS`  | Requested camera format.                                                        |

### Option inventory

Every option added during tuning. Default is OFF except `INDEX_REQUIRED_TOUCHDOWN`.
"Adopt" means a candidate worth enabling after more data; "keep off" means kept in
the code, default off, evidence thin; "reject" means the code was removed.

| Option (constants) | Default | What it fixes | Evidence (clips / frames) | Status |
| ------------------ | ------- | ------------- | ------------------------- | ------ |
| `TOUCHDOWN_GATE`, `TOUCHDOWN_RATIO_MIN` | OFF | touch-down from 0 contacts and pinch start while the hand is edge-on (2D palm length ÷ width below the minimum) | old fist pose 0: 15/15 wrong frames → 0; old lens pose 2 frames; new fist pose 0 (2.58–3.21 s): not fixed (palm 1.10 at onset); 49 frames changed in the 21 phased clips (pinchdrag_r2 45: REST 28, RAISE 17; press 1.49 → 1.57 s; scroll2_down_r3 4 LOWER); `@intended` 83.9% unchanged | keep off |
| `INDEX_REQUIRED_TOUCHDOWN` | ON | ring + pinky flags ON with index OFF (0011, 0001) touching down as 2 contacts in a fist | both fist failures fixed: old 15/15 → 0/15, new 18/18 → 0/18; new fist pose count% 81 → 100; 0 frames changed in the 21 phased clips, `@intended` 83.9% unchanged; non-prefix flags in the 21 phased clips: 1 frame (`1101`, swipe4_left, outside MOVE+HOLD); 0 in MOVE+HOLD. In-sample: the two fist stretches motivated it. Out-of-sample live log (one 178.7 s session, 5233 frames): replay OFF vs ON matched the logged count and click; ON blocked 2 touch-downs (10 contact frames): 24.25 s n=2 flags 0011 (ring+pinky) and 109.69 s n=3 flags 0111 (middle+ring+pinky); 0 presses removed | adopt (enabled) |
| `PREFIX_ONLY` | OFF | any non-prefix flag pattern (e.g. 0001, 0110, 1101) creating or changing a count; holds the previous output instead | same measured result as `INDEX_REQUIRED_TOUCHDOWN` on all clips (0 changed phased frames, both fist windows → 0); no real pose used a non-prefix pattern in MOVE+HOLD (0 frames in all 7 gestures); index flicker OFF during a 3-finger swipe did not appear (0 non-prefix frames in the swipe clips) | keep off |
| `SWIPE_LATCH`, `SWIPE_LATCH_FRAMES`, `SWIPE_MOVE_SPEED` | OFF / 8 / 0.10 | ±1 count change during a fast 3/4-finger move | swipe3_right_r2 74 → 76%, changed frames 3 → 2; r3 unchanged; all 83.9 → 84.0%; intended 3 → 4 cost +5 frames ≈ 167 ms | keep off |
| `PINCH_RELEASE_FRAMES`, `PINCH_OTHERS_MIN` | 1 / 1 | threshold chatter: a held pinch spikes to 0.36 for one frame (> `PINCH_OFF` 0.35), the click releases and re-presses | In-sample old clips: N = 2/3/4 with others ≥ 2 identical on 3 clips: presses 2 → 1, releases → 0, re-presses within 1 s (double click or broken drag) 3 → 0, scroll2_down_r3 `@intended` 82 → 100%, integrity 47 → 100%, click held to clip end (`end` = 3); guided pinch pose 5 count 99.1%, click 90.7% (off 1.0–1.34 s) unchanged. New clips (pre-registered labels; 5 pinch reps with a hand, 4 release events): current OFF=0.35/REL=1 gives 1 press + 1 release on 163411/r2 (64 ms latency), re-presses within 1 s (double click or broken drag) on 163411/r1 and old r1–r3 (fixed by both variants), 3 presses/2 releases (91, 0 ms) on 160026/r3; REL=3 removes the release on 163411/r2 (release delayed past clip end, `end` 7 → 8 over all 33 clips) and adds +99/+184 ms on the 2 releases of 160026/r3; OFF=0.45 has the same chatter result as REL=3, keeps `end` = 7 and keeps the 64 ms release on 163411/r2; guided steady part (1.5–4.5 s) click 100% for all 3 configs; pinch > 0.35: 3 frames at pose entry, > 0.45: 0. Step 4 HOLD-skeleton labels (8 clips, 24 tiles; criteria `labels_phased_pinch_hold_prereg.md` 17:11:49, labels CSV 17:15:26, evaluation after): old r1–r3, 160026/r2, 163411/r3 pinched on all tiles; 160026/r3 pinched then open/open (max pinch 0.695, first > 0.35 at +0.30 s, release at once, 0 ms); 163411/r1 open/pinched/pinched (max 0.399, > 0.35 at +0.10 s, release 0 ms, re-press at +0.38 s); 163411/r2 open/open/pinched (max 0.549, > 0.35 at +0.26 s with palm 0.81 after a missed hand frame, release 0 ms, no re-press). No open label failed to release. Live-log replay: OFF=0.35 REL=1: 21 presses, 843 press frames (logged 845), 10 re-presses within 1 s (double click or broken drag), 0 missed, pinch-release latency 0 ms (n=18; 3 hand lost); OFF=0.35 REL=3: 19 presses, 892 frames, 8 re-presses within 1 s (double click or broken drag), 0 missed, latency p50 71 ms (n=16, 63–98 ms); OFF=0.45 REL=1: 19 presses, 860 frames, 8 re-presses within 1 s (double click or broken drag), 0 missed, 0 ms (n=16); OFF=0.45 REL=3: 19 presses, 901 frames, 8 re-presses within 1 s (double click or broken drag), 0 missed, p50 68 ms (n=16, 62–98 ms). Only n = 4 releases: too thin to adopt; adopt nothing | keep off (thin) |
| `TOUCHDOWN_SETTLE`, `TOUCHDOWN_SETTLE_SPEED`, `TOUCHDOWN_SETTLE_S`, `SETTLE_MIN_CONTACTS` | OFF / 0.20 / 0.15 s / 1 | touch-down from 0 contacts while the hand is still moving (RAISE, REST); entry starts before MOVE | In-sample (21 old clips, X/D tuned here): RAISE contact frames 504 → 487 (−17); entry mis 11 → 8; `@intended` 83.9 → 83.3%; guided "index" delay 69 → 200 ms, count% 97.2 → 93.4. Out-of-sample (live log, one 178.7 s session): `INDEX_REQUIRED_TOUCHDOWN` on, no retune (X=0.20, D=0.15). Gate OFF: 43 n>=3 touch-downs, 30 bind-direction matches, 19 n=1, 845 press frames. Gate ON all n: 33 n>=3 (17 matches), n=1 19 → 11, 702 press frames. Gate ON n>=3 only (`SETTLE_MIN_CONTACTS=3`): 29 n>=3 touch-downs, 14 bind matches (dispatcher 22 → 8, workspace 5 → 2, swipe no bind dir 9 → 15, below 150u 3 → 4, no motion 4 → 0); of 28 time-matched gestures, delay p50 316 ms, p95 785 ms, max 963 ms, 15 lost (10 with a bind direction); 16/19 n=1 touch-downs at the same frame (0 ms), other 3 start 80–210 ms earlier because a blocked n>=3 touch-down no longer occupies the pad (no n=1 delay). Clips (in-sample for X/D, new 12 out-of-sample): no `@intended` drop on any of 33 clips; swipe3_right_r3 changes 2 → 1; 160049/scroll2_down_r1 84.3 → 88.2%; all 33 85.35 → 85.48%. Intended-swipe mapping is pending the live-trial notes | keep off |
| `HAND_STICKY`, `HAND_STICKY_RADIUS`, `HAND_STICKY_ABSENT_FRAMES` | OFF / 0.25 / 10 | chosen-hand switching when the other hand enters (pointer jumps without a lift) | Pre-registered 2026-12-17 16:04 +0530; not tuned on any data. Unit tests on synthetic two-hand sequences; no existing log has `hand_centres`, so the replay comparison is pending a new Trial v2 log (the latest `live_1797499967.npz` has 22 switches and jumps up to 14.6 mm) | keep off (default), try in Trial v2 |
| `OUTLIER_REJECT`, `OUTLIER_REJECT_MM`, `OUTLIER_REJECT_SPEED` | — | single-frame contact centroid jump at low hand speed | Rejected and removed: at 135.89 s the index tip moved 20.48 mm over about 3 frames and stayed there. The hand centre was steady, the index 2D PIP angle went 110.8° → 5.1°, wrist ratio 0.896 → 1.328 and tip-to-MCP 0.0655 → 0.2885 (in-sample, `live_1797419109.npz`). This is an index extension/flex with tip anchoring, not a one-frame landmark jump; holding one frame only delays the move | rejected (code removed) |
| `ANGLE_OFF` sweep (35/40/45/50) | 35 | bent-finger gate on `scroll2_down` | Old clips (in-sample): only r2 improves 55 → 65 → 69 → 75%, r1/r3 stay 0%. New clips (out-of-sample, pre-registered labels from tiles; 163435 r1/r2 100%/84%, r3 70%; 160049 r1/r2/r3 84%/82%/84% at 35): raising `ANGLE_OFF` to 40–50 gives 100/69/70% on 163435 (r2 drops because ring stays ON, 3 contacts, 10 frames) and 84/82/84% on 160049 (r2 80% at 50); lost frames on the new clips are mostly an extra ring finger (n=3), not an index/middle veto; vetoed frames (160049/r3 entry, 8 frames) fail both angle and ratio (e.g. middle 172° ratio 0.43) and do not recover at 50 | rejected (keep 35) |
| `PINCH_START_FRAMES` (pinch-start dwell) | — | candidate: pinch must hold N frames before it starts | N = 2/3/4/5: no fix; static pinch pose count 99.1% and click 90.7% unchanged | reject (removed) |
| `PINCH_DOWN_SPEED_MAX` | — | candidate: block pinch start while the hand moves down fast | 0.10 ROI units/s: no effect; 0.05 delays r1 press by 0.07 s | reject (removed) |
| `PINCH_ARMED`, `PINCH_ARM_WINDOW_S`, `PINCH_ARM_SPEED_MAX` | — | candidate: pinch may start only if index was ON, pinch open and hand slow recently | r3 0 presses; `@intended` 79.8% (worse) | reject (removed) |

### Live-log and new-clip findings

Live log `live_1797419109.npz` (one person, one 178.7 s session, 5233 frames,
29.3 fps, complete, last frame 178.7 s): 67 contact runs, 43 n>=3 touch-downs
(28 with n=4, 15 with n=3; 8 more runs start below 3 and reach 3+), 21 presses
and 21 releases, 0 presses still down at the end; 60 of 67 runs started at
speed >= 0.20 ROI/s. Out-of-sample check of `INDEX_REQUIRED_TOUCHDOWN`: removed
2 touch-downs (10 contact frames), 0 presses.

Reconciled 3/4-finger counts (denominator: 43 n>=3 touch-downs): 31 = first-300 ms
centroid direction matches an active Hyprland bind; 30 with same-contact-count
centroids. 35 = runs whose maximum excursion reaches the libinput minimum move
(2.0 mm for 3 fingers, 2.5 mm for 4) on same-count frames (mixed-count centroids
give 32; run 24 is an artefact of two remaining contacts shifting the centroid).
libinput emits swipe motion only after both tracked touches move >= min_move
(1.5 + 0.5*(n-2) mm, same direction), or after 150 ms if the touches start
within 40x7 mm. Hyprland starts a trackpad gesture at accumulated 5 units, the
dispatcher gesture fires at gesture end, and a workspace swipe switches at end
when |delta| >= 150 units or average speed >= 30; the unit is libinput's
normalised delta (about 0.0254 mm unaccelerated at 1000 dpi), so the exact mm
threshold is not fixed by the source and must be measured. Class of the 43 runs:
bind fires? workspace 5, bind fires? dispatcher 22, swipe emitted with no bind
direction 9, below 150 units 3, no motion 4.

Short runs: 7 are below 250 ms (22, 31, 32, 39, 55, 57, 59; 217–246 ms). All
end with 7 frames of hand loss, then count 0; actual contact life from first
contact to the lift frame is 263–279 ms, so `MIN_CONTACT_S` held. The run end is
the last frame with count > 0, one frame short of the deferred lift. The rule
applies to the whole active set via `last_add_t` (reset on any count increase),
not per slot; no hole found. Gaps: 30 gaps <= 500 ms (min 129, p50 316, p95 450,
max 463 ms); 23 tracked flags-all-down drops, 3 hand-lost gaps, 4 pinch release.
Of the 23 tracked drops, first-drop cause: angle gate 21, both angle and ratio 1,
ratio floor 1; all drop events: angle 61, both 3, ratio 2. Presses: 21; 4 are
shorter than 300 ms (7.98, 35.16, 94.53, 117.85 s), 8 occur during speed >= 0.20.
Re-press within 1 s (double click or broken drag): 10. First press duration /
gap / second press duration (ms): 700/535/7036, 7036/635/270, 3583/851/475,
475/860/1721, 1000/586/2238, 2238/849/3423, 3423/270/2784, 2784/844/577,
577/97/805, 317/200/437. Hand-centre jumps > 0.25 ROI: 51; 18 are the first
frame after a detection gap, 33 are between consecutive detected frames, 0 are
at the exact touch-down frame (the count debounce waits 3 frames; 14 are within
3 frames of a touch-down). The old log stores only the chosen hand's landmarks, not
handedness, score or hand index, so it cannot tell if a jump is a switch between
two hands. New logs store `n_hands`, `hand_i`, `hand_label`, `hand_score` and
`hand_centres`,
and `analyse_live.py` reports two-hand frames, chosen-hand switches and how many
hand-centre jumps coincide with a switch; on old logs it reports "not stored".
Rest jitter (n=1, speed < 0.05): 130 frames; p50 0.137 mm, p95
0.807 mm, max 20.48 mm; on eDP-1 1920x1200 with a 100x75 mm pad that is about
2.6/2.2 px p50 and 15.5/12.9 px p95 (x/y; ESTIMATE: 16-19 px/mm assumes a
1:1 pad-to-screen mapping; libinput applies acceleration). At 135.89 s the hand was detected,
count 1, flags [1,0,0,0], click 0, hand centre stable (0.667,0.700 → 0.666,0.699)
and speed 0.03 ROI/s. The index 2D PIP angle dropped from 110.8° at 135.72 s to
28.4° at 135.76, 15.8° at 135.79 and 5.1° at 135.89; wrist ratio rose
0.896 → 1.032 → 1.308 → 1.328; tip-to-MCP distance rose 0.0655 → 0.1141 →
0.2543 → 0.2885; tip (x,y) moved (0.5738,0.6584) → (0.5819,0.5778) →
(0.5264,0.4438) → (0.5228,0.4078) and stayed near (0.5064,0.4082); contact y
moved 50.12 → 30.12 mm and stayed near 29.5 mm. The index extended/flexed over
several frames and the tip stayed at its new place: this is an index flex with
tip anchoring, not a one-frame landmark jump. `OUTLIER_REJECT` is rejected and
removed.
The order of actions and intended clicks are pending the live-trial notes;
these counts describe the log, not user intent.

Real-socket test of `hypr_events.py` (20 s, campad not running, read-only):
logged 2 events, `openlayer>>swaync-notification-window` and
`closelayer>>swaync-notification-window`; no workspace event appeared when the
workspace keybind was pressed. Expected clock alignment is about one frame
(frame gap p95) plus the logger-init to first-frame delay.

New `set_*` clips (labelled from skeleton-only sheets before engine output; CSV
files `labels_phased_set_*.csv` in the recordings folder):
`set_20261216_163435/scroll2_down` r1, r2 formed on all tiles, r3 formed on 3
tiles and curled on the last; `set_20261216_160049/scroll2_down` r1 tile 1 open
palm, r2 formed on all tiles, r3 tile 1 curled; `set_20261216_163411/pinchdrag`
r1, r3 pinched on all tiles, r2 tiles 1–2 pinched then the tracker moved to
the resting hand near the face (tiles 3–4, not formed). `eval_offline.py` now
keys clips by folder (`set_.../name`) and shows the folder in every row.

### Follow-up analysis (2026-12-17, offline only)

Labels: **in-sample** = measured on existing recordings (including
`live_1797419109.npz`, one 178.7 s session, 5233 frames); **out-of-sample** =
measured on new trial data. No camera, uinput or replay was used.

- **Workspace fixture (synthetic, in-sample).** The 8-line fixture has two
  `workspacev2>>` lines, so it gives 2 switches, not 4. The parser accepts
  `activewindow>>class,title`, `activewindowv2>>address`, `workspace>>id` and
  `workspacev2>>id,name`; titles are redacted by default.
- **Hand identity fields (new).** `live_1797419109.npz` is an old log with no
  hand identity fields, so two-hand frame counts, chosen-hand switches and the
  coincidence with the 51 hand-centre jumps are reported as "not stored".
  Out-of-sample data will come from the next live trial log.
- **Re-press causes (in-sample, `live_1797419109.npz`).** All 10 re-presses and
  the 7036 ms press released because pinch > `PINCH_OFF` (0.35); 0 releases were
  from "others" flags or hand loss. Five were direct pinch releases (#2, #3,
  #8, #14, #16); five were a brief pinch excursion > 0.35 that switched the
  pinch off and then count 0 after `STABLE_FRAMES` debounce (#9, #13, #15,
  #17, #20). Gaps were 97–860 ms; hand speed at release was 0.036–1.213 ROI/s
  (peak within ±0.5 s up to 2.2 ROI/s). This is pinch opening during a fast
  move, not single-frame threshold chatter.
- **Ratio hold / Step 4 (in-sample, proxy Group B).** Group C (curled by design,
  n=4281 samples: guided 1374, old clips 1634, new sets 1273): 2D PIP
  p5/p50/p95 = 50.3/127.1/174.8°, wrist ratio 0.58/0.69/0.98, 3D PIP
  51.6/75.0/90.4°. Group B (first-drop fingers, proxy, n=32 = 16 fingers at
  k-1 and k-6): 2D PIP 1.2/11.5/30.5°, wrist ratio 1.24/1.31/1.40, 3D PIP
  8.5/21.8/37.4°. At the drop frame (n=16: angles 37–128°, ratio 0.85–1.19,
  3D 29–71°) no "stay ON" rule got below 10% error in both groups: angle
  35/45/55 gave C 3.3/4.0/6.3% false ON and B 100/75/50% false OFF; ratio hold
  gave 4.1% / 37.5%; 3D 35/45/55 gave 1.0/2.3/8.0% / 81.2/68.8/37.5%; best
  3D sweep (T=65) gave 24.3% / 18.8%. Ratio does not separate the groups well
  (the lost-data note had folded fingers with ratio up to about 2.5). No rule
  is proposed or implemented.

### Scripted trial pairs (in-sample, 2026-12-17)

These two pairs were recorded on 2026-12-17 14:01-14:09, before the Dec 17
14:38 additions to `trial_criteria.md`. The original criteria are in commit
`4e8f639` (2026-12-16 18:22:58 +0530; the pre-registration note said 17:57);
the additions are in commit `bb7edc6` (2026-12-17 14:45:07 +0530, file mtime
14:39:22). Scores below use the original criteria; fragmentation, extra-finger
frames and hand identity are post-hoc and labelled. Both logs are old format
(14 keys) and do not store hand identity: "not stored". One person, two
sessions; in-sample (nothing was tuned on these pairs).

**Validity notes (2026-12-17).**
- Script A was capped at `--max-contacts 2` (the log stores `MAX_CONTACTS=4`
  and no runtime `max_contacts` key). The maximum contact count in
  `live_1797496288.npz` is 2, so "0 unintended n>=3 per minute" is structurally
  zero; it is marked "not applicable", not a result.
- The script B Hyprland log `hypr_1797496559.log` ends at log t 136.9 s, before
  the SWIPE3 cues (142.9-167.0 s). The workspace-event sub-criterion is "not
  evaluable" for those six cues, not fail.
- The 16 workspace switches during script A are outside all cue windows (contact
  count 0; the first 4 are before the live log start; pairs 7->6 and 7->9).
  Script A cannot emit a 3-finger swipe. The source (physical touchpad or
  keybinds) is unknown.
- All pixel numbers in this README are ESTIMATE: the 16-19 px/mm figure assumes
  a 1:1 pad-to-screen mapping, and libinput applies acceleration. Trial v2
  replaces them with measured cursor pixels.

File times and alignment:
- Script A: `live_1797496288.npz` mtime 14:05:13 (start 14:01:28, 224.0 s),
  `cues_1797496302.json` mtime 14:04:16 (first cue 14.9 s after log start,
  last window end 53.3 s before log end), `hypr_1797496275.log` mtime 14:05:08
  (events -10.9 to +221.0 s around log start). All 25 cue windows are inside
  the log span.
- Script B: `live_1797496572.npz` mtime 14:09:48 (start 14:06:12, 215.5 s),
  `cues_1797496672.json` mtime 14:09:17 (first cue 100.6 s after log start,
  last window end 28.5 s before log end), `hypr_1797496559.log` mtime 14:08:29
  (events -12.3 to +136.9 s; the log ends before the SWIPE3 cues). All 15 cue
  windows are inside the log span. The same live log also contains an earlier
  script B attempt (`cues_1797496582.json`, log t 10.1-94.7 s).

Script A (25 cues; `--max-contacts 2`):
- OUT n=2: 1 pass, 1 fail (cue 1 had two 2-finger runs, 1.23 s scroll and
  1.20 s pinch; cue 25 pass).
- ENTER n=3: 2 pass, 1 fail (cue 2 reached n=2, not 1; cues 3 and 4 reached 1).
- HOLD STILL n=2: 1 pass, 1 fail (cue 6 had one press at 54.67 s, released at
  54.74 s; no count changes). Rest jitter: cue 5 n=198, p50 0.025 mm, p95
  0.245 mm, max 0.544 mm; cue 6 n=214, p50 0.028 mm, p95 0.120 mm, max
  10.116 mm; pooled n=1 n=412, p50 0.026 mm, p95 0.158 mm (about 0.4-0.5 px
  p50 and 2.5-3.0 px p95 on eDP-1 1920x1200 with a 100x75 mm pad; ESTIMATE).
- POINTER n=1 and CLUTCH n=3: no criterion in `trial_criteria.md`, not scored.
  Raw: 2 presses in POINTER, 1 press in CLUTCH cue 8, 1 press in cue 10.
- CLICK n=3: 2 pass (cues 12, 13), 1 fail (cue 11: press at 101.41 s, no
  release in its window; released at 103.08 s in cue 12). Cue 12 has two
  releases in its window (103.08 s from cue 11 and 104.21 s from its own
  press); the scorer passes it, a strict "exactly one release" reading fails
  it. Missed 0, extra 0. Attribution: cue 11 press 101.408 s -> release
  103.076 s; cue 12 press 103.645 s -> release 104.212 s. Re-scored: current
  2/3; strict exactly-one-release 1/3; attributed 3/3.
- DOUBLE-CLICK n=2: 0 pass, 2 fail. Cue 14 had 4 presses (extra; first press
  released before the second); cue 15 had 1 press (missed).
- DRAG n=3: 1 pass (cue 17), 2 fail. Cue 16 had 2 presses; cue 18 had 2 contact
  runs (split, not by a count change). Count changes inside drag runs: 0.
- SCROLL n=6: 3 pass (up 2/3, down 1/3), 3 fail. Direction match: up 1/3,
  down 1/3. Contact runs per scroll cue: [1, 0, 1, 1, 0, 0] (up [1,0,1], down
  [1,0,0]).
- SWIPE3: none. Unintended n>=3 per minute: not applicable (log max count 2;
  `--max-contacts 2` capped the contacts). Stray presses: 6 (30.49, 54.67,
  64.51, 68.29, 72.79, 94.90 s). Hyprland log: 16 workspace switches (deduped
  pairs), all outside cue windows (contact count 0), no swipe cues.
- Post-hoc: extra-finger frames 0; fragmentation runs per cue SCROLL
  [1,0,1,1,0,0], DRAG [1,1,2], HOLD STILL [1,1]; hand identity not stored.

Script B (15 cues; default 4 contacts):
- OUT n=2: 2 pass.
- ENTER n=6: 4 pass (cues 2, 3, 4, 7), 2 fail (cue 5 reached n=2 not 3; cue 6
  reached n=3 not 4). n=2 class: cues 2 and 3 scroll; swipe directions: cue 4
  right, cue 5 right, cue 6 down, cue 7 up. Bind-would-fire (current bind
  list): cues 4, 6, 7 match a 3/4-finger bind; cue 5 starts at n=2 (no bind).
- SWIPE3 n=6: direction pass 1 (cue 12, right, n=3), direction fail 4 (cues 8,
  9, 11, 13), missed 1 (cue 10 started at n=1). Runs per swipe: 1 for all 6.
  Workspace sub-criterion: NOT EVALUABLE for all 6 cues (the Hyprland log ends
  at log t 136.9 s, before the SWIPE3 cues at 142.9-167.0 s), not fail.
  Extra-finger frames (post-hoc): 8 in cue 11, 10 in cue 13.
  Original first-300 ms scoring is primary. Post-hoc direction views:
  net displacement over the n=3 run gives direction pass for cues 8, 11, 13;
  fail for 9, 12; missed for 10. libinput cumulative direction at SWIPE_BEGIN
  (2 mm) gives pass for 12, 13; fail for 8, 9, 11; missed for 10.
- HOLD STILL n=1: 1 pass (no presses, no count changes); 2 contact runs
  (168.20-171.14 s and 172.37-175.90 s). Rest jitter n=161, p50 0.047 mm,
  p95 0.157 mm, max 0.591 mm (about 0.8-0.9 px p50, 2.5-3.0 px p95; ESTIMATE).
- Unintended n>=3 per minute: not applicable (script B has ENTER cues that
  expect n>=3 contacts; the old 5 in 62.4 s = 4.81/min count was inflated by
  the script design). Stray presses: 4 (65.36, 78.33, 85.74, 151.29 s); the
  first three are in the earlier script B attempt, the last is in SWIPE3 cue
  10.
- Post-hoc: fragmentation runs per cue SWIPE3 [1,1,1,1,1,1], HOLD STILL [2];
  extra-finger frames 18 in 2 SWIPE3 cues; hand identity not stored.

### Failure diagnosis (in-sample, 2026-12-17; one person, two sessions, nothing tuned)

Stray presses: 10 (A: 30.49, 54.67, 64.51, 68.29, 72.79, 94.90 s; B: 65.36,
78.33, 85.74, 151.29 s). Labels were saved from skeleton-only images before
the traces were read: labels file `labels_stray_presses_20261217_154816.csv`
(timestamp 15:48:16.03); first trace 15:50:08.57; full per-press traces
`stray_press_traces_20261217_155008.txt` (both in the recordings folder, not in
git). Labels at press (and ±0.2 s): A 30.486 pinched; A 54.674 not formed;
A 64.513 not formed; A 68.285 pinched; A 72.785 pinched; A 94.904 pinched;
B 65.359 not formed; B 78.330 not formed; B 85.737 not formed; B 151.287 not
formed (-0.2 s out). Classes: real pinch (probably unintended) 2 (A 30.486,
A 68.285); thumb brush during a curl/clutch transition 6 (A 54.674, A 64.513,
A 72.785, A 94.904, B 78.330, B 85.737); tracking error 2 (B 65.359,
B 151.287). The saved trace file has the per-press cue type, duration, pinch
trace ±0.5 s, flags, index angle and ratio, 3D thumb-to-index distance, palm
ratio, hand speed and pointer displacement.

- 10.1 mm jump in HOLD STILL cue 6: at 54.842 s, 100 ms after the 54.742 s
  release and 168 ms after the 54.674 s press; pointer frozen at (57.82,52.27)
  then jumps to (60.86,42.62); hand speed 0.06 ROI/s. It is a consequence of
  the false pinch/hold, not hand motion (n=1).
- DOUBLE-CLICK cue 14 (4 presses): 108.516-109.315 (0.799 s), 110.383-110.415
  (0.032 s), 110.547-110.684 (0.137 s, released by middle flag 1100),
  110.717-112.317 (1.600 s). Cue 15 (1 press): 113.483-114.251 (0.768 s,
  pinch 0.035, 3D thumb-index 9.53 mm). Cue 16 (2 presses): 115.987-117.519
  (released by middle flag 1100), 117.587-118.456. Cue 18 (2 contact runs):
  131.93-135.27 (drag, hand lost 135.07-135.27) and 136.07-136.47 (re-touch,
  pinch 0.70-0.76, no press).
- SCROLL: cue 19 pass; cue 20 no run start because the run continues from cue
  19 (count 2, flags 1100, det 120/120, net up) - a scoring-definition issue;
  cue 21 run 147.58-151.42 net down (dx -3.30, dy +18.72) against cue UP -
  a real motion mismatch; cue 22 pass; cues 23/24 no hand (det 0/121 and
  0/120, count 0). The scroll2_up/down clips confirm up = dy < 0, down =
  dy > 0 (in-sample).
- Most important daily-use problem: false/extra presses, 13 in 2 sessions
  (10 stray + 3 extra in CLICK/DRAG cues). The separate pointer-stability
  problem is hand-index switching: 22 switches and jumps up to 14.6 mm in the
  new log `live_1797499967.npz` (one session, 5663 frames).

### Step 0-2 follow-up (2026-12-18, offline only)

- **Test hygiene.** Before the fix the suite gave 1 `ResourceWarning`
  (`test_no_overwrite.py:72`, an unclosed `open(out, "rb").read()`); after
  with-blocks the same suite run with `-W error::ResourceWarning` gives 0
  warnings. 126 tests pass, including the new Trial v2 scoring tests.
- **Press groups** (two old pairs, script A and B): STRAY 10, EXTRA 3,
  INTENDED 9, protocol group 15 (1 guided pinch steady-part press + 14 phased
  pinchdrag presses across the 3 flat clips and 2 pinchdrag sets). The raw
  per-press table is kept out of git at
  `~/.local/share/campad/recordings/press_features_20261218_1611.csv`.
- **Candidate rules** (blocked / total; allow-condition rules, pre-registered
  2026-12-18 16:11 +0530 with no sweeps):

  | Rule | STRAY | EXTRA | INTENDED | PROTOCOL |
  | ---- | ----- | ----- | -------- | -------- |
  | R1 3D < 15 mm | 10/10 | 2/3 | 8/9 | 15/15 |
  | R1b 3D < 20 mm | 8/10 | 2/3 | 8/9 | 12/15 |
  | R2 armed (index ON within 1 s) | 5/10 | 0/3 | 2/9 | 5/15 |
  | R4 palm >= 1.2 | 0/10 | 0/3 | 0/9 | 1/15 |
  | R1+R2 | 10/10 | 2/3 | 8/9 | 15/15 |
  | R3 dwell 100 ms | 2/10 | 0/3 | 1/9 | 0/15 |
  | R3 dwell 150 ms | 2/10 | 1/3 | 1/9 | 0/15 |

  R3 added latency: 100 ms p50 109.5 ms (min 100.1, max 151.8, n=34); 150 ms
  p50 167.5 ms (min 151.0, max 200.1, n=32; one R3-150 press at B 151.287 s
  has no click-true frame at or after +150 ms before its release). No rule met
  >= 80% of STRAY+EXTRA and <= 10% of INTENDED and the protocol group, so
  **nothing was implemented**. n is tiny; these are hypotheses, not proof. A
  26 ms stray press is still a click for the application, so duration is not a
  measure of harm.
- **Labels vs classes.** The saved labels are pose calls from skeleton images:
  "pinched" = thumb and index tips touch at the press frame, not "intended
  pinch". The Step 2 classes add the cause/context: real pinch A 30.486 and
  A 68.285 (ENTER/POINTER, no curl), thumb brush A 72.785 and A 94.904 (CLUTCH,
  index curled: angle 101/104 deg, ratio 0.80/0.86, flags 0000) plus four
  "not formed" brush cases, and tracking error B 65.359 and B 151.287. The two
  pinched-labelled brush cases are consistent with the label (tips did touch)
  and with the class (the cue was a curl/clutch transition, not a pinch
  gesture). The labels stay as saved.
- **Trial v2 scoring code.** `analyse_live.py` now computes the pre-registered
  amendments: peak-500 ms and SWIPE_BEGIN secondary directions and lowering
  count, SCROLL net-direction success for `script_version >= 2`, CLICK
  attributed press/release pairs (old rule reported as secondary), and
  per-window contact / no-detection / ROI-rejected frame counts.

### Hand identity in the new log (in-sample, `live_1797499967.npz`)

The frame is mirrored before detection, so MediaPipe handedness labels are
swapped: in the guided sessions where the right hand was used
(`guided_1797348807`, `guided_1797350959`), the chosen hand is labelled "Left"
(1107/1118 and 301/301 frames; 11 "Right" frames in the first). "Left" is the
real right hand (working hand); "Right" is the real left hand (other hand).

`live_1797499967.npz` (5663 frames, 188.9 s, no cue file) chosen-hand frames:
working hand 1887, other hand 259. Frames with 2 hands: 113 in 7 episodes
(5 short episodes <= 0.10 s; two 1.70 s episodes at 99.67-101.38 s and
102.31-104.01 s). Chosen-hand index switches: 22 (29.82-29.89 s and
99.74-104.04 s); handedness label switches: 59. At all 22 switches the contact
count did not change (no lift); pointer displacement was 0.00-14.59 mm (median
0.08 mm; 11 switches 0.00 mm). Hand-centre jumps > 0.25 ROI: 27; 17 are
consecutive-frame jumps and all 17 coincide with an index switch (pointer
displacement 0.00-14.59 mm); the other 10 follow detection gaps. In two-hand
frames the chosen hand was the working hand in 26 frames (25 with contact
down, 2 clicks) and the other hand in 87 frames (82 with contact down). The
other hand's centre is stored only when it was chosen (87 frames): mean ROI uv
(0.304, 0.640), range u 0.112-0.466, v 0.372-1.012, plus one frame at
(0.577, -0.003). The log stores only the chosen hand's landmarks, so a "stay
with the previous hand" rule cannot be replayed from it.

New log field `hand_centres`: 4 float32 per frame, ROI-normalised centres of
both detected hands `[u0, v0, u1, v1]` in detection order (NaN for a missing
hand). Old logs still load. Measured cost: `LiveLogger.add` 8.43 -> 9.10
microseconds/frame median (+0.67), `run_loop` 0.209 -> 0.218 ms/frame median
(within noise), +12.5 bytes/frame compressed (150.5 -> 163.1 bytes/frame; 16
bytes/frame uncompressed). `HAND_STICKY` (default OFF) now implements the
pre-registered selection rule; see the Trial v2 protocol.

### Steps 1-4 - ROI, logging, double-click, swipe/scroll (post-hoc, in-sample, 2026-12-18)

All results in this subsection are post-hoc and in-sample on the five
2026-12-18 runs unless noted. No picker, ROI, selection or threshold behaviour
was changed; `PINCH_ON` stays 0.24.

**Step 1 - ROI rejection vs hand identity (post-hoc).**

- Rejected frames (`n_hands > 0, hand_i = -1`): 1257 690, 1453 122, 1732 652,
  1919 13, 2107 70. Rejected frames keep `hand_centres` and a blank
  `hand_label`, but no `lm` landmarks. Most are at the bottom edge; median
  outside distance is 0.068-0.092 ROI units. Only the centre can be replayed;
  the landmarks cannot.
- `StickyHandPicker.pick()` skips `in_roi` for a tracked hand within the sticky
  radius. The A2 default-vs-sticky comparison therefore changes both ROI
  handling and hand identity at once.
- DISTRACTOR cues 27-28: in 1732 default the chosen hand switches from working
  Left (real right) to open other Right (real left) in cues 27-28. In 1919
  sticky stays on working Left at about (0.76, 0.65) for 11.94 s; the other
  hand enters only during the two 3 s distractor phases. The n=4 run is the
  working hand, not the distractor. The sticky pilot's lower disturbance is
  confounded by wrong pose and ROI handling; "locked onto the open distractor"
  is not supported.
- Working-hand centre outside ROI during POINTER, CLICK, DRAG, HOLD STILL:
  35.8%, 52.2%, 31.8%, 40.0%. Within 0.05 of an edge: 22.2%, 9.0%, 18.8%,
  19.3%. Within 0.10: 54.8%, 14.2%, 40.3%, 33.2%. In 1257 HOLD STILL cues 5
  and 6, 321/321 frames are rejected and outside the bottom edge with 0
  contact frames, so both cues are not evaluable. User notes remain blank.

**Step 2 - raw-hand logging (post-hoc).** Per-frame `raw_lm` (21x2 float16
image coordinates, best raw hand by handedness score without ROI) and
`raw_accepted` are now logged; `best_raw_hand()` finds that hand. Old logs load
unchanged. Synthetic 5000-frame benchmark: 0.199 -> 0.220 ms/frame and 148.5 ->
199.3 bytes/frame; added logging cost 9.45 us/frame. No selection or ROI logic
changed. `test_smoke.py` covers real `main()` with a rejected hand.

**Step 3 - double-click (post-hoc; labels saved first).** 0/6 pass in the three
A2 runs. Criteria file `labels_double_click_prereg.md` mtime 17:24:15.813;
labels file `labels_double_click_20261218_172555.csv` mtime 17:25:55.056;
first trace `double_click_trace_20261218_172639.csv` mtime 17:26:39.746
(44.69 s after labels). No cue had 2 presses, so there is no click-to-click
interval.

- 1257 cue 14: press local frame 20 / k2820 / t0.669 s; release frame 61 /
  t2.037 s; pinch stayed >OFF for frames 61-90 (30 frames); no second pinch
  (rhythm). Frame 18 blocked the first pinch start by `idx_ratio 0.833 <= 0.85`.
- 1257 cue 15: press frame 12 / t0.424 s; release frame 52 / t1.756 s; pinch
  stayed >OFF 25 frames, then ratio stayed 0.24-0.35 and never went <ON;
  count -> 0 at frame 77 (rhythm/pose).
- 1732 cue 14: press frame 42 / t1.430 s; accepted 0-65, rejected 66-68,
  accepted 69-70, rejected 71-89; `LOST_FRAMES` ended the click at frame 78
  (ROI loss).
- 1732 cue 15: press frame 69 / t2.314 s, held to window end; rejected 85-90
  (late rhythm and loss hold).
- 1919 cue 14: press frame 13 / t0.467 s; no hand (`n_hands=0`) frames 37-89;
  click ended at frame 44 via `LOST_FRAMES` (detection loss).
- 1919 cue 15: no hand in all 91 frames; no press (detection loss).

Cause: 3 rhythm/pose, 3 detection/ROI loss; no engine limit blocked a valid
second pinch.

**Step 4 - swipe/scroll protocol and workspace logging (post-hoc, except 4c).**

- Exact SWIPE3 cue text: `SWIPE3 LEFT: 3 fingers up, swipe left` and
  `SWIPE3 RIGHT: 3 fingers up, swipe right`. Exact SCROLL cue text:
  `SCROLL: 2 fingers UP` and `SCROLL: 2 fingers DOWN`. No cue asked for a FIST
  before lowering. Since fist means lift in the hand language, this is a
  protocol flaw of mine. In 2107 the swipe-start direction matched the cue for
  at least one run in 5/6 cues (4/6 on the first run), while the net run
  direction matched 0/6; cue 13 had 25 lowering frames with count >= 3.
- Workspace switches (post-hoc view; locked criteria unchanged; run end = last
  frame with count >= 3):

| Run | Switch log s | Event | Preceding run start | Since start | Run end | Since end | Net dir |
| --- | ---: | --- | ---: | ---: | ---: | ---: | --- |
| 2107 | 60.744 | workspacev2>>6,6 | 58.876 | 1.868 s | 60.477 | 0.267 s | left |
| 2107 | 64.589 | workspacev2>>4,4 | 61.544 | 3.045 s | 64.312 | 0.277 s | down |
| 1453 | 52.906 | workspacev2>>3,3 | 51.169 | 1.738 s | 52.636 | 0.270 s | right |
| 1453 | 57.409 | workspacev2>>2,2 | 55.040 | 2.370 s | 57.140 | 0.270 s | right |
| 1453 | 62.955 | workspacev2>>3,3 | 61.208 | 1.748 s | 62.576 | 0.380 s | left |
| 1453 | 64.925 | workspacev2>>4,4 | 63.411 | 1.515 s | 64.648 | 0.277 s | left |

  The 2107 cue 13 switch came 8.7 ms after run 14 touch-down (64.580 s), but
  run 14 ended at 66.379 s. It was produced by run 13's end (64.312 s, 0.277 s
  before) with net direction down.
- 4c code: `hypr_events.py` writes `# start_workspace <id>` at start using a
  read-only `hyprctl activeworkspace -j` query, tracks the previous workspace
  id, and `analyse_live.py` reports workspace events as `from -> to` using
  that header. Tests use a fake socket and fake `hyprctl`; the fake records
  only `activeworkspace -j`. No dispatch or set command exists.
- Trial v3 draft (NOT FINAL, not in `trial_criteria.md`): saved at
  `~/.local/share/campad/recordings/trial_v3_amendment_DRAFT_NOT_FINAL.md`.
  Proposed: every SWIPE and SCROLL cue ends `close your hand into a FIST, then
  lower it`; clean SWEEP cue `SWEEP: index finger only, whole box, slowly,
  fist between sweeps`; workspace sub-criterion measured in
  `[run_end, run_end + 2.0 s]` with run end = last frame count >= n_first. It
  becomes final only when the user says so.

### Step 5 - sweep gain retraction (post-hoc, in-sample, 2026-12-18)

**Retraction.** The earlier "4-30x" sweep-gain claim is retracted. It mixed
SWEEP cues that had 2 or 4 contacts (2/4-finger contacts do not move the
pointer), and the contact moved only 6-35 mm. It is not a valid gain
measurement and must not be quoted.

New measurement from the five 2026-12-18 runs (post-hoc, in-sample):

- Take maximal stretches where `count == 1` for at least 1.0 s, with at least 2
  valid contact frames and at least 2 cursor samples in the window. Keep only
  stretches where the cursor moved: net cursor >= 5 px and net contact >= 1.0
  mm. There were 39 stretches of at least 1 s; 35 passed the filter (1257: 10,
  1732: 13, 1919: 12; 1453 and 2107 had no n=1 stretch >= 1 s). The 4 excluded
  stretches were stationary or tiny motion.
- Contact distance is the 1-contact centroid in mm (`pad_res = 20 px/mm`);
  cursor distance is from the 20 Hz cursor CSV in screen px. Contact speed is
  net contact displacement / stretch duration. Gain is cursor displacement /
  contact displacement. `net` is first-to-last displacement; `path` is the
  summed frame/sample path length. Per-stretch spread is large: net gain IQR
  8.52-11.62 px/mm (min 1.46, max 16.92); path gain IQR 7.65-9.25 px/mm (min
  2.49, max 10.28). n is shown per speed cell.

| Contact speed, net (mm/s) | n | Median net gain (px/mm) | Median path gain (px/mm) |
| --- | ---: | ---: | ---: |
| 0-2 | 11 | 11.42 | 7.99 |
| 2-5 | 14 | 10.71 | 8.29 |
| 5-10 | 5 | 10.50 | 8.72 |
| 10-15 | 3 | 10.38 | 9.94 |
| 15-20 | 2 | 9.75 | 9.31 |
| >= 20 | 0 | - | - |

All speeds are slow (max net speed 15.4 mm/s; max path speed 26.9 mm/s). Net
gain does not rise with speed. Path gain rises from about 8.0 to 9.9 px/mm in
the small faster cells (n=3 and n=2), then dips at 15-20 mm/s. This is weak
evidence at best for libinput acceleration; there is no 4-30x effect.

Overall median gain: net 10.57 px/mm (IQR 8.52-11.62); path 8.68 px/mm (IQR
7.65-9.25).

Implied full-box sweep (usable pad 80 x 60 mm after the 10% margins; screen
1920 x 1200):

| Measure | Horizontal 80 mm | % of 1920 | Vertical 60 mm | % of 1200 |
| --- | ---: | ---: | ---: | ---: |
| Median net gain 10.57 px/mm | 846 px | 44.0% | 634 px | 52.9% |
| Median path gain 8.68 px/mm | 695 px | 36.2% | 521 px | 43.4% |
| Net gain IQR 8.52-11.62 px/mm | 682-930 px | 35.5-48.4% | 511-697 px | 42.6-58.1% |
| Path gain IQR 7.65-9.25 px/mm | 612-740 px | 31.9-38.5% | 459-555 px | 38.3-46.3% |

A full 80 x 60 mm sweep covers about 36-44% of screen width and 43-53% of
screen height (median), not the whole 1920 x 1200 screen. Reaching across the
width needs about 2.3-2.8 full sweeps, and across the height about 1.9-2.3 full
sweeps. These are in-sample, slow-motion estimates; fast swipes where libinput
acceleration may differ were not measured.

### Step 6 - defect priorities (post-hoc, in-sample, 2026-12-18)

Ranked by combined daily harm, frequency and evidence strength in the five
2026-12-18 runs (in-sample, post-hoc) plus the earlier labelled traces where
noted. Scores: H/M/L. n is tiny; the "What data would settle it" column says
what would change the rank.

| Rank | Defect | Frequency | Harm | Evidence | What data would settle it |
| ---: | --- | --- | --- | --- | --- |
| 1 | ROI rejection | H: 1,547 rejected frames / 5 runs (690/122/652/13/70); 32-52% of working centres outside ROI | H: empty HOLD STILL cues, lost clicks/drags | H: centre stats + double-click traces + 1257 empty cues | Next run with `raw_lm`/`raw_accepted`; replay ROI margin and centre-guided placement; correlate per-frame rejection with missed contact |
| 2 | Pointer reach / gain | H: affects all n=1 motion; 35 clean stretches | H: full 80x60 mm sweep covers 36-44% W, 43-53% H | H slow / M fast: 35 slow stretches; max 15.4 mm/s net | Controlled straight sweeps at 5-100+ mm/s across the full pad and each axis; measure px/mm and the libinput acceleration profile, then full-screen reach |
| 3 | Stray presses | M: 5 in five runs (0/1/2/2/0); 13 (10 stray + 3 extra) in 2 older sessions | H: unintended clicks at the cursor, any duration | H: labelled press traces; no candidate rule passed | More labelled intended vs stray presses (real pinch, brush, curl); test R1/R2/R5 on out-of-sample logs; false-positive vs latency curve |
| 4 | Double-click | M: 0/6 pass in 3 A2 runs; single press in all 6 | H: common action fails | M-H: full per-frame traces; 3 rhythm/pose, 3 loss; n=6 | More double-click cues with hand kept in ROI and `raw_lm`; compare click-to-click interval with debounce; fixed rhythm/lowering protocol |
| 5 | Swipe | H: 0/12 SWIPE3 cues pass (1453 and 2107); 14 unmatched n>=3 runs | H: workspace gesture fails or fires from the wrong run | M: failure is clear, cause is protocol + run-end scoring | Trial v3 FIST cue text and run-end window; record start workspace; compare pass rate and direction at start vs net |
| 6 | Scroll direction | M: 8/18 A2 SCROLL cues pass (1257 2/6, 1732 2/6, 1919 4/6) | M: scrolls wrong way or not at all | M: 18 cues, mixed rhythm/pose/loss; net rule post-hoc | More clean 2-finger SCROLL cues with FIST lowering; log scroll event start and per-frame contact; test v3 rules |
| 7 | Hand identity | L-M: 2-hand frames 5-178 per run; index switches 0-10 per run | M: pointer jump or wrong hand if the chosen hand changes | L-M: clear default switch in 1732; 1919 sticky pilot confounded | Two-hand/distractor task with labelled intended hand, ROI held constant, and `raw_lm` + `hand_centres`; compare default vs sticky |

### Hand position findings and ROI replay amendment (2026-12-19, offline, post-hoc)

All numbers are offline, post-hoc and in-sample. Inputs: the five Trial v2
logs (1257, 1453, 1732, 1919, 2107) and the two older pairs (old A:
`live_1797496288.npz` + `cues_1797496302.json`; old B: `live_1797496572.npz` +
`cues_1797496672.json`). Pointing-type cues are POINTER, CLICK, DRAG, HOLD
STILL, CLUTCH and SCROLL, with the `trial_criteria.md` window
`[start, min(end+2 s, next start)]`. The centre is the ROI-normalised mean of
the 21 landmarks (logged `hand_centres` for new logs; mean `lm` for old logs).
Accepted = chosen hand accepted (`hand_i >= 0`); rejected = `n_hands > 0` and
`hand_i == -1`; lost = `n_hands == 0` (no centre; invisible to the analysis);
unknown = old log `det == False` (old logs do not store `n_hands` or
`hand_centres`, so lost and rejected cannot be separated). One rejected
two-hand frame in 1732 was assigned to the working hand by nearest centre.

Pooled over all 7 runs: 14,096 frames = 9,940 accepted, 1,073 rejected, 1
rejected two-hand frame, 2,188 lost (`n_hands = 0`, all in the five Trial v2
logs) and 894 old-log unknown. Accepted centres: u median 0.653, v median
0.803, v p5/p95 0.405/1.027, 11.2% outside the ROI. Rejected centres: u median
0.696, v median 1.089, v p5/p95 0.553/1.194, v max 1.271, 100% outside the ROI
and 89.6% below v=1. Overshoot below the ROI in rejected frames: p50 0.091 and
p95 0.196 ROI (about 31 px and 66 px; the ROI is 336 px high).

| Run | Frames | Accepted | Rejected | Lost (`n_hands=0`) | Unknown (old) | Accepted v med | Rejected v med |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v2 1257 | 3343 | 2035 | 584 | 724 | 0 | 0.596 | 1.089 |
| v2 1453 | 241 | 241 | 0 | 0 | 0 | 0.782 | - |
| v2 1732 | 3343 | 2311 | 487 (+1 two-hand) | 544 | 0 | 0.903 | 1.091 |
| v2 1919 | 3342 | 2420 | 2 | 920 | 0 | 0.949 | 1.075 |
| v2 2107 | 241 | 241 | 0 | 0 | 0 | 0.883 | - |
| old A | 3345 | 2523 | - | - | 822 | 0.788 | - |
| old B | 241 | 169 | - | - | 72 | 0.717 | - |

Five Trial v2 logs only, by pointing cue type (centre available for accepted
and rejected frames):

| Cue | Frames | Accepted | Rejected | Lost | Centre outside ROI | v median |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| POINTER | 722 | 511 | 98 | 113 | 35.8% | 0.961 |
| CLICK | 815 | 632 | 149 | 34 | 52.2% | 1.005 |
| DRAG | 2170 | 1022 | 263 | 885 | 31.8% | 0.893 |
| HOLD STILL | 1924 | 1296 | 353 | 275 | 40.0% | 0.969 |
| CLUTCH | 2710 | 2546 | 78 | 86 | 9.3% | 0.703 |
| SCROLL | 2169 | 1241 | 133 | 795 | 15.6% | 0.745 |

Run 1919 used sticky hand selection, so accepted frames can be outside the ROI
(35.0% of its accepted pointing centres are outside; it has only 2 rejected
frames). Lost frames (`n_hands = 0`) cannot be located at all; the old pairs
have 894 `det == False` frames with no stored rejection/loss split and no
`n_hands` count.

Drift over a run (median v of available working-hand centres): 1257 first
pointing cue 1.089 -> last 0.701 (first3 1.090 -> last3 0.664; slope
-0.026/cue); 1732 0.949 -> 0.940 (first3 0.951 -> last3 0.972; slope -0.0009);
1919 0.987 -> 0.912 (first3 1.001 -> last3 0.938; slope -0.0048). Runs 1453
and 2107 have only one pointing-type cue each (HOLD STILL, v 0.782 and 0.883),
so no start-vs-end comparison. The hand does not sit consistently lower later:
1257 starts lowest and rises, 1732 is flat, and 1919 moves slightly higher.

The hand-position numbers in this section are in-sample and post-hoc. The
placement test above is the planned out-of-sample check of the low-hand
hypothesis.

No existing log has `raw_lm` or `raw_accepted` (all 7 checked). Geometry from
the ROI and logged accepted `lm`: ROI (0.15, 0.15, 0.85, 0.85) on 640x480 is
x 96..544, y 72..408; the box bottom is y=408, 72 px above the frame bottom
(y=480). A centre at v=1 is y=408; median rejected overshoot 0.091 gives
y=439 and p95 0.196 gives y=474. In accepted frames the wrist is a median
96 px below the centre and the fingertips 102 px above (bbox height median
210 px); 3,521 of 11,779 accepted frames have a landmark beyond y=480, and
1,683 of 2,856 accepted frames with centre v>=0.95 do. So at the box bottom the
wrist/lower palm is already out of the image (median wrist around y=504) while
the fingers are still in view; lower down more of the hand is cut off
(landmarks can extrapolate below the image, max y 600 px). The rejected hand's
exact landmarks cannot be checked without `raw_lm`; `n_hands=0` frames are
fully invisible.

**Amended ROI pre-registration (2026-12-19 14:25 +0530).** Final before any
session with `raw_lm` exists. It adds V3 (ROI shifted down 0.10 frame:
(0.15, 0.25, 0.85, 0.95)) and V4 (shifted down 0.15: (0.15, 0.30, 0.85,
1.00)), using the V0 acceptance rule and the same ROI size (so the pad mapping
shifts down and gain stays identical), with the same measures, validity check
and support rule. The 0.10 and 0.15 shifts were chosen post-hoc from the five
Trial v2 logs (overshoot median 1.089/1.091 and p95 1.194 ROI). No other
variants and no sweeps. `raw_lm` stores full-frame image coordinates (not
cropped to the ROI), so shifted ROI replay is possible; no log has `raw_lm`
yet, so V3/V4 are not yet validated on real data. `replay_roi.py` implements
V3/V4 and its tests pass. `campad.py` ROI constants are unchanged.

## Run at login (systemd --user)

Three unit examples are provided: `systemd/campad.service.example` (safe mode,
`--max-contacts 2`), `systemd/campad-full.service.example` (full mode, up to
4 contacts) and `systemd/campad-pointer.service.example` (pointer and scroll
mode, `--max-contacts 2 --no-click`). Copy one or more, replace
`/path/to/Campad` with your checkout path, then:

```bash
cp systemd/campad.service.example ~/.config/systemd/user/campad.service
cp systemd/campad-full.service.example ~/.config/systemd/user/campad-full.service
# edit the paths in the copied files
systemctl --user daemon-reload
systemctl --user start campad      # safe mode; or: systemctl --user stop campad
```

The camera is exclusive while campad runs, so it is usually better to start it on
demand than to `enable` it permanently. campad handles SIGTERM, so `stop` releases
the camera and lifts all contacts cleanly.

**Marks and free-use sessions.** `scripts/campad-mark.sh` appends one
wall-clock timestamp `<epoch.3f>` to the running session's marks file
(`~/.local/share/campad/recordings/marks_<epoch>.txt`) and shows
`notify-send "mark"` when available. It reads or sends nothing else. While
campad runs, the session exists only as `live_<epoch>_partial.npz` (campad
writes it every 10 s). The script uses the newest such partial file if its
mtime is at most 30 s old and writes `marks_<epoch>.txt` with that epoch;
with no running session it writes `marks_fallback.txt`. So
`marks_<epoch>.txt` belongs to `live_<epoch>.npz` (same epoch number): the
complete file appears only at a clean exit, and the partial file during the
run has the same epoch. A clean exit leaves both `live_<epoch>.npz` and the
last `live_<epoch>_partial.npz` in the folder; if the complete
`live_<epoch>.npz` exists the script treats the session as ended and uses
`marks_fallback.txt`. A mark pressed in the first ~10 s of a session,
before the first partial write, goes to `marks_fallback.txt`. Check that the
epoch in the marks file name equals the epoch of the running
`live_*_partial.npz`. `run_trial.py --script FREE
--minutes 10` starts `hypr_events.py`, `cursor_log.py` and `campad.py
--max-contacts 2 --log --log-events --ready-file` with no cues, waits for the
ready file, notifies `campad on, free use, N minutes` and
`campad off, free use ended`, stops campad first, then the loggers, verifies
complete files and prints their paths and sizes. `raw_lm` / `raw_accepted` are
stored in that session's `live_<epoch>.npz`. Follow-up analysis (offline):

```bash
.venv/bin/python replay_roi.py ~/.local/share/campad/recordings/live_<epoch>.npz
.venv/bin/python analyse_live.py ~/.local/share/campad/recordings/live_<epoch>.npz \\
  --marks ~/.local/share/campad/recordings/marks_<epoch>.txt \\
  --hypr-events ~/.local/share/campad/recordings/hypr_<epoch>.log \\
  --cursor ~/.local/share/campad/recordings/cursor_<epoch>.csv
```

`--marks` lists a compact 3 s timeline before each mark (touch-downs, count
changes, lifts, presses/releases, rejected frames, hand-index switches,
outlier cursor steps) and ranks event types that precede marks; it says how
small n is. It also prints how many marks fall inside the log's time span and
how many outside, and warns loudly (in the report and on stderr) when no mark
falls inside: that usually means the wrong marks file (check the epoch). The ROI replay study (measurements, V0-V4 variants, validity and
support rule) is pre-registered in `trial_criteria.md` (2026-12-18 18:03
+0530; amended 2026-12-19 14:25 +0530 with post-hoc V3/V4 shifts) before any
`raw_lm` session exists; `replay_roi.py` reuses the real
`campad.pick_hand()` code. `raw_lm` holds only the best raw hand per frame, so
two-hand frames are excluded and reported. Nothing is adopted automatically.
Free-use analysis pre-registered 2026-12-22 17:31 IST (before the session) in
`trial_criteria.md`: detection/rejected/lost %, gap classification (exit vs
vanish, with the caveat that last-seen is unreliable after long gaps),
rejection-caused lifts, ROI replay V0-V4 with the validity check first, stray
presses per minute (presses in the 3 s before a mark), contact runs shorter
than 250 ms, marks ranked, hand height, fps and gaps. The questions (most
common event before a mark; whether rejection or lost frames precede marks
more than their share of time; whether any ROI variant removes the lifts
without a pointer jump > 5 mm) are stated there with the exact commands to
run afterwards.

## Toggle keybind

The camera is exclusive while campad runs, so start it on demand. The helper script
starts or stops the user service and shows a notification. By default it starts
the safe unit (`campad`, `--max-contacts 2`); `campad-toggle.sh --full` starts
the full unit (`campad-full`, up to 4 contacts); `campad-toggle.sh --pointer`
starts the pointer and scroll unit (`campad-pointer`, `--max-contacts 2
--no-click`):

```bash
install -m 755 scripts/campad-toggle.sh ~/.config/hypr/scripts/campad-toggle.sh
install -m 755 scripts/campad-mark.sh ~/.config/hypr/scripts/campad-mark.sh
```

Then bind it (hyprlang, Hyprland 0.54 and older):

```ini
bindd = SUPER SHIFT, P, Toggle webcam touchpad, exec, $scriptsDir/campad-toggle.sh
```

`SUPER+P` is normally already bound to pseudo-tiling, hence the extra modifier.

A free mark bind (checked with `hyprctl binds`; not applied automatically):

```ini
bindd = SUPER SHIFT, X, Mark campad moment, exec, $scriptsDir/campad-mark.sh
```

### Disable tap-to-click for the virtual pad only

Clicks come from the thumb+index pinch, and a misdetected pose must not become a
libinput tap-click. Taps are enabled globally by the compositor, so turn them off
for this device only:

```ini
device[campad-virtual-touchpad]:tap-to-click = false
```

On Hyprland 0.53.x the bracketed device form is the one that exists; the
`device:name:option` spelling is rejected as `no such option`.

## Calibration tooling

`calibrate.py` records hand poses and dynamic gestures and replays them through the
same `GestureEngine` (and, with `--emit`, through a real `VirtualTouchpad`), so
tuning decisions can be checked against measurements instead of feel:

```bash
.venv/bin/python campad.py --dry-run --guided         # static pose check (8 poses)
.venv/bin/python campad.py --dry-run --guided --only fist,index   # only those poses
.venv/bin/python calibrate.py --seconds 3 --preview   # record the static poses
.venv/bin/python calibrate.py --replay                # per-pose accuracy table
.venv/bin/python calibrate.py --phased --preview      # phased dynamic clips (press r to redo a rep)
.venv/bin/python calibrate.py --phased --only scroll2_down   # only the listed gestures (comma list)
.venv/bin/python calibrate.py --placement --dry-run  # placement test, 8 cells (never creates a touchpad)
.venv/bin/python calibrate.py --placement2 --dry-run # placement v2, 3 cells (never creates a touchpad)
.venv/bin/python calibrate.py --placement2 --dry-run --save-video   # also save local 640x480 MJPG video (mode 600)
.venv/bin/python redetect.py ~/.local/share/campad/recordings/placement2_<epoch>   # offline 0.6/0.4/0.3 replay
.venv/bin/python calibrate.py --dynamic --preview     # old flat gesture clips (3 reps each)
.venv/bin/python calibrate.py --emit ~/.local/share/campad/recordings/campad_dyn_*.npz   # replay into uinput
.venv/bin/python eval_offline.py --split                   # metrics, fit vs holdout
.venv/bin/python eval_offline.py --baseline                # same table, old ratio rule
.venv/bin/python trial_cues.py --script A --fake-clock --out /tmp/cues.json   # offline test
.venv/bin/python -m unittest test_placement test_calib_placement test_redetect test_label_tiles test_foreshorten test_no_overwrite test_candidates test_live_log test_analyse_live test_smoke test_hypr_events test_trial_cues test_trial_score test_run_trial test_campad_mark test_check_diff_sane
```

Guided pose keys: `fist`, `index`, `two`, `three`, `four`, `pinch`, `tilt`, `lens`.
Each phased rep is REST (1 s) -> RAISE (1 s) -> MOVE (1.2 s) -> HOLD (0.5 s) -> LOWER
(1 s), with the phase saved next to every timestamp; `eval_offline.py` scores only
the MOVE and HOLD phases. Every rep is recorded (nothing is auto-rejected); press
`r` during or right after a rep to record it again. The recorder never creates a
virtual touchpad. A recording never overwrites an existing clip: the phased
recorder writes the whole set into a new `set_<YYYYmmdd_HHMMSS>` folder under the
recordings folder when a target clip already exists (the other recorders add a
`_2`, `_3` … suffix). `--phased --only <gesture,...>` records only the listed
gestures of the phased set.

`eval_offline.py` press accounting per clip: `prs` = presses, `fals` = old false
presses (presses in a non-pinch clip), `tap` = tap-like contacts, `rel` = releases,
`str` = stray presses (any press in a non-pinch clip; in a pinch clip any press
after the first release), `brk` = re-press within 1 s (double click or broken
drag: release then re-press within 1 s while the hand stays tracked), `end` =
press still down on the last frame.
The phased screen shows one hint line per gesture (for pinchdrag: "PINCH + DRAG
RIGHT, then OPEN THE PINCH FULLY in HOLD, then lower"; for scroll2_down: "FINGERS
STRAIGHT, PALM TO CAMERA, MOVE YOUR WHOLE FOREARM DOWN") and a flashing
"OPEN PINCH NOW" during HOLD for pinchdrag.

Captures are written to `~/.local/share/campad/recordings/` as `.npz` (landmarks
plus per-frame timestamps) and are never committed; set `CAMPAD_DATA_DIR` to use
another base folder. The folder is created with mode 700. Camera snapshots (PNG/JPEG
stills from the webcam) go to a `snapshots/` subfolder inside the recording folder,
never into the repo, and are deleted after analysis; only the numeric `.npz` files
are kept. `--emit` replays at the recorded timing, because libinput's tap and swipe
logic is time based.

**Placement test (built 2026-12-19, run 2026-12-19; snapshots deleted after
review).** One complete run saved 1921 frames (`placement_1797693679/frames.npz`).
Detection was 223/240 (92.9%) in cell 1 (top), with all 17 misses in the first
0.56 s before the hand entered the frame, and 100% in the other seven cells.
Recorded hand-centre medians did not match the labels for cells 1 and 2:
cell 1 v image 0.453 (middle third), cell 2 v 0.277 (top third). No detected
hand centre reached image v >= 0.90 (max 0.874), so the run did not reach the
range where the earlier ROI rejections occurred (median 0.91, p95 0.99); the
low-hand hypothesis is untested, not refuted. `calibrate.py --placement
--dry-run` checks the low-hand hypothesis from the hand-position findings below.
It refuses to run without `--dry-run` and never creates a uinput device. Each of
8 cells has 3 s get ready and 8 s recorded, with big on-screen text and a green
guide rectangle: 1 top third, still; 2 middle third, still; 3 bottom third,
still; 4 middle, far (arm extended or lean back), still; 5 index up, slow sweep
up and down through the box; 6 index up, slow sweep left and right; 7 two
fingers, slow scroll up and down; 8 fist, still (control). Per cell it reports
detection %, frames with any landmark outside the image (x or y out of 0..1),
wrist visible %, MediaPipe hand score (median, p5), index-tip jitter at rest in
px (p50/p95, cells 1-4), bounding-box height as % of the frame, hand-centre v
and u range, and n. Results are descriptive only: one person, one session, no
hypothesis tests. Frames with no detection save up to 12 camera snapshots per
cell (320x240 PNG) and a contact sheet per cell under
`~/.local/share/campad/recordings/placement_<epoch>/snapshots/`; the numeric
`frames.npz` lives in the same folder (on abort it is `frames_partial.npz`, the
same save rules as the guided mode). Snapshots are real camera images outside
the repo; delete them after the sheets are reviewed with the user. The exact
command is:

```bash
.venv/bin/python calibrate.py --placement --dry-run
```

**Placement v2 (pre-registered 2026-12-20 13:35 IST; LOW HOLD v2 pre-registered
19:09 IST; click-pose cells 4-8 pre-registered 13:36 IST; cells 9-10
pre-registered 14:16 IST; built offline, not run yet for cells 9-10).**
`calibrate.py --placement2 --dry-run` has 10 cells with a countdown, big text
and a green guide rectangle. The first three (unchanged) are: 1 LOW HOLD
v2 (3 s get ready, 8 s recording; wrist at or beyond the bottom edge, image
v >= 0.95, while the fingertips stay in view, v <= 0.85; guide rectangle
v 0.95-1.00; the preview shows live wrist v and fingertip v, green when both
conditions hold, and says so when there is no detection). LOW HOLD v2 is valid
only if median wrist v >= 0.95 and median fingertip v <= 0.85 over scored
frames with finite values; PASS = valid and `n_hands > 0` in at least 95% of
scored frames; FAIL = valid and below 95%; otherwise "not tested". 2 RAISE FROM
BELOW (5 reps: 2 s hand below frame, 4 s raise and hold, 2 s lower; PASS = at
least 4 of 5 reps reach image v <= 0.85 and have no `n_hands = 0` gap > 0.2 s
from first reach to the end of the scored phase); 3 NATURAL FLICKS (12 reps:
3 left, 3 right, 3 up, 3 down; 2 s get ready, 2 s flick; PASS = `n_hands > 0` in
at least 95% of scored frames and no lost gap > 0.2 s). Rejected frames
(`n_hands > 0`, `hand_i == -1`) are reported separately as a percentage of
scored frames. It refuses without `--dry-run` and never creates a touchpad.
`--save-video` writes `placement2.avi` (640x480 MJPG, file mode 600) and
`frames.npz` (one metadata row per video frame, including `wrist_v`, `tip_v`
and `note`) under `~/.local/share/campad/recordings/placement2_<epoch>/` outside
the repo, prints its path and size, and shows face/room: keep it local only, and
ask the user before deleting it after analysis. `--note TEXT` records the
lighting condition in the npz and prints it in the report. Without
`--save-video` only `frames.npz` is saved. On abort the numeric file is
`frames_partial.npz`.

`redetect.py` is offline and refuses to run without the saved `placement2.avi`
and its `frames.npz`. It replays the video through HandLandmarker at
`min_hand_detection_confidence` 0.6 (current), 0.4 and 0.3 with every other
option fixed, and reports per cell the scored frames with a hand per threshold
and the frames recovered versus 0.6. It writes labelled contact sheets (up to 12
recovered frames per cell per lower threshold) under the run folder's `redetect/`
folder (mode 700, sheets mode 600) plus `report.txt`. Pre-registered rule: a
lower threshold counts as helping only if it recovers frames AND the user
confirms by eye on the contact sheet that a hand is really there; false
positives are reported after that review and nothing is adopted automatically.

`redetect.py --variants` replays the pre-registered V0-V3 tracking/presence
variants (0.6/0.5/0.5, 0.6/0.3/0.3, 0.4/0.3/0.3, 0.3/0.3/0.3) and writes
`redetect/variants_report.txt` plus up to 12 recovered frames per variant and
cell under `redetect/variants/`. It reports scored detection, RAISE reps passing
and gaps, FLICKS pooled detection and gap, recovered/lost versus V0, and
index-tip jitter in LOW HOLD. A variant helps only if it strictly increases
RAISE reps passing or FLICKS pooled detection and the eye check finds no false
positives; no campad.py constants change. One run per lighting condition cannot
separate small differences (in the first run, lost flick frames were concentrated
in 3 of 12 flicks). The `labels/` folder holds raw index-only tiles, a separate
`key.csv` and eye labels for the offline ground-truth check.

**Placement v2 first run (2026-12-20 recording, offline analysis 2026-12-21).**
Recorded `frames.npz` scored frames as with-a-hand / lost / rejected
(`n_hands > 0`, `hand_i == -1`): LOW HOLD 239 / 0 / 0; RAISE FROM BELOW 453 /
147 / 4; NATURAL FLICKS 625 / 96 / 6. All 96 lost flick frames are in reps 1, 7
and 11 (49, 30, 17 lost). The earlier per-rep figures 11/60, 30/60 and 45/62 are
frames with a hand, not lost frames (they sum to 86); the lost frames sum to
96. The offline redetect replay at 0.6 differs (80 lost, all in reps 1, 7, 11;
lost 41, 29, 10) because it uses fixed 30 fps timestamps and decoded MJPG frames,
while the live log uses the camera clock. The 35 eye-C (no hand) negative
controls get 0 detections at V0-V3. Blind eye check of all unshown recovered
frames for V1, V2 and V3 (39 tiles, all recovered frames checked, 0 unchecked)
finds a hand on every tile (no false positive). Preprocessing variants
(pre-registered 2026-12-21 19:11 IST) cost p50/p95 per 640x480 frame: gamma 0.6
(P1) 0.20/0.33 ms, CLAHE (P2) 1.60/2.00 ms, CLAHE+V2 (P2+V2) 1.67/2.08 ms. P2 and
P2+V2 raise RAISE reps from 2/5 to 3/5, but each detects 1 of the 35 no-hand
control frames (frame 368) and their FLICKS gains (+0.6 and +1.8 percentage
points) are below the pre-registered +3 points; P1 has no false positives but
no helping gain. No preprocessing variant meets the helping rule. No code or
`campad.py` constants changed. The 38 A-labelled frames (29 lost, 9 recovered at
0.3) are mostly a blurred hand; medians lost vs recovered:
hand speed 77 vs 112 px/s, time since last detection 0.58 vs 0.04 s, time until
next detection 0.16 vs 0.03 s, box Laplacian variance 31.8 vs 37.0, box luma
contrast 192 vs 170. n is small, nothing is tuned, and co-occurrence is not
cause. `v4l2-ctl` is not installed; sysfs names the colour nodes `/dev/video0`
and `/dev/video1` (HP 5MP Camera) and the IR nodes `/dev/video2` and
`/dev/video3`. Per-cell timestamps give 27.47 fps (LOW HOLD, one 962 ms gap at
the first GET_READY frame), 29.88 fps (RAISE) and 29.85 fps (FLICKS); intervals
over 50 ms: LOW HOLD 2/302, RAISE 1/1200, FLICKS 1/1440.

**Placement v2 second offline check (pre-registered 2026-12-21 19:55 and 20:04
IST; offline only).** Pre-registrations are in `trial_criteria.md`. The blinded
redo batch (`fp_check2/`, 143 shuffled raw tiles: 59 recovered frames for
V2/P2/P2+V2, 35 eye-C negatives, 35 V0-detected positives) had labels saved at
19:58:52 (sha256 `e1116f8c...`); the join refused before 60 s and ran at age
98 s. Positive false-negative rate 0/35 = 0.000. Negative false-positive rate
11/35 = 0.314 (11 eye-C tiles were labelled hand-like; on review they show only
a faint lower-right blur, not a clear hand). Recovered tiles labelled not a
hand: V2 1 of 41 (frame 2318); P2 4 of 45 (frames 2318, 2317, 367, 368);
P2+V2 4 of 59 (the same four). All three checks fail the rule that every
recovered tile is a hand. Frame 368 shows no hand at any edge, so the
eye-C label was right; P2 detects it at handedness score 0.9954, with
the landmark box x 346-432, y 362-459 px (lower centre-right, on the
body), a tracked continuation after the hand
left (frames 360-368 detected, 369 lost). Step 2 noise floor, two floors
stated together: (i) repeat-replay and one re-encode noise: V0 replay three
times gives identical masks (0 differing frames); V0 on the once re-encoded
video changes RAISE 5 frames (2 recovered, 3 lost), FLICKS 2 (1 recovered, 1
lost), LOW HOLD 0 (pooled 7 of 1321 scored frames). (ii) the live-versus-replay
gap on the baseline is larger: RAISE 11 frames (453 vs 448; 8 frames live
has/replay lost, 3 live lost/replay has), FLICKS 16 (625 vs 641; all 16 live
lost/replay has; reps 1/7/11: 8/1/7), LOW HOLD 0 (27 scored frames pooled).
Re-reading the variant table per cell against the larger floor (ii): LOW HOLD
all variants differ 0 (not above 0); RAISE all six vary by more than 11 frames
(V1 16, V2 25, V3 30, P1 24, P2 41, P2+V2 46); FLICKS none differs by more than
16 frames (V2 16 equals the floor; V3 12, P2+V2 13, P2 10, V1 3 and P1 0 are
below it). Against floor (i), RAISE V1 16, V2 25, V3 30, P1 24, P2 41, P2+V2 46
clear 5; FLICKS V2 16, V3 12, P2 10, P2+V2 13 clear 2, V1 3 is at the floor and
P1 0 is not. Nothing is adopted. The aborted partial lighting folder
(`placement2_1797862996`, note "front lamp on, blind closed", 208 frames:
49 GET_READY and 159 HOLD scored, 0 hands) is not a lighting result. The
complete front-lit folder `placement2_1797937643` (recorded 2026-12-22
16:37-16:39, note "front lamp on, blind closed", `partial=False`, 2960 frames)
is analysed below.

**Live timestamps replay (2026-12-22, offline).** The live timestamps were
reconstructed from the per-frame `t` rows of `frames.npz` with
`ms_i = max(int(t_i * 1000), ms_{i-1} + 1)` (live step: median 33 ms, max
962 ms at the first gap, 3 steps > 50 ms). V0 (0.6/0.5/0.5) was replayed three
ways: (i) fixed 30 fps, (ii) reconstructed live timestamps, (iii)
`frame_index * 33 ms`. The three replays gave identical masks on all scored
frames (0 differences), so (ii) does not reproduce the live result better than
(i). All three differ from live on the same 27 scored frames (19 live lost /
replay found, 8 live found / replay lost; RAISE 11, FLICKS 16). The timestamp
hypothesis is not supported, and no `campad.py` change is proposed. Nothing is
adopted.

**Front-lighting run (placement2_1797937643, offline 2026-12-22; not a
pre-registered pass rule).** Pre-registration 2026-12-21 19:55 IST in
`trial_criteria.md`. Live detections (`frames.npz n_hands`) against baseline
`placement2_1797754977`; V0 replay as a second view; floors from Step 2 (i)
repeat-replay/re-encode: 0/5/2 frames and (ii) live-vs-replay gap: 0/11/16
frames. RAISE FROM BELOW: 543/601 = 90.3% vs 453/600 = 75.5% (+90 frames,
+14.8 points; above both floors), 5/5 reps passing vs 2/5, longest gap 0.070 s
vs 1.083 s (replay 545/601 vs 448/600, +97 frames above both floors). NATURAL
FLICKS: 547/725 = 75.4% vs 625/721 = 86.7% (-78 frames, -11.2 points; worse than
both floors), longest gap 1.455 s vs 1.232 s, 7 reps with a gap over 0.2 s vs 3
(replay 548/725 vs 641/721, -93 frames). LOW HOLD v2: median wrist v 0.8865
(< 0.95), median fingertip v 0.6952, so validity fails and the verdict is
"not tested" (live 228/240 = 95.0%, 16 rejected frames = 6.7%; wrist_v/tip_v
were not recorded in the baseline). Light and blur: box Laplacian variance for
detected scored frames median 163.9 (p5 115.9, p95 182.9) vs 39.3 (27.3, 50.0);
pre-registered box luma contrast median 198 vs 191; hand-versus-ring contrast
median +3.9 vs -7.2 gray levels; box mean luma 120.2 vs 108.7; whole-frame mean
luma 107.5 vs 99.0; bright pixels >250 mean 2.28% vs 3.03%; the brightest blob
(>250) is at median bbox x 257-321, y 177-250 in the new run vs x 148-233,
y 244-365 in the baseline, so a bright object (lamp) is near the centre-upper
of the frame in the new run. Per-second dark (<10) pixels: baseline 0.00% every
second; new run 85.47% in second 0 and 0.13% in second 1 (startup), 0.00% from
second 2 on; >250 peak 13.64% in second 1, 1.4-3.1% later. Effective fps: new
29.70 overall (LOW HOLD 27.41, RAISE 29.98, FLICKS 29.98), gaps over 50 ms
6/2959 (max 871 ms in LOW HOLD); baseline 29.60 overall, 4/2944 (max 962 ms).
One run per condition cannot separate small differences. The lamp, the blind and
the user's practice changed together (one run per condition, practice effect not
controlled). The pre-registered prediction (detection rises in every cell) held
for RAISE and failed for FLICKS. Nothing is adopted and `campad.py` does not
change.

**FLICKS worsening follow-up (2026-12-22, offline; pre-registered 17:31 IST in
`trial_criteria.md`; report only).** The lamp changed together with the blind,
one run per condition, practice effect not controlled. Per flick and direction
(3 flicks each; lamp vs baseline detection): LEFT 85.6% vs 72.8%, RIGHT 89.0%
vs 100%, UP 74.6% vs 83.3%, DOWN 52.7% vs 90.4%. Lamp weak reps: 12 (26.2%,
45-frame gap), 8 (51.7%, 29), 11 (52.5%, 20), 2 (60.7%, 21), 6 (66.7%, 18), 7
(71.7%, 16); baseline weak reps: 1 (18.3%, 38), 7 (50.0%, 30), 11 (72.6%,
16). Hand motion over detected frames: median mean speed 128.2 px/s in the
lamp run vs 82.5 px/s in the baseline; median flick duration from the phase
markers 1.98 s in both; median fraction of flick frames with a hand 0.76 vs
1.00. Per-flick speed vs detection: Pearson -0.287 (lamp) and -0.340
(baseline), n = 12 flicks each. This correlation is not reliable (only 12
points per run). Reps with detection below 80% had median speed 160.5 vs 106.4
px/s (lamp) and 81.2 vs 83.8 px/s (baseline). This is not a cause claim.
Hand height in the lamp run: during FLICKS the median wrist v was 0.988 and the
median fingertip v was 0.822, so the hand sat at the bottom edge of the image.
DOWN flicks fell from 90.4% in the baseline to 52.7% in the lamp run. The
baseline has no wrist data, so hand height cannot be compared. The link between
hand height and the FLICKS drop is a hypothesis, not a finding. Position: 178 lamp missed flick frames and 96 baseline; median
last/next detected hand centre lamp (323.8, 396.7) px, baseline (394.7,
336.8) px; 0 missed frames in either run had a hand centre within 60 px of its
run's bright blob (lamp blob centre (289, 213.5) px, baseline (190.5, 304.5)
px; minimum distance 165.5 px lamp, 139.3 px baseline). This is not proof.
Contact sheet (raw frames, no overlay: 12 worst-missed lamp frames and 6
baseline weak-flick frames) saved at
`placement2_1797937643/analysis/flick_contact_sheet.png` (mode 600, not
committed). Visible in the sheet: both runs show a bright background at
upper centre; no lamp fixture is visible in the lamp frames;
the lamp frames are brighter with the hand motion-blurred (not
strongly overexposed), with a hand or part of a hand visible
in all 12; the baseline frames are dark and the raised hand is
blurred against the bright background, with a hand or part of a
hand visible in 4 of 6 (frames 2290, 2319, 2802, 2817), frames 1566 and 1603
too blurred to see a clear hand. These are eye statements; the earlier eye
labels had a 31% false-positive rate for hands. Full per-missed-frame table
`placement2_1797937643/analysis/step2_missed_frames.csv`. The pre-registered
prediction held for RAISE and failed for FLICKS. Nothing is adopted.

**Independent labeller join (2026-12-22).** `fp_check3/labels.csv` was saved at
2026-12-22 17:10:13 IST (sha256
`386c276e930f240e311aabf6c61836f905fb5dfb172ad75b2c36bc499a88ebeb`, 143
labels); the join refused at age 32 s and 48 s and ran at age 78 s. Independent
labeller false-positive rate 3/35 = 0.086 (frames 2314, 2297, 2305, all "part
of a hand"); false-negative rate 1/35 = 0.029 (frame 2346, "not a hand").
Agent (row) vs independent labeller (column), h/p/n/u over all 143 tiles:
agent h 57/27/5/0 (89), agent p 8/11/7/0 (26), agent n 0/6/22/0 (28); labeller
totals h 65, p 44, n 34, u 0. Recovered tiles: V2 41 tiles, 27 real hand, 14
part of a hand, 0 not a hand, 0 unclear (passes the labeller rule); P2 45
tiles, 28 real hand, 16 part of a hand, 1 not a hand (frame 619, tile y025);
P2+V2 59 tiles, 30 real hand, 28 part of a hand, 1 not a hand (the same tile).
Specific frames: 2318 (y092) part of a hand; 2317 (y115) part of a hand; 367
(y048) part of a hand; 368 appears twice: recovered tile y070 "part of a hand"
and negative tile y120 "not a hand". Of the 11 negatives the agent called
hand-like, the labeller says not a hand for 10 and part of a hand for 1 (y035,
frame 2314). Agreement with the earlier C labels on the 35 eye-C negatives:
32 agree, 3 disagree (frames 2314, 2297, 2305, all "part of a hand"). Nothing
is adopted.

**Assumptions (assumed from file timestamps).** The user's notes were blank, so
these are assumed from file timestamps and not confirmed: (1)
`placement2_1797937643` is the user's lamp redo (folder mtime 2026-12-22
16:37-16:39, `frames.npz` note "front lamp on, blind closed", `partial=False`;
baseline folder mtime 2026-12-20 13:54); (2) `fp_check3/labels.csv` are the
user's own labels (file mtime 2026-12-22 17:10:13 and the `label_tiles.py` save
format); (3) the lamp run is the user's second time doing the placement test
(practice), from the recording dates 2026-12-20 and 2026-12-22. The earlier
wording "I confirmed with you" was wrong: the user's notes were blank. All
such items are assumed from file timestamps.

**Duplicate frame and label audit (2026-12-22, offline; report only).** Frame
368 appears twice in the 143 tiles: `y070.png` (recovered, P2;P2+V2) labelled
"part of a hand" and `y120.png` (negative) labelled "not a hand". The two PNG
files are pixel-identical (sha256 starts `d139d4a09faf`). The labeller gave
opposite labels to the same image, so borderline tiles such as the blurred
shape at frame 368 carry label noise, and the two copies do not add
independent evidence. The three false positives on negatives (frames 2314,
2297, 2305) are all cell 2 rep 7 (UP) FLICK missed frames (`n_hands` 0); the
visible part is a small thumb-like tip at the bottom-left of the
tile (about x 37-50, y 234-239 of 320x240). This
matches the earlier eye note "small thumb-like tip at bottom-left" on rep
7 frames 2293, 2306, 2307, 2309, 2316 and 2317. The user's labels therefore say
3 of the 35 eye-C negatives contained part of a hand. V2's 41 recovered tiles:
14 are "part of a hand" (27 real hand, 0 not a hand/unclear). Earlier eye
labels in `labels/labels.csv`: 8 of the 14 are B (hand cut by the bottom edge),
1 is A (frame 2810), 5 were not in the earlier sample. V2 landmarks at those 14
frames: 12 frames have landmarks beyond the bottom edge (frames 609-612: wrist
landmark 0 only, max y 1.001-1.004; frames 1093-1099: landmarks 0, 1, 2, 3, 17,
max y 1.079-1.121; frame 1353: landmark 0, max y 1.021); 2 frames stay inside
the image (frame 2318 max y 0.955; frame 2810 max y 0.982) with no landmark
beyond any edge. Downstream engine replay (pre-registered 17:31 IST;
`campad.GestureEngine` current defaults over the baseline V0/V2 replays of
RAISE and FLICKS): V0 RAISE contact 454, touch-down 6, count-change 8, click 0;
FLICKS contact 579, touch-down 12, count-change 28, click 5. V2 RAISE contact
469, touch-down 6, count-change 9, click 0; FLICKS contact 606, touch-down 13,
count-change 30, click 8. V2-only events: 3 clicks (frames 1852, 1985, 1986),
4 touch-downs with count >= 2 (frames 635 count 2, 1095 count 4, 1355 count 4,
1580 count 4), 13 count changes (frames 635, 639, 1095, 1355, 1580, 1589, 1600,
1625, 1852, 2293, 2466, 2570, 2812). At the 14 V2 recovered part-of-hand
frames: V2 count 4 with all four flags ON on frames 609-612 and 1095-1099 (9
frames); count 0 with all four flags ON on frames 1093, 1094 and 1353; count 0
with flags all OFF on frame 2318; count 0 with only the index flag ON on frame
2810; no click at these frames. Full log
`placement2_1797937643/analysis/step1_audit.log`. Nothing is adopted; V2 stays
an opt-in flag, not adopted.

**Daily-use hand height (2026-12-22, offline, existing logs only).** Trial v2
logs (five, cues paired): per cue type median wrist v / fingertip v /
wrist-centre px, and fraction of accepted-hand frames with wrist v >= 0.95:
POINTER n=511, wrist 0.971, tip 0.579, wrist-centre 75 px, >= 0.95 84.1%; CLICK
n=632, 0.965, 0.711, 65 px, 54.7%; DRAG n=1022, 0.933, 0.611, 79 px, 43.7%;
HOLD STILL n=1296, 1.012, 0.571, 95 px, 97.3%; SCROLL n=1241, 0.899, 0.447, 125
px, 38.6%. All five Trial v2 logs pooled: n=11779, wrist 0.967, tip 0.557,
centre 0.738, wrist-centre 110 px, wrist >= 0.95 57.3%. All live logs pooled:
n=23513, wrist 0.886, tip 0.537, wrist >= 0.95 33.1%; older logs without Trial
v2 cues: `live_1797419109` wrist 0.827 (19.7% >= 0.95), `1797496288` 0.874
(3.1%), `1797496572` 0.867 (3.8%), `1797499967` 0.706 (0.6%). Placement cells
(lamp run, wrist_v/tip_v recorded): LOW HOLD n=228, wrist 0.886, tip 0.695, >=
0.95 7.0% (validity fails, verdict not tested); RAISE FROM BELOW n=543, wrist
0.887, tip 0.580, >= 0.95 24.1%; NATURAL FLICKS n=547, wrist 0.988, tip 0.822,
>= 0.95 77.1%; the baseline has no wrist_v/tip_v. The daily-use hand is much
lower in the image (wrist at or beyond the bottom edge, v near 1.0) than the
placement-test hand (LOW HOLD median wrist v 0.8865, below the 0.95 the
placement test needs), so the placement test is not representative; the
free-use session is the representative data.

**Preview readout test image (2026-12-23, offline).**
`placement2_1797937643/analysis/preview_readout_test.png` (mode 600, not
committed; 1280x1542, 2 columns x 3 rows of 640x480 lamp-run frames plus a
caption strip each) shows the new readout drawn by `campad.draw_preview` on
existing placement test frames: (1) frame 196, LOW HOLD, `wrist v 0.88 / tip v
0.67` in GREEN (contacts 1, click YES, hand raised with thumb and index
together); (2) frame 2155, GET_READY, `wrist v 0.66 / tip v 0.93` in AMBER
(hand low on the cushion, index tip below v 0.90); (3) frame 2315, FLICK,
`wrist v 1.06 / tip v 0.69` in RED (wrist below the v 0.95 line); (4) frame
1676, rejected hand, drawn before the `outside box` change: the saved image
shows `no hand` in light grey (no skeleton; the engine still reports contacts
1 held from earlier frames; the placement run does not store raw landmarks, so
the tile is not redrawn, and the current code shows `outside box` in amber for
a rejected hand); (5) frame 1951, FLICK, `wrist v 0.91 / tip v 0.55` in GREEN;
(6) frame 2270, GET_READY, `no hand` in light grey (contacts 0). In every tile the thin v 0.95 line crosses the frame near
the bottom (y = 456 of 480) and the readout sits under the yellow contact/fps
line and the green finger-flags line.

**Free-use setup note and A/B comparison (pre-registered 2026-12-23 00:07 IST).**
`run_trial.py --script FREE --note TEXT` saves the setup note in the live log
metadata (`note`) and prints it at the end; `--note` is rejected for the
scripted trials. `trial_criteria.md` pre-registers FREE-A (current setup) vs
FREE-B (screen tilted forward until the `--preview` readout is GREEN in the
natural pointing and clicking position), one 10-minute session each, same safe
mode, mark key, seat and light. The final amendment (2026-12-23 15:48 IST,
in `trial_criteria.md`) replaces the withdrawn stray-press definition (it could
never hold, because a press needs the pinch latch) and the accepted-only
primary metric. Primary metric: fraction of frames with a detected hand
(`n_hands > 0`) and a finite raw wrist v where raw wrist v >= 0.95, using
`raw_lm` landmark 0 for accepted and rejected hands alike (the accepted-only
version is a secondary metric; a log without `raw_lm` is labelled so).
Secondary: lost %, rejected %, contact lifts caused by rejection, marks per
minute, contact runs shorter than 250 ms, wrist v and tip v medians. Press
metrics: total and per minute; share of presses within 3 s before a mark and
share of marks with a press in the 3 s before; the user's self-reported
intended clicks N (`analyse_live.py --intended-clicks N` prints N, the press
count and the difference); per press: duration, index flag, whether the pinch
latched while the count was 0 (from an engine replay on `lm`, validity
first), hand speed; presses shorter than 300 ms and re-presses within 1 s. No
automatic definition of "unintended" exists. Decision rule: helping if the
primary metric is below 25% AND lost % + rejected % does not rise AND marks
per minute does not rise; anything else is "not shown". One session per
condition: a practice effect and a different task mix can move these numbers.
ROI replay V0-V4 and gap classification stay as pre-registered (2026-12-22
17:31 IST). No free-use session has been run. Existing logs: none of the nine
complete `live_*.npz` logs has `raw_lm`; the only log with `raw_lm` is the
partial `live_1797962866_partial.npz` (16249 frames, 541.2 s, `partial=True`),
where the new primary metric is 644/14019 = 4.6% (accepted-only 591/13976 =
4.2%; 43 rejected frames, none with wrist v >= 0.95). That is a baseline
value on a partial log only, not a pre-registered session.

**Free-use A/B design repair (pre-registered 2026-12-23 16:02 IST; final).**
Motivated by the exploratory log below (seen), made before any registered
session. Reason: the rule "helping if the primary metric < 25%" cannot
discriminate if the free-use baseline is already near 5%. Gate: session A is
run first and analysed first; if A's primary metric is below 25%, the
hypothesis "my daily-use hand sits too low in the image" is recorded as NOT
SUPPORTED for free use, session B is skipped, and no screen-tilt change is
needed for tracking reasons; if A's primary metric is 25% or more, session B
runs under the original rule with the original conditions. Added to the
secondary list: presses within 3 s of a mark, the self-reported intended click
count N (and presses - N), and the wrist-v distribution (p5/median/p95).
Everything else is unchanged. Not decided by this design: practice effects, a
different task mix, one session per condition, and anything about the screen
tilt if session B is skipped.

**Free-use session A result (pre-registered FREE-A, analysed 2026-12-23,
offline).** Log: `live_1798023753.npz`, note `FREE-A: current setup`,
`started` 1798023753.705 (2026-12-23 16:42 IST), `partial=False`, 18009 frames,
599.85 s (10.00 min), effective fps 30.02. The log has `raw_lm` and
`MAX_CONTACTS` 4 in its constants; FREE safe mode caps the count at 2. One
session only; all values are descriptive.

- Gate (pre-registered 2026-12-23 16:02 IST): the primary metric (frames with
  `n_hands > 0` and finite raw wrist v, raw wrist v >= 0.95) is 2156 / 12311 =
  **17.51%**. That is below 25%, so the hypothesis "my daily-use hand sits too
  low in the image" is **NOT SUPPORTED for free use**, and **session B is
  skipped**. No screen-tilt change is made for tracking reasons.
- Hand height: raw wrist v p5/p50/p95 = 0.612 / 0.923 / 0.981 (n=12311); raw
  tip v (landmark 8) p5/p50/p95 = 0.415 / 0.685 / 0.961. Accepted-only (frames
  with `hand_i >= 0`, `lm` landmark 0): 1241 / 9488 = 13.08%, wrist v
  p5/p50/p95 = 0.559 / 0.911 / 0.973, tip v p50 0.650. Rejected frames: 790 /
  2823 have raw wrist v >= 0.95 (raw wrist v p50 0.935). Of the frames with raw
  wrist v >= 0.95, 1366 have an accepted hand and 790 a rejected hand.
- Detection over all frames: detected (`n_hands > 0`) 12311 = 68.36%; rejected
  (`n_hands > 0`, `hand_i == -1`) 2823 = 15.68%; lost (`n_hands == 0`) 5698 =
  31.64%; accepted (`hand_i >= 0`) 9488 = 52.68%; `n_hands` counts 0: 5698,
  1: 10832, 2: 1479. **Lost + rejected = 47.32%** of frames with no usable
  hand. That is comparable to the Trial v2 pooled value (lost 38.7% + rejected
  7.1% = 45.8%, about 46%) and well above the exploratory partial log of
  Dec 22 (lost 13.7% + rejected 0.3% = 14.0%).
- The gate tested one hypothesis only: whether the wrist sits at the image
  edge. It does not explain why 47.3% of frames had no usable hand.
- Gaps of 3+ lost frames: 23 (EXIT-BOTTOM 8, EXIT-RIGHT 2, OTHER 13,
  VANISH-MID 0), 5685 frames; whole-log median centre speed 0.056 image
  units/s. Caveat as pre-registered: last-seen is unreliable after a long gap.
- Contact lifts caused by rejection (count > 0 to 0, rejected frame in [i-3,
  i]): 9 at log t 4.658, 6.194, 7.158, 35.837, 252.392, 290.166, 388.067,
  414.914 and 573.872 s; all count > 0 to 0 transitions: 91.
- ROI replay V0-V4 (`replay_roi.py`): validity first: V0 mismatches 0, accepted
  count replay 8023 vs logged 8023 = VALID. Rejected frames V0 2823, V1 2782,
  V2 562, V3 94, V4 122; lifts after rejection removed 0% (V0), 11% (V1), 67%
  (V2), 44% (V3), 33% (V4); re-acceptance jump max 42.48 mm (V0), 42.48 (V1),
  39.07 (V2), 39.07 (V3), 54.09 (V4). No variant is supported (each removes <
  50% of the lifts or has a jump > 5 mm). Nothing adopted.
- Presses: 28 total = 2.80/min (28 / 10.00 min); all 28 released by log end;
  duration p5/p50/p95 = 58.2 / 333.9 / 2240.8 ms (min 32.8, max 2431.7 ms);
  index flag ON at the press frame 6/28; pinch latched while count was 0 19/28;
  hand speed at the press p5/p50/p95 = 0.014 / 0.135 / 0.748 ROI units/s.
  Engine replay validity: click mismatches 0, flag mismatches 0, count
  mismatches 0 with count capped at 2 = VALID. Presses shorter than 300 ms:
  12 (8.92, 10.99, 38.60, 39.04, 80.74, 81.51, 182.21, 246.83, 288.44,
  408.15, 573.61 s; 49.23 s is 300 ms and is not counted). Re-presses within
  1 s: 8. Contact runs: 91; runs shorter than 250 ms: 5 (39.04, 182.21,
  288.43, 563.15, 573.61 s; 232 ms each).
- Marks: no `marks_1798023753.txt` or other `marks_*.txt` existed at analysis
  time (a `marks_fallback.txt` with two timestamps appeared later, at 22:15,
  with no running session). Marks per minute, presses within 3 s
  of a mark, and the share of marks with a press before them are therefore not
  computable for session A. Intended clicks N was not given, so presses - N is
  not computable.
- Frame gaps: p50/p95/max 32.4 / 36.7 / 47.7 ms; 0 gaps over 50 ms.

**Correction to the exploratory wording (2026-12-23).** The earlier sentence
that the cue-script hand-height problem "does not appear in normal use" is
wrong. It was based on one partial session (`live_1797962866_partial.npz`),
which is an outlier on hand height and unusable frames: session A (the
pre-registered free-use session) gives 47.3% lost + rejected, about the same
as Trial v2's 46%, and 17.51% wrist v >= 0.95 (vs 4.6% in that partial log).
One partial session cannot show that a problem is absent.

**Session A follow-up, Step 2: where the unusable frames come from
(pre-registered 2026-12-23 22:21 IST; offline; report only).** Definitions are
in `trial_criteria.md` and were written before any number was computed. Full
log: `free_A_1798023753_analysis/step2.log`.

- Activity split without marks (active = run start -3 s to run end +3 s,
  merging periods under 5 s apart): 91 contact runs give 4 merged active
  periods, 386.75 s (6.45 min). Active frames 11614 = 64.49% (386.87 s, 6.45
  min), idle frames 6395 = 35.51% (213.02 s, 3.55 min). Active: lost 903 =
  7.78%, rejected 1223 = 10.53%, sum 18.31%; raw wrist v set n=10711, >= 0.95
  in 2025 = 18.91%. Idle: lost 4795 = 74.98%, rejected 1600 = 25.02%, sum
  100.00%; raw wrist v set n=1600, >= 0.95 in 131 = 8.19%. Lost frames: 903
  active (15.85%), 4795 idle (84.15%). Correction (2026-12-24): this
  active/idle split is circular. "Idle" was defined as no contact run, and a
  run needs a tracked hand, so idle frames cannot contain a usable hand by
  construction (idle = 100% lost or rejected). The earlier claim that
  whole-session loss "overstates loss during use" is removed. Active-period
  loss of 18.3% is a lower bound only, because the active periods were defined
  from tracking outcome.
- The 2823 rejected frames (all have finite `raw_lm`): centre edges LEFT 0,
  RIGHT 30 (1.06%), TOP 0, BOTTOM 2793 (98.94%), inside box 0; combinations
  BOTTOM 2793, RIGHT 30. Amount beyond the slack edge: BOTTOM n=2793 p50
  0.028, p95 0.053, max 0.115 (bins <=0.02 / 0.02-0.05 / 0.05-0.10 /
  0.10-0.20 / >0.20: 88 / 2265 / 429 / 11 / 0); RIGHT n=30 p50 0.020, p95
  0.099, max 0.104 (15 / 4 / 9 / 2 / 0). State at the frame before (logged):
  no accepted hand before 2786, open 20, fist 12, pinch-latched 5; count
  before {0: 2730, 1: 36, 2: 57}; flags 0000 in 2803 of 2823. Single-frame
  `raw_lm` pose over detected frames: fist 4957, open 7354; accepted fist 2338
  / open 7150; rejected fist 2619 / open 204. Correction (2026-12-24): this
  single-frame fist/open split depends on a pose rule and is not proven. The
  rule quoted from `trial_criteria.md`: finger j is extended when the 2D PIP
  bend angle (MCP-PIP-DIP) is < ANGLE_ON (20 deg) and wrist->tip / wrist->pip
  ratio >= RATIO_FLOOR_ON (0.85), with x scaled by 640/480; fist = no finger
  extended, open = at least one finger extended. The conclusion "likely
  harmless (a fist means lifted)" is marked likely harmless (a fist means
  lifted), not proven. Centre-minus-wrist offset
  (camera units), dy p50: accepted fist -0.113 (p5 -0.194, p95 -0.040),
  accepted open -0.162 (p5 -0.245, p95 -0.087); rejected fist -0.038 (p5
  -0.042, p95 -0.030), rejected open -0.164 (p5 -0.208, p95 0.001). dx p50:
  accepted fist -0.032, open -0.036; rejected fist -0.068, open -0.037. The
  hypothesis direction matches: the fist centre sits closer to the wrist, so
  it is lower in the image and reaches the bottom edge sooner. The 2033
  rejected frames with raw wrist v < 0.95 have wrist v p5/p50/p95 =
  0.924/0.933/0.946 (min 0.596, max 0.950) and centre y p5/p50/p95 =
  0.892/0.896/0.910; 2003 of 2033 are below the bottom edge (centre y > 0.87)
  and 30 are at the right edge. Rejected wrist v bins (<0.80 / 0.80-0.85 /
  0.85-0.90 / 0.90-0.95 / 0.95-1.00 / >=1.00): 5 / 1 / 26 / 2001 / 587 / 203.
- All 91 contact lifts by fixed cause priority (engine replay VALID: click 0,
  flag 0, count cap 2 0 mismatches): 1 rejected frame in [i-3, i] 9; 2 hand
  lost (`n_hands == 0`) 6; 3 all flags off with hand detected 76; 4 pinch
  release 0; 5 other 0. Class 1: 9 next touch-downs, time p50 0.900 s, p95
  42.484 s, min 0.236, max 68.919; during a press 2/9; during a 2-contact run
  5/9 (`count[i-1] == 2` 5); times 4.658, 6.194, 7.158, 35.837, 252.392,
  290.166, 388.067, 414.914, 573.872 s. Class 2: 6 next touch-downs, p50
  1.914 s, p95 84.302 s, min 0.600, max 108.828; during a press 0/6; 2-contact
  run 5/6 (`count[i-1] == 2` 5); times 62.987, 377.639, 435.733, 546.292,
  561.348, 575.703 s. Class 3: 75 of 76 have a next touch-down, p50 0.668 s,
  p95 2.669 s, min 0.100, max 52.830; during a press 8/76; 2-contact run 65/76
  (`count[i-1] == 2` 55); times 10.721, 14.421, 23.445, 30.609, 38.736,
  39.305, 41.300, 46.033, 54.292, 56.691, 64.520, 68.283, 70.448, 74.148,
  80.175, 81.612, 86.139, 100.825, 104.059, 159.320, 163.652, 165.052,
  170.316, 177.975, 180.575, 182.107, 182.471, 184.038, 187.434, 189.835,
  193.966, 197.030, 198.864, 203.659, 205.690, 246.560, 251.760, 286.803,
  288.699, 289.335, 360.616, 364.248, 366.580, 368.548, 370.411, 372.476,
  380.839, 383.670, 386.167, 392.195, 397.095, 399.890, 401.959, 405.454,
  407.720, 408.551, 409.886, 411.182, 417.145, 418.678, 422.442, 424.573,
  426.574, 428.205, 429.737, 431.469, 432.601, 548.588, 550.988, 560.018,
  563.411, 565.579, 566.380, 572.539, 588.631, 599.854 s.
- The 13 OTHER gaps of the 23 gaps >= 3 lost frames (numbers only; whole-log
  median centre speed 0.056 camera units/s; camera x,y and ROI u,v are the
  last-seen chosen-hand centre; lm wrist v is NaN when the last frame is
  rejected; last-seen is unreliable after long gaps):

| Gap frames | n | Duration s | t_last s | Centre camera (x,y) | ROI (u,v) | Wrist v raw / lm | Last state (n_hands, hand_i, count, flags) | Speed vx, vy, abs (camera/s) |
| --- | ---: | ---: | ---: | --- | --- | --- | --- | --- |
| 0-100 | 101 | no last-seen before start | - | - | - | - | - | - |
| 168-171 | 4 | 0.167 | 5.558 | (0.676, 0.894) | (0.751, 1.063) | 0.997 / NaN | (1, -1, 0, 0000) | 0.008, -0.076, 0.076 |
| 1080-1091 | 12 | 0.436 | 35.937 | (0.913, 0.741) | (1.090, 0.845) | 0.904 / NaN | (1, -1, 0, 0000) | 0.194, 0.139, 0.238 |
| 1884-1906 | 23 | 0.799 | 62.720 | (0.519, 0.656) | (0.527, 0.723) | 0.812 / 0.812 | (1, 0, 2, 1100) | -0.199, 1.524, 1.537 |
| 2043-2046 | 4 | 0.167 | 68.016 | (0.587, 0.214) | (0.624, 0.091) | 0.309 / 0.309 | (1, 0, 2, 1111) | 0.202, -1.010, 1.030 |
| 2070-2077 | 8 | 0.300 | 68.916 | (0.576, 0.571) | (0.608, 0.601) | 0.615 / 0.615 | (1, 0, 0, 0000) | 0.246, 0.593, 0.642 |
| 8990-10777 | 1788 | 59.595 | 299.426 | (0.627, 0.961) | (0.681, 1.158) | 0.987 / NaN | (1, -1, 0, 0000) | -0.005, -0.047, 0.047 |
| 11185-11187 | 3 | 0.133 | 372.544 | (0.568, 0.419) | (0.598, 0.384) | 0.470 / 0.470 | (1, 0, 0, 0000) | 0.178, 0.787, 0.807 |
| 11658-11730 | 73 | 2.463 | 388.299 | (0.682, 0.973) | (0.760, 1.176) | 0.965 / NaN | (1, -1, 0, 0000) | -0.061, -0.113, 0.128 |
| 11905-11908 | 4 | 0.168 | 396.526 | (0.633, 0.334) | (0.690, 0.264) | 0.432 / 0.432 | (1, 0, 2, 0000) | -0.397, 0.356, 0.533 |
| 11913-11918 | 6 | 0.233 | 396.795 | (0.573, 0.597) | (0.605, 0.638) | 0.618 / 0.618 | (1, 0, 2, 1111) | -0.275, 1.035, 1.071 |
| 17009-17067 | 59 | 1.999 | 566.544 | (0.654, 0.884) | (0.719, 1.049) | 0.976 / NaN | (1, -1, 0, 0000) | -0.353, 1.116, 1.171 |
| 17882-17937 | 56 | 1.895 | 595.627 | (0.660, 0.915) | (0.729, 1.093) | 0.990 / NaN | (1, -1, 0, 0000) | -0.006, -0.230, 0.230 |

**Session A follow-up, Steps 3-4 (offline; report only).** Definitions fixed
before computing in `trial_criteria.md` (22:21 IST). Full log:
`free_A_1798023753_analysis/step34.log`.

- Intended clicks N: the notes are still placeholders, so presses - N is not
  computable (session A 28 presses; Dec 22 partial log 96).
- Press groups (press frame `click` false->true; touch-down from lifted when
  `count[i-1] == 0`, inside a run when `count[i-1] > 0`, other otherwise).
  Session A: 19 from lifted (67.9%; duration ms n=19 p5/p50/p95 = 32.9/467.9/
  2148.7, min 32.8, max 2299.4; index flag ON 3/19; n_hands {1: 18, 2: 1};
  hand_i {0: 18, 1: 1}; labels Left 17, Right 2), 9 inside a run (32.1%;
  duration n=9 p5/p50/p95 = 115.6/300.2/2284.0, min 105.1, max 2431.7; index
  flag ON 3/9; n_hands {1: 9}; hand_i {0: 9}; labels Left 9), 0 other. Dec 22
  partial log: 84 from lifted (87.5%; duration p5/p50/p95 = 99.8/433.5/
  4058.2, min 36.0, max 6662.9; index flag ON 0/84; n_hands {1: 66, 2: 18};
  hand_i {0: 69, 1: 15}; labels Left 73, Right 11), 12 inside a run (12.5%;
  duration p5/p50/p95 = 36.7/231.5/1921.0; index flag ON 3/12; n_hands
  {1: 10, 2: 2}; hand_i {0: 11, 1: 1}; labels Left 11, Right 1), 0 other. Same
  denominators: two-hand share of all frames 1479/18009 = 8.21% (session A)
  vs 2777/16249 = 17.09% (Dec 22 partial); chosen hand over accepted frames:
  hand_i == 1 1341/9488 = 14.13% vs 1880/13976 = 13.45%; labels Left 7879 /
  Right 1609 vs Left 11738 / Right 2238; at the press frame labels Left 26 /
  Right 2 vs Left 84 / Right 12. The press rate differs (2.80/min vs
  10.64/min); the two logs cannot show why.
- Presses within +/-0.5 s of a cursor step over 100 px: session A 0/28 (29
  steps over 100 px); Dec 22 partial 17/96 presses near one of its 119 steps.
- Cursor steps over 100 px, fixed priority (contact-driven: a log frame
  within +/-0.10 s has count > 0; else a Hyprland event within +/-0.5 s; else
  unexplained). Dec 22 partial log: 119 steps over 100 px -> contact-driven 79,
  Hyprland event 2, unexplained 38 (of the 79 contact-driven, the nearest
  frame had count 0 in 3 cases and another frame within 0.10 s had count > 0).
  Session A: 29 steps over 100 px -> contact-driven 4 (nearest count 1 in 2,
  count 2 in 2), Hyprland event 2 (318.4 px and 160.7 px at 491.355 and
  491.405 s, workspace/activewindow lines), unexplained 23 (all with the
  nearest frame `n_hands == 0`, `hand_i == -1`, count 0). Session A cursor:
  12049 samples, 12048 steps, step px p50/p95/p99/max = 0.00/3.16/26.21/387.74;
  >100 px 29, >300 px 3, >500 px 0. The two 2011 px steps at 40.9 s in the
  Dec 22 log are contact-driven: cursor rows (log t, x, y, step) 40.805 s
  (254,243) 120.1 px; 40.855 s (1,205) 255.8 px; 40.905 s (1918,815) 2011.7
  px; 40.955 s (1,290) 1987.6 px; 41.009 s (1,229) 61.0 px. Campad frames
  1225-1232 (40.802-41.038 s) all have count 1, click 1, hand_i 0, n_hands 1,
  contact positions near (440, 916) pad units; no Hyprland events in 40.8-41.05
  s. `hyprctl -j getoption` (read-only): cursor:warp_on_change_workspace = 2
  (set true), cursor:persistent_warps = 0 (set false), cursor:no_warps = 1
  (set true), input:follow_mouse = 1 (set true).

**Marks check and proposal (Step 5, 2026-12-23; no change applied).** The
installed `~/.config/hypr/scripts/campad-mark.sh` is 1211 bytes, mode 755,
mtime 2026-12-23 16:30:39 IST; the repo copy is 1211 bytes, mode 755, mtime
16:27:27; `cmp` says identical; sha256
f7dcb5188b6088973d6766aba32009bba63576da0f9b50b3182168014e06d1e0 for both. The
bind is key X, modmask 65 (SUPER+SHIFT), dispatcher exec, arg
/home/user/.config/hypr/scripts/campad-mark.sh (`UserKeybinds.conf` line 56,
file mtime 2026-12-19 14:26 IST, before session A). Marks files in
`~/.local/share/campad`: only `marks_fallback.txt` (30 bytes, two lines
1798044297.800 and 1798044303.332 = 2026-12-23 22:15:03 and 22:15:05 IST, mode
664); there is no `marks_1798023753.txt` or other `marks_*.txt`. Files cannot
tell if the mark key was pressed in session A; no mark was recorded for it.
The two fallback lines show the script worked with no session running (files
cannot tell key press from a manual run). Possible causes, checked read-only:
different HOME/CAMPAD_DATA_DIR: `/proc/<Hyprland>/environ` has HOME=/home/user
and no CAMPAD_DATA_DIR; `systemctl --user show-environment` and the current
shell have the same (CAMPAD_DATA_DIR unset). A temp test with HOME set to a
temp folder and no CAMPAD_DATA_DIR wrote under that HOME; with a temp
CAMPAD_DATA_DIR it wrote there. Locale: installed locales are C, C.utf8,
POSIX and en_* only; no comma-decimal locale is installed, so the comma
decimal printf failure could not be reproduced here. `env -i` tests with
LC_ALL=de_DE.UTF-8 and LC_NUMERIC=de_DE.UTF-8 (not installed; fell back to C)
wrote dot-decimal lines. Hyprland's environment has LANG=en_US.UTF-8, no
LC_ALL/LC_NUMERIC, PATH with /usr/bin (notify-send at /usr/bin/notify-send),
DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus,
XDG_RUNTIME_DIR=/run/user/1000, SHELL=/usr/bin/zsh, USER=<user>. A failure today
would be silent: with CAMPAD_DATA_DIR=/dev/null/x the current script printed a
stderr error but exited 0 and logged nothing. Proposal (not installed; diff
shown to the user): log any failure to `recordings/marks_errors.log` with a
UTC timestamp and show `notify-send "mark FAILED: ..."`, pin LC_ALL=C for the
timestamp, and make the success notification name the file (`mark ->
marks_<epoch>.txt` or `mark -> marks_fallback.txt`). Tested in temp folders:
the running-session test wrote `marks_3000.txt` and notified `mark ->
marks_3000.txt`; the no-session test wrote `marks_fallback.txt` and notified
`mark -> marks_fallback.txt`; an output path that is a directory exited 1,
wrote `2026-12-23T16:58:02Z mark FAILED: cannot write ...` to
`marks_errors.log` and notified `mark FAILED: cannot write ...`; an unwritable
data dir exited 1 and notified `mark FAILED: cannot create ...`; the 9 existing
`test_campad_mark.py` tests passed against the proposed copy. Applied and
installed on 2026-12-24; see "Mark script v2 applied" below.

**Sensitivity proposal (Step 6, 2026-12-23; no config edit).** Existing line in
`~/.config/hypr/UserConfigs/UserSettings.conf` line 18:
`device[campad-virtual-touchpad]:tap-to-click = false`. Proposed line, same
file and syntax, directly after it:
`device[campad-virtual-touchpad]:sensitivity = 0.3`. To remove: delete that
line (or comment it with `#`), then `hyprctl reload`; start campad again so the
virtual device is created after the reload. After the line is in the config,
`gain_probe.py`'s default block runs `hyprctl reload` only, so the setting
stays, and its pre-registered validity check at 5 and 20 mm/s will fail by
design: measured 0.3 gains (Dec 22) are 17.13 px/mm at 5 mm/s and 18.73 px/mm
at 20 mm/s (both axes equal), outside 8.0-13.0, so all four cells print INVALID
and `PROBE INVALID`. Read that as evidence that the sensitivity setting applied,
not as a probe fault. Jitter cost, scaling estimate only: Trial v2 HOLD STILL
cursor steps (five logs, 8 cues, n=1275 steps) p95 1.00 px, max 33.14 px; scaled
by 1.8 (sensitivity 0.3): p95 1.80 px, max 59.65 px; scaled by 2.15
(sensitivity 0.4): p95 2.15 px, max 71.25 px. This is an estimate: libinput
acceleration is not linear and the cursor samples are integer pixels at 20 Hz.
Applied on 2026-12-24; see "Sensitivity 0.3 applied" below.

**Cursor-step classification v2 (offline; pre-registered 2026-12-24 16:40 IST;
report only).** Rule in `trial_criteria.md`: contact-driven only if the contact
displacement in the +/-0.10 s around the step, times 20.8 px/mm (default gain
10.4 px/mm with up to 2.0x for acceleration), is at least 50% of the cursor
step; else a Hyprland event within +/-0.5 s; else unexplained. Engine replay
validity: session A count/click mismatches 0; Dec 22 partial 0 (both VALID,
count cap 2). Steps over 100 px:

- Session A: 29 -> v2 contact-driven 0, Hyprland event 2, not campad (device
  not identified) 27 (with g = 10.4 px/mm also 0 / 2 / 27); the old rule gave
  4 / 2 / 23.
- Dec 22 partial: 119 -> v2 contact-driven 11, Hyprland event 2, not campad
  (device not identified) 106 (with g = 10.4 px/mm: 4 / 2 / 113); the old rule
  gave 79 / 2 / 38.
- Renamed class: with session C's libinput file, 43 of 46 in-block steps over
  100 px coincided with the real touchpad (event9). The old label
  "unexplained" meant "not explained by campad frames", not "no device caused
  it". Session A and the Dec 22 partial log have no libinput file, so their
  steps in this class cannot be split by device.
- Dec 22 trace frames 1220-1235 and +/-0.2 s of 40.905 s: count 1, click 1,
  flags 0000, pinch ratio 0.09-0.33 (replayed pinch True), n_hands 2 until
  frame 1223 then 1, hand_i 0 from frame 1221. Contact at (1383.5, 1196.1)
  pad units = (69.18, 59.81) mm at frame 1220, then near (440, 916) pad units
  = (22.0, 45.8) mm from frame 1224; per-frame displacement 0.03-1.90 mm
  (0.07-1.16 mm over frames 1224-1235). Around each of the five steps the
  contact displacement in +/-0.10 s is 1.898 mm at 40.805 s (implied 19.7 px
  at 10.4, 39.5 px at 20.8), 0.649 mm at 40.855 s (6.8 / 13.5 px), 0.125 mm at
  40.905 s (1.3 / 2.6 px), 0.065 mm at 40.955 s (0.7 / 1.3 px) and 0.127 mm
  at 41.009 s (1.3 / 2.6 px). Cursor rows: 40.805 s (254,243) step 120.1 px;
  40.855 s (1,205) 255.8 px; 40.905 s (1918,815) 2011.7 px; 40.955 s (1,290)
  1987.6 px; 41.009 s (1,229) 61.0 px. No Hyprland events in 40.0-41.5 s. So
  contact movement cannot explain the 2011.7 px step (0.13% of it at 20.8
  px/mm). Candidates and the data that would separate them: cursor sampler
  artifact (`hyprctl cursorpos` transient; needs a faster sampler or raw
  input events); Hyprland drag of a window (needs Hyprland debug log or window
  geometry); edge-clamp alternation at x = 1 and x = 1918 (needs Hyprland
  cursor warp/clamp log); another pointing device (needs libinput
  debug-events); other. Report only.

**Mark script v2 applied (2026-12-24).** Repo copy `scripts/campad-mark.sh`
(commit `4e01019`): failures write a UTC line to `marks_errors.log`, exit 1
and notify `mark FAILED: ...`; time formatting pins `LC_ALL=C`; success
notifies `mark -> <file>`. `test_campad_mark.py` has 13 tests, all pass. Old
installed copy backed up to
`~/.config/hypr/scripts/campad-mark.sh.bak-20261224` (1211 bytes); new
installed copy 1627 bytes, mode 755, `cmp` identical to the repo copy. One
test of the installed copy with a temp `CAMPAD_DATA_DIR` wrote
`marks_fallback.txt` (one timestamp) and showed the notification text
`-a campad mark -> marks_fallback.txt`; the temp folder was removed. The
Hyprland bind was not triggered.

**Sensitivity 0.3 applied (2026-12-24).** Backup:
`~/.config/hypr/UserConfigs/UserSettings.conf.bak-20261224`. Lines 18-20 of
`UserSettings.conf` are now:
`device[campad-virtual-touchpad]:tap-to-click = false`,
`# campad: pointer gain, measured 1.8x at 0.3 (probes.md); remove to revert`,
`device[campad-virtual-touchpad]:sensitivity = 0.3`. `hyprctl reload` replied
`ok`; `hyprctl configerrors` printed nothing. Revert: delete or comment the
comment and the sensitivity line (or copy the backup back), run
`hyprctl reload`, then start campad again. While the line exists,
`gain_probe.py`'s default block fails its 8.0-13.0 px/mm validity check by
design (see `probes.md`). Campad was not started.

**Session C design (pre-registered 2026-12-24 16:44 IST; built, not run).**
Task-structured session in `trial_criteria.md`: safe mode (`--max-contacts
2`), same loggers as FREE, mark key active, empty workspace. Blocks: `T1
CLICK` 120 s (click about 20 times; then the terminal prompt "How many clicks
did you make on purpose?" saves the typed number or "no answer" with a
timestamp in the cue JSON, 60 s to answer), `T2 NO-CLICK` 120 s, `T3 NATURAL`
180 s (press the mark key on unwanted events), `T4 REST` 45 s. `trial_cues.py
--script TASKS` (script_version 3), `run_trial.py --script TASKS --note TEXT`
(accepts `--note` for FREE and TASKS). Metrics are pre-registered: presses in
T1 vs N; presses/min in T2 and T4 with per-press duration, index flag, pinch
latch at count-0 touch-down, hand state; touch-downs in T4; contact lifts/min
in T2; detection/rejected/lost % per block; T3 marks with ranked events before
each. `analyse_live.py --cues` scores TASKS blocks and filters `--marks` to
the T3 window when a T3 cue is present. Candidate rule `PINCH_ARMED_S`
(default 0 = off; tests in `test_candidates.py`) lets a pinch start from
count 0 only if the index flag was ON in the previous 1.0 s. `replay_armed.py`
replays the engine, checks validity first (default replay must match logged
click, flags and count capped at 2 on every frame), then compares
`PINCH_ARMED_S = 1.0` against default: supported only if T2+T4 presses fall
by at least 80% and T1 loses at most 10% of N (at least 1 press tolerance).
One session of about 8 minutes is thin; the result is descriptive only and
nothing is adopted automatically. Commands:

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

**Session C run (2026-12-24 16:59–17:07 IST; one session, descriptive only;
pre-registered analysis; offline report).** Files (epoch 1798111760):
`live_1798111760.npz` 4,010,648 B complete (`partial=False`, 14525 frames,
483.80 s, 30.0 fps); `live_1798111760_partial.npz` 4,010,038 B is the leftover
partial; `cues_1798111760.json` 2310 B complete (script_version 3, 4 blocks,
answer `n=40`, status answered); `hypr_1798111759.log` 3713 B complete (84
events, `# stopped 1798112245.565`); `cursor_1798111759.csv` 245,915 B, 9718
samples; `marks_1798111760.txt` 30 B (2 marks); no `marks_errors.log`.
`marks_fallback.txt` has 3 lines: two old (Dec 23) and one at 16:58:24 IST,
56 s before the session start, so that press found no running session. The
marks epoch equals the live epoch. Cues span 1798111760.42–1798112244.34; log
span 1798111760.37–1798112244.17; cursor 1798111759.57–1798112245.41; hypr
1798111760.43–1798112245.57; all cues are inside the log. Clock accuracy: one
frame gap (p50 32.4 ms, p95 36.8 ms) plus logger-init to first-frame delay
(not stored). The user notes stayed placeholders ("don't remember"); N = 40 is
taken from the cue JSON, and the notification text, mark count, sensitivity
feel and real-touchpad use were not recalled. Libinput logger was run
(`~/libinput_sessionC.txt`). `analyse_live.py` replay validity: 0 count
mismatches (cap 2), 0 click, 0 flag — VALID.

- T1 CLICK (122.0 s, 3664 frames; 50 runs, 50 touch-downs, 50 lifts): 47
  presses vs N = 40 (+7). Durations min 62.8 / p50 268.1 / max 2899.2 ms; index
  flag ON at 5/47; pinch latched at a count-0 touch-down in 29/47; all 47 at
  n_hands 1, hand_i 0, count 1 (flags 1000 for the 5 index presses, 0000 for
  the other 42). Detection 61.3%, rejected 4.3%, lost 34.4%. wrist v
  p5/p50/p95 = 0.750/0.786/0.834; fingertip v 0.655/0.698/0.760 (n=2247
  accepted frames). Cursor steps >100 px: 11 -> v2 contact 0, Hyprland event 2,
  unexplained 9. fps 30.0; gaps p50 32.5, p95 36.9, max 39.6 ms, none >100 ms.
- T2 NO-CLICK (120.0 s, 3604 frames; 29 runs): 6 presses (3.00/min);
  durations 64.3 / 364.6 / 2364.4 ms; index ON 1/6; latch at count-0
  touch-down 5/6; all n_hands 1, hand_i 0, count 1 (flags 1000 once, 0000 five
  times). Contact lifts 28 (13.99/min). Detection 84.2%, rejected 2.4%, lost
  13.4%. wrist v 0.472/0.761/0.863; fingertip v 0.339/0.640/0.820 (n=3034).
  Steps >100 px: 10 -> 0 / 0 / 10. fps 30.0; gaps p50 32.5, p95 36.8, max
  38.8 ms, none >100 ms.
- T3 NATURAL (180.1 s, 5405 frames; 34 runs): 2 marks, both in T3 (log t
  336.15 and 337.62 s). Events before each mark (3.0 s window): mark 1 -
  lift, press, release, touch-down (3 occurrences each), count-change 1; mark
  2 - lift, release, touch-down, press (1 each). Ranks: lift/press/release/
  touch-down 2/2 marks (3 occurrences), count-change 1/2 (1), hand-switch,
  outlier-cursor-step and rejected-frames 0. Presses 15 (5.00/min); durations
  30.6 / 399.7 / 3927.1 ms; index ON 2/15; latch 10/15. Detection 53.5%,
  rejected 0.5%, lost 46.0%. wrist v 0.556/0.778/0.866; fingertip v
  0.408/0.676/0.804 (n=2889). Steps >100 px: 24 -> 0 / 0 / 24. fps 30.0; max
  gap 45.3 ms, none >100 ms.
- T4 REST (47.0 s, 1347 frames): one 0.43 s phantom contact run at 440.70 s
  with count 2 (flags 1100, n_hands 1, hand_i 0, Left, 14 contact frames),
  1 touch-down, 0 presses, in a window where detection was 1.6% (rejected
  0.0%, lost 98.4%). Phantom by definition. wrist v 0.758/0.776/0.810;
  fingertip v 0.583/0.601/0.696 (n=21). Steps >100 px: 1 -> 0 / 1 / 0. fps
  30.0; max gap 41.2 ms.

**Session C candidate rule (replay only; pre-registered).** `replay_armed.py`:
validity at `PINCH_ARMED_S = 0` VALID (0 count mismatches cap 2, 0 click, 0
flag). At `PINCH_ARMED_S = 1.0`: T1 47 -> 27 (lost 20; N 40; allowed loss 4.0
-> fails), T2 6 -> 5, T3 15 -> 10, T4 0 -> 0. T2+T4 pooled 6 -> 5, removed 1
(16.7%; needs >= 80% -> fails). Verdict as written: **NOT SUPPORTED**. Nothing
adopted; `PINCH_ARMED_S` stays 0 (off). Decision: the index flag is not a
usable discriminator for the user's clicks, because many intended presses
start with it off (in T1 only 5 of 47 presses had the flag ON), and the rule
would have removed 20 of the 47 T1 presses against a typed N of 40. Limits: N
is the user's typed count, not ground truth (the default replay already has 47
T1 presses vs N 40); T2 has only 6 presses; the rule changes only pinch starts
from count 0, so it cannot remove a press made while count > 0; T3 presses are
outside the support rule; one session is thin; the latch comes from replay.
The numbers cannot show which of the 47 T1 presses beyond N were unintended.

**Session C sensitivity and jitter (report only).** T2 cursor steps (n=2401):
p50 0.00, p95 7.28, p99 45.10, max 277.95 px. Session A whole log (n=12048):
0.00 / 3.16 / 26.21 / 387.74 px. Trial v2 HOLD STILL (n=1275): p95 1.00, max
33.14 px (p50/p99 not printed). T2 rest jitter (n=1, hand speed <0.05 ROI/s):
186 frames, contact jitter p50 0.023 / p95 0.264 / max 0.752 mm; in the 8
HOLD-like stretches of >=5 frames (146 frames): contact jitter n=138 p50 0.017
/ p95 0.132 / max 0.482 mm; cursor steps in those time spans n=93 p50 0.00 /
p95 5.21 / max 12.08 px. Scaling estimate at sensitivity 0.3 = 1.8x (Trial v2
HOLD STILL p95 1.00 -> 1.80 px, max 33.14 -> 59.65 px); observed T2 rest
cursor p95 5.21 px is above that estimate. Limits: T2 was not a HOLD STILL
block and includes pointer moves and real-touchpad input; only one rest stretch
is >=2 s (181.28–183.81 s); T2 vs session A differs in activity and device
mix. No adoption.

**Session C cursor jumps and libinput (report only).** `~/libinput_sessionC.txt`
1,028,096 B, 12,507 lines, ends mid-line at +874.860 s; covers the whole
session; 83 unparsed/partial lines. Device table: 13 devices including event9
ELAN07D5 Touchpad, event8 ELAN07D5 Mouse and event20 CamPad Virtual Touchpad
(added at log t 2.4 s). Alignment: campad press wall = 1798111425.244 +
libinput relative time; 68/68 presses matched within 0.15 s, residual p50 0.0 /
p95 5.5 / max 13.8 ms. event20 produced 4235 events (2753 scroll-finger, 1346
motion, 136 button), log time 2.4–441.2 s. Real touchpad event9 produced 4287
events inside the session (2589 motion, 1656 scroll-finger, 42 button); event8
none. Of the 49 cursor steps >100 px: 43 have event9 events within ±0.2 s, 4
have event20 events only (t = 46.747, 172.396, 405.048, 405.398 s), 2 have no
event (124.646, 416.797 s). Three of the 49 are outside block windows
(122.296, 124.596, 124.646 s); the 46 in-block steps are 3 Hyprland (also
with event9), 0 contact and 43 unexplained. Of those 43 unexplained in-block
steps, 38 had real-touchpad event9 events, 4 had event20 only and 1 had none:
the v2 rule uses only campad frames and Hyprland events, so it calls
real-touchpad moves unexplained. The cursor file alone cannot separate which
device moved the pointer; libinput can, but only with a ±0.2 s window and
overlapping devices. The class name in the v2 table is therefore "not campad
(device not identified)". Session A and the Dec 22 partial log have no libinput
file, so their steps in that class cannot be split by device.

**Session C press duration and PINCH_MIN_HOLD_S (pre-registered 2026-12-24
17:18 IST; offline, replay only; one session, descriptive only).** Default
replay VALID (0 count mismatches cap 2, 0 click, 0 flag). Presses and durations:
T1 47 (p50 268 ms; shorter than 0.12 / 0.20 / 0.30 s: 7 / 11 / 29), T2 6 (365
ms; 1 / 1 / 3), T3 15 (400 ms; 6 / 6 / 7), T4 0. Release causes: T1 contact
lifted 36, pinch released 11; T2 5 / 1; T3 5 / 10. Likely candidates for the 7
T1 excess presses (shortest 7 T1 presses; inferred, N is a typed count): t =
49.566, 49.398, 39.570, 49.730, 49.198, 19.784, 74.012 s; durations 62.8, 67.1,
67.8, 68.2, 68.8, 98.7, 100.9 ms; all inside a run, no count-0 latch, cause
pinch released; 3 had the index flag ON. Support rule: remove at least 50% of
T2+T4 presses AND keep T1 presses >= 0.90 * N - 1 = 35, validity first.

- `PINCH_MIN_HOLD_S = 0.12 s`: T1 47 -> 30 (fails), T2 5, T4 0; T2+T4 6 -> 5,
  removed 1 (16.7%, fails); added latency p50 68.1 / p95 135.8 / max 366.2 ms ->
  NOT SUPPORTED.
- `0.20 s`: T1 47 -> 20 (fails), T2 4, T4 0; T2+T4 6 -> 4, removed 2 (33.3%,
  fails); latency 164.3 / 231.5 / 434.2 ms -> NOT SUPPORTED.
- `0.30 s`: T1 47 -> 15 (fails), T2 3, T4 0; T2+T4 6 -> 3, removed 3 (50.0%,
  passes the removal part); latency 264.2 / 332.7 / 567.1 ms -> NOT SUPPORTED.

Nothing adopted; `PINCH_MIN_HOLD_S` stays 0. The delay applies to every
intended click, and a drag start is delayed by the same amount. From the code:
a pinch that ends before the hold sets `pinched = False`; `click` is computed
per frame and never latched, and the pad writes BTN_LEFT 0, so it produces no
press at all, not a stuck press. Descriptive replays (no intended counts): Dec
22 partial VALID, 96 presses -> 81 / 66 / 53 at 0.12 / 0.20 / 0.30 s, removed
15 / 30 / 43, latency p50 68.1 / 164.0 / 267.1 ms; session A VALID, 28 presses
-> 19 / 15 / 12, removed 9 / 13 / 16, latency p50 67.9 / 167.6 / 264.2 ms.

**Session C press duration vs pinch duration (offline, report only).** Default
replay VALID. A press is a click run. The pinch state that triggers it starts
at a latch frame L (pinch False -> True) and ends at E. Click ON starts only
when `pinched` is true and the contact count is 1: 0 frames after the latch
inside a run, and 2 frames (about 67 ms) after it from count 0, because the
count needs STABLE_FRAMES = 3 frames. After the pinch ends, click stays ON
until a hold path lets it fall: count debounce (STABLE_FRAMES = 3; 2-4 frames,
about 67 ms), the MIN_CONTACT_S = 0.25 s rule (a 1-contact run cannot lift
sooner than 250 ms after touch-down; up to 5 more frames), or LOST_FRAMES = 8
on hand loss (about 265 ms). T1: click p50 268.1 ms against pinch-state p50
169.0 ms; 120 held-beyond frames (74 count debounce, 46 MIN_CONTACT_S); 36 of
47 presses have the click outlive the pinch, outlive of the last pinch p50
67.8 ms, max 235.9 ms. One T1 click run (t = 64.354 s, 2899.2 ms) spans two
pinch intervals (first pinch 199.0 ms; the second pinch keeps the click
down). So PINCH_MIN_HOLD_S removed more presses than the count of short
clicks: it measures the pinch hold from pinch start, not the click duration.
T2: 6 presses, click p50 364.6 ms, pinch p50 364.5 ms; 18 held frames (10
debounce, 7 hand lost, 1 MIN_CONTACT_S); outlive p50 68.4, max 300.2 ms. T3:
15 presses, click p50 399.7 ms, pinch p50 394.8 ms; 14 held frames (all
debounce); outlive max 68.8 ms. T4: 0 presses. At every release frame the
pinch was already OFF (0 of 68 presses have pinch ON at the release frame). Of
the 36 T1 releases whose release frame has count 0 ("contact lifted"), all 36
had pinch OFF: the click stays down until the contact lifts although the
pinch is already over. Worst outlive-last-pinch cases: t = 214.488 s (T2,
300.2 ms, 7 hand-lost frames + 2 debounce), t = 45.035 s (T1, 235.9 ms), t =
47.233 s (T1, 231.9 ms; 2 debounce + 5 MIN_CONTACT_S). All pinch intervals by
block (block of pinch start): T1 52 intervals p50 167.9 ms, p95 1586.9 ms, 10
over 500 ms; T2 7 intervals p50 268.0 ms, p95 1622.2 ms, 1 over 500 ms; T3 16
intervals p50 313.7 ms, p95 2382.8 ms, 6 over 500 ms; T4 0. T1 pinch durations
look shorter than T2/T3, but T2 has only 7 intervals and T4 has none.

**Session C pinch ratio at the trigger frames (pre-registered 2026-12-24
17:33 IST; descriptive).** Trigger frames = L-1 and L (pinch latch frame).
min trigger ratio = min of the two; min during press = min logged pinch over
click-True frames. T1 (n=47): min trigger p5/p50/p95 = 0.126 / 0.162 / 0.208;
min during press 0.117 / 0.165 / 0.229. T2 (n=6): 0.089 / 0.192 / 0.226;
0.028 / 0.179 / 0.237. T3 (n=15): 0.084 / 0.166 / 0.210; 0.012 / 0.132 /
0.300. T4 (0). T2 presses (t, click ms, min trigger, min press): 164.822,
364.6, 0.0763, 0.0303; 179.977, 64.3, 0.2226, 0.2451; 210.123, 265.0, 0.1265,
0.1560; 214.488, 2364.4, 0.1836, 0.2105; 242.299, 267.6, 0.2009, 0.2009;
254.126, 432.0, 0.2267, 0.0265. T1 shortest seven (t, click ms, min trigger,
min press): 49.566, 62.8, 0.1751, 0.1751; 49.398, 67.1, 0.1738, 0.1738;
39.570, 67.8, 0.2268, 0.2299; 49.730, 68.2, 0.1769, 0.1769; 49.198, 68.8,
0.1779, 0.1779; 19.784, 98.7, 0.2097, 0.1803; 74.012, 100.9, 0.1622, 0.1622.
Descriptive extras (median min trigger / min during press): Dec 22 partial
(96 presses, VALID) 0.164 / 0.109; session A (28 presses, VALID) 0.128 /
0.126. T2 has 6 presses and nothing here is a test.

**R5 and RP3 replays (pre-registered 2026-12-24 17:35 IST; replay only; one
session, descriptive).** Default replay VALID on session C (0 count
mismatches cap 2, 0 click, 0 flag), Dec 22 partial and session A. Session C
(68 presses):
- R5 (`PINCH_ON = 0.20`, `PINCH_OFF = 0.35`): T1 47 -> 38 (threshold 35,
  passes); T2 6 -> 3; T4 0 -> 0; T2+T4 6 -> 3, removed 3 (50.0%, passes) ->
  SUPPORTED by the pre-registered rule on this one session ("worth testing
  again"; nothing adopted). Burst 49.15-49.75 s before: 49.198 (68.8 ms),
  49.398 (67.1), 49.566 (62.8), 49.730 (68.2); after: 49.198 kept (68.8 ms),
  49.566 kept (62.8 ms); 49.398 and 49.730 removed.
- RP3 (`PINCH_RELEASE_FRAMES = 3`): presses 68 -> 68; re-presses gap < 0.5 s
  30 -> 28, fall 6.7% (need 70%) fails; T1 47 -> 46, outside 38-43 fails;
  added release latency p50 67.3 / p95 399.7 ms (n=63 matched, max 4027.1),
  T1 p50 66.7 / p95 399.7 (n=43); T1 presses > 500 ms: 10 checked, 1 bad:
  t = 11.955 s cut (missing), fails -> NOT SUPPORTED. Burst after: 49.198
  click 131.2 ms, 49.398 click 466.8 ms; 49.566 and 49.730 removed.
- Descriptive (no intended counts): Dec 22 partial (VALID, 96 presses): R5
  96 -> 74 (removed 22); RP3 96 -> 83, re-presses 26 -> 17, release latency
  p50 68.1 / p95 3995.9 ms. Session A (VALID, 28 presses): R5 28 -> 24; RP3
  28 -> 27, re-presses 4 -> 1, latency p50 68.3 / p95 468.5 ms.
One session can show no more than "worth testing again". R5 and RP3 were
registered for replay on session D (amendment 2026-12-24 17:37 IST). After
session C, RP3 is dropped from further testing. R5 stays "worth testing
again" only: it is supported only at the bar (3 of 6 = 50.0%; one press
different would fail), and T1 47 -> 38 against N = 40 (9 removed) means some
intended presses are probably lost. `PINCH_ON` stays 0.24 unless R5 passes on
C and D under the registered rule and the user says OK.

**The 49.2-49.7 s burst (step 1 follow-up; descriptive).** Four presses of
62.8-68.8 ms (2 frames at 30 fps), about 0.17 s apart, trigger ratios
0.174-0.178. "Release flicker" is NOT established: deliberate rapid clicking
is equally consistent with these four presses. Both explanations fit.
Shortest click the engine can emit (from the code): 1 frame, about 30-36 ms
at 30 fps; examples in session C: t = 343.631 s (35.8 ms) and t = 404.958 s
(30.6 ms). Click ON needs `pinched and n == 1`; the pinch latches only after
2 `ok` frames (`pinch_frames >= 2`) and releases at once when pinch > 0.35
(`PINCH_OFF`) or another finger flag is ON (`PINCH_RELEASE_FRAMES = 1`). A
1-frame click happens when the frame after the latch already releases. In the
burst the contact count stays 1 (click = pinch state), and the first frame
after the latch still has pinch 0.221 / 0.273 / 0.219 / 0.203 (below 0.35), so
release waits one more frame: all four are 2 frames (the latch frame plus one
hysteresis frame), not an absolute minimum.

**CLICK_FOLLOWS_PINCH (pre-registered 2026-12-24 22:12 IST; replay only;
one session, nothing adopted).** From the code, the paths that return the
held last output and carry the last click value (True if the last output was
a click) are: hand a brief dropout (`lm is None`, `lost < LOST_FRAMES`); hand
lost and too young (`lm is None`, `lost >= LOST_FRAMES`, `active` and
`t - last_add_t < MIN_CONTACT_S`); `PREFIX_ONLY` reject (default off); count
debounce while undecided; `MIN_CONTACT_S` deferral; and the touchdown gate
returns when `active == 0` (normally click False there). The candidate adds
`CLICK_FOLLOWS_PINCH` (default False) in `campad.py`: with a tracked hand
(`lm is not None`) and pinch False, click is False at once even if contacts
are held. The hand-loss hold is unchanged; contact positions and counts are
unchanged; the masked False is stored in `last_out` so a stale True cannot
come back later.
- Session C (VALID; 0 count cap 2, 0 click, 0 flag): default 68 -> candidate
  69 presses; tracked-hand presses 67/67 (100.0%) outlive pinch by <= 1 frame
  (all 0 frames); 1 press with a hand-loss frame also had 0 frames; no press
  removed (missing press starts 0); T2 6 -> 6 and T4 0 -> 0 unchanged. One
  split: t = 64.354 s default 2899.2 ms, 2 runs, gap 100 ms at 64.489 s. T1
  47 -> 48, outside N-2..N+3 = 38..43. Presses > 500 ms: 17 checked, 1 split
  (64.354 s) -> condition (iv) fails. SUPPORTED: no (no long split + T1 range
  fail; the outlive and no-removal checks pass).
- Dec 22 partial (VALID, no TASKS cues, descriptive): 96 -> 106 presses
  (+10); tracked-hand 96/96 (100.0%) outlive 0 frames; 0 removed; 9 splits
  (t = 69.417, 184.305, 186.936, 190.169, 202.061 [3 runs], 426.044, 426.875,
  428.808, 460.286 s); presses > 500 ms: 43 checked, 6 split. Descriptive
  only, no support verdict.
- Session A (VALID, descriptive): 28 -> 30 presses (+2); tracked-hand 26/26
  (100.0%) outlive 0 frames; 2 presses with a hand-loss frame had 0 frames;
  0 removed; 1 split at t = 181.639 s (default 467.9 ms, 3 runs, gaps 64 and
  63 ms); presses > 500 ms: 11 checked, 0 split. Descriptive only.
- Unit tests (pinch end during count debounce -> click False same frame; hand
  lost unchanged; pinch end during MIN_CONTACT_S -> click False and contact
  held; long drag not split) pass, with 8 replay tests. Adopted by nobody.

**Session D (repeat of session C; pre-registered 2026-12-24 17:24 IST; amended
17:37 IST with R5/RP3 and 22:20 IST final with T5, RP3 dropped; built and run;
results above).** TASKS script version 4 keeps T1-T4 in the registered order and
appends T5 DOUBLE-CLICK: a 10 s GET READY phase ("Double-click 10 times: two
quick clicks each, about 3 s between doubles. Count your doubles.") then a
60 s DOUBLE-CLICK phase, then the typed prompt "How many double-clicks did
you make?" with 60 s to answer (same typed-N mechanism as T1). Intended T5
presses = 2 x N5; N5 is typed, not truth. The T5 press window is the 60 s
task phase plus the 2 s reaction; the GET READY phase is excluded. Session
plan length: 535 s of cue time (8 min 55 s) plus up to 60 s for each typed
prompt = maximum 655 s (10 min 55 s). The optional `--libinput-log PATH`
(default off) never runs sudo: it prints the exact command `sudo libinput
debug-events > PATH 2>&1`, and checks that the file exists and grew; if not,
it reports MISSING or did not grow and exits non-zero. Primary question: does
session C's pattern repeat (T1 presses - N > 0, T2 presses > 0, at least one
T4 contact or press), descriptive only. Candidates on D: R5 (`PINCH_ON =
0.20`; base rule unchanged AND T5 presses >= 0.90*(2*N5) - 1);
`PINCH_MIN_HOLD_S` 0.12/0.20/0.30 (base rule + the same T5 rule);
CLICK_FOLLOWS_PINCH (Step 2 rules + no T5 press lost and pair count not
lower); RP3 is dropped. T5 metrics: presses vs 2 x N5, pairs (gap < 0.6 s)
vs N5, extra and missing presses, press durations, per-press pinch trigger
ratio. R5 has no T5 data for C, so it can be at most "supported on D, passed
C"; "supported on two sessions" needs the same candidate to pass on C and D
with nothing changed. `PINCH_ON` stays 0.24 unless R5 passes on C and D and
the user says OK. Nothing is adopted automatically. Commands:

```bash
# in another terminal first (needs sudo; run_trial never runs it):
sudo libinput debug-events > ~/libinput_sessionD.txt 2>&1
# launch session D:
.venv/bin/python run_trial.py --script TASKS --note "SESSION-D: task-structured repeat" \
  --libinput-log ~/libinput_sessionD.txt
# after the run, replace <epoch> with the epoch from run_trial output:
.venv/bin/python analyse_live.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json \
  --marks ~/.local/share/campad/recordings/marks_<epoch>.txt \
  --hypr-events ~/.local/share/campad/recordings/hypr_<epoch>.log \
  --cursor ~/.local/share/campad/recordings/cursor_<epoch>.csv
.venv/bin/python replay_armed.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json --seconds 1.0
.venv/bin/python replay_min_hold.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json
.venv/bin/python replay_r5_rp3.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json
.venv/bin/python replay_click_follows.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json
.venv/bin/python replay_t5.py ~/.local/share/campad/recordings/live_<epoch>.npz \
  --cues ~/.local/share/campad/recordings/cues_<epoch>.json
```

**Session D run (2026-12-24 22:37–22:46 IST; two sessions, one person; one
session, descriptive only; pre-registered analysis; offline report).** Files
(epoch 1798132042): `live_1798132042.npz` 4,207,492 B complete
(`partial=False`, 16318 frames, 543.53 s, 30.0 fps);
`live_1798132042_partial.npz` 4,207,019 B is the leftover partial;
`cues_1798132042.json` 3360 B complete (script_version 4, 5 cues; T1 answer
`n=20` answered, T5 answer `n=20` answered); `hypr_1798132041.log` 14,268 B
complete (324 lines, `# stopped 1798132587.147`); `cursor_1798132041.csv`
268,963 B, 10,902 samples; **no `marks_1798132042.txt`** (T3 marks cannot be
evaluated; `marks_fallback.txt` has no line in the session window); no
`marks_errors.log`. The user notes stayed placeholders ("don't remember").
Cue times 1798132042.71–1798132586.35; log span 1798132042.63–1798132586.16;
cursor 1798132041.96–1798132587.01; hypr 1798132042.72–1798132587.15. All
block windows are inside the log: T1 0.08–122.12 s, T2 124.94–244.97 s, T3
244.97–425.01 s, T4 425.01–470.03 s, T5 480.06–542.07 s (the 10 s GET READY
phase 470.0–480.0 s is excluded). The last T5 answer was saved 0.19 s after
the last log frame. Clock accuracy: one frame gap (p50 32.3 ms, p95 36.7 ms,
max 39.2 ms, none > 100 ms) plus logger-init to first-frame delay (not
stored). Libinput logger `~/libinput_sessionD.txt` exists and covers the
session; it is still running and growing after the session (1,439,666 B at
22:56 IST, tail +1124.9 s; ask before deleting). Alignment: campad press wall
= 1798132033.592 + libinput relative time; 55/55 presses matched within
0.15 s, residual abs p50 1.8 ms, p95 4.0 ms, max 8.8 ms. Replay validity:
0 count mismatches (cap 2), 0 click, 0 flag — VALID.

- T1 CLICK (122.0 s, 3664 frames; 20 runs, 20 touch-downs, 20 lifts): 20
  presses vs N = 20 (+0). Durations min 231.9 / p50 268.6 / max 765.0 ms;
  index flag ON 1/20; pinch latched at a count-0 touch-down 18/20; all 20 at
  n_hands 1, hand_i 0, count 1 (flags 1000 once, 0000 19 times). Detection
  19.5%, rejected 0.0%, lost 80.5%. wrist v p5/p50/p95 = 0.712/0.730/0.740
  (n=715 accepted frames).
- T2 NO-CLICK (120.0 s, 3604 frames; 25 runs): 8 presses (4.00/min);
  durations min 167.2 / p50 269.0 / max 1400.6 ms; index ON 1/8; latch at
  count-0 touch-down 7/8; all n_hands 1, hand_i 0, count 1 (flags 1000 once,
  0000 7 times). Contact lifts 24 (12.00/min). Detection 88.5%, rejected
  2.1%, lost 9.5%. wrist v 0.711/0.775/0.980 (n=3189).
- T3 NATURAL (180.0 s, 5404 frames; 35 runs): 17 presses (5.67/min);
  durations min 35.9 / p50 499.4 / max 2832.0 ms; index ON 1/17; latch 10/17;
  all n_hands 1, hand_i 0, count 1. T3 marks: marks file missing, cannot be
  evaluated. Detection 78.5%, rejected 3.3%, lost 18.3%. wrist v
  0.710/0.771/0.880 (n=4240).
- T4 REST (45.0 s, 1352 frames): 0 runs, 0 touch-downs, 0 presses. Detection
  5.0%, rejected 0.1%, lost 94.9%. wrist v 0.765/0.772/0.814 (n=68).
- T5 DOUBLE-CLICK (60 s task phase + 2 s reaction = 62.0 s, 1862 frames; 5
  runs): 5 presses (4.84/min); N5 = 20 typed (not truth); intended 2 x N5 =
  40; extra 0, missing 35; pairs (press gap < 0.6 s) = 0 vs N5 = 20;
  durations min 299.4 / p50 863.7 / max 8265.3 ms; index ON 0/5; latch at
  count-0 touch-down 5/5; all n_hands 1, hand_i 0, count 1 (flags 0000).
  Per-press min pinch trigger ratio: 0.1577, 0.1411, 0.1354, 0.1314, 0.1373
  (min 0.1314 / p50 0.1373 / max 0.1577). Five more presses at t = 475.839,
  476.773, 477.940, 478.704, 479.505 s fall in the GET READY phase and are
  outside the T5 window by rule. Detection 22.7%, rejected 0.2%, lost 77.1%.
  wrist v 0.746/0.779/0.785 (n=423).

Candidate verdicts on session D, as written (all replays VALID):

- PINCH_ARMED_S = 1.0: T1 20 -> 2 (lost 18, allowed 2.0, fails); T2 8 -> 5;
  T3 17 -> 8; T4 0 -> 0; T5 5 -> 0. T2+T4 pooled 8 -> 5, removed 3 (37.5%;
  needs >= 80%, fails). Verdict: NOT SUPPORTED.
- PINCH_MIN_HOLD_S = 0.12 s: T1 20 -> 17 (threshold 17.0, passes), T2 5,
  T4 0; T2+T4 8 -> 5, removed 3 (37.5%, fails); T5 5 -> 5 (threshold 35,
  fails); added latency p50 68.1 / p95 132.0 / max 267.9 ms. Verdict: NOT
  SUPPORTED.
- 0.20 s: T1 20 -> 6 (fails), T2 4, T4 0; T2+T4 8 -> 4, removed 4 (50.0%,
  passes); T5 5 -> 5 (fails); latency p50 163.7 / p95 231.7 / max 368.7 ms.
  Verdict: NOT SUPPORTED.
- 0.30 s: T1 20 -> 3 (fails), T2 3, T4 0; T2+T4 8 -> 3, removed 5 (62.5%,
  passes); T5 5 -> 3 (fails); latency p50 267.6 / p95 331.5 / max 331.7 ms.
  Verdict: NOT SUPPORTED.
- R5 (`PINCH_ON = 0.20`, `PINCH_OFF = 0.35`): base rule passes: T1 20 -> 20
  (threshold 17.0, passes); T2 8 -> 4; T4 0 -> 0; T2+T4 8 -> 4, removed 4
  (50.0%, passes). T5 rule fails: 5 T5 presses against >= 0.90*(2*N5) - 1 =
  35.0 (N5 = 20 typed). Under the final pre-registration (T5 rule added before
  the run), R5 is NOT SUPPORTED on session D. It passed the session C rule
  only (C had no T5), so it is not "supported on two sessions"; `PINCH_ON`
  stays 0.24.
- CLICK_FOLLOWS_PINCH: default 55 -> candidate 58 presses (removed 0, added
  3 via splits). (i) tracked-hand presses 53/53 (100.0%) outlive pinch by <= 1
  frame (all 0 frames); 2 presses with a hand-loss frame also 0 frames.
  (ii) no press removed (missing press starts 0). (iii) 2 splits, T1 20 -> 20
  (in N-2..N+3 = 18..23). (iv) presses > 500 ms: 15 checked, 1 split (t =
  339.865 s) -> fails. (v) T2 8 -> 8, T4 0 -> 0 unchanged. T5 rule: no T5
  press lost (5 -> 5) and pair count not lower (0 -> 0) -> passes. Registered
  verdict: NOT SUPPORTED (criterion (iv) fails). Not supported on C or D.
- RP3 is dropped and was not evaluated. No candidate is "supported on two
  sessions".

Breakdown for CLICK_FOLLOWS_PINCH (report only; no rule changed): 0 splits
inside T5 (no double-click pair was merged; T5 has 5 presses, 0 pairs, and
the candidate also has 5 presses and 0 pairs). Splits of long presses
elsewhere: 2, both in T3 NATURAL: t = 336.433 s (default 300.3 ms, 2 runs,
gap 100 ms at 336.469 s) and t = 339.865 s (default 631.4 ms, 3 runs, gaps
100 ms at 339.898 s and 68 ms at 340.266 s). Both gaps are pinch flickers:
pinch ratio rises above PINCH_OFF 0.35 (0.533/0.502 and 0.512/0.478 etc.) for
1–2 frames while count stays 1. Criterion (iv) checks only presses > 500 ms
and cannot tell an intended split (two presses the default merged) from an
unintended split (a drag broken by a pinch flicker).

Does session C's pattern repeat on D? No. Conditions: T1 presses - N > 0: D
0 (no), C +7 (yes); T2 presses > 0: D 8 (4.00/min, yes), C 6 (3.00/min, yes);
at least one T4 contact or press: D 0 contacts and 0 presses (no), C one
0.43 s contact run (count 2, 1 touch-down, 0 presses) at 440.70 s (yes). So
D meets 1 of 3 conditions and C met 3 of 3. Per-block comparison (D vs C):

- T1: D presses 20 vs N 20 (+0); detection/rejected/lost 19.5/0.0/80.5;
  wrist v p5/p50/p95 0.712/0.730/0.740. C: 47 vs 40 (+7); 61.3/4.3/34.4;
  0.750/0.786/0.834.
- T2: D 4.00 presses/min (8), lifts 12.00/min (24), 88.5/2.1/9.5, wrist
  0.711/0.775/0.980. C: 3.00/min (6), lifts 13.99/min (28), 84.2/2.4/13.4,
  wrist 0.472/0.761/0.863.
- T3: D 5.67 presses/min (17), 78.5/3.3/18.3, wrist 0.710/0.771/0.880. C:
  5.00/min (15), 53.5/0.5/46.0, wrist 0.556/0.778/0.866.
- T4: D 0 presses, 0 contacts, 5.0/0.1/94.9, wrist 0.765/0.772/0.814. C: 0
  presses, 1 contact, 1.6/0.0/98.4, wrist 0.758/0.776/0.810.
- T5: D 5 presses (4.84/min), 0 pairs vs N5 20, detection/rejected/lost
  22.7/0.2/77.1, wrist 0.746/0.779/0.785. C: no T5.

Practice and fatigue: T5 is last; it had only 5 campad presses (4.84/min) and
77.1% lost, while the physical touchpad event9 buttons appear at 497–542 s;
T1 (first) also had 80.5% lost, so practice/fatigue cannot be separated from
tracking loss and touchpad use.

Cursor jumps and libinput (report only). Cursor steps p50 0.00 / p95 18.60 /
p99 70.04 / max 450.18 px. Steps over 100 px: 67 whole log. Within ±0.2 s of
each step, pointer events came from event9 ELAN07D5 Touchpad only for 54
steps, event20 CamPad Virtual Touchpad only for 9 steps, and no pointer event
for 4 steps; no step had both devices within ±0.2 s. Per block: T1 15 (all
event9), T2 6 (4 event9, 2 event20), T3 27 (19 event9, 6 event20, 2 none),
T4 3 (2 event9, 1 none), T5 14 (12 event9, 1 event20, 1 none), outside 2
(event9). event20-only steps: t = 231.631, 231.682, 259.481, 259.731,
259.781, 259.832, 259.931, 341.981, 494.382 s. No-event steps: t = 254.581,
346.831, 453.281, 512.681 s. Devices in the session window: event20 CamPad
Virtual Touchpad (110 POINTER_BUTTON = 55 press + 55 release, 1893 motion,
1132 scroll-finger, pinch 2/218/2, hold 102/113; log time 1.57–494.39 s);
event9 ELAN07D5 Touchpad (2586 motion, 611 scroll-finger, 35 POINTER_BUTTON
= 17 pressed + 18 released, 1359 swipe-update, 54/62 swipe begin/end,
83/85 hold, pinch 3/44/3); event4 keyboard 10 keys; event8 ELAN07D5 Mouse 0.
event9 (the physical touchpad) had pointer events in every block, including
button events in T1 (5 pressed), T2 (2), T3 (2) and T5 (8); the user notes
are placeholders. The cursor file alone has only wall time, x and y: it
cannot separate which device moved the pointer (campad virtual touchpad,
physical ELAN touchpad, or another device), nor a deliberate pointer move
from a physical-touchpad gesture or campad contact drift. Libinput names a
device only inside the ±0.2 s window; overlapping devices or a step with no
event nearby cannot be attributed to one device.

**Session D follow-up (2026-12-25, offline only; report only; notes: don't
remember).** Pre-registrations added to `trial_criteria.md` before computation:
"Lost-hand in click blocks study" (13:35 IST) and "Click-pose placement test"
(13:36 IST). All typed numbers are typed, not truth. Logs:
`sessionD_1798132042_analysis/` (`step1_libinput.log`, `step2_lost.log`,
`step3_*`, `step4_stray.log`, `step5_pinch_click.log`, `step6_tests.log`).

**Step 1 - Libinput ground truth (report only).** The libinput files for C
and D were deleted by the user; only
`~/.local/share/campad/recordings/sessionD_window_pointer_only.txt` remains
(mode 600, in the recordings folder, outside git). The full-file numbers
below were read before deletion. Full session D libinput file
`~/libinput_sessionD.txt` (stopped; 3,546,369 B, mtime 2026-12-25 13:29:54):
alignment base 1798132033.590 (campad press wall = base + libinput relative
time); 55/55 event20 presses matched 1:1 to campad log presses within 0.15 s
(residual p50 0.0, p95 2.2, max 7.0 ms); event8 Mouse 0; event9 physical
touchpad 17 presses. Session C alignment base 1798111425.244; 68/68 matched
(p50 0.0, p95 5.5, max 13.8 ms).

| Block | C typed N (typed) | C ev20 | C ev9 | C sum | D typed (typed) | D ev20 | D ev9 | D sum |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| T1 CLICK | 40 | 47 | 4 | 51 | 20 (N) | 20 | 5 | 25 |
| T2 NO-CLICK |  | 6 | 6 | 12 |  | 8 | 3 | 11 |
| T3 NATURAL |  | 15 | 9 | 24 |  | 17 | 2 | 19 |
| T4 REST |  | 0 | 0 | 0 |  | 0 | 0 | 0 |
| T5 GET READY |  |  |  |  |  | 5 | 0 | 5 |
| T5 DOUBLE-CLICK |  |  |  |  | 20 (N5) | 5 | 7 | 12 |
| TOTAL |  | 68 | 19 | 87 |  | 55 | 17 | 72 |

All 55 D and 68 C event20 presses fall inside a block window; none outside.
The 5 D presses at 475.838-479.506 s are in T5 GET READY (470.05-480.05 s log
time), so they are not in the T5 DOUBLE-CLICK window and are excluded from
T5. The T5 event9 presses are 497.478, 502.999, 504.181, 504.969, 509.032,
520.532 and 525.274 s (7 in T5 DOUBLE-CLICK); 541.954 s is after the T5 end
(483.9-540.1 s window), in the answer prompt. Typed N in D T1 (20) matches
event20 only (20), not event9 (5) and not the sum (25); in C T1 typed 40 is
nearest event20 (47), not event9 (4) or the sum (51). Typed N5 = 20 (cue said
10 doubles = 20 clicks) matches neither: D T5 event20 5 (10 with GET READY),
event9 7 (8 with 541.954), sum 12 (17 with GET READY). Typed numbers are not
truth.

- (a) D T1: typed N = 20 equals event20 presses = 20 (typed, not truth). C T1:
  typed 40 vs 47 event20 presses. D T5: the cue said 10 doubles; typed 20
  matches no device (event20 5, event9 7, sum 12), so T5 cannot be scored
  against the typed number. Physical touchpad presses (event9): 19 in C, 17
  in D, including in blocks meant to be camera-only.
- (b) The libinput files for C and D were deleted by the user; only the
  trimmed pointer-only D file remains (see above).
- (c) Detection near presses versus elsewhere in the same block (numbers in
  Step 2) has a caveat: no video exists for these sessions, so "hand outside
  the image" and "pinch easier to detect" are not separated.

Privacy extraction: event types in the full D file (lines): POINTER_MOTION
27063, POINTER_SCROLL_FINGER 9828, GESTURE_SWIPE_UPDATE 3110,
GESTURE_HOLD_BEGIN 905, GESTURE_HOLD_END 905, KEYBOARD_KEY 616 (event4 612,
event0 2, event3 2), POINTER_BUTTON 382, GESTURE_PINCH_UPDATE 262,
GESTURE_SWIPE_BEGIN 133, GESTURE_SWIPE_END 133, DEVICE_ADDED 13,
GESTURE_PINCH_BEGIN 5, GESTURE_PINCH_END 5, TOUCH_FRAME 2, SWITCH_TOGGLE 2,
TOUCH_DOWN 1, TOUCH_UP 1, DEVICE_REMOVED 1. Tail after session D ended (log
end 22:46:26 IST): 34,345 lines, 2,804,619 bytes; event timestamps span
1.471 h after the log end (last event +5296.5 s = 2026-12-25 00:05:30 IST).
The file mtime is 13:29:54 IST (about 14.7 h after the session) but there are
no event lines after +5296.5 s (the machine was likely suspended). Tail
contains 593 KEYBOARD_KEY, 22,196 POINTER_MOTION, 8,065
POINTER_SCROLL_FINGER, 230 POINTER_BUTTON, 69/1,715/69 swipe begin/update/end
and 701/701 hold begin/end. Trimmed file
`~/.local/share/campad/recordings/sessionD_window_pointer_only.txt` (mode
600): only `DEVICE_ADDED` and `POINTER_*` lines from 60 s before to 60 s after
the log span; 7,950 lines, 646,542 bytes. Per-device per-block counts from the
trimmed file equal the full file in every block (ev20 20/8/17/0/5/5 and ev9
5/3/2/0/0/7 for T1/T2/T3/T4/T5 GET READY/T5; all OK). The full C and D files
were deleted by the user; the trimmed D file keeps no keyboard events and no
tail after +60 s.

**Step 2 - Lost hand in click blocks (logs only; pre-registered).** Detection
over the pre-registered window `[cue start, cue end]` (T5 = DOUBLE-CLICK
phase only): D T1 19.8%, T2 88.5%, T3 78.5%, T5 23.5%; C T1 62.3%, T2 84.2%,
T3 53.5%. The numbers quoted in the prompt (D T1 19.5%, T5 22.7%, C T1 61.3%)
use the trial-criteria +2 s reaction tail (3664/1862/3664 frames); both agree.

- D T1: 2 lost runs: 1.297 s at 0.098-1.395 s (block start, no last-seen;
  first-seen flags 1111, wrist v 1.014) and 94.868 s at 25.247-120.114 s (last
  seen t=25.214 flaps 1111, pinch 0.866, wrist v 0.715, STILL NO-PINCH;
  first-seen t=127.178 flags 1000, wrist v 0.999). Thirds: first 20 s 93.3%
  detected, middle 6.4%, last 20 s 0%. Within +-0.5 s of presses: 589 frames
  100.0% detected; elsewhere: 3015 frames 4.2%. Wrist v p5/p50/p95
  0.712/0.730/0.740, tip v 0.452/0.522/0.557. The hand is present for every
  press at 4.03-24.08 s and then stays out of the image (or undetected) for
  the rest of T1.
- D T5: 1 lost run, 494.160-540.061 s (45.902 s to the block end; no
  first-seen in the log). Last seen t=494.127, flags 0000, pinch 0.159, wrist
  v 0.866, LOWERING (PINCH, LOW). Presses at 480.271, 481.204, 482.237,
  483.268 and 486.131 s; after 494.16 s no hand is seen. Thirds 70.4/0/0.
  +-0.5 s of presses 100.0% (139 frames) vs elsewhere 17.1% (1663). Wrist v
  0.746/0.779/0.785, tip v 0.570/0.747/0.756 (detected frames are all in the
  first 14 s).
- D T2: 5 runs 2.200, 6.664, 0.836, 0.764, 3.201 s; thirds 55.4/93.9/100;
  +-0.5 s 96.1% vs elsewhere 88.0%; wrist v 0.711/0.775/0.980, tip v
  0.398/0.562/0.699. Gap classes: 1 PINCH+LOWERING, 1 NO-PINCH+RISING, 3
  NO-PINCH+LOWERING (first run's last-seen is from the end of T1).
- D T3: 14 runs, p50 0.564 s, max 12.792 s; thirds 71.3/76.4/0; +-0.5 s 97.6%
  vs elsewhere 76.5%; wrist v 0.710/0.771/0.880, tip v 0.445/0.617/0.738.
  Classes: 6 PINCH, 8 NO-PINCH; 8 LOWERING, 4 RISING, 2 STILL.
- C T1: 9 runs: 2.001, 0.598, 1.933, 1.500, 1.265, 0.763, 0.564, 0.300,
  35.974 s; thirds 86.7/71.9/0; +-0.5 s 98.6% vs elsewhere 46.2%; wrist v
  0.750/0.786/0.834, tip v 0.483/0.560/0.665. Last-seen frames: 1 PINCH (t=
  21.083), 8 NO-PINCH; 5 LOWERING, 1 RISING, 2 STILL, 1 block-start n/a.
- C T2: 8 runs, p50 1.199 s, max 9.659 s; thirds 82.8/84.6/83.8; +-0.5 s
  100.0% vs elsewhere 83.4%; wrist v 0.472/0.761/0.863, tip v 0.258/0.478/
  0.808.
- C T3: 14 runs, p50 0.982 s, max 31.949 s; thirds 79.7/57.4/0; +-0.5 s
  96.8% vs elsewhere 50.2%; wrist v 0.556/0.778/0.866, tip v 0.258/0.518/
  0.756. Classes: 6 PINCH, 8 NO-PINCH; most starts LOWERING or STILL.
- All gaps in D T1/T3/T5 and C T1/T3, full state rows: `step2_lost.log`.
  Summary: detection is much higher within +-0.5 s of presses than elsewhere
  in the click blocks. Most gaps start with the hand lowering (wrist v
  increasing) or still, with pinch ratio above PINCH_ON at the last-seen
  frame, and the hand is often near/below the bottom edge (wrist v close to
  or above 0.9 in T2/T3; T1 D at 0.73-0.74). A minority start after a pinch
  (PINCH at last-seen), mostly while lowering towards the bottom edge. D T5
  is one long gap from 494 s to the block end; C T1 has one long gap from 84 s
  to the block end.
- Hypotheses and what would separate them (no cause claimed):
  1. Hand not in the image between clicks (resting/lowering after each click
     or after the block's first section). Separated by eye on video frames at
     the last-seen/first-seen times, or a placement2 CLICK x10 cell (hand
     stays raised) versus this session (hand lowers). The logs show lowering
     wrist motion and wrist v near the bottom edge in the long gaps, which is
     consistent but not proof (no video).
  2. Pinch pose hard to detect: MediaPipe fails on the closed thumb-index
     pose. Separated by a PINCH HOLD cell (thumb and index touching, hand
     still and visible) versus OPEN HAND HOLD and INDEX UP HOLD in the same
     light; also frames where the last-seen state has pinch <= 0.24.
  3. Evening versus daylight light (D at 22:37 IST, C at about 17:00 IST):
     compare PINCH/OPEN/INDEX HOLD cells in evening light with the daylight
     placement2 runs (not directly comparable without the same cells and
     light note); log-only data cannot separate it because light is not
     stored in the live log.
  4. Camera exposure or autofocus change (for example a bright screen or lamp
     after the click section): separated by frame luma/sharpness/contrast
     time series from a video, and by `--save-video` in the placement2 cells;
     the log stores no light values.
  5. Something else (tracking loss on a fast hand, ROI edge, occlusion by the
     body or desk, two hands). Separated by video tiles at the gaps, raw
     landmark positions, and the per-frame log fields in `step2_lost.log`.

Caveat: no video exists for sessions C and D, so "hand outside the image"
and "pinch easier to detect" are not separated by these numbers.

**Step 3 - Click-pose placement test (built; run 2026-12-25 evening).** `calibrate.py
--placement2` now has 10 cells: 3 existing (LOW HOLD, RAISE FROM BELOW, NATURAL
FLICKS; unchanged) plus 7 new pre-registered cells: 4 OPEN HAND HOLD (3 s
ready, 8 s), 5 INDEX UP HOLD (3 s, 8 s), 6 PINCH HOLD (3 s, 8 s), 7 CLICK x10
(3 s, 40 s, about one click every 3 s with the hand raised), 8 PINCH HOLD
(drift) (3 s, 8 s, same as cell 6 at the end), 9 REST HOLD (3 s, 8 s, natural
resting position, natural working posture) and 10 CLICK FROM REST x10 (3 s,
40 s, one click about every 3 s, hand back at the resting position between
clicks, raised only for each click). Cells 9-10 are pre-registered 2026-12-25
14:16 IST. Every new cell PASS = detection (n_hands > 0) >= 95% of scored
frames. Per cell report: detection %, rejected %, wrist/tip v p5/p50/p95,
frames with a landmark outside the image, hand score p5/p50, box mean luma,
box sharpness (Laplacian variance) and box contrast (p95-p5), all from the raw
frames. `frames.npz` stores the new fields and the same video format;
`redetect.py` works on the new video and reports all 10 cells. Tests
(`test_calib_placement`, `test_redetect`) use the fake camera and detector and
the main() path. Evening-light results are not comparable with the daylight
placement2 runs; record the light in `--note`. Exact command (about 240 s =
4 min 0 s plus start-up):

```bash
.venv/bin/python calibrate.py --placement2 --dry-run --save-video --note "evening, lamp on"
.venv/bin/python redetect.py ~/.local/share/campad/recordings/placement2_<epoch>
```

**Click-pose placement run `placement2_1798186708` (2026-12-25 evening; report
only).** Note `"evening, lamp on"` (lighting: lamp on). User notes not filled:
where the hand was and whether the physical touchpad was used for clicks in D
T1-T5: don't remember. 5,593 frames, 186.945 s, `video_frame == row`; effective
fps 29.91 (frames/time span); frame gap p50 32.6 / p95 38.6 ms, one gap of
802.9 ms between frames 0 and 1 (cell 1 GET_READY), all other gaps < 50 ms.
Pre-registration: 2026-12-25 13:36 IST. Scripts and logs in
`placement2_1798186708/analysis/` (`run_analysis.py`, `run_analysis.log`,
`redetect.log`, `build_blind.py`, `build_blind.log`, `fp_join.py`).

Per-cell live-log results (scored frames):

| Cell | Scored | Detected | Rejected | Wrist v p5/p50/p95 | Tip v p5/p50/p95 | Outside | Score p5/p50 | Luma | Sharp | Contrast | FPS | Rule |
|---|---:|---:|---:|---|---|---:|---|---:|---:|---:|---:|---|
| 1 LOW HOLD | 241 | 211 (87.6%) | 11 (4.6%) | 0.962/0.973/0.999 | 0.701/0.725/0.920 | 10 | 0.924/0.944 | 138.7 | 63.9 | 155.8 | 28.20 | FAIL (< 95%) |
| 2 RAISE FROM BELOW | 601 | 530 (88.2%) | 16 (2.7%) | 0.795/0.860/1.043 | 0.633/0.665/0.849 | 53 | 0.920/0.941 | 138.6 | 60.4 | 152.8 | 30.02 | PASS (raise rule 5/5; det < 95%) |
| 3 NATURAL FLICKS | 729 | 494 (67.8%) | 11 (1.5%) | 0.656/0.865/0.978 | 0.514/0.704/0.834 | 16 | 0.859/0.960 | 129.5 | 97.9 | 155.7 | 30.03 | FAIL (det < 95%; longest lost gap 1.295 s > 0.2 s) |
| 4 OPEN HAND HOLD | 241 | 241 (100.0%) | 0 | 0.716/0.783/0.937 | 0.544/0.625/0.783 | 2 | 0.921/0.956 | 139.6 | 47.2 | 142.2 | 30.00 | PASS |
| 5 INDEX UP HOLD | 241 | 241 (100.0%) | 0 | 0.761/0.791/0.856 | 0.680/0.714/0.778 | 0 | 0.984/0.988 | 139.6 | 54.8 | 144.7 | 30.03 | PASS |
| 6 PINCH HOLD | 241 | 241 (100.0%) | 0 | 0.796/0.811/0.834 | 0.725/0.739/0.757 | 0 | 0.993/0.995 | 137.1 | 69.0 | 135.8 | 30.03 | PASS |
| 7 CLICK x10 | 1201 | 1201 (100.0%) | 0 | 0.803/0.806/0.835 | 0.732/0.740/0.769 | 0 | 0.991/0.994 | 137.9 | 79.5 | 157.7 | 30.02 | PASS |
| 8 PINCH HOLD (drift) | 241 | 241 (100.0%) | 0 | 0.817/0.825/0.899 | 0.747/0.751/0.806 | 0 | 0.993/0.995 | 134.4 | 117.7 | 161.9 | 30.02 | PASS |

LOW HOLD cell 1: wrist median 0.973 >= 0.95 and tip median 0.725 <= 0.85, so
the cell is valid but fails detection (211/241 < 95%). RAISE FROM BELOW: 5/5
reps pass the pre-registered raise rule (no `n_hands == 0` gap > 0.2 s after the
centre reaches v <= 0.85), so it PASSES by that rule even though pooled
detection is 88.2%. NATURAL FLICKS: 494/729 detection and 13 lost runs, longest
1.295 s (threshold 0.2 s), so FAIL. Unscored GET_READY phases: cell 1 0/70
detected, cell 2 305/606, cell 3 372/727, cell 4 50/90, cells 5-8 91/91.

Lower-threshold replay (`redetect.py`, scored frames; 0.6 / 0.4 / 0.3):

| Cell | 0.6 | 0.4 | 0.3 | Recovered vs 0.6 at 0.4 | Recovered at 0.3 |
|---|---:|---:|---:|---:|---:|
| 1 LOW HOLD | 212/241 (88.0%) | 212 (88.0%) | 212 (88.0%) | 0 | 0 |
| 2 RAISE FROM BELOW | 534/601 (88.9%) | 539 (89.7%) | 541 (90.0%) | 9 | 11 |
| 3 NATURAL FLICKS | 498/729 (68.3%) | 501 (68.7%) | 503 (69.0%) | 4 | 6 |
| 4 OPEN HAND HOLD | 241/241 (100%) | 241 (100%) | 241 (100%) | 0 | 0 |
| 5 INDEX UP HOLD | 241/241 (100%) | 241 (100%) | 241 (100%) | 0 | 0 |
| 6 PINCH HOLD | 241/241 (100%) | 241 (100%) | 241 (100%) | 0 | 0 |
| 7 CLICK x10 | 1201/1201 (100%) | 1201 (100%) | 1201 (100%) | 0 | 0 |
| 8 PINCH HOLD (drift) | 241/241 (100%) | 241 (100%) | 241 (100%) | 0 | 0 |

0.4 recovered: cell 2 frames 1104-1110, 1356, 1357; cell 3 frames 1580, 1581,
1829, 2700 (13 frames). 0.3 recovered: cell 2 frames 621-624, 1105-1110, 1357;
cell 3 frames 1615-1618, 1829, 2700 (17 frames). Union by frame: 21 frames
(13 in cell 2, 8 in cell 3). One recovered frame (2700) had `n_hands = 1` in
the live log but was lost at the 0.6 replay; the others had `n_hands = 0` live.
Labelled contact sheets (frame number printed on each tile, up to 12 recovered
frames per cell): `redetect/c01_040.png`, `c01_030.png`, `c02_040.png`,
`c02_030.png`; cells with 0 recovered frames have no sheet. Redetect report:
`redetect/report.txt`. Note the replay 0.6 counts differ slightly from the live
log (for example cell 1 212 vs 211).

PINCH HOLD, CLICK x10 and DRIFT versus OPEN and INDEX (same run, same
lighting; descriptive only, one run, evening only; not comparable with the
daylight placement2 runs): detection is 100% in OPEN HAND HOLD, INDEX UP HOLD,
PINCH HOLD, CLICK x10 and the second PINCH HOLD (241/241, 241/241, 241/241,
1201/1201, 241/241), so detection during a pinch is NOT lower than with an open
hand or index up in this run. The 0.6-score p50 rises from OPEN 0.956 and
INDEX 0.988 to PINCH 0.995, CLICK 0.994 and DRIFT 0.995. Drift between the
first and second PINCH HOLD: detection 100% in both; wrist v p50 0.811 ->
0.825, tip v p50 0.739 -> 0.751 (slightly lower in the image), luma 137.1 ->
134.4, sharpness 69.0 -> 117.7, contrast 135.8 -> 161.9. CLICK x10 5 s bins:
detection 100% in every bin, 0 outside landmarks, 0 lost runs; wrist v p50
0.804 -> 0.835 and tip v p50 0.732 -> 0.768 from the first to the last 5 s,
wrist max 0.839 and tip max 0.771. From these numbers the hand did NOT leave
the image between clicks in CLICK x10 (no lost run, no frame with wrist v near
or above the bottom edge, no outside landmark); no claim is made from tiles.

Blind check (pre-registered in `trial_criteria.md` 2026-12-25 14:00 IST before
building the batch; labels saved 2026-12-25 14:14:32 IST): source batch
`placement2_1798186708/fp_check4/` has 91 raw 320x240 tiles, shuffled (seed
20261225), folder mode 700, files mode 600, separate key: 21 recovered frames
(union of 0.4 and 0.3), 35 known no-hand frames (cell 2 GET_READY with
`n_hands == 0` in the live log, sampled seed 20261225), 35 known hand frames
(scored frames of cells 2 and 3 with `n_hands > 0` in the live log, not in the
recovered union, sampled seed 20261225). Key sha256
`9010f4e7799b2fb815f03b4448239f9e0a0abe34e87d01b5af6b5d994c74648e`. The user
labels it with `label_tiles.py` (new shuffled order `fp_check5/`, separate
key), then the join `analysis/fp_join.py` runs only when the labels file is at
least 60 s old; it prints the labels sha256/mtime, FPR, FNR and every recovered
tile's user label. Exact commands:

```bash
.venv/bin/python label_tiles.py --batch ~/.local/share/campad/recordings/placement2_1798186708/fp_check4 --out ~/.local/share/campad/recordings/placement2_1798186708/fp_check5
# label all 91 tiles (h/p/n/u/b/q); wait at least 60 s after saving
.venv/bin/python ~/.local/share/campad/recordings/placement2_1798186708/analysis/fp_join.py
```

Join result (run as a separate command 2026-12-25 14:15:45 IST, 73 s after
save): labels file sha256
`9d0acd8e20894ed598269fab230e91972c32130a052028a30c1c7379580149b5`, mtime
2026-12-25 14:14:32 IST, 91 of 91 tiles labelled. The agent did not open or
label any tile, so there is no agent-versus-user comparison.

- Negative controls (35 known no-hand frames): 28 `not a hand`, 7 `part of a
  hand`, 0 `unclear`. False-positive rate = 7/35 = 20.0% by the pre-registered
  rule. All 7 are in cell 2 GET_READY with `n_hands == 0` in the live log:
  frames 556, 842, 845, 848, 853, 1058, 1095 (tiles y011, y025, y021, y074,
  y086, y066, y062). The pre-registered "known no-hand" set is not pure
  no-hand for cell 2 GET_READY: the user labelled 7 of these 35 tiles `part of
  a hand`.
- Correction (2026-12-25): the first report of this join said the hand was
  partly visible at the bottom edge "from your labels". That had no source:
  the labels file stores only h/p/n/u/b/q with no position, and the agent had
  not looked at the tiles. The position statement was an inference from the
  cell design (cell 2 GET_READY: "hand BELOW the frame").
- Tile review after the labels were saved (agent, 2026-12-25; the 7 tiles
  y011, y025, y021, y074, y086, y066, y062, each 320x240, viewed whole and
  as a 4x crop of the lower-right region). Only what is visible:
  - All 7 tiles show fingers of a hand entering from the BOTTOM edge, right
    of centre (tile x about 165-235 of 320). Certainty: high (hand part at
    the bottom edge in 7 of 7 tiles). No other image edge shows a hand part.
    Certainty: medium-high.
  - Frames 556 (y011), 842 (y025), 845 (y021), 848 (y074), 853 (y086): about
    four fingers (index to little) enter from the bottom edge; the fingertips
    reach to about y 190-202 of 240 (v about 0.79-0.84); the knuckles and
    palm are below the bottom edge. Certainty: high that fingers enter from
    the bottom edge; medium on the finger count and fingertip height.
  - Frames 1058 (y066), 1095 (y062): the hand is higher; four fingers and
    part of the back of the hand are visible above the bottom edge
    (fingertips at about y 182 and 197 of 240). Certainty: high that a hand
    enters from the bottom edge; medium on how much of the hand is visible.
- These 7 tiles are therefore not confirmed no-hand frames. In those frames
  live `n_hands` was 0 and the replay at 0.3 found nothing: the detector
  missed a partially visible hand. They are detector misses on partial hands,
  not mislabelled controls (the user's label `part of a hand` matches the
  tiles; the live control rule `n_hands == 0` picked impure frames). Report
  the 20.0% FPR as pre-registered, with this note.
- Positive controls (35 known hand frames): 24 `real hand`, 11 `part of a
  hand`, 0 `not a hand`/`unclear`. False-negative rate = 0/35 = 0.0%.
- Recovered union (21 tiles): 19 `part of a hand`, 2 `not a hand`. Cell 2
  (RAISE FROM BELOW), 13 tiles: all 13 `part of a hand`. Cell 3 (NATURAL
  FLICKS), 8 tiles: 6 `part of a hand`, 2 `not a hand` (frames 1580 and 1581,
  both at 0.4 only; tiles y056 and y085).
- Check 0.4: 13 recovered (cell 2: 9, all hand; cell 3: 4, 2 hand, 2 not a
  hand) -> 2 false positives at 0.4, so the 0.4 check fails the rule "every
  recovered tile is a hand". Check 0.3: 17 recovered (cell 2: 11, cell 3: 6),
  all 17 `part of a hand` -> no false positive among the recovered tiles at
  0.3. The negative-control part of the check has the 7/35 hand-like tiles
  above.
- Are the recovered frames hands under the user's labels? Yes for 19 of 21
  (`part of a hand`); no for 2 of 21 (frames 1580, 1581; `not a hand`).
- Effect on redetect for RAISE FROM BELOW and NATURAL FLICKS: no detection
  count and no PASS/FAIL changes. RAISE stays PASS by the pre-registered 5/5
  raise rule with detection 534/601 (0.6), 539 (0.4), 541 (0.3), all below
  95% (571/601 needed). FLICKS stays FAIL: 498/729 (0.6), 501 (0.4), 503
  (0.3; 69.0%), below 95% (693/729 needed). Under the user's labels, every
  recovered RAISE tile (13/13) and every recovered FLICKS tile at 0.3 (6/6)
  is a hand; at 0.4, 2 of 4 recovered FLICKS tiles are not a hand. Nothing is
  adopted. One run, evening, descriptive only.

**What the placement run implies for the click problem (report only,
2026-12-25).** (a) Differences between the two settings (no cause claimed):
- CLICK x10 in this placement run: one deliberate click about every 3 s, hand
  held raised for the whole 40 s, one pose and one instruction, no
  pointer/click task, no physical touchpad; wrist v p50 0.806 (p5/p95
  0.803/0.835, max 0.839), tip v p50 0.740; detection 100% in every 5 s bin,
  0 lost runs, 0 outside landmarks.
- Sessions C and D click blocks: the hand is raised for a press and lowered or
  held still between presses in a natural task; detection is 98-100% within
  +-0.5 s of a press and 4-50% elsewhere in the same block; most lost gaps
  start with the hand lowering or still, with wrist v near the bottom edge;
  whole-block detection is low (D T1 19.5%, T5 22.7%; C T1 61.3%); wrist v
  p50 is lower (D T1 0.730, C T1 0.786). Block structure (scripted blocks with
  mixed cues, typed click counts, possible physical touchpad use), posture
  (held raised versus rest-raise-click-lower) and light/time also differ. One
  run cannot separate these.
- Cheapest separating test (pre-registered 2026-12-25 14:16 IST in
  `trial_criteria.md`, now built as cells 9-10, not run): REST HOLD 8 s in the
  user's natural resting position, and CLICK FROM REST x10 (hand back at rest
  between clicks, raised only to click, about 3 s apart, natural working
  posture); PASS = detection >= 95% for each. Compare both with CLICK x10 in
  the same run and light. Exact command:

```bash
.venv/bin/python calibrate.py --placement2 --dry-run --save-video --note "evening, lamp on"
.venv/bin/python redetect.py ~/.local/share/campad/recordings/placement2_<epoch>
```

(b) If camera clicking proves workable in real use: no press-suppression
candidate is supported. R5 (`PINCH_ON = 0.20`) met its registered rule on
session C only, at the bar, and failed the session D T5 rule; the
pinch-armed rule (`PINCH_ARMED_S`) is not supported on C or D;
`PINCH_MIN_HOLD_S` 0.12/0.20/0.30 is not supported on C or D;
`CLICK_FOLLOWS_PINCH` is not supported by its registered rule on C or D; RP3
is dropped. Nothing is adopted: `PINCH_ON` 0.24, `PINCH_ARMED_S` 0,
`PINCH_MIN_HOLD_S` 0, `CLICK_FOLLOWS_PINCH` False. What is left to try: first
show that detection is high in the real working posture and light (cells 9-10,
then real-use logs), then collect out-of-sample logs from real use with
per-press intent labels (intended versus unintended) to test any press rule;
none is proposed now. The sessions show about 3-4 unintended presses per
minute in no-click blocks (C T2: 6 presses in 120 s = 3.0/min; D T2: 8
presses in 120 s = 4.0/min). This is why pointer-and-scroll mode exists:
`campad.py --no-click` makes camera clicks impossible and keeps pointer,
scroll and gestures. Until camera clicking is shown workable, pointer-and-scroll
mode is the safe choice.

**Step 4 - Stray presses in T2 NO-CLICK (exploratory, two sessions, defined
after seeing C and D).** 14 presses: 6 in C T2 and 8 in D T2; replay validity VALID on both logs; all 14 at
n_hands 1 (no two-hand frame), hand_i 0, flags 0000 except two with 1000.
Per press (log time s, duration ms, index flag, latch from count 0, max count
in previous 1 s, frames count==2 in previous 1 s, pinch at press, hand speed
ROI/s, wrist v):
- C 164.822: 364.6 ms, OFF, latch from 0 yes, max 0 (0 frames), pinch 0.126,
  speed 0.05, wrist 0.772.
- C 179.977: 64.3 ms, OFF, from 0 yes, max 2 (7/30 frames), pinch 0.245,
  speed 0.45, wrist 0.729.
- C 210.123: 265.0 ms, OFF, from 0 yes, max 2 (9/30), pinch 0.215, speed 0.05,
  wrist 0.743.
- C 214.488: 2364.4 ms, OFF, from 0 yes, max 2 (2/30), pinch 0.211, speed
  0.79, wrist 0.589.
- C 242.299: 267.6 ms, ON (1000), from 0 no (0->1), max 0, pinch 0.201, speed
  0.56, wrist 0.775.
- C 254.126: 432.0 ms, OFF, from 0 yes, max 2 (13/29), pinch 0.112, speed 0.09,
  wrist 0.758.
- D 140.470: 399.7 ms, OFF, from 0 yes, max 0, pinch 0.119, speed 1.20, wrist
  0.840.
- D 141.370: 264.3 ms, OFF, from 0 yes, max 1, pinch 0.157, speed 0.12, wrist
  0.738.
- D 157.090: 167.2 ms, OFF, from 0 no (1->1), max 1, pinch 0.220, speed 0.05,
  wrist 0.757.
- D 157.825: 264.0 ms, OFF, from 0 yes, max 1, pinch 0.195, speed 0.02, wrist
  0.741.
- D 180.140: 268.7 ms, OFF, from 0 yes, max 2 (8/30), pinch 0.092, speed 0.04,
  wrist 0.811.
- D 206.122: 269.3 ms, OFF, from 0 yes, max 0, pinch 0.322, speed 0.13, wrist
  0.778.
- D 211.318: 1200.4 ms, ON (1000), from 0 yes, max 0, pinch 0.248, speed 0.14,
  wrist 0.784.
- D 217.582: 1400.6 ms, OFF, from 0 yes, max 2 (21/30), pinch 0.233, speed
  0.04, wrist 0.770.
Summary: 12/14 latched from count 0; index flag ON 2/14; previous 1 s had no
two-finger run (max <= 1) in 8/14, and 6/14 had count==2 before the press
(C 4, D 2); pinch at the press below 0.24 in 11/14;
hand speed at the press 0.02-1.20 ROI/s (12/14 below 0.6); wrist v 0.589-0.840.
The pinch ratio +-0.3 s trace is in `step4_stray.log`. Exploratory only.

**Step 5 - Pointer and scroll mode (built, tested, installed nowhere).**
`campad.py`: `PINCH_CLICK = True` (new constant), `--no-click` sets it False;
`run_trial.py`: `--no-click` passes it to campad. When off, click is always
False (including held paths and hand-loss hold), the pinch state is still
computed and logged, and contacts, counts, flags, pinch state and pinch ratio
are bit-identical to the default. The log metadata `constants` stores
`PINCH_CLICK`. `VirtualTouchpad` now writes BTN_LEFT only on change, so with
click False it sends no BTN_LEFT event at all. Tests: engine unit test, fake
uinput test (no BTN_LEFT when click False; 1 then 0 on click), main()-level
smoke test with a pinch hand (`--no-click` logs click 0 and PINCH_CLICK false;
default logs clicks), run_trial flag forwarding tests. Replay of sessions C and
D with on/off: VALID; off click 0 frames (default 68 presses on C, 55 on D);
count, contacts, flags, pinch state and pinch ratio identical in every frame.
`scripts/campad-toggle.sh` gains `--pointer` (starts `campad-pointer`) and
`systemd/campad-pointer.service.example` is added; neither is installed and no
local file is touched. README section "Pointer and scroll mode" added.

**Step 6 - Flaky test.** `test_cursor_log.py`: `test_sighup_stops_cleanly` and
`test_rows_are_flushed_while_running` now wait for readiness by polling the CSV
for the header + first data row (timeout 10 s, polling interval 20 ms, no fixed
sleep before the signal) and poll for child exit with a 10 s timeout before
reading stdout/stderr. The test was run 30 times in a loop: 30 OK, 0 fail.
Fixed sleeps in the other subprocess tests: `test_run_trial.py` has fixed
sleeps only in the fake child scripts and sender threads (`time.sleep(0.05)`
for early crash, `time.sleep(0.4)` for mid crash, `time.sleep(0.8/0.7)` before
sending SIGINT in three tests, fake cue sleep 0.2-5 s); run_trial itself polls
the ready file (25 s timeout, 50 ms interval) and polls cue/campad exit.
`test_hypr_events.py` has fixed sleeps in fake socket server threads (0.05 s
between sends, 2.0 s hold) and joins with timeouts; no fixed wait for a child
process. `test_smoke.py` uses `subprocess.run(..., timeout=...)` with pipes
(blocking call with timeout), no fixed sleeps.

**Step 7 - Pointer mode installation plan (shown 2026-12-25; not run; waits
for the user's OK).** Nothing was installed and no local file was touched. Local state:
`~/.config/systemd/user/` has `campad.service` and `campad-full.service` (no
`campad-pointer.service`); installed `~/.config/hypr/scripts/campad-toggle.sh`
(Dec 19) is the old version without `--pointer` (it does not know
`campad-pointer` and does not stop or start it). Plan to run only after the
user says OK, with backups: (1) back up and copy `scripts/campad-toggle.sh` to
`~/.config/hypr/scripts/campad-toggle.sh`; (2) write
`~/.config/systemd/user/campad-pointer.service` from
`systemd/campad-pointer.service.example` with `/path/to/Campad` replaced by the
real checkout path `/home/user/Projects/Campad` and the placeholder
comment removed (no existing unit file to back up); (3)
`systemctl --user daemon-reload`; (4) `systemd-analyze --user verify
~/.config/systemd/user/campad-pointer.service`; (5) start with `campad-toggle.sh
--pointer`, which runs `systemctl --user start campad-pointer` (after stopping
any active campad unit) and shows the notification `campad on (pointer)`.
Revert: `systemctl --user disable --now campad-pointer` (or stop), remove the
unit file, restore the toggle backup, `systemctl --user daemon-reload`. Exact
commands are in the chat reply.

**Exploratory analysis of `live_1797962866_partial.npz` (2026-12-23, offline;
exploratory, partial log, not session A, not blind).** The log started
2026-12-22 23:37:46 IST (epoch 1797962866), 16249 frames, 541.2 s (9.02 min),
`partial=True`. `hypr_1797962866.log` and `cursor_1797962866.csv` share the
epoch; there is no marks file and no cue JSON. The cursor's first sample is
0.65 s before the live logger start; only `run_trial.py` starts `cursor_log.py`
with the others, and the log's counts match a `GestureEngine` replay with the
count capped at 2 (`--max-contacts 2`, which FREE sets automatically), so it
was most likely `run_trial.py --script FREE`. No launcher log exists, so the
exact command and `--minutes` are unknown (the 10-minute default is 59 s longer
than the log). It ends abnormally: no frame gap over 39 ms, last frame at
541.23 s with a hand visible (`n_hands` 1, `hand_i` 0, count 0, click 0), last
press 509.85 s, last count change 511.48 s; the hypr log has no `# stopped`
marker and the cursor file ends with 486 NUL bytes with its mtime 10 s after
its last row; no complete `live_1797962866.npz` exists. So no clean shutdown
ran; the files cannot tell a crash from a kill. The user notes for this log
were unfilled placeholders: what it was, why it ended, the marks pressed and
the intended clicks are unknown.

Numbers (exploratory, partial log, not session A, not blind): detection 86.3%
detected, 0.3% rejected (43 frames), 13.7% lost. Hand height on detected-hand
frames from `raw_lm` (n=14019): wrist v p5/p50/p95 = 0.614/0.696/0.941, wrist v
>= 0.95 in 644 = 4.6%; tip v p5/p50/p95 = 0.343/0.520/0.678. Accepted-only
(n=13976): wrist 0.615/0.696/0.932, >= 0.95 in 591 = 4.2%; tip
0.343/0.520/0.668. Gaps of 3+ lost frames: 10 (EXIT-BOTTOM 1, EXIT-TOP 1, OTHER
8, VANISH-MID 0; whole-log median centre speed 0.052 image units/s); longest
gaps 38.7 s at 211.8-250.5 s, 14.1 s, 13.5 s (last-seen is unreliable after
long gaps). Contact lifts caused by rejection: 2 (18.220 s, 330.775 s). ROI
replay VALID (V0 mismatches 0; 13472 replayable frames, 2777 two-hand frames
excluded): rejected V0 43, V1 39, V2 32, V3 57, V4 76; lifts after rejection 2
in every variant (0% removed); re-acceptance jump max 10.16 mm for V0-V2 and
2.23 mm for V3/V4; no variant supported. Presses: 96 (10.64/min); no marks
file, so mark shares are not computable; intended clicks unknown; duration
p5/p50/p95/max 67/400/4037/6663 ms; index flag ON at the press frame in 3/96
(93 presses flags 0000, 3 flags 1000); pinch latched while count was 0 in
84/96; hand speed at the press p5/p50/p95 = 0.027/0.148/1.403 ROI/s (max
18.16); presses shorter than 300 ms: 39; re-presses within 1 s: 35; presses
within 2 s of a count change: 95/96. Contact runs: 168; 19 shorter than 250 ms
(230-237 ms). Effective fps 30.02; frame gap p50/p95/max 32.3/36.6/39.3 ms;
0 gaps over 50 ms. Cursor: 10734 samples at 20 Hz, last sample 5.2 s before
the log end; net dx -1216, dy -130 (1222.9 px), range x 1917, y 1197 px, step
p95 16.6 px, max 2011.7 px, 119 steps over 100 px. Trial v2 pooled (accepted
only, no `raw_lm`): detected 61.3%, rejected 7.1%, lost 38.7%, wrist
p5/p50/p95 0.660/0.967/1.075, >= 0.95 in 57.3%, tip p50 0.557; this partial
log: 86.3%, 0.3%, 13.7%, 0.614/0.696/0.941, 4.6%, tip p50 0.520. This partial
free-use log was at first read as suggesting that the hand-height problem found
in the cue-script logs does not appear in normal use; that reading is corrected
above: it is one partial session (exploratory, not blind, not session A) and an
outlier compared with pre-registered session A. Possible differences (no cause
claim): cue scripts versus free use, and posture, lighting and camera angle (not
recorded in either log type). Full log `partial_1797962866_analysis/explore.log`.

**Why the 22 Dec files ended abnormally (investigated 2026-12-23, offline).**
The machine went down at about 23:46:48–52 IST and booted again at 23:52:56 IST.
Journal boot -1 ends at 23:46:43 with routine lines and no shutdown, reboot or
power message; boot 0 starts at 23:52:56; the log files were last written at
23:46:48–52. `/var/crash` has no report for campad, cursor_log, hypr_events or
Hyprland (only blueman-applet at 23:53 and older hypr* files from Dec 21).
`coredumpctl` and `last` are not installed, and `/sys/fs/pstore` and
`/var/log/boot.log` are not readable by this user. `campad.py` and
`hypr_events.py` stop cleanly on SIGINT and SIGTERM, and `cursor_log.py` now
stops cleanly on SIGINT, SIGTERM and SIGHUP and flushes each row to the file as
it is written. So the three files ended because the whole system stopped
abruptly (power loss, hard reset, or a kernel hang/panic); the readable logs
cannot tell which. It was not an application crash. The mark script was
installed later (16:09 on Dec 23), so no mark was recorded for this session.

**Presses: which hand and how they group (exploratory, partial log, not session
A, not blind).** Of the 96 presses, 76 are at frames with one hand visible and
20 with two hands; the chosen hand index is 0 for 80 and 1 for 16 (model label
Left 84, Right 12). Frames with two hands visible are 17.1% of the log; 24/96
presses have a two-hand frame within ±0.1 s, 29/96 within ±0.5 s, 31/96 within
±1.0 s. All 96 presses are inside contact runs; 89 of the 168 runs have at
least one press. Grouped with a 1 s gap: 62 single presses, 6 groups of 2, 4 of
3, 1 of 4, 1 of 6; the six groups of 3 or more start at 47.14 s (3), 185.64 s
(4), 298.86 s (3), 423.38 s (6), 460.29 s (3), 467.11 s (3). Count changes:
396 frames (43.9/min, 2.44% of frames; 209 increases, 187 decreases; 0→1 125,
0→2 43, 1→2 41, 1→0 103, 2→0 65, 2→1 19). Base rate of a count change in the
0.2 s before a frame: 15.0% of all frames, 17.1% of detected-hand frames; 86/96
presses (89.6%) have one. At 0.5 s: 30.1% / 34.0% vs 90/96 (93.8%); at 1 s:
44.8% / 50.3% vs 92/96 (95.8%); at 2 s: 59.8% / 66.6% vs 93/96 (96.9%).
105/396 count changes (26.5%) have a press within 0.2 s after; 133/396 (33.6%)
within 0.5 s. Presses follow count changes far more than the base rate; no
cause is claimed. Full tables: `partial_1797962866_analysis/b_step34.log`.

**Cursor jumps (exploratory, partial log, not session A, not blind).** 10734
samples at 20 Hz, 10733 steps between samples: p50 0.00 px, p95 16.59 px, p99
109.55 px, max 2011.71 px. Steps >20 px: 465; >50: 202; >100: 119; >300: 29;
>500: 9; >1000: 3; >2000: 1. Of the 119 steps over 100 px, 7 are within ±0.1 s
of a press and 24 within ±0.5 s; 15 are within ±0.1 s of a count change and 40
within ±0.5 s. Largest: 2011.7 px at 40.905 s ((1,205) → (1918,815)), 1987.6
px at 40.955 s back to (1,290), 1287.7 px at 33.256 s ((1191,1025) →
(133,291)), 646.8 px at 71.255 s. Top-20 list and all steps over 300 px:
`partial_1797962866_analysis/b_step34.log`.

**Stray clicks in the V0 FLICKS replay (2026-12-23, offline; report only).**
The 5 V0 click frames in scored NATURAL FLICKS are frames 1740-1741 (rep 2,
LEFT, 2 frames, 0.033 s) and 1853-1855 (rep 3, LEFT, 3 frames, 0.067 s): two
separate short presses. At the click frames: pinch ratio 0.106-0.367 (run 1)
and 0.164-0.477 (run 2), thumb-index distance 9.2-37.1 px (640x480), all four
finger flags OFF (0000) on all 5 frames, index PIP angle 57-120 deg, wrist to
tip/PIP ratio 0.84-1.08, palm ratio 1.30-1.76, hand speed 0.05-0.51 ROI/s, and
no landmark beyond any image edge (max y 0.923, x range 0.504-0.663). In run 1
the pinch started on frames 1739-1740 while count was 1 (the index was curling:
angle 112 deg, ratio 0.88-0.90); in run 2 the pinch started on frames 1851-1852
while count was 0 and the click began when the count came back at 1853
(touch-down 0 -> 1, flags 0000). Both are the same mechanism as the earlier
stray presses: a thumb brush during a quick index curl/extend, with the index
flag OFF and the thumb close to the index tip (pinch ratio < PINCH_ON 0.24).
The click flag stays one frame longer than the pinch (1741, 1855) because the
count debounce holds the previous output. Full log
`placement2_1797937643/analysis/step2_stray_clicks.log`. Propose nothing;
change nothing.

**P2 (CLAHE) rejected.** Frame 368 (no hand in view) was
detected as a hand with handedness score 0.9954, a tracked continuation of
frames 360-368; no preprocessing goes into `campad.py`.

**Eye-label uncertainty (2026-12-22).** In the blinded decoy check the agent's
eye labels had 11/35 false positives on known-empty tiles (31%), so all earlier
statements that depend on those eye labels are uncertain. Each item below is
marked "eye-label based; labeller false-positive rate 31%".

- README, set_* sheet descriptions: "New `set_*` clips (labelled from
  skeleton-only sheets before engine output ...)" and the tile descriptions
  that follow -- eye-label based; labeller false-positive rate 31%.
- README, labels folder: "The `labels/` folder holds raw index-only tiles, a
  separate `key.csv` and eye labels for the offline ground-truth check." --
  eye-label based; labeller false-positive rate 31%.
- README, negative controls: "The 35 eye-C (no hand) negative controls get 0
  detections at V0-V3." -- eye-label based; labeller false-positive rate 31%.
- README, blind eye check: "Blind eye check of all unshown recovered frames for
  V1, V2 and V3 (39 tiles, all recovered frames checked, 0 unchecked) finds a
  hand on every tile (no false positive)." -- eye-label based; labeller
  false-positive rate 31%.
- README, preprocessing control: "P2 and P2+V2 ... each detects 1 of the 35
  no-hand control frames (frame 368)" -- eye-label based; labeller
  false-positive rate 31%.
- README, A-labelled frames: "The 38 A-labelled frames (29 lost, 9 recovered at
  0.3) are mostly a blurred hand" and the feature medians
  next to it -- eye-label based; labeller false-positive rate 31%.
- README, second check: "Frame 368 shows no hand at any edge, so the eye-C
  label was right" and the agent's recovered-tile
  labels (V2 1 of 41, P2 4 of 45, P2+V2 4 of 59) -- eye-label based; labeller
  false-positive rate 31%.
- trial_criteria.md, Eye ground-truth pre-registration (2026-12-20 18:36 IST):
  the A/B/C split, the tile sample and "a confusion table against the
  last-seen exit/mid-frame class" -- eye-label based; labeller false-positive
  rate 31%.
- trial_criteria.md, Tracking and presence variant pre-registration (18:54
  IST): "A variant counts as helping only if ... the eye check finds no false
  positives" and the contact sheet description rule -- eye-label based;
  labeller false-positive rate 31%.
- trial_criteria.md, False-positive control and descriptive checks (19:11 IST):
  "Ground truth: the 35 `sample_lost` tiles labelled C (no hand in the
  image)" -- eye-label based; labeller false-positive rate 31%.
- trial_criteria.md, Visible-but-missed A frames (19:11 IST): "the 29
  `sample_lost` tiles labelled A ... and the 9 `recovered_03` tiles labelled
  A" and "Tile description by eye from the existing 320x240 tiles" --
  eye-label based; labeller false-positive rate 31%.
- trial_criteria.md, Preprocessing variants (19:11 IST): "the 38 A-labelled
  frames (29 `sample_lost` A + 9 `recovered_03` A)", "detections on the 35
  eye-C frames" and "the eye check finds no false positives (all checked tiles
  real hand or part of a hand; no not-a-hand and no unclear; the 35 eye-C
  frames give zero detections)" -- eye-label based; labeller false-positive
  rate 31%.
- trial_criteria.md, Prediction for the lighting run (19:55 IST): "missed
  A-labelled frames" -- eye-label based; labeller false-positive rate 31%.
- trial_criteria.md, False-positive control redo (19:55 IST): "the 35 eye-C
  no-hand frames from `labels/labels.csv` (known negatives)" -- eye-label
  based; labeller false-positive rate 31%.

**Camera controls (read-only listing, 2026-12-22 16:44 IST).** `v4l2-ctl` is
installed (v4l-utils 1.32.0). `--list-devices` shows one HP 5MP Camera with
colour nodes `/dev/video0` and `/dev/video1` and IR nodes `/dev/video2` and
`/dev/video3`. On the colour node `/dev/video0`, `--list-formats-ext` lists
MJPG 640x480 at 30 and 15 fps. `--list-ctrls` lists `backlight_compensation`
(int 0..1, default 0, value 0), `auto_exposure` (menu 0..3, value 3 = Aperture
Priority Mode), `exposure_time_absolute` (int 40..10000, default 312, value
312, flags=inactive), `gain` 0..4 (value 0), `brightness` -64..64 (value 0) and
`gamma` 72..500 (value 100). `--list-formats` lists MJPG and YUYV; the node
lists Video Capture only (no Metadata Capture in Device Caps). Read-only
`--get-ctrl=auto_exposure,exposure_time_absolute` returns `auto_exposure: 3
(Aperture Priority Mode)` and `exposure_time_absolute: 312`. While auto
exposure is on, `exposure_time_absolute` is marked `inactive` (range 40..10000,
default 312), so 312 is not the live exposure. The Linux kernel camera-control
documentation gives `V4L2_CID_EXPOSURE_ABSOLUTE` in 100 us units (1 = 1/10000
s, 10000 = 1 s), so 312 = 31.2 ms and the range is 4..1000 ms. The live
exposure cannot be read while auto exposure is on (`--get-ctrl` returns the
inactive default; no metadata node is listed). Amended plan (pre-registered
2026-12-22 17:18 IST in `trial_criteria.md`): the "BLC off" arm is removed
(BLC is already 0 = baseline), and the 312-based formula is removed. Arms:
baseline (BLC 0, auto exposure), BLC 1, and manual exposure (`auto_exposure=1`,
`gain=0`, `exposure_time_absolute` 40 / 80 / 160 = 4 / 8 / 16 ms). ROI-box mean
luma outside 50..120 is reported and the run is not repeated. Replay
differences are read against the larger floor (ii) 0/11/16 frames. Two runs of
one cell cannot separate small differences. `scripts/camera_test.sh` (proposed,
not run) saves `--list-ctrls`, applies one setting, runs `calibrate.py
--placement2 --dry-run --save-video --note "..."`, and restores the saved
controls in a trap on EXIT/INT/TERM (including `auto_exposure` back to 3); the
restore is checked with a before/after `--list-ctrls` diff. Nothing was applied
and no camera-control test was run. Lamp note (2026-12-22 17:31 IST): the front
lamp raised hand-box sharpness about 4x (Laplacian variance 164 vs 39), so auto
exposure probably chose shorter exposures. Lamp placement is a bigger lever
than the manual-exposure arms. The pre-registered plan is unchanged;
`scripts/camera_test.sh` was not run.

**Independent labeller tool (2026-12-22).** `label_tiles.py` (offline, no camera)
builds a new shuffled order in `fp_check3/` (seed 20261222, new index names
`y000.png` ...), shows the 143 raw tiles one at a time in a cv2 window
(`QT_QPA_PLATFORM=xcb`), enlarged 3x with no overlay on the tile, and shows only
"tile N of 143" and the key legend. Keys: `h` real hand, `p` only part of a
hand, `n` no hand, `u` unclear, `b` back one tile, `q` save and quit. It saves
`labels.csv` after every tile (temp file + rename), supports `--resume`, keeps
the new key file separate, and shows no label to the labeller. The join is a
separate command (`analysis/fp3_join.py`): it refuses to run until the labels
file is at least 60 s old and prints the labels file sha256 and mtime. The
labels file was saved on 2026-12-22 at 17:10:13 IST (assumed from file
timestamps to be the user's own run of the tool; join at age 78 s).
Command and time:

```bash
.venv/bin/python label_tiles.py            # about 143 tiles, 7-10 min
.venv/bin/python label_tiles.py --resume   # continue after a break
```

```bash
.venv/bin/python calibrate.py --placement2 --dry-run
.venv/bin/python calibrate.py --placement2 --dry-run --save-video --note "lighting condition"
.venv/bin/python redetect.py ~/.local/share/campad/recordings/placement2_<epoch>
.venv/bin/python redetect.py --variants ~/.local/share/campad/recordings/placement2_<epoch>
.venv/bin/python label_tiles.py
.venv/bin/python label_tiles.py --resume
scripts/camera_test.sh "backlight_compensation=1" "front lamp, BLC on"
scripts/camera_test.sh "auto_exposure=1,exposure_time_absolute=80,gain=0" "front lamp, manual 8 ms"
```

**Hands-free gain probe (`gain_probe.py`; run 2026-12-19 with the default,
sensitivity +0.5 and flat blocks; the default block passed the validity check).**
The probe creates the VirtualTouchpad and moves the pointer with synthetic
straight single-finger strokes at 5, 20, 50, 100 and 150 mm/s, 3 reps per cell,
horizontal and vertical. In default and flat blocks strokes are 20 mm long,
except at 100 and 150 mm/s where they are 40 mm long; in sensitivity blocks
every stroke is 15 mm at every speed (`--sensitivity VALUE` sets the keyword
value, default 0.5). Each speed/axis cell starts
with one dummy warm-up stroke at the target speed, so libinput has velocity
history before the measured strokes, and every warm-up and measured stroke
starts with the cursor re-centred. Strokes are sent at a nominal 60 Hz and
paced with sleeps against `time.monotonic`; the real event timestamps and sleep
lateness are recorded per stroke (monotonic clock), with p50, p95 and max
lateness per speed. A stroke is flagged late when its max lateness is above
20 ms; the summary prints medians both with and without late strokes.
The probe records the cursor position before and after each stroke with
`hyprctl cursorpos` (read-only), so it needs no 20 Hz sampling, no clicks, no
multi-finger contacts and no hand. Before creating any device it refuses to
start if `campad.py` is running, if `campad.service` or `campad-full.service`
is active, or if a device named `campad-virtual-touchpad` already exists.
After preflight, the only dispatched command is
`hyprctl dispatch movecursor`, which moves the cursor to the screen centre
(inside the central 50% region) before every warm-up and measured stroke.
The dry run lists every planned move and makes no hyprctl calls. A stroke is
clamped when the cursor ends within 3 px of a screen edge, or its net cursor
travel is less than 50% of the median net travel of the same cell. A stroke is
cross-axis when motion on the other axis exceeds 5% of its net travel.
Clamped and cross-axis strokes stay in the CSV with flags (`clamped`,
`clamp_reason`, `cross_axis`), are counted per cell (`CLAMPED`, `CROSS_AXIS`),
and are excluded from medians and from the validity check. The CSV also has
`sensitivity`, `event_mono_s`, `lateness_ms` and `late` fields.

It runs three separate blocks: default settings; `sensitivity VALUE` (default
0.5) via `hyprctl keyword 'device[campad-virtual-touchpad]:sensitivity' VALUE`;
and `accel_profile flat` via `hyprctl keyword 'device[campad-virtual-touchpad]:accel_profile' flat`.
For each block the order is: remove options (`hyprctl reload`), apply the
option (`hyprctl keyword`), then create the device, because Hyprland may apply
device options only at device creation. The device is closed and `hyprctl
reload` runs after each block and on exit, including Ctrl-C and SIGTERM. On
Hyprland 0.53.3 `hyprctl getoption` rejects per-device options (`no such
option`). The script tries to parse "default speed" for the device from
`hyprctl devices` and says when it is not shown. The summary prints for each
block that the script cannot confirm from hyprctl that a keyword applies to a
device created after the keyword; the block-to-block change in measured gain
is the only evidence.

The pre-registered validity check is in `probes.md` (timestamp 2026-12-19
20:29 IST, before any run): each default block cell at 5 and 20 mm/s
(horizontal and vertical) must have median gain 8.0 to 13.0 px/mm inclusive
from the primary summary (late strokes included). If a cell is missing, has
no non-clamped strokes, or falls outside that range, the probe is INVALID and
must be fixed. The sensitivity and flat blocks have no expectation; their
results are compared with the default block. `probes.md` also has a sensitivity
curve pre-registration (timestamp 2026-12-20 13:21 IST): measured values only,
no interpolation as evidence; planned runs in one session are the default
block, then `--block sensitivity --sensitivity 0.2`, `0.3`, `0.4`; report the
ratio of medians to the default block per cell with n on each side. At the
highest measured sensitivity gain (26.3 px/mm at +0.5), 15 mm gives 394.5 px,
which is 65.8% of the 600 px from screen centre to the nearest edge, above the
40% target; it still ends 205.5 px inside the edge. Results go to
`~/.local/share/campad/recordings/gain_<epoch>.csv` and a summary table prints
px/mm per speed and axis with n and the spread (max minus min), with and
without late strokes, clamped and cross-axis counts, latency lines, and the
validity result. The script has a hard timeout of 60 s per block, so run one
`--block` at a time. Cleanup on any exit lifts all contacts, closes the device
and reloads Hyprland. The planned commands are:

```bash
.venv/bin/python gain_probe.py --dry-run
.venv/bin/python gain_probe.py --block default
.venv/bin/python gain_probe.py --block sensitivity --sensitivity 0.2
.venv/bin/python gain_probe.py --block sensitivity --sensitivity 0.3
.venv/bin/python gain_probe.py --block sensitivity --sensitivity 0.4
.venv/bin/python gain_probe.py --block flat
```

**Gain blocks of 2026-12-22 17:26–17:28 IST (default, sensitivity 0.2, 0.3,
0.4; analysed 2026-12-23, offline, per `probes.md`; options only, no config was
changed).** Four CSVs: `gain_1797940592.csv` (default, sensitivity '', lengths
20/40 mm), `gain_1797940638.csv` (sensitivity 0.2, 15 mm),
`gain_1797940673.csv` (0.3, 15 mm), `gain_1797940709.csv` (0.4, 15 mm); each
has 30 rows: 5 speeds × 2 axes × 3 reps. They match the planned same-day set.
Default block validity (5 and 20 mm/s, horizontal and vertical, median of
non-clamped strokes, late included): 9.400, 9.400, 10.350, 10.350 px/mm; all
inside 8.0–13.0, so PROBE VALID. All 120 rows of the four blocks are
non-clamped, non-cross-axis and not late (the only spreads not 0.00 are 0.07
px/mm at 150 mm/s vertical for 0.3 and 150 mm/s horizontal for 0.4). Median
gain in px/mm by speed (horizontal = vertical in every cell): default 9.40 /
10.35 / 10.05 / 10.07 / 10.40; 0.2: 14.27 / 15.60 / 15.07 / 14.13 / 13.80; 0.3:
17.13 / 18.73 / 18.13 / 17.07 / 16.60; 0.4: 20.40 / 22.27 / 21.53 / 20.27 /
19.73 (speeds 5/20/50/100/150). Ratio of medians to default per cell (n=3 vs 3
in every cell): 0.2: 1.518 / 1.507 / 1.499 / 1.403 / 1.327; 0.3: 1.823 / 1.810 /
1.804 / 1.694 / 1.596; 0.4: 2.170 / 2.151 / 2.143 / 2.012 / 1.897. All ratios
are well above 1.0, so each keyword changed the gain of the device created
after it. Full-sweep coverage of the usable 80 × 60 mm pad as a % of the 1920
× 1200 screen (pad mm × median gain / screen px): default: 20 mm/s 43.1% wide,
51.7% tall; 50 mm/s 41.9%, 50.2%. 0.2: 20 mm/s 65.0% / 78.0%; 50 mm/s 62.8% /
75.3%. 0.3: 20 mm/s 78.1% / 93.7%; 50 mm/s 75.6% / 90.7%. 0.4: 20 mm/s 92.8% /
111.3%; 50 mm/s 89.7% / 107.7%. Pad in mm needed for the full screen at 20 and
50 mm/s: default 186–191 wide and 116–119 tall; 0.2: 123–127 / 77–80; 0.3:
102–106 / 64–66; 0.4: 86–89 / 54–56. So only sensitivity 0.4 covers the full
height with a 60 mm sweep; even at 0.4 the 80 mm width sweep covers 89.7–92.8%,
not all 1920 px. Measured values only; no interpolation is used. Full tables:
`partial_1797962866_analysis/gain_dec22.log`.

**Lost data.** The measurement numbers quoted earlier in this project — the
`@intended` figures, the anchor-study tables in commit messages, and the 40–78°
angle range below — were measured on a recording set that is now lost; they cannot
be re-verified and will be re-measured with the new recorder.

**Click-from-rest placement run `placement2_1798289382` (2026-12-26; evening,
lamp on; report only).** Note `"evening, lamp on, click from rest"`.
Pre-registration: `trial_criteria.md` "Click-from-rest placement cells"
(2026-12-25 14:16 IST). One person, one evening run, descriptive only. No
video was viewed by the agent and no tile was opened.

Run completeness: `frames.npz` present, `frames_partial.npz` absent,
`partial=False`; 7,219 rows; all 10 cells present; scored frames per cell
241/601/729/241/241/241/1201/241/241/1201; `video_frame == row`; time span
0.000-241.180 s; effective fps 29.93 (7,218 intervals / 241.180 s); one frame
gap over 50 ms (869.6 ms between frames 0 and 1 in cell 1 GET_READY), all
other gaps under 50 ms. No cell is missing or short, so every rule can be
evaluated.

Per-cell live-log results (scored frames; pre-registered 2026-12-25 14:16 IST):

| Cell | Scored | Detected | Rejected | Wrist v p5/p50/p95 | Tip v p5/p50/p95 | Outside | Score p5/p50 | Luma | Sharp | Contrast | FPS | Rule |
|---|---:|---:|---:|---|---|---:|---|---:|---:|---:|---:|---|
| 1 LOW HOLD | 241 | 241 (100.0%) | 0 | 0.914/0.931/0.960 | 0.757/0.769/0.816 | 0 | 0.961/0.971 | 134.3 | 110.4 | 114.3 | 28.01 | not tested (invalid: wrist median 0.931 < 0.95) |
| 2 RAISE FROM BELOW | 601 | 482 (80.2%) | 5 (0.8%) | 0.801/0.830/0.984 | 0.648/0.671/0.861 | 16 | 0.934/0.950 | 137.0 | 110.4 | 108.4 | 30.03 | PASS (raise rule 5/5; det < 95%) |
| 3 NATURAL FLICKS | 729 | 693 (95.1%) | 34 (4.7%) | 0.581/0.847/0.928 | 0.608/0.711/0.909 | 2 | 0.902/0.948 | 137.9 | 110.7 | 107.9 | 30.02 | FAIL (longest lost gap 0.969 s > 0.2 s) |
| 4 OPEN HAND HOLD | 241 | 241 (100.0%) | 0 | 0.635/0.647/0.705 | 0.562/0.587/0.621 | 0 | 0.895/0.938 | 135.8 | 116.0 | 102.4 | 30.02 | PASS |
| 5 INDEX UP HOLD | 241 | 241 (100.0%) | 0 | 0.686/0.692/0.718 | 0.620/0.632/0.653 | 0 | 0.920/0.937 | 134.8 | 120.3 | 108.8 | 30.01 | PASS |
| 6 PINCH HOLD | 241 | 241 (100.0%) | 0 | 0.691/0.700/0.704 | 0.628/0.647/0.655 | 0 | 0.980/0.986 | 135.5 | 120.3 | 108.7 | 30.02 | PASS |
| 7 CLICK x10 | 1201 | 1170 (97.4%) | 0 | 0.704/0.729/0.854 | 0.655/0.713/0.765 | 0 | 0.967/0.999 | 136.0 | 118.4 | 107.7 | 30.02 | PASS |
| 8 PINCH HOLD (drift) | 241 | 241 (100.0%) | 0 | 0.641/0.660/0.668 | 0.571/0.606/0.631 | 0 | 0.949/0.995 | 134.9 | 123.8 | 109.4 | 30.02 | PASS |
| 9 REST HOLD | 241 | 207 (85.9%) | 3 (1.2%) | 0.749/0.760/0.794 | 0.762/0.855/0.908 | 2 | 0.950/0.985 | 137.7 | 114.2 | 106.8 | 30.02 | FAIL (det < 95%) |
| 10 CLICK FROM REST x10 | 1201 | 1201 (100.0%) | 0 | 0.746/0.759/0.787 | 0.766/0.810/0.840 | 0 | 0.975/0.991 | 137.1 | 119.2 | 109.1 | 30.02 | PASS |

LOW HOLD cell 1: wrist median 0.931 < 0.95 (tip median 0.769 <= 0.85), so the
cell is not valid and is `not tested`. RAISE FROM BELOW: 5/5 reps pass the
raise rule (no `n_hands == 0` gap > 0.2 s after the centre reaches v <= 0.85;
each rep's longest gap 0.000 s), so PASS by that rule. NATURAL FLICKS:
detection 693/729 = 95.1% (>= 95%) but the longest lost gap is 0.969 s
(> 0.2 s), so FAIL. Unscored GET_READY/LOWER detection: cell 1 11/68 (16.2%),
cell 2 230/608 (37.8%), cell 3 603/729 (82.7%), cells 4-10 91/91 (100.0%)
each.

Lost runs in scored frames (durations s): cell 2 5 runs 1.670 / 0.400 / 0.795 /
0.336 / 0.598; cell 3 3 runs 0.969 (53.330-54.300 s) / 0.056 / 0.055; cell 7
1 run 0.991 (168.529-169.520 s); cell 9 1 run 1.087 (190.587-191.674 s, rows
5699-5732); all other cells 0. Cell 9: the frame before the run (row 5698,
t 190.551 s) has wrist v 0.849, tip v 1.021, outside True; the frame after
(row 5733, t 191.705 s) has wrist v 0.813, tip v 1.022, outside True; the 3
rejected frames are rows 5698, 5733, 5734; the 2 frames with a landmark
outside the image are rows 5698 and 5733. Detected frames in cell 9 have
wrist v 0.727-0.849 and tip v 0.733-1.022. Cell 7 lost run: before (row 5036,
t 168.494 s) wrist v 0.761, tip v 0.928; after (row 5068, t 169.561 s) wrist
v 0.910, tip v 0.796; no outside landmark.

Lower-threshold replay (`redetect/report.txt`, scored frames; 0.6 / 0.4 /
0.3):

| Cell | 0.6 | 0.4 | 0.3 | Recovered vs 0.6 at 0.4 | Recovered at 0.3 |
|---|---:|---:|---:|---:|---:|
| 1 LOW HOLD | 241/241 (100.0%) | 241 (100.0%) | 241 (100.0%) | 0 | 0 |
| 2 RAISE FROM BELOW | 486/601 (80.9%) | 601 (100.0%) | 601 (100.0%) | 115 | 115 |
| 3 NATURAL FLICKS | 663/729 (90.9%) | 729 (100.0%) | 729 (100.0%) | 66 | 66 |
| 4 OPEN HAND HOLD | 241/241 (100.0%) | 241 (100.0%) | 241 (100.0%) | 0 | 0 |
| 5 INDEX UP HOLD | 241/241 (100.0%) | 241 (100.0%) | 241 (100.0%) | 0 | 0 |
| 6 PINCH HOLD | 241/241 (100.0%) | 241 (100.0%) | 241 (100.0%) | 0 | 0 |
| 7 CLICK x10 | 1171/1201 (97.5%) | 1171 (97.5%) | 1184 (98.6%) | 0 | 13 |
| 8 PINCH HOLD (drift) | 241/241 (100.0%) | 241 (100.0%) | 241 (100.0%) | 0 | 0 |
| 9 REST HOLD | 208/241 (86.3%) | 207 (85.9%) | 241 (100.0%) | 0 | 33 |
| 10 CLICK FROM REST x10 | 1201/1201 (100.0%) | 1201 (100.0%) | 1201 (100.0%) | 0 | 0 |

Recovered frame ranges: cell 2 0.4 and 0.3: frames 370-416, 420, 612-624,
854-877, 1095-1105, 1336-1354 (115); cell 3 0.4 and 0.3: frames 1579-1608,
2612, 2723-2725, 2944-2975 (66); cell 7 0.3 only: frames 5054-5066 (13);
cell 9 0.3 only: frames 5699-5731 (33). Union by frame: 227. Cells 1, 4, 5, 6,
8, 10 have 0 recovered frames; no frames were added for them. Replay 0.6
counts differ slightly from the live log (cell 2 486 vs 482, cell 3 663 vs
693, cell 7 1171 vs 1170, cell 9 208 vs 207). Contact sheets written by
`redetect.py` (not viewed by the agent): `redetect/c01_040.png`,
`c01_030.png`, `c02_040.png`, `c02_030.png`, `c06_030.png`, `c08_030.png`.

Clicks and pinch state (from stored landmarks; pinch ratio = thumb tip to
index tip / wrist to index MCP, aspect 4:3; a pinch event = pinch < 0.24 for
at least 2 frames, release above 0.35):
- Cell 10 CLICK FROM REST: 11 pinch events at t = 201.204, 205.668, 208.499,
  211.362, 214.463, 217.460, 220.429, 223.523, 226.487, 229.287, 232.320 s;
  min pinch 0.026-0.124; 4-10 frames below 0.24 each. The cell asked for 10
  clicks; 11 pinch events were made.
- Cell 10, +-0.5 s around each click: 318 frames, detection 318/318 (100.0%),
  wrist v 0.747/0.756/0.764, tip v 0.760/0.797/0.831. Between clicks: 883
  frames, detection 883/883 (100.0%), wrist v 0.746/0.760/0.787, tip v
  0.792/0.813/0.841. Between-click wrist v range 0.729-0.792, tip v range
  0.741-0.848; 0 lost runs, 0 frames with a landmark outside the image.
- Cell 7 CLICK x10: 10 clear pinch events at t = 138.415, 142.114, 145.310,
  148.375, 151.239, 154.339, 157.268, 160.335, 163.398, 166.298 s (min pinch
  0.031-0.081, 5-76 frames each), plus one weak dip at 167.861 s (min pinch
  0.191, 3 frames < 0.24, 2 consecutive) just before the 0.991 s loss run at
  168.529 s.
- The `GestureEngine` replay gives 0 click frames in cells 7 and 10 because
  its pinch-latch conditions are not met on these poses; the click times
  above use the pinch ratio only.

Rest position against working position and sessions C/D (wrist v,
p5/p50/p95 unless stated): cells 4-8 p50 = 0.647 (OPEN), 0.692 (INDEX),
0.700 (PINCH), 0.729 (CLICK x10), 0.660 (DRIFT); tip v p50 = 0.587 / 0.632 /
0.647 / 0.713 / 0.606. Cell 9 REST HOLD: wrist 0.749/0.760/0.794, tip
0.762/0.855/0.908 (detected frames). Cell 10 between clicks: wrist p50 0.760
(range 0.729-0.792), tip p50 0.813. So the rest position is 0.031-0.113
higher in wrist v (lower in the image) than the working position of cells
4-8. Session D T1 wrist v 0.712/0.730/0.740; session C T1 0.750/0.786/0.834.
Rest p50 0.760 lies between D T1 and C T1; rest p5/p95 0.749/0.794 overlaps
the C T1 range and is above D T1. In CLICK FROM REST the rest hand stayed
fully in the image (no outside landmark, tip v max 0.848); in REST HOLD the
fingertips went below the bottom edge (tip v 1.021-1.022, outside True)
around the 1.087 s loss.

Blind check (built only; labels wait for the user). Source batch
`placement2_1798289382/fp_check4/`: 262 raw 320x240 tiles, shuffled (seed
20261225), index-only names `x000.png` ..., folder 700, files 600, separate
`key.csv`; key sha256
`8d1b9b622166e730a430d58132d0223928f3b65e77cafecee3d78b48ffe02173`. No tile
was opened or viewed by the agent.
- (i) Recovered frames: the union of 0.4 and 0.3 = 227 frames (cell 2 115,
  cell 3 66, cell 7 13 at 0.3 only, cell 9 33 at 0.3 only); cells with 0
  recovered frames contribute none.
- (ii) Known no-hand frames ("hand BELOW the frame": cell 2 GET_READY with
  live `n_hands == 0`) with live detection 0, 0.3 replay 0 and no hand near
  any image edge in live-detected rows +-15 (edge margin 0.05): 263 candidate
  frames, and 0 of them have the 0.3 replay zero (the 0.3 replay reports a
  hand in all 263; in scored cell 2 the 0.4 and 0.3 replays both report a
  hand in 601/601). The edge filter excluded 0. So 0 known no-hand frames
  satisfy all three conditions (fewer than 20); all of them (none) are used.
  For context, the whole run has 59 frames with live `n_hands == 0` and 0.3
  replay 0: 42 in cell 1 GET_READY (rows 0-41, before hand entry; the
  instruction there is not "hand below the frame") and 17 in cell 7 HOLD
  (rows 5037-5053, in the 0.991 s loss run while the hand was lowered). All 59
  pass the edge filter. They are not used as negative controls because they
  are not declared no-hand frames. The batch has no known no-hand tiles, so
  the false-positive rate cannot be measured from this batch.
- (iii) Known hand frames: 35 sampled (seed 20261225) from cells 9-10 scored
  frames with live `n_hands > 0` (pool 1,408).

Exact commands (the agent did not run `label_tiles.py` and did not view any
tile):

```bash
.venv/bin/python label_tiles.py --batch ~/.local/share/campad/recordings/placement2_1798289382/fp_check4 --out ~/.local/share/campad/recordings/placement2_1798289382/fp_check5
# label all 262 tiles (h/p/n/u/b/q); wait at least 60 s after saving
.venv/bin/python ~/.local/share/campad/recordings/placement2_1798289382/analysis/fp_join.py
```

Scripts and logs: `placement2_1798289382/analysis/` (`build_blind.py`,
`build_blind.log`, `fp_join.py`, `run_analysis.py`, `run_analysis.log`,
`has_060.npy`, `has_040.npy`, `has_030.npy`).

Rule applied (from the user's message): "if both cells have detection >= 95%,
the hand loss in sessions C and D was specific to how I worked in those
blocks, and the next step is a daily-use trial with click mode and my own
marks (propose its design; don't build). If either cell is below 95%, camera
clicking is not viable in my setup and pointer-and-scroll mode is the
recommendation."

Result: cell 9 REST HOLD 207/241 = 85.9% < 95% (FAIL); cell 10 CLICK FROM
REST 1201/1201 = 100.0% (PASS). One cell is below 95%. By the rule, camera
clicking is not viable in the user's setup, and pointer-and-scroll mode is
the recommendation (`campad.py --no-click` with `--max-contacts 2`; click with
the physical touchpad or keyboard). The daily-use trial with click mode and
the user's own marks is not proposed.

Pre-registered purpose (descriptive): the branch "REST HOLD is lost and CLICK
FROM REST is lower than CLICK x10" is not met: REST HOLD was lost (1.087 s)
but CLICK FROM REST is 100.0% (live) versus CLICK x10 97.4% (live), 100% vs
97.5% at 0.6 and 0.4 replay, 100% vs 98.6% at 0.3 replay. The REST HOLD loss
happened at the bottom image edge with fingertip landmarks outside the image
(tip v 1.021-1.022); in CLICK FROM REST between clicks the hand stayed inside
the image. One evening run cannot separate lighting from posture. Nothing is
adopted; no rule is changed. No README sentence becomes wrong; README is not
edited. (A later commit, 2026-12-26, adds the final recommendation text to the
README; see "Final recommendation" below.)

**Click-from-rest placement replication run `placement2_1798268542` (2026-12-26;
evening, lamp on; report only).** Found on 2026-12-26 after the first report.
`frames.npz` present, no `frames_partial.npz`, `partial=False`; note
`"evening, lamp on, click from rest"`; 6,858 rows; all 10 cells present;
scored frames per cell 240/605/678/233/224/217/1098/220/236/1116;
`video_frame == row`; time span 0.000-241.014 s; effective fps 28.45 (6,857
intervals / 241.014 s); 24 frame gaps over 50 ms (largest 428.3 ms between
frames 0 and 1; the others 50.1-59.8 ms). The video and the redetect images
were deleted by the user; `redetect/report.txt` (2026-12-26 12:43) remains.
The run is complete.

Cells 9 and 10 (live log, scored frames):

| Cell | Scored | Detected | Rejected | Wrist v p5/p50/p95 | Tip v p5/p50/p95 | Outside | Score p5/p50 | Luma | Sharp | Contrast | Rule |
|---|---:|---:|---:|---|---|---:|---|---:|---:|---:|---|
| 9 REST HOLD | 236 | 179 (75.8%) | 0 | 0.790/0.803/0.878 | 0.613/0.706/0.941 | 0 | 0.970/0.994 | 139.8 | 59.7 | 142.2 | FAIL (< 95%) |
| 10 CLICK FROM REST x10 | 1116 | 1116 (100.0%) | 30 (2.7%) | 0.848/0.874/0.906 | 0.752/0.814/0.951 | 2 | 0.978/0.994 | 142.0 | 60.3 | 144.8 | PASS |

Cell 9 lost runs: 3 runs: 1.444 s (194.596-196.040 s, rows 5550-5595), 0.243 s
(196.496-196.739 s, rows 5607-5616), and 0.000 s (one frame, row 5627,
t 197.171 s). Before the first run (row 5549) wrist v 0.864, tip v 0.974,
outside False; after it (row 5596) wrist v 0.922, tip v 0.936, outside False.
Cell 9 range over detected frames: wrist v 0.789-0.922, tip v 0.610-0.974; 0
outside landmarks, 0 rejected. Cell 10: 0 lost runs; 30 rejected frames
(2.7%), 2 frames with a landmark outside the image (tip v max 1.004); wrist v
range 0.719-0.929. Unscored GET_READY detection: cell 9 88/88, cell 10 89/91.

Other cells (live log, context): cell 7 CLICK x10 1044/1098 (95.1%), PASS, 1
lost run 1.678 s (167.877-169.556 s); cells 4-8 detection 100.0% each
(233/224/217/220 scored); cell 1 FAIL (invalid: wrist median 1.011 >= 0.95
not met with tip median 0.795; 173 outside landmarks); cell 2 FAIL (raise reps
1/5, detection 18.7%, one 32.519 s lost run); cell 3 FAIL (detection 85.3%,
longest gap 1.066 s). Working position wrist v p50: cells 4-8 0.769 / 0.766 /
0.755 / 0.826 / 0.830; tip v p50 0.556 / 0.670 / 0.657 / 0.718 / 0.736. Rest
cell 9 wrist v p50 0.803 (tip p50 0.706) lies between the working positions of
cells 4-6 (0.755-0.769) and cells 7-8 (0.826-0.830). Cell 10 between-click
wrist v 0.854/0.876/0.907 (range 0.809-0.923).

Replay (`redetect/report.txt`, scored frames): cell 9 0.6 175/236 (74.2%), 0.4
184/236 (78.0%), 0.3 190/236 (80.5%); recovered vs 0.6: 10 at 0.4 (frames
5594, 5595, 5608-5616) and 15 at 0.3 (5594-5595, 5603-5610, 5613-5616,
5627). Cell 9 is still below 95% at 0.3. Cell 10 1116/1116 (100.0%) at 0.6,
0.4 and 0.3; 0 recovered. Live 0.6 detection differs slightly from the replay
(cell 9 179 vs 175). No new replay was run (no video exists).

Cell 10 clicks (pinch ratio from stored landmarks, same method as the first
run): 21 pinch events (t = 203.579-238.428 s, min pinch 0.012-0.208, 2-55
frames below 0.24, several clustered within 2 s); the cell asked for 10
clicks. The threshold count is not a reliable click count in this run. +-0.5 s
around the 21 events: 489 frames, detection 489/489 (100.0%), wrist v
0.847/0.870/0.903, tip v 0.736/0.791/0.952. Between-click frames (627):
detection 627/627 (100.0%), wrist v 0.854/0.876/0.907, tip v 0.774/0.824/0.951;
wrist v range 0.809-0.923.

Agreement with `placement2_1798289382`:
- REST HOLD: FAIL in both runs. First run 207/241 = 85.9% (one 1.087 s loss,
  recovered at 0.3 to 241/241 = 100%); this run 179/236 = 75.8% (3 runs,
  longest 1.444 s; 0.3 replay 190/236 = 80.5%, still FAIL). This run had no
  landmark outside the image in cell 9 (tip v max 0.974); the first run had
  the index fingertip outside the image (tip v 1.02) before and after its
  loss.
- CLICK FROM REST: PASS in both runs (100.0% live detection, 100% at 0.4 and
  0.3 replay, 0 lost runs in both).
- So the two runs agree: REST HOLD fails and CLICK FROM REST passes. Two runs
  on one day, same person, same note (`evening, lamp on`), same practised
  held pose, are still one setting; they cannot separate lighting from
  posture. Descriptive only.

**Decision: the `fp_check4` blind batch is not labelled (2026-12-26).** Batch
`placement2_1798289382/fp_check4/` has 227 recovered tiles and 0 known no-hand
tiles, so it cannot measure false positives. The user will not label it and
will delete the run's video and tiles. No labels were collected, no tile was
viewed by the agent, `label_tiles.py` and `fp_join.py` were not run for this
batch, and no labels are requested.

**Note on the pre-registered rule (crude cut; 2026-12-26).** The rule was
applied as written to run `placement2_1798289382`. It is a crude cut: the cell
that matches real use (CLICK FROM REST) passed at 100% (1201/1201 live; 100%
at 0.4 and 0.3 replay), while REST HOLD failed on one 1.087 s loss (frames
5699-5731) with the index fingertip outside the image (tip v 1.02) before and
after the loss; the 0.3 replay recovered that loss (241/241, 100%). The other
side: one evening run only, a practised held pose (about one click every 3 s),
while sessions C and D showed hand loss between presses (whole-block detection
D T1 19.5%, T5 22.7%; C T1 61.3%) that this run did not reproduce. The
replication run above agrees on both cells.

**Final recommendation (README text added 2026-12-26).** The default
recommendation is pointer-and-scroll mode with physical clicks; camera
clicking is optional and noisy. Numbers stay in the research log. README
"State of the project" and "Daily use" carry the short text and the commands;
the full README is the source.

**Daily-use click trial: design only (proposed 2026-12-26; not built).** Short
configuration and protocol to test optional camera clicking in daily use:

- Config: safe mode with click enabled (`campad-toggle.sh` default, unit
  `campad.service`, `campad.py --max-contacts 2`; SUPER+SHIFT+P). Keep
  `device[campad-virtual-touchpad]:tap-to-click = false` and the current
  sensitivity. Use SUPER+SHIFT+X (`campad-mark.sh`) for ONE mark per unwanted
  click and for nothing else, so each mark is an unwanted click.
- Sessions: 3 sessions x 10 min (30 min), same tasks you already do at the
  desk, same lamp and time of day as far as practical. Each session:
  `.venv/bin/python run_trial.py --script FREE --minutes 10 --note "daily-use click trial, session N, lamp on"`
  (`--note` already exists for `FREE` in `run_trial.py`). Count intended
  clicks yourself with a tally (one mark on paper per click you meant to
  make).
- Baseline: one 10 min session with the physical touchpad only (no campad),
  same tasks, same mark key for each unwanted click; compare unwanted-click
  marks per hour.
- Measure per session: unwanted-click marks per hour; presses per minute
  from the log (`analyse_live.py`); your intended-click tally against the
  number of device presses in the log. Analysis:
  `.venv/bin/python analyse_live.py ~/.local/share/campad/recordings/live_<epoch>.npz --marks ~/.local/share/campad/recordings/marks_<epoch>.txt`
- Pass/fail rule, written before the trial: PASS if every session has at
  most 6 unwanted-click marks per hour and all 3 sessions finish without
  turning click off; FAIL if any session has more than 6 unwanted-click marks
  per hour or a session is stopped early for click noise; INCONCLUSIVE if
  fewer than 2 sessions finish. Compare with the touchpad baseline: camera
  clicking is offered as optional only if its unwanted-click rate is not
  worse than the touchpad baseline; otherwise the default stays
  pointer-and-scroll mode.
- Early stop: stop the session and switch to pointer mode if 3 unwanted-click
  marks fall in any 2 min, if any unwanted click causes a destructive or
  hard-to-reverse action, or if a click stays held and cannot be released.
- Decision: if PASS and not worse than baseline, keep camera clicking as an
  optional mode (default still pointer-and-scroll); if FAIL, keep
  pointer-and-scroll only and record that camera clicking stays optional off;
  if INCONCLUSIVE, repeat. Do not change `campad.py` constants from this
  trial.
- Limits: one person, evening/lamp light, short sample (30 min), self-typed
  tally and marks are not truth, one setting (lighting and posture not
  separated). Descriptive only.
- Small additions needed (not built): a marks-per-hour and presses-per-minute
  summary line in `analyse_live.py`; an `--intended N` option (or tally field)
  to print intended clicks next to device presses. `--note` exists already in
  `run_trial.py` for `FREE`; `campad-mark.sh` needs no change if marks are
  used only for unwanted clicks.

