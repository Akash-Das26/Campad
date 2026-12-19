#!/usr/bin/env python3
"""Hands-free pointer gain probe (PROPOSAL, not run).

Creates the campad VirtualTouchpad and moves the pointer with synthetic
straight single-finger strokes at controlled speeds. No clicks, no
multi-finger contacts, no hand needed. The cursor position before and after
each stroke is read with `hyprctl cursorpos` (read-only), so no 20 Hz sampling.

Blocks (run in separate blocks):
  default      no runtime option; `hyprctl reload` clears earlier runtime options
  sensitivity  hyprctl keyword 'device[campad-virtual-touchpad]:sensitivity' 0.5
  flat         hyprctl keyword 'device[campad-virtual-touchpad]:accel_profile' flat

Runtime options are removed with `hyprctl reload` after every block and again
on exit. On Hyprland 0.53.3 `hyprctl getoption` does not accept per-device
options ("no such option"), so the script cannot read the value back from the
device. It checks the keyword reply and that the device is listed by
`hyprctl devices`; it prints a clear note that it cannot tell whether the
option took effect on the new device.

    .venv/bin/python gain_probe.py --dry-run              # only print the plan
    .venv/bin/python gain_probe.py --block default        # one block, 60 s limit
    .venv/bin/python gain_probe.py                        # all three blocks
"""
import argparse
import json
import math
import subprocess
import sys
import time

import campad

DEVICE = "campad-virtual-touchpad"
SPEEDS_MM_S = (5.0, 20.0, 50.0, 100.0, 150.0)
STROKE_MM = 20.0            # within 20-40 mm
REPS = 3
AXES = ("horizontal", "vertical")
TIMEOUT_S = 60.0            # hard timeout for one block
PRE_S = 0.03                # wait after lifting before reading the cursor
SETTLE_S = 0.10             # wait after a stroke before reading the cursor
CENTRE_MARGIN = 0.25        # cursor must be inside the central 50% of the screen
BLOCKS = (
    ("default", None, None),
    ("sensitivity", "sensitivity", "0.5"),
    ("flat", "accel_profile", "flat"),
)


class ProbeTimeout(Exception):
    pass


def plan_strokes(speeds=None, reps=None, axes=None, length_mm=None):
    speeds = SPEEDS_MM_S if speeds is None else speeds
    reps = REPS if reps is None else reps
    axes = AXES if axes is None else axes
    length_mm = STROKE_MM if length_mm is None else length_mm
    out = []
    for speed in speeds:
        for axis in axes:
            for rep in range(1, reps + 1):
                out.append(dict(speed=float(speed), axis=axis, rep=rep,
                                length_mm=float(length_mm),
                                duration_s=float(length_mm) / float(speed)))
    return out


def hyprctl(*args):
    """Run one hyprctl command. Returns (rc, stdout, stderr)."""
    try:
        p = subprocess.run(["hyprctl", *args], capture_output=True, text=True,
                           timeout=5)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except Exception as exc:                     # noqa: BLE001 - reported to the user
        return 1, "", repr(exc)


def parse_cursorpos(text):
    parts = text.replace("\n", " ").split(",")
    if len(parts) < 2:
        raise ValueError(f"bad cursorpos: {text!r}")
    return int(float(parts[0].strip())), int(float(parts[1].strip()))


def get_cursorpos():
    rc, out, err = hyprctl("cursorpos")
    if rc != 0:
        raise RuntimeError(f"hyprctl cursorpos failed: rc={rc} {out!r} {err!r}")
    return parse_cursorpos(out)


def get_screen_size():
    rc, out, err = hyprctl("monitors", "-j")
    if rc != 0:
        raise RuntimeError(f"hyprctl monitors -j failed: rc={rc} {out!r} {err!r}")
    monitors = json.loads(out)
    if not monitors:
        raise RuntimeError("hyprctl monitors -j returned no monitors")
    mon = next((m for m in monitors if m.get("focused")), monitors[0])
    return int(mon["width"]), int(mon["height"])


def in_centre(pos, size, margin=CENTRE_MARGIN):
    x, y = pos
    w, h = size
    return (margin * w <= x <= (1.0 - margin) * w
            and margin * h <= y <= (1.0 - margin) * h)


