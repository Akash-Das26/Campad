# campad

Use your webcam as a multitouch touchpad on Linux (Wayland / Hyprland friendly).

The research log (measurements, sessions, tool details) is in
[docs/research-log.md](docs/research-log.md).

## State of the project (2026-12-25)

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

**How to run.**
```bash
.venv/bin/python campad.py --dry-run --preview     # tracking only, no uinput
.venv/bin/python campad.py --max-contacts 2        # safe daily mode
.venv/bin/python run_trial.py --script FREE --minutes 10
.venv/bin/python run_trial.py --script TASKS --note "SESSION-D: task-structured repeat" \
  --libinput-log ~/libinput_sessionD.txt           # prints the sudo command for you
```
See "Usage", "Session C" and "Session D" below for cues and analysis commands.

**How to revert the sensitivity line.** In
`~/.config/hypr/UserConfigs/UserSettings.conf`, remove or comment line 20
(`device[campad-virtual-touchpad]:sensitivity = 0.3`; keep the
`tap-to-click = false` line above it), then run `hyprctl reload` and restart
campad. A backup is `UserSettings.conf.bak-20261224` in the same folder.

**This tool is not a replacement for a touchpad.** It is a camera-based
prototype with lossy tracking and noisy clicks. Keep the real touchpad for
normal work.

## Requirements

- Linux with libinput (developed on Hyprland / Wayland)
- A webcam
- Python 3.10+
- `python3-dev` and `build-essential` if `evdev` has no wheel for your Python
- XWayland for `--preview` (OpenCV's bundled Qt only ships the X11 plugin)

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### Give your user access to /dev/uinput

```bash
echo 'KERNEL=="uinput", SUBSYSTEM=="misc", GROUP="input", MODE="0660"' \
  | sudo tee /etc/udev/rules.d/60-campad-uinput.rules
echo uinput | sudo tee /etc/modules-load.d/uinput.conf
sudo usermod -aG input "$USER"
sudo udevadm control --reload-rules && sudo udevadm trigger --name-match=uinput
```

Log out and back in so the new group membership applies. Then check:

```bash
ls -l /dev/uinput    # expect: crw-rw---- 1 root input
id -nG | grep input
```

## Usage

```bash
.venv/bin/python campad.py --dry-run --preview   # tracking only, no uinput needed
.venv/bin/python campad.py --preview             # real touchpad + debug window
.venv/bin/python campad.py                       # headless
.venv/bin/python campad.py --camera /dev/video2  # pick another camera
```

The hand model is downloaded to `~/.cache/campad/hand_landmarker.task` on first run.

## Hand gestures

| Hand pose                  | Touchpad equivalent                    |
| -------------------------- | -------------------------------------- |
| fist                       | all fingers lifted (use as a clutch)   |
| one finger (index)         | move the pointer                       |
| thumb + index pinch        | left click (hold and move = drag)      |
| two fingers                | scroll / pinch zoom (spread or close)  |
| three fingers              | 3-finger swipe                         |
| four fingers               | 4-finger swipe                         |

## Pointer and scroll mode

`campad.py --no-click` sets `PINCH_CLICK = False` (default `True`):
- **What it gives:** click is always False, so stray clicks from the camera
  pinch cannot happen by construction. The virtual pad never sends a BTN_LEFT
  event. The pinch state is still computed and logged (`pinch`, `pinched`
  replay), and contacts, counts, scroll and pointer output are identical to
  the default. Replay of sessions C and D with PINCH_CLICK on and off: default
  validity VALID, off click 0 frames (default 68 presses on C, 55 on D), and
  count, contacts, flags, pinch state and pinch ratio bit-identical.
- **What it does not:** clicking by camera. It is meant for pointer, scroll
  and gestures only.
- **How to click instead:** use the physical touchpad buttons or the keyboard
  (for example a Hyprland `bindd` to a key or to a script that runs a click).
- **What the two sessions show about detection during clicking:** the camera
  hand is usually detected around a press but lost between presses in the
  click blocks (D T1 19.5%, T5 22.7% detection), so camera clicking is also
  unreliable in evening light. See "Lost hand in click blocks".
- The setting is stored in the live-log metadata (`constants` JSON,
  `PINCH_CLICK`). `run_trial.py --no-click` passes `--no-click` to campad for
  FREE or scripted runs. `scripts/campad-toggle.sh --pointer` starts the
  example unit `campad-pointer.service.example` (`--max-contacts 2
  --no-click`); copy it to `~/.config/systemd/user/campad-pointer.service`
  and edit the paths to use it. Nothing is installed automatically.

## Repo layout

- `campad.py`: detector, gesture engine, virtual touchpad and logging.
- `calibrate.py`, `redetect.py`, `label_tiles.py`: pose recording, replay and tile labelling.
- `run_trial.py`, `trial_cues.py`, `analyse_live.py`: scripted sessions and offline analysis.
- `replay_*.py`, `eval_offline.py`, `anchor_study.py`, `gain_probe.py`: offline replay and probe tools.
- `cursor_log.py`, `hypr_events.py`: cursor and Hyprland event loggers.
- `scripts/`: helper scripts: `campad-toggle.sh`, `campad-mark.sh`, `camera_test.sh`, `check_diff_sane.sh`.
- `systemd/`: unit examples for safe, full and pointer modes.
- `test_*.py`: offline tests.
- `trial_criteria.md`, `probes.md`: pre-registered criteria and probe rules (timestamps; do not edit).
- `docs/research-log.md`: the research log.

## Known limitations

- **Lighting.** Dim rooms reduce detection confidence; a missed frame streak lifts
  the contacts. Add light rather than lowering thresholds.
- **Camera placement.** The hand should stay inside `ROI` at roughly arm's length,
  at face/chest height with the palm towards the camera. The PIP bend angle handles
  moderate foreshortening but is not projection-invariant: once a finger points into
  the lens its distal segment collapses to a few pixels and the angle degrades (a
  straight finger measured 40-78 degrees in the guided pose check), so a strongly
  tilted hand can lose contacts. A finger hidden behind another is a guess for the
  landmark model and can flip the count either way.
- **Pointing the fingers straight at the lens is not supported.** Keep fingers up
  with the palm facing the camera. In one session the fingers held pointing at the
  lens were lost after about 1 s and only about half the hold had a detected hand.
  A 3D PIP angle from the world landmarks separated extended-at-lens from curled
  in that session at about 45° with 1 error in 788 samples, but that threshold was
  picked on the same 60 samples (one 1 s hold), so it is in-sample and no 3D rule is
  implemented.
- **`--preview` needs XWayland.** The script forces `QT_QPA_PLATFORM=xcb` because
  OpenCV's bundled Qt has no Wayland plugin. On a system without XWayland the debug
  window fails; the headless mode is unaffected.
- **One hand.** The model is asked for two candidates and the one inside the ROI is
  used, so a second hand or a foot in frame cannot steal the tracking; only one hand
  drives the pad at a time.
- **Single camera.** The camera is exclusive while campad runs, which is why it is
  better to start it on demand than to leave it running permanently.

## License

MIT — see [LICENSE](LICENSE).
