# campad

Use your webcam as a multitouch touchpad on Linux (Wayland / Hyprland friendly).

The research log (measurements, sessions, tool details) is in [docs/research-log.md](docs/research-log.md).

## State of the project (2026-12-26)

This tool turns a webcam hand into a virtual touchpad. It is a prototype, not a replacement for a touchpad.

**Default recommendation: pointer-and-scroll mode with physical clicks.**
Use `campad.py --no-click --max-contacts 2` or `campad-toggle.sh --pointer`;
click with the physical touchpad or the keyboard. Camera clicking is optional
and noisy: stray presses happen at about 3-4 per minute in no-click blocks, and
typed and device click counts differ (details in the [research log](docs/research-log.md)).

**What works:** pointer move with one finger, two-finger scroll, and four modes.

| Mode | Command | Contacts | Camera click |
| ---- | ------- | -------- | ------------ |
| Safe (default) | `campad-toggle.sh` | 2 | yes |
| Full | `campad-toggle.sh --full` | up to 4 | yes |
| Full, no click | `campad-toggle.sh --full-noclick` | up to 4 | no |
| Pointer and scroll | `campad-toggle.sh --pointer` | 2 | no |
Safe and pointer mode block 3/4-finger binds; full mode reaches them. Tools:
`analyse_live.py`, `replay_*.py`, `calibrate.py`, `redetect.py`,
`label_tiles.py`, `gain_probe.py` (details in the research log).

**What is not reliable (evidence in the [research log](docs/research-log.md)).**
- Sessions C and D were task-structured with a typed click count. Camera
  clicking was noisy (47 presses in session C T1 for 40 typed clicks), and
  tracking was lossy in the click blocks (detection 19.5% in D T1, 22.7% in
  T5), so the hand was lost between clicks.
- The click-from-rest placement runs were detected at 100% in the click cell
  (practised, held pose); REST HOLD failed in both runs (85.9% and 75.8%).
  In the earlier sessions the hand left the image between clicks; the logs
  cannot separate posture from lighting.
- Stray presses happen at about 3-4 per minute in the no-click blocks.

**What is unmeasured.** Long free use, other lighting and camera positions, a
second hand or person, drag accuracy, swipe reliability in daily use, and
whether the sensitivity 0.3 jitter is acceptable.

**Optional tip: sensitivity.** In `~/.config/hypr/UserConfigs/UserSettings.conf`,
add `device[campad-virtual-touchpad]:sensitivity = 0.3`. In one probe this raised
the measured gain about 1.7x (details in the [research log](docs/research-log.md)).
To revert it, remove or comment that line, keep `tap-to-click = false`, then run
`hyprctl reload` and restart campad.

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

## Daily use

Start or stop a mode with its key: SUPER+SHIFT+L pointer and scroll (no click),
SUPER+SHIFT+P safe. If any mode runs, the key stops it; else it starts its
mode. The keys call `~/.config/hypr/scripts/campad-toggle.sh` and
`~/.config/hypr/scripts/campad-mark.sh`.

```bash
~/.config/hypr/scripts/campad-toggle.sh --pointer       # pointer and scroll, SUPER+SHIFT+L
~/.config/hypr/scripts/campad-toggle.sh                 # safe, SUPER+SHIFT+P
~/.config/hypr/scripts/campad-toggle.sh --full          # full, up to 4 contacts (no key yet)
~/.config/hypr/scripts/campad-toggle.sh --full-noclick  # full, no camera click (no key yet)
# press the same key again to stop, or stop every mode:
systemctl --user stop campad campad-full campad-fullnoclick campad-pointer
# check which unit is running (active or inactive per unit):
systemctl --user is-active campad campad-full campad-fullnoclick campad-pointer
~/.config/hypr/scripts/campad-mark.sh                   # unwanted-click mark, SUPER+SHIFT+X
```

Revert the sensitivity setting: remove or comment the line
`device[campad-virtual-touchpad]:sensitivity = 0.3` in
`~/.config/hypr/UserConfigs/UserSettings.conf`, keep
`device[campad-virtual-touchpad]:tap-to-click = false`, then run `hyprctl reload`
and restart campad.

## Hand gestures

| Hand pose                  | Touchpad equivalent                    |
| -------------------------- | -------------------------------------- |
| fist                       | all fingers lifted (use as a clutch)   |
| one finger (index)         | move the pointer                       |
| thumb + index pinch        | left click (hold and move = drag)      |
| two fingers                | scroll / pinch zoom (spread or close)  |
| three fingers              | 3-finger swipe                         |
| four fingers               | 4-finger swipe                         |

3/4-finger swipes need full mode (`--full` or `--full-noclick`, not safe mode)
and are untested in daily use. Pinch-click is noisy; see the
[research log](docs/research-log.md).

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
- `systemd/`: unit examples for safe, full, full no-click and pointer modes.
- `test_*.py`: offline tests.
- `trial_criteria.md`, `probes.md`: pre-registered criteria and probe rules (timestamps; do not edit).
- `docs/research-log.md`: the research log.

## Known limitations

- **Lighting.** Dim rooms reduce detection confidence; a missed frame streak lifts
  the contacts. Lighting effects were not established; see the
  [research log](docs/research-log.md).
- **Camera placement.** The hand should stay inside `ROI` at roughly arm's length,
  at face/chest height with the palm towards the camera. The PIP bend angle handles
  moderate foreshortening but is not projection-invariant: once a finger points into
  the lens its distal segment collapses to a few pixels and the angle degrades, so
  a strongly tilted hand can lose contacts. A finger hidden behind another is a
  guess for the landmark model and can flip the count either way.
- **Pointing the fingers straight at the lens is not supported.** Keep fingers up
  with the palm facing the camera; pointing at the lens often loses the hand
  (details in the [research log](docs/research-log.md)).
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