def make_pad():
    return campad.VirtualTouchpad()


def device_present():
    rc, out, err = hyprctl("devices")
    return rc == 0 and DEVICE in out, out, err


def apply_option(opt, value):
    """Apply one runtime device option and try to read it back."""
    if opt is None:
        rc, out, err = hyprctl("reload")
        print(f"  hyprctl reload -> rc={rc} out={out!r} err={err!r}", flush=True)
    else:
        key = f"device[{DEVICE}]:{opt}"
        rc, out, err = hyprctl("keyword", key, value)
        print(f"  hyprctl keyword {key!r} {value!r} -> rc={rc} out={out!r} err={err!r}",
              flush=True)
        rc2, out2, err2 = hyprctl("getoption", key)
        print(f"  hyprctl getoption {key!r} -> rc={rc2} out={out2!r} err={err2!r}",
              flush=True)
        low = out2.lower()
        if rc2 != 0 or "no such option" in low or "invalid" in low:
            print("  NOTE: cannot read back this per-device option; cannot tell from "
                  "hyprctl whether it took effect on the new device.", flush=True)


def remove_options():
    rc, out, err = hyprctl("reload")
    print(f"  hyprctl reload -> rc={rc} out={out!r} err={err!r}", flush=True)


def _endpoints(axis, length_mm):
    length_u = length_mm * campad.PAD_RES
    cx, cy = campad.PAD_W / 2.0, campad.PAD_H / 2.0
    if axis == "horizontal":
        return (cx - length_u / 2.0, cy), (cx + length_u / 2.0, cy)
    return (cx, cy - length_u / 2.0), (cx, cy + length_u / 2.0)


def run_stroke(pad, stroke, deadline, clock=time.monotonic, sleep=time.sleep):
    """Send one straight single-finger stroke; contacts are lifted at the end."""
    start, end = _endpoints(stroke["axis"], stroke["length_mm"])
    duration = stroke["duration_s"]
    steps = max(2, int(duration * 60.0))
    t0 = clock()
    pad.update([(start[0], start[1])], False)
    try:
        for k in range(1, steps + 1):
            target = t0 + duration * k / steps
            now = clock()
            if now > deadline:
                raise ProbeTimeout
            wait = target - now
            if wait > 0:
                sleep(min(wait, max(0.0, deadline - now)))
            if clock() > deadline:
                raise ProbeTimeout
            frac = k / steps
            pad.update([(start[0] + (end[0] - start[0]) * frac,
                         start[1] + (end[1] - start[1]) * frac)], False)
    finally:
        pad.update([], False)


