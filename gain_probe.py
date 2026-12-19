#!/usr/bin/env python3
"""Hands-free pointer gain probe (PROPOSAL, not run).

Creates the campad VirtualTouchpad and moves the pointer with synthetic
straight single-finger strokes at controlled speeds. No clicks, no
multi-finger contacts, no hand needed. The cursor position before and after
each stroke is read with `hyprctl cursorpos` (read-only), so no 20 Hz sampling.

Before any touchpad is created, the probe refuses to start if campad.py is
running, if campad.service or campad-full.service is active, or if a device
named campad-virtual-touchpad already exists.

Blocks (run in separate blocks):
  default      no runtime option; `hyprctl reload` clears earlier runtime options
  sensitivity  hyprctl keyword 'device[campad-virtual-touchpad]:sensitivity' 0.5
  flat         hyprctl keyword 'device[campad-virtual-touchpad]:accel_profile' flat

For each block the runtime option is applied BEFORE the virtual touchpad is
created, because Hyprland may apply device options only at device creation.
The device is closed and `hyprctl reload` runs after every block and again on
exit, including Ctrl-C and SIGTERM. `hyprctl getoption` does not accept
per-device options on Hyprland 0.53.3 ("no such option"). The script tries to
parse "default speed" for the device from `hyprctl devices`; if it is not
shown, it says so. A change in measured gain between blocks is the real check.

Each speed/axis cell starts with one dummy warm-up stroke at the target speed.
Strokes at 100 mm/s or more are 40 mm long (not 20 mm) to give libinput more
velocity history. Results go to gain_<epoch>.csv in campad.REC_DIR and a
summary table is printed.

    .venv/bin/python gain_probe.py --dry-run              # only print the plan
    .venv/bin/python gain_probe.py --block default        # one block, 60 s limit
    .venv/bin/python gain_probe.py                        # all three blocks
"""
import argparse
import contextlib
import csv
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time

import campad

DEVICE = "campad-virtual-touchpad"
SERVICES = ("campad.service", "campad-full.service")
SPEEDS_MM_S = (5.0, 20.0, 50.0, 100.0, 150.0)
STROKE_MM = 20.0            # within 20-40 mm
HIGH_SPEED_MM_S = 100.0
HIGH_STROKE_MM = 40.0       # longer stroke at high speed
REPS = 3
AXES = ("horizontal", "vertical")
EVENT_HZ = 60.0
WARMUP_S = 0.25
WARMUP_MIN_MM = 5.0
WARMUP_MAX_MM = 40.0
TIMEOUT_S = 60.0            # hard timeout for one block
PRE_S = 0.03                # wait after lifting before reading the cursor
SETTLE_S = 0.10             # wait after a stroke before reading the cursor
CENTRE_MARGIN = 0.25        # cursor must be inside the central 50% of the screen
CSV_FIELDS = ("block", "speed_mm_s", "axis", "rep", "length_mm", "duration_s",
              "before_x", "before_y", "after_x", "after_y", "dx", "dy",
              "gain_px_per_mm", "edge")
BLOCKS = (
    ("default", None, None),
    ("sensitivity", "sensitivity", "0.5"),
    ("flat", "accel_profile", "flat"),
)


class ProbeTimeout(Exception):
    pass


class ProbeInterrupted(BaseException):
    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


@contextlib.contextmanager
def _signal_guard():
    """Turn SIGINT and SIGTERM into ProbeInterrupted so finally blocks run."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def handler(signum, _frame):
        raise ProbeInterrupted(signum)

    old = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        old[sig] = signal.getsignal(sig)
        signal.signal(sig, handler)
    try:
        yield
    finally:
        for sig, h in old.items():
            signal.signal(sig, h)


def stroke_length_mm(speed):
    return HIGH_STROKE_MM if float(speed) >= HIGH_SPEED_MM_S else STROKE_MM


def plan_strokes(speeds=None, reps=None, axes=None, length_mm=None):
    speeds = SPEEDS_MM_S if speeds is None else speeds
    reps = REPS if reps is None else reps
    axes = AXES if axes is None else axes
    out = []
    for speed in speeds:
        for axis in axes:
            length = (float(length_mm) if length_mm is not None
                      else stroke_length_mm(speed))
            for rep in range(1, reps + 1):
                out.append(dict(speed=float(speed), axis=axis, rep=rep,
                                length_mm=length,
                                duration_s=length / float(speed)))
    return out


def warmup_stroke(speed, axis):
    length = min(WARMUP_MAX_MM, max(WARMUP_MIN_MM, float(speed) * WARMUP_S))
    return dict(speed=float(speed), axis=axis, rep=0, length_mm=length,
                duration_s=length / float(speed))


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


def device_block(text, name=DEVICE):
    """Return the hyprctl devices block for one device, or None."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if name in line:
            indent = len(line) - len(line.lstrip())
            block = [line]
            for nxt in lines[i + 1:]:
                if nxt.strip() and (len(nxt) - len(nxt.lstrip())) <= indent:
                    break
                block.append(nxt)
            return "\n".join(block)
    return None


