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
