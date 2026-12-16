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

Live logging: `--log` writes every frame (timestamps, 2D and world landmarks,
flags, angles, pinch ratio, palm ratio, engine count, click, contact positions, and
the engine constants as metadata; no images) to
`~/.local/share/campad/recordings/live_<epoch>.npz`. Frames go into preallocated
numpy buffers. The periodic flush every 10 s runs on a background thread without
the load-back check, so the camera loop does not wait for the write; the save at
exit is synchronous and does the load-back check. Saves use the same
temp-file/rename and partial-file rules as the recorders. `--log-events` prints
only count changes, presses and releases with timestamps.

```bash
.venv/bin/python campad.py --dry-run --log --log-events
.venv/bin/python analyse_live.py            # newest live_*.npz (offline only)
```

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
| `ONE_EURO`                   | One-euro filter tuning: smooths jitter at rest, stays responsive when moving.    |
| `CAM_W`, `CAM_H`, `CAM_FPS`  | Requested camera format.                                                        |

### Option inventory

Every option added during tuning. Default is OFF except `INDEX_REQUIRED_TOUCHDOWN`.
"Adopt" means a candidate worth enabling after more data; "keep off" means kept in
the code, default off, evidence thin; "reject" means the code was removed.

| Option (constants) | Default | What it fixes | Evidence (clips / frames) | Status |
| ------------------ | ------- | ------------- | ------------------------- | ------ |
| `TOUCHDOWN_GATE`, `TOUCHDOWN_RATIO_MIN` | OFF | touch-down from 0 contacts and pinch start while the hand is edge-on (2D palm length ÷ width below the minimum) | old fist pose 0: 15/15 wrong frames → 0; old lens pose 2 frames; new fist pose 0 (2.58–3.21 s): not fixed (palm 1.10 at onset); 49 frames changed in the 21 phased clips (pinchdrag_r2 45: REST 28, RAISE 17; press 1.49 → 1.57 s; scroll2_down_r3 4 LOWER); `@intended` 83.9% unchanged | keep off |
| `INDEX_REQUIRED_TOUCHDOWN` | ON | ring + pinky flags ON with index OFF (0011, 0001) touching down as 2 contacts in a fist | both fist failures fixed: old 15/15 → 0/15, new 18/18 → 0/18; new fist pose count% 81 → 100; 0 frames changed in the 21 phased clips, `@intended` 83.9% unchanged; non-prefix flags in the 21 phased clips: 1 frame (`1101`, swipe4_left, outside MOVE+HOLD); 0 in MOVE+HOLD. In-sample: the two fist stretches motivated it; out-of-sample check = live log | adopt (enabled) |
| `PREFIX_ONLY` | OFF | any non-prefix flag pattern (e.g. 0001, 0110, 1101) creating or changing a count; holds the previous output instead | same measured result as `INDEX_REQUIRED_TOUCHDOWN` on all clips (0 changed phased frames, both fist windows → 0); no real pose used a non-prefix pattern in MOVE+HOLD (0 frames in all 7 gestures); index flicker OFF during a 3-finger swipe did not appear (0 non-prefix frames in the swipe clips) | keep off |
| `SWIPE_LATCH`, `SWIPE_LATCH_FRAMES`, `SWIPE_MOVE_SPEED` | OFF / 8 / 0.10 | ±1 count change during a fast 3/4-finger move | swipe3_right_r2 74 → 76%, changed frames 3 → 2; r3 unchanged; all 83.9 → 84.0%; intended 3 → 4 cost +5 frames ≈ 167 ms | keep off |
| `PINCH_RELEASE_FRAMES`, `PINCH_OTHERS_MIN` | 1 / 1 | threshold chatter: a held pinch spikes to 0.36 for one frame (> `PINCH_OFF` 0.35), the click releases and re-presses | N = 2/3/4 with others ≥ 2 identical on 3 clips: presses 2 → 1, releases → 0, broken drags 3 → 0, scroll2_down_r3 `@intended` 82 → 100%, integrity 47 → 100%, click held to clip end (`end` = 3); guided pinch pose 5 count 99.1%, click 90.7% (off 1.0–1.34 s) unchanged | adopt candidate |
| `TOUCHDOWN_SETTLE`, `TOUCHDOWN_SETTLE_SPEED`, `TOUCHDOWN_SETTLE_S` | OFF / 0.20 / 0.15 s | touch-down from 0 contacts while the hand is still moving (RAISE, REST); entry starts before MOVE | tuned on the 21 clips: RAISE contact frames 504 → 487 (−17); entry misclassifications 11 → 8 (fixes scroll2_down_r3, spread2_r2, swipe3_right_r1, swipe3_left_r1; breaks swipe3_left_r2); `@intended` 83.9 → 83.3% (swipe3_left_r1 18 → 12); guided new "index" pose touch-down delay 69 → 200 ms, count% 97.2 → 93.4, other guided poses unchanged. X = 0.50 keeps `@intended` and poses, but changes almost nothing (entry mis 11 → 11, RAISE 504 → 502) | keep off |
| `PINCH_START_FRAMES` (pinch-start dwell) | — | candidate: pinch must hold N frames before it starts | N = 2/3/4/5: no fix; static pinch pose count 99.1% and click 90.7% unchanged | reject (removed) |
| `PINCH_DOWN_SPEED_MAX` | — | candidate: block pinch start while the hand moves down fast | 0.10 ROI units/s: no effect; 0.05 delays r1 press by 0.07 s | reject (removed) |
| `PINCH_ARMED`, `PINCH_ARM_WINDOW_S`, `PINCH_ARM_SPEED_MAX` | — | candidate: pinch may start only if index was ON, pinch open and hand slow recently | r3 0 presses; `@intended` 79.8% (worse) | reject (removed) |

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

## Toggle keybind

The camera is exclusive while campad runs, so start it on demand. The helper script
starts or stops the user service and shows a notification:

```bash
install -m 755 scripts/campad-toggle.sh ~/.config/hypr/scripts/campad-toggle.sh
```

Then bind it (hyprlang, Hyprland 0.54 and older):

```ini
bindd = SUPER SHIFT, P, Toggle webcam touchpad, exec, $scriptsDir/campad-toggle.sh
```

`SUPER+P` is normally already bound to pseudo-tiling, hence the extra modifier.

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
.venv/bin/python calibrate.py --dynamic --preview     # old flat gesture clips (3 reps each)
.venv/bin/python calibrate.py --emit ~/.local/share/campad/recordings/campad_dyn_*.npz   # replay into uinput
.venv/bin/python eval_offline.py --split                   # metrics, fit vs holdout
.venv/bin/python eval_offline.py --baseline                # same table, old ratio rule
.venv/bin/python -m unittest test_placement test_foreshorten test_no_overwrite test_candidates test_live_log test_analyse_live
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
after the first release), `brk` = broken drags (release then re-press within 1 s
while the hand stays tracked), `end` = press still down on the last frame.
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

**Lost data.** The measurement numbers quoted earlier in this project — the
`@intended` figures, the anchor-study tables in commit messages, and the 40–78°
angle range below — were measured on a recording set that is now lost; they cannot
be re-verified and will be re-measured with the new recorder.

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
