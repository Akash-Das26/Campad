# Probe notes

## Pre-registered validity check for gain_probe.py

Timestamp: 2026-12-19 20:29 IST. Written before any gain_probe run (and before
the dry run).

- Scope: default block only. The sensitivity and flat blocks have no
  expectation; their results are compared with the default block.
- Cells: each default block cell at speed 5 mm/s and 20 mm/s, for horizontal
  and vertical axes (four cells).
- Statistic: the median gain in px/mm over the non-clamped strokes of the
  cell, from the primary summary (late strokes included).
- Rule: every such cell must have a median from 8.0 to 13.0 px/mm inclusive.
- If a required cell is missing, has no non-clamped strokes, or its median is
  outside 8.0 to 13.0 px/mm, the probe is INVALID. Fix the probe before any
  further run. Do not change this expectation after seeing data.

## Other rules fixed before the run

- Clamped stroke: the cursor ends within 3 px of a screen edge, or its net
  cursor travel is less than 50% of the median net travel of the same
  block/speed/axis cell. Clamped strokes are kept in the CSV with a flag,
  counted separately per cell, and excluded from medians.
- Late stroke: the maximum sleep lateness (monotonic clock, actual event time
  minus target time) is above 20 ms. The summary reports medians with and
  without late strokes. Late strokes are not used silently to explain results.
- Re-centring: after preflight passes, gain_probe.py uses only
  `hyprctl dispatch movecursor` to move the cursor to the screen centre
  (inside the central 50% region) before every warm-up and measured stroke.
  No other dispatch is allowed. The dry run lists every planned move.
- Option order per block: `hyprctl reload` (remove options), apply the option
  with `hyprctl keyword`, then create the device. If hyprctl cannot confirm
  that a keyword applies to a device created after the keyword, the
  block-to-block change in measured gain is the only evidence.

## Sensitivity curve pre-registration

Timestamp: 2026-12-20 13:21 IST. Written before any sensitivity-curve run.

- Measured values only. Interpolation between sensitivity values is not
  evidence and is not used.
- Planned runs in one session: the default block, then `--block sensitivity`
  with `--sensitivity 0.2`, `--sensitivity 0.3`, and `--sensitivity 0.4`
  (one block each, about 50 s). The default block in the same session is the
  same-day comparison for every sensitivity value.
- Analysis: for each sensitivity value, report the ratio of medians to the
  default block per cell (speed and axis), with n on each side. A ratio near
  1.0 means the keyword did not affect a device created after the keyword.
  Cells with n under 3, or with clamped, late, or cross-axis strokes that
  leave too few clean strokes, are not used to claim an effect.
- The 8.0-13.0 px/mm validity check for the default block above stays
  unchanged.
- Sensitivity blocks use 15 mm strokes at every speed. Existing warm-up and
  re-centring stay unchanged. Clamped and late rules stay unchanged.
- Cross-axis stroke: displacement on the other axis exceeds 5% of the net
  travel. Cross-axis strokes are excluded from medians, kept in the CSV with
  a flag, and counted per cell.
- Expected travel check from the code: `SENSITIVITY_STROKE_MM` is 15 mm. At
  the highest measured gain at sensitivity +0.5 (26.3 px/mm at 20 and
  50 mm/s), 15 mm gives 394.5 px. From screen centre (960, 600) the nearest
  edge is 600 px away, so 40% is 240 px. 394.5 px is 65.8% of the distance to
  the nearest edge (41.1% of the 960 px horizontal distance), so the stroke
  does NOT meet the 40% condition. It still ends 205.5 px inside the nearest
  edge (600 - 394.5), so no edge clamp is expected. This is recorded here
  before any run; the 15 mm length is kept as requested.

## Clarification: 15 mm stroke travel (2026-12-20 13:31 IST)

The 40% of the distance-to-edge figure above was an arbitrary design rule,
not a validity criterion, and it is not a pass/fail test. The user decided to
keep the 15 mm sensitivity strokes. Evidence from the 2026-12-19 sensitivity
+0.5 block: the 20 mm strokes at 5, 20 and 50 mm/s (about 480-526 px travel)
ran with no clamps; only the 40 mm strokes clamped. At +0.5, 15 mm is about
394 px and ends about 205 px inside the screen edge. The clamp and cross-axis
flags decide which strokes enter the medians. The earlier text above is left
unchanged.

## Live config sensitivity 0.3 (2026-12-24)

While `device[campad-virtual-touchpad]:sensitivity = 0.3` is in
`~/.config/hypr/UserConfigs/UserSettings.conf`, `gain_probe.py`'s default block
runs `hyprctl reload` only, so the setting stays, and its pre-registered default
validity check (each 5 and 20 mm/s cell must be 8.0-13.0 px/mm) will fail by
design: the measured 0.3 gains on Dec 22 are 17.13 and 18.73 px/mm, so all
four cells print INVALID and the probe prints PROBE INVALID. Read that as
evidence that the sensitivity setting applied, not as a probe fault.
