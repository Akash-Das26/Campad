# campad

Use your webcam as a multitouch touchpad on Linux (Wayland / Hyprland friendly).

## How it works

OpenCV grabs webcam frames and MediaPipe's Tasks API `HandLandmarker` finds the 21
hand landmarks. A small gesture engine counts extended fingers and turns each
fingertip into a touch contact, then feeds those contacts to a virtual multitouch
device created with `uinput` (python-evdev). Because that device advertises the same
evdev capabilities as a real touchpad, libinput treats it as one — so pointer
acceleration, two-finger scrolling, pinch zoom and your compositor's 3/4-finger
gestures all work without campad knowing anything about them.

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
| `EXT_RATIO`                  | Finger counts as extended when wrist→tip > ratio × wrist→PIP.                    |
| `IDX_MIN`                    | How curled the index may be and still start a pinch.                            |
| `STABLE_FRAMES`              | Frames a new finger count must persist before it is applied.                    |
| `LOST_FRAMES`                | Frames without a hand before all contacts are lifted.                           |
| `PINCH_ON`, `PINCH_OFF`      | Thumb→index distance (÷ palm length) that starts / ends a pinch.                |
| `PINCH_HOLD_S`               | Freezes the pointer briefly around a pinch so a click does not drift.           |
| `ONE_EURO`                   | One-euro filter tuning: smooths jitter at rest, stays responsive when moving.    |
| `CAM_W`, `CAM_H`, `CAM_FPS`  | Requested camera format.                                                        |

## Run at login (systemd --user)

A unit file is provided as `systemd/campad.service.example`. Copy it, replace
`/path/to/Campad` with your checkout path, then:

```bash
cp systemd/campad.service.example ~/.config/systemd/user/campad.service
# edit the paths in ~/.config/systemd/user/campad.service
systemctl --user daemon-reload
systemctl --user start campad      # or: systemctl --user stop campad
```

The camera is exclusive while campad runs, so it is usually better to start it on
demand than to `enable` it permanently. campad handles SIGTERM, so `stop` releases
the camera and lifts all contacts cleanly.

## Known limitations

- **Lighting.** Dim rooms reduce detection confidence; a missed frame streak lifts
  the contacts. Add light rather than lowering thresholds.
- **Camera placement.** The hand should stay inside `ROI` at roughly arm's length,
  at face/chest height with the palm towards the camera. Foreshortened poses (hand
  pointing into the lens) flatten the extension ratios and confuse the finger count.
- **`--preview` needs XWayland.** The script forces `QT_QPA_PLATFORM=xcb` because
  OpenCV's bundled Qt has no Wayland plugin. On a system without XWayland the debug
  window fails; the headless mode is unaffected.
- **One hand.** `num_hands=1` by design.
- **Single camera.** The camera is exclusive while campad runs, which is why it is
  better to start it on demand than to leave it running permanently.

## License

MIT — see [LICENSE](LICENSE).
