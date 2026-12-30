# Campad

Use your webcam as a multitouch touchpad on Linux (Wayland / Hyprland friendly).

The research log (measurements, sessions, tool details) is in [docs/research-log.md](docs/research-log.md).

## State of the project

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
Safe and pointer mode block 3/4-finger binds; full mode reaches them. Tools in
`tools/`: `analyse_live.py`, `replay_*.py`, `calibrate.py`, `redetect.py`,
`label_tiles.py`, `gain_probe.py` (details in the research log).

**What is not reliable (evidence in the [research log](docs/research-log.md)).**
- Sessions C and D (typed click count): camera clicking was noisy (47 presses
  in C T1 for 40 typed clicks) and tracking was lossy in the click blocks
  (detection 19.5% in D T1, 22.7% in T5), so the hand was lost between clicks.
- The click-from-rest placement runs were detected at 100% in the click cell
  (practised, held pose); REST HOLD failed in both runs (85.9%, 75.8%). Earlier
  sessions lost the hand between clicks; the logs cannot separate posture from
  lighting.
- Stray presses happen at about 3-4 per minute in the no-click blocks.

**What is unmeasured.** Long free use, other lighting and camera positions, a second
hand or person, drag accuracy, swipe reliability in daily use, and whether the sensitivity 0.3 jitter is acceptable.

**Optional tip: sensitivity.** In `~/.config/hypr/UserConfigs/UserSettings.conf`,
add `device[campad-virtual-touchpad]:sensitivity = 0.3`. In one probe this raised
the measured gain about 1.7x (details in the [research log](docs/research-log.md)).
To revert, remove or comment that line, keep `tap-to-click = false`, run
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

Or use the offline installer for the units, scripts, Hyprland/Waybar lines and system files: `scripts/install.sh --dry-run`, `scripts/install.sh --apply`, `scripts/install.sh --apply --system` (see [docs/install.md](docs/install.md)).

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

Press SUPER+SHIFT+P to open the campad menu: Pointer and scroll (no click),
Safe (2 fingers, camera click), Full (up to 4 fingers, camera click), Full, no
click (up to 4 fingers), Stop campad (when a mode runs), and Mark unwanted
moment. The key calls `~/.config/hypr/scripts/campad-menu.sh`. With Waybar, the bar icon shows only while campad runs: left click opens the menu, right click stops every mode, and the icon glows while on. The module snippet is in [docs/waybar-module.md](docs/waybar-module.md).

```bash
~/.config/hypr/scripts/campad-toggle.sh --pointer       # pointer and scroll, no click
~/.config/hypr/scripts/campad-toggle.sh                 # safe, 2 fingers, camera click
~/.config/hypr/scripts/campad-toggle.sh --full          # full, up to 4 contacts
~/.config/hypr/scripts/campad-toggle.sh --full-noclick  # full, no camera click
# stop every mode:
systemctl --user stop campad campad-full campad-fullnoclick campad-pointer
# check which unit is running (active or inactive per unit):
systemctl --user is-active campad campad-full campad-fullnoclick campad-pointer
~/.config/hypr/scripts/campad-mark.sh                   # unwanted-click mark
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
and are untested in daily use. Pinch-click is noisy; see the [research log](docs/research-log.md).

## Pointer and scroll mode

`campad.py --no-click` sets `PINCH_CLICK = False` (default `True`):
- **What it gives:** click is always False, so stray clicks from the camera
  pinch cannot happen by construction. The virtual pad never sends a BTN_LEFT
  event. Pinch is still computed and logged (`pinch`, `pinched` replay);
  contacts, counts, scroll and pointer output match the default. Replay of C
  and D with PINCH_CLICK on/off: default VALID, off click 0 frames (default 68
  presses on C, 55 on D), count, contacts, flags, pinch and ratio identical.
- **What it does not:** camera click and 3/4-finger swipes. With
  `--max-contacts 2` it gives pointer, two-finger scroll and two-finger pinch;
  3/4-finger swipes are not available in that mode.
- **How to click instead:** use the physical touchpad buttons or the keyboard
  (for example a Hyprland `bindd` to a key or to a script that runs a click).
- **Detection during clicking (sessions C, D):** the hand is usually detected
  around a press but lost between presses (D T1 19.5%, T5 22.7%), so camera
  clicking is also unreliable in evening light. See "Lost hand in click blocks".
- Stored in the live-log metadata (`constants` JSON, `PINCH_CLICK`).
  `tools/run_trial.py --no-click` passes `--no-click` to campad for FREE or
  scripted runs. `scripts/campad-toggle.sh --pointer` starts the example unit
  `campad-pointer.service.example` (`--max-contacts 2 --no-click`); copy it to
  `~/.config/systemd/user/campad-pointer.service` and edit the paths. Nothing
  is installed automatically.

## Repo layout

```
campad/
├── campad.py              main program (stays at root; the systemd units call it)
├── README.md  LICENSE  requirements.txt  .gitignore
├── trial_criteria.md  probes.md    pre-registration files, left where they are
├── docs/                  research-log.md
├── scripts/               toggle, mark and guard scripts (unchanged)
├── systemd/               unit examples (unchanged)
├── tools/                 analysis, replay, calibration, trial runner, loggers
└── tests/                 every test_*.py
```

## Development

Tools live in `tools/`; tests live in `tests/`. Run the full offline suite and
the compile guard from the repo root with `scripts/run_tests.sh` (or
`.venv/bin/python -m unittest discover -s tests -t .`). Analysis scripts
outside the repo that import project modules need `tools/` on `PYTHONPATH`,
for example `PYTHONPATH=/path/to/Campad/tools`.

## Known limitations

- **Lighting.** Dim rooms reduce detection confidence; a missed frame streak lifts
  the contacts. Lighting effects were not established; see the [research log](docs/research-log.md).
- **Camera placement.** The hand should stay inside `ROI` at roughly arm's length,
  at face/chest height with the palm towards the camera. The PIP bend angle handles
  moderate foreshortening but is not projection-invariant: a finger pointing into
  the lens collapses to a few pixels and the angle degrades, so a tilted hand can
  lose contacts. A finger hidden behind another can flip the count either way.
- **Pointing the fingers straight at the lens is not supported.** Keep fingers up
  with the palm facing the camera; pointing at the lens often loses the hand
  (details in the [research log](docs/research-log.md)).
- **`--preview` needs XWayland.** The script forces `QT_QPA_PLATFORM=xcb` because
  OpenCV's bundled Qt has no Wayland plugin. Without XWayland the debug window fails; the headless mode is unaffected.
- **One hand at a time, but the other hand can take over.** The model is asked
  for two candidates and the one inside the ROI is used. The other hand can take
  over when the working hand is rejected or lost (hand-switching and two-hand
  frames appear in the logs). `HAND_STICKY` is off by default; it did not help.
- **Single camera.** The camera is exclusive while campad runs, which is why it is
  better to start it on demand than to leave it running permanently.

## Uninstall

Uninstall (see [docs/uninstall.md](docs/uninstall.md)): `scripts/uninstall.sh --dry-run`, `scripts/uninstall.sh --apply`, `scripts/uninstall.sh --apply --system`; restore with `scripts/uninstall.sh --restore FOLDER`.

## License

MIT — see [LICENSE](LICENSE).