def _median(values):
    vals = sorted(values)
    n = len(vals)
    if not n:
        return None
    if n % 2:
        return vals[n // 2]
    return 0.5 * (vals[n // 2 - 1] + vals[n // 2])


def summarize(results):
    groups = {}
    for r in results:
        groups.setdefault((r["block"], r["speed"], r["axis"]), []).append(r["gain"])
    for (block, speed, axis), gains in sorted(groups.items()):
        med = _median(gains)
        print(f"SUMMARY {block:12s} speed={speed:5.1f} mm/s axis={axis:10s} "
              f"n={len(gains)} median_gain={med:.3f} px/mm", flush=True)


def run_probe(args, clock=time.monotonic, sleep=time.sleep):
    by_name = {b[0]: b for b in BLOCKS}
    names = [b[0] for b in BLOCKS] if args.block == "all" else [args.block]
    blocks = [by_name[n] for n in names]
    strokes = plan_strokes()

    if args.dry_run:
        print("DRY RUN: no touchpad, no hyprctl commands", flush=True)
        for name, opt, value in blocks:
            if opt is None:
                print(f"BLOCK {name}: default settings (hyprctl reload)", flush=True)
            else:
                print(f"BLOCK {name}: hyprctl keyword "
                      f"'device[{DEVICE}]:{opt}' {value}", flush=True)
            for s in strokes:
                print(f"  stroke speed={s['speed']:5.1f} mm/s axis={s['axis']:10s} "
                      f"rep={s['rep']}/{REPS} length={s['length_mm']:.0f} mm "
                      f"duration={s['duration_s']:.3f} s", flush=True)
        print(f"planned strokes per block: {len(strokes)}; "
              f"hard timeout per block: {TIMEOUT_S:.0f} s; "
              f"blocks: {len(blocks)}", flush=True)
        return 0

    size = get_screen_size()
    pos = get_cursorpos()
    print(f"screen size: {size[0]}x{size[1]}; cursor: {pos}", flush=True)
    if not in_centre(pos, size):
        if args.move_cursor:
            cx, cy = size[0] // 2, size[1] // 2
            rc, out, err = hyprctl("dispatch", "movecursor", str(cx), str(cy))
            print(f"hyprctl dispatch movecursor {cx} {cy} -> rc={rc} "
                  f"out={out!r} err={err!r}", flush=True)
            pos = get_cursorpos()
            print(f"cursor after move: {pos}", flush=True)
        if not in_centre(pos, size):
            print("REFUSE: cursor is not in the screen centre area; hold it there "
                  "or pass --move-cursor", flush=True)
            return 2

    pad = None
    results = []
    timeout = False
    try:
        pad = make_pad()
        ok, out, err = device_present()
        print(f"device {DEVICE!r} listed by hyprctl devices: {ok}", flush=True)
        if not ok:
            print("  NOTE: device name not found in hyprctl devices; check the name.",
                  flush=True)
        for name, opt, value in blocks:
            print(f"\nBLOCK {name}", flush=True)
            apply_option(opt, value)
            ok, _out, _err = device_present()
            print(f"  device {DEVICE!r} present after option: {ok}", flush=True)
            deadline = clock() + TIMEOUT_S
            try:
                for stroke in strokes:
                    if clock() > deadline:
                        raise ProbeTimeout
                    pad.update([], False)
                    sleep(PRE_S)
                    before = get_cursorpos()
                    run_stroke(pad, stroke, deadline, clock=clock, sleep=sleep)
                    sleep(SETTLE_S)
                    after = get_cursorpos()
                    dx, dy = after[0] - before[0], after[1] - before[1]
                    axis_delta = dx if stroke["axis"] == "horizontal" else dy
                    gain = axis_delta / stroke["length_mm"]
                    edge = (after[0] <= 0 or after[1] <= 0
                            or after[0] >= size[0] - 1 or after[1] >= size[1] - 1)
                    note = " EDGE/CLAMP?" if edge else ""
                    results.append(dict(block=name, speed=stroke["speed"],
                                        axis=stroke["axis"], rep=stroke["rep"],
                                        before=before, after=after, dx=dx, dy=dy,
                                        gain=gain, edge=edge))
                    print(f"  {name} speed={stroke['speed']:5.1f} axis={stroke['axis']:10s} "
                          f"rep={stroke['rep']}/{REPS} cursor {before}->{after} "
                          f"d=({dx},{dy}) gain={gain:.3f} px/mm{note}", flush=True)
            except ProbeTimeout:
                timeout = True
                print(f"TIMEOUT: block {name} hit the {TIMEOUT_S:.0f} s limit; "
                      "partial block kept", flush=True)
                break
            finally:
                remove_options()
        summarize(results)
        return 3 if timeout else 0
    finally:
        if pad is not None:
            try:
                pad.update([], False)
            finally:
                pad.close()
            print("cleanup: all contacts lifted, device closed", flush=True)
        try:
            remove_options()
        except Exception:                         # noqa: BLE001 - cleanup only
            pass


def main():
    ap = argparse.ArgumentParser(description="hands-free pointer gain probe (proposal)")
    ap.add_argument("--dry-run", action="store_true",
                    help="only print the planned strokes; no touchpad, no hyprctl")
    ap.add_argument("--block", choices=("all",) + tuple(b[0] for b in BLOCKS),
                    default="all", help="which block to run (default all; each block "
                                        "has its own 60 s hard timeout)")
    ap.add_argument("--move-cursor", action="store_true",
                    help="if the cursor is not in the centre area, move it to the "
                         "screen centre with hyprctl dispatch movecursor (needs the "
                         "user's OK; position move only)")
    args = ap.parse_args()
    raise SystemExit(run_probe(args))


if __name__ == "__main__":
    main()