def parse_default_speed(text, name=DEVICE):
    """Parse the 'default speed' line for the named device, if shown."""
    block = device_block(text, name)
    if block is None:
        return None
    m = re.search(r"default[\s_-]*speed\s*[:=]\s*"
                  r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)", block, re.I)
    return float(m.group(1)) if m else None


def _cmdline_args(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            raw = fh.read()
    except OSError:
        return []
    return [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]


def is_campad_cmdline(args):
    return any(os.path.basename(arg) == "campad.py" for arg in args)


def campad_processes():
    """PIDs whose command line runs campad.py (read-only /proc scan)."""
    try:
        entries = os.listdir("/proc")
    except OSError:
        return []
    pids = []
    for entry in entries:
        if not entry.isdigit() or int(entry) == os.getpid():
            continue
        if is_campad_cmdline(_cmdline_args(entry)):
            pids.append(int(entry))
    return pids


def service_active(name):
    """Return (active, state) for one systemd service."""
    try:
        p = subprocess.run(["systemctl", "is-active", name],
                           capture_output=True, text=True, timeout=5)
    except Exception as exc:                     # noqa: BLE001 - reported
        return False, repr(exc)
    state = (p.stdout or p.stderr or "").strip()
    return state in ("active", "activating", "reloading"), state


def preflight():
    reasons = []
    pids = campad_processes()
    if pids:
        reasons.append(f"campad.py is running (pid {pids})")
    for svc in SERVICES:
        active, state = service_active(svc)
        if active:
            reasons.append(f"{svc} is {state}")
    present, _out, _err = device_present()
    if present:
        reasons.append(f"device {DEVICE} already exists")
    if reasons:
        for reason in reasons:
            print(f"REFUSE: {reason}", flush=True)
        return False
    return True


def apply_option(opt, value):
    """Apply one runtime device option and try to read it back."""
    if opt is None:
        return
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
    steps = max(2, int(duration * EVENT_HZ))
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
    print("SUMMARY block speed_mm_s axis n median_px_per_mm min_px_per_mm "
          "max_px_per_mm spread_px_per_mm", flush=True)
    for (block, speed, axis), gains in sorted(groups.items()):
        med = _median(gains)
        lo, hi = min(gains), max(gains)
        print(f"SUMMARY {block:12s} {speed:10.1f} {axis:10s} {len(gains):2d} "
              f"{med:16.3f} {lo:13.3f} {hi:13.3f} {hi - lo:16.3f}", flush=True)


def _close_pad(pad):
    if pad is None:
        return
    try:
        pad.update([], False)
    except Exception as exc:                     # noqa: BLE001 - cleanup only
        print(f"  cleanup: lift contacts failed: {exc!r}", flush=True)
    try:
        pad.close()
    except Exception as exc:                     # noqa: BLE001 - cleanup only
        print(f"  cleanup: close failed: {exc!r}", flush=True)
    print("cleanup: all contacts lifted, device closed", flush=True)


def _write_row(writer, fh, name, stroke, before, after, dx, dy, gain, edge):
    writer.writerow(dict(block=name, speed_mm_s=stroke["speed"],
                         axis=stroke["axis"], rep=stroke["rep"],
                         length_mm=stroke["length_mm"],
                         duration_s=stroke["duration_s"],
                         before_x=before[0], before_y=before[1],
                         after_x=after[0], after_y=after[1],
                         dx=dx, dy=dy, gain_px_per_mm=gain, edge=edge))
    fh.flush()


def _run_probe_real(args, clock=time.monotonic, sleep=time.sleep):
    if not preflight():
        return 2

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

    by_name = {b[0]: b for b in BLOCKS}
    names = [b[0] for b in BLOCKS] if args.block == "all" else [args.block]
    blocks = [by_name[n] for n in names]
    strokes = plan_strokes()

    campad.ensure_private_dir(campad.REC_DIR)
    csv_path = os.path.join(campad.REC_DIR, f"gain_{int(time.time())}.csv")
    results = []
    pad = None
    timeout = False
    try:
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
            writer.writeheader()
            fh.flush()
            print(f"CSV: {csv_path}", flush=True)
            for name, opt, value in blocks:
                print(f"\nBLOCK {name}", flush=True)
                remove_options()
                apply_option(opt, value)
                pad = make_pad()
                try:
                    ok, out, _err = device_present()
                    print(f"device {DEVICE!r} listed by hyprctl devices: {ok}",
                          flush=True)
                    default_speed = parse_default_speed(out)
                    if default_speed is None:
                        print(f"  default speed for {DEVICE!r}: not shown; cannot "
                              "tell from hyprctl devices whether the option took "
                              "effect. A change in measured gain between blocks is "
                              "the real check.", flush=True)
                    else:
                        print(f"  default speed for {DEVICE!r}: "
                              f"{default_speed:.5f} from hyprctl devices; a change "
                              "in measured gain between blocks is the real check.",
                              flush=True)
                    deadline = clock() + TIMEOUT_S
                    last_key = None
                    try:
                        for stroke in strokes:
                            if clock() > deadline:
                                raise ProbeTimeout
                            key = (stroke["speed"], stroke["axis"])
                            if key != last_key:
                                pad.update([], False)
                                sleep(PRE_S)
                                run_stroke(pad, warmup_stroke(stroke["speed"],
                                                              stroke["axis"]),
                                           deadline, clock=clock, sleep=sleep)
                                last_key = key
                            pad.update([], False)
                            sleep(PRE_S)
                            before = get_cursorpos()
                            run_stroke(pad, stroke, deadline, clock=clock,
                                       sleep=sleep)
                            sleep(SETTLE_S)
                            after = get_cursorpos()
                            dx, dy = after[0] - before[0], after[1] - before[1]
                            axis_delta = (dx if stroke["axis"] == "horizontal"
                                          else dy)
                            gain = axis_delta / stroke["length_mm"]
                            edge = (after[0] <= 0 or after[1] <= 0
                                    or after[0] >= size[0] - 1
                                    or after[1] >= size[1] - 1)
                            note = " EDGE/CLAMP?" if edge else ""
                            results.append(dict(block=name, speed=stroke["speed"],
                                                axis=stroke["axis"],
                                                rep=stroke["rep"],
                                                before=before, after=after,
                                                dx=dx, dy=dy, gain=gain,
                                                edge=edge))
                            _write_row(writer, fh, name, stroke, before, after,
                                       dx, dy, gain, edge)
                            print(f"  {name} speed={stroke['speed']:5.1f} "
                                  f"axis={stroke['axis']:10s} "
                                  f"rep={stroke['rep']}/{REPS} "
                                  f"cursor {before}->{after} d=({dx},{dy}) "
                                  f"gain={gain:.3f} px/mm{note}", flush=True)
                    except ProbeTimeout:
                        timeout = True
                        print(f"TIMEOUT: block {name} hit the {TIMEOUT_S:.0f} s "
                              "limit; partial block kept", flush=True)
                        break
                finally:
                    _close_pad(pad)
                    pad = None
                    try:
                        remove_options()
                    except Exception as exc:         # noqa: BLE001 - cleanup only
                        print(f"  cleanup: reload failed: {exc!r}", flush=True)
            summarize(results)
        return 3 if timeout else 0
    finally:
        _close_pad(pad)
        pad = None
        try:
            remove_options()
        except Exception as exc:                     # noqa: BLE001 - cleanup only
            print(f"  cleanup: reload failed: {exc!r}", flush=True)


def run_probe(args, clock=time.monotonic, sleep=time.sleep):
    if args.dry_run:
        by_name = {b[0]: b for b in BLOCKS}
        names = [b[0] for b in BLOCKS] if args.block == "all" else [args.block]
        blocks = [by_name[n] for n in names]
        strokes = plan_strokes()
        print("DRY RUN: no touchpad, no hyprctl commands", flush=True)
        for name, opt, value in blocks:
            if opt is None:
                print(f"BLOCK {name}: default settings (hyprctl reload)", flush=True)
            else:
                print(f"BLOCK {name}: hyprctl keyword "
                      f"'device[{DEVICE}]:{opt}' {value}", flush=True)
            last_key = None
            for s in strokes:
                key = (s["speed"], s["axis"])
                if key != last_key:
                    w = warmup_stroke(s["speed"], s["axis"])
                    print(f"  warm-up speed={s['speed']:5.1f} mm/s "
                          f"axis={s['axis']:10s} length={w['length_mm']:.1f} mm "
                          f"duration={w['duration_s']:.3f} s", flush=True)
                    last_key = key
                print(f"  stroke speed={s['speed']:5.1f} mm/s axis={s['axis']:10s} "
                      f"rep={s['rep']}/{REPS} length={s['length_mm']:.0f} mm "
                      f"duration={s['duration_s']:.3f} s", flush=True)
            print(f"  planned strokes per block: {len(strokes)}; "
                  f"hard timeout per block: {TIMEOUT_S:.0f} s", flush=True)
        print(f"blocks: {len(blocks)}", flush=True)
        return 0
    with _signal_guard():
        return _run_probe_real(args, clock=clock, sleep=sleep)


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
    try:
        rc = run_probe(args)
    except ProbeInterrupted as exc:
        print(f"interrupted by signal {exc.signum}; cleanup done", flush=True)
        raise SystemExit(128 + exc.signum)
    except KeyboardInterrupt:
        print("interrupted; cleanup done", flush=True)
        raise SystemExit(130)
    raise SystemExit(rc)


if __name__ == "__main__":
    main()
