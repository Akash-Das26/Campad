# campad

Use your webcam as a multitouch touchpad on Linux (Wayland / Hyprland friendly).

The research log (measurements, sessions, tool details) is in
[docs/research-log.md](docs/research-log.md).

## State of the project (2026-12-26)

This tool turns a webcam hand into a virtual touchpad. It is a prototype, not a
replacement for a touchpad.

**What works.**
- Pointer move with one finger and two-finger scroll.
- Safe mode (`--max-contacts 2`): pointer and scroll, with 3/4-finger Hyprland
  binds blocked. Start it with `campad-toggle.sh` or the systemd units.
- Pointer and scroll mode (`--no-click` with `--max-contacts 2`): pointer,
  two-finger scroll and two-finger pinch only; 3/4-finger swipes are not
  available in that mode. Click with the physical touchpad or the keyboard.
- Tools: `analyse_live.py`, `replay_*.py`, `calibrate.py`, `redetect.py`,
  `label_tiles.py`, `gain_probe.py` (details in the research log).

**What does not work (evidence in the research log).**
- Camera clicking is noisy: 47 presses in session C T1 for N = 40 typed clicks,
  and 6 stray presses in 120 s in T2.
- Tracking is lossy in the click blocks: detection falls to 19.5% in session D
  T1 and 22.7% in T5, so the hand is lost between clicks.
- Stray presses happen at about 3-4 per minute in the no-click blocks.

**What is unmeasured.** Long free use, other lighting and camera positions, a
second hand or person, drag accuracy, swipe reliability in daily use, and
whether the sensitivity 0.3 jitter is acceptable.

**Safe-mode recommendation.** Use `--max-contacts 2`, keep `PINCH_ARMED_S = 0`
and `PINCH_MIN_HOLD_S = 0`, and keep the mark key nearby.

**How to revert the sensitivity line.** In
`~/.config/hypr/UserConfigs/UserSettings.conf`, remove or comment line 20
(`device[campad-virtual-touchpad]:sensitivity = 0.3`; keep the
`tap-to-click = false` line above it), then run `hyprctl reload` and restart
campad. A backup is `UserSettings.conf.bak-20261224` in the same folder.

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
- **What it does not:** clicking by camera, and 3/4-finger swipes. With
  `--max-contacts 2`, pointer and scroll mode gives pointer, two-finger scroll
  and two-finger pinch only; 3/4-finger swipes are not available in that mode.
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
- **One hand at a time, but the other hand can take over.** The model is asked
  for two candidates and the one inside the ROI is used, so only one hand drives
  the pad at a time. The other hand can take over when the working hand is
  rejected or lost (hand-switching and two-hand frames appear in the logs). The
  `HAND_STICKY` option exists, is off by default, and was not shown to help.
- **Single camera.** The camera is exclusive while campad runs, which is why it is
  better to start it on demand than to leave it running permanently.

## License

MIT — see [LICENSE](LICENSE).
