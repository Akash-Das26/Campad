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

After preflight passes, the cursor is moved to the screen centre with
`hyprctl dispatch movecursor` before every warm-up and measured stroke. Only
that position move is dispatched. Clamped strokes (cursor ends within 3 px of
a screen edge, or net travel is less than half the median travel of the same
cell) are flagged in the CSV, counted per cell, and excluded from medians. The
real event times and sleep lateness are recorded per stroke; strokes with max
lateness above 20 ms are flagged late, and the summary is printed with and
without late strokes. The default 5 and 20 mm/s cells have a pre-registered
validity check in probes.md.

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
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import campad

DEVICE = "campad-virtual-touchpad"
SERVICES = ("campad.service", "campad-full.service")
SPEEDS_MM_S = (5.0, 20.0, 50.0, 100.0, 150.0)
STROKE_MM = 20.0            # within 20-40 mm
HIGH_SPEED_MM_S = 100.0
HIGH_STROKE_MM = 40.0       # longer stroke at high speed
SENSITIVITY_DEFAULT = 0.5
SENSITIVITY_STROKE_MM = 15.0  # every speed in a sensitivity block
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
EDGE_MARGIN_PX = 3          # clamped if the cursor ends this close to an edge
CLAMP_TRAVEL_FRACTION = 0.5  # clamped if net travel is below this share of median
CROSS_AXIS_FRACTION = 0.05  # cross-axis if other-axis displacement > this share
LATE_MS = 20.0              # late if max sleep lateness is above this
VALIDITY_BLOCK = "default"
VALIDITY_SPEEDS = (5.0, 20.0)
VALIDITY_RANGE = (8.0, 13.0)
CSV_FIELDS = ("block", "sensitivity", "speed_mm_s", "axis", "rep", "length_mm",
              "duration_s", "before_x", "before_y", "after_x", "after_y",
              "dx", "dy", "net_travel_px", "gain_px_per_mm", "edge",
              "clamped", "clamp_reason", "cross_axis", "lateness_p50_ms",
              "lateness_p95_ms", "lateness_max_ms", "late", "event_mono_s",
              "lateness_ms")


def format_sensitivity(value):
    return f"{float(value):g}"


def build_blocks(sensitivity=SENSITIVITY_DEFAULT):
    """Return (name, option, value, stroke_length_mm) for each block."""
    return (
        ("default", None, None, None),
        ("sensitivity", "sensitivity", format_sensitivity(sensitivity),
         SENSITIVITY_STROKE_MM),
        ("flat", "accel_profile", "flat", None),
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


def is_cross_axis(axis, dx, dy):
    """True if motion on the other axis exceeds 5% of net travel."""
    travel = math.hypot(dx, dy)
    if travel <= 0:
        return False
    other = dy if axis == "horizontal" else dx
    return abs(other) > CROSS_AXIS_FRACTION * travel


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


def near_edge(pos, size, margin=EDGE_MARGIN_PX):
    """True if pos is within margin px of any screen edge."""
    x, y = pos
    w, h = size
    return (x <= margin or y <= margin
            or x >= w - 1 - margin or y >= h - 1 - margin)


def centre_point(size):
    w, h = size
    return w // 2, h // 2


def centre_cursor(size):
    """Move the cursor to the screen centre (position only), then read it.

    Only this movecursor dispatch is allowed. The target must lie inside the
    central region. Called only after preflight has passed.
    """
    target = centre_point(size)
    if not in_centre(target, size):
        raise RuntimeError(f"refuse to move cursor to {target}: not in central region")
    rc, out, err = hyprctl("dispatch", "movecursor", str(target[0]), str(target[1]))
    if rc != 0:
        raise RuntimeError(f"hyprctl movecursor failed: rc={rc} {out!r} {err!r}")
    pos = get_cursorpos()
    if not in_centre(pos, size):
        raise RuntimeError(f"cursor {pos} is not in the central region after move")
    return pos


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
    """Send one straight single-finger stroke and return event data.

    Returns (event_times, lateness_ms): the real monotonic time of each
    movement update and (actual - target) in ms for that update.
    """
    start, end = _endpoints(stroke["axis"], stroke["length_mm"])
    duration = stroke["duration_s"]
    steps = max(2, int(duration * EVENT_HZ))
    t0 = clock()
    events = []
    lateness = []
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
            event_t = clock()
            if event_t > deadline:
                raise ProbeTimeout
            events.append(event_t)
            lateness.append((event_t - target) * 1000.0)
            frac = k / steps
            pad.update([(start[0] + (end[0] - start[0]) * frac,
                         start[1] + (end[1] - start[1]) * frac)], False)
    finally:
        pad.update([], False)
    return events, lateness


def _percentile(values, p):
    vals = sorted(values)
    n = len(vals)
    if not n:
        return None
    if n == 1:
        return vals[0]
    pos = (n - 1) * p
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return vals[lo]
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def _median(values):
    return _percentile(values, 0.5)


def mark_clamped(rows):
    """Set clamped/clamp_reason on rows of one block/speed/axis cell."""
    median_travel = _median([r["net_travel"] for r in rows])
    for r in rows:
        edge_clamped = bool(r["edge"])
        travel_clamped = (median_travel is not None
                          and r["net_travel"]
                          < CLAMP_TRAVEL_FRACTION * median_travel)
        reasons = []
        if edge_clamped:
            reasons.append("edge")
        if travel_clamped:
            reasons.append("low_travel")
        r["clamped"] = edge_clamped or travel_clamped
        r["clamp_reason"] = "+".join(reasons)
    return rows


def _stats_line(prefix, block, speed, axis, gains):
    n = len(gains)
    if n:
        med = _median(gains)
        lo, hi = min(gains), max(gains)
        return (f"{prefix} {block:12s} {speed:10.1f} {axis:10s} {n:2d} "
                f"{med:16.3f} {lo:13.3f} {hi:13.3f} {hi - lo:16.3f}")
    return (f"{prefix} {block:12s} {speed:10.1f} {axis:10s} {n:2d} "
            "             n/a           n/a           n/a              n/a")


def validity_report(results):
    """Return (applicable, valid, lines) for the pre-registered check."""
    default = [r for r in results if r["block"] == VALIDITY_BLOCK]
    if not default:
        return False, None, [
            "VALIDITY not applicable: default block was not run; sensitivity "
            "and flat have no expectation and are compared with the default block."]
    ok = True
    lines = []
    lo, hi = VALIDITY_RANGE
    for speed in VALIDITY_SPEEDS:
        for axis in AXES:
            rows = [r for r in default if r["speed"] == speed
                    and r["axis"] == axis and not r["clamped"]
                    and not r.get("cross_axis", False)]
            if not rows:
                ok = False
                lines.append(f"VALIDITY default speed={speed:5.1f} axis={axis:10s} "
                             "INVALID (no non-clamped strokes)")
                continue
            med = _median([r["gain"] for r in rows])
            good = lo <= med <= hi
            if not good:
                ok = False
            lines.append(f"VALIDITY default speed={speed:5.1f} axis={axis:10s} "
                         f"n={len(rows):2d} median={med:8.3f} px/mm "
                         f"range={lo:.1f}-{hi:.1f} -> "
                         f"{'VALID' if good else 'INVALID'}")
    lines.append(f"PROBE {'VALID' if ok else 'INVALID'}")
    return True, ok, lines


def summarize(results):
    groups = {}
    for r in results:
        groups.setdefault((r["block"], r["speed"], r["axis"]), []).append(r)
    for block in sorted({r["block"] for r in results}):
        if block == "default":
            action = "applies hyprctl reload only"
        else:
            action = "applies the keyword before device creation"
        print(f"NOTE block {block}: remove options, apply option, create device "
              f"({action}); cannot confirm from hyprctl that a keyword applies "
              "to a device created after the keyword; the block-to-block change "
              "in measured gain is the only evidence.", flush=True)
    header = ("block speed_mm_s axis n median_px_per_mm min_px_per_mm "
              "max_px_per_mm spread_px_per_mm")
    print("SUMMARY (late strokes included; clamped and cross-axis excluded) "
          + header, flush=True)
    for (block, speed, axis), rows in sorted(groups.items()):
        gains = [r["gain"] for r in rows if not r["clamped"]
                 and not r.get("cross_axis", False)]
        print(_stats_line("SUMMARY", block, speed, axis, gains), flush=True)
    print("SUMMARY (late strokes excluded; clamped and cross-axis excluded) "
          + header, flush=True)
    for (block, speed, axis), rows in sorted(groups.items()):
        gains = [r["gain"] for r in rows
                 if not r["clamped"] and not r.get("cross_axis", False)
                 and not r["late"]]
        print(_stats_line("SUMMARY", block, speed, axis, gains), flush=True)
    for (block, speed, axis), rows in sorted(groups.items()):
        clamped = sum(1 for r in rows if r["clamped"])
        cross = sum(1 for r in rows if r.get("cross_axis", False))
        late = sum(1 for r in rows if r["late"])
        print(f"CLAMPED {block:12s} {speed:10.1f} {axis:10s} {clamped:2d}",
              flush=True)
        print(f"CROSS_AXIS {block:12s} {speed:10.1f} {axis:10s} {cross:2d}",
              flush=True)
        print(f"LATE {block:12s} {speed:10.1f} {axis:10s} {late:2d}",
              flush=True)
    latency_groups = {}
    for r in results:
        key = (r["block"], r["speed"])
        latency_groups.setdefault(key, []).append(r)
    print("LATENCY block speed_mm_s n_events p50_ms p95_ms max_ms "
          "late_strokes", flush=True)
    for (block, speed), rows in sorted(latency_groups.items()):
        vals = [v for r in rows for v in r.get("lateness_ms", [])]
        if not vals:
            print(f"LATENCY {block:12s} {speed:10.1f} 0 n/a n/a n/a "
                  f"{sum(1 for r in rows if r['late']):2d}", flush=True)
            continue
        p50 = _percentile(vals, 0.5)
        p95 = _percentile(vals, 0.95)
        print(f"LATENCY {block:12s} {speed:10.1f} {len(vals):8d} "
              f"{p50:6.2f} {p95:6.2f} {max(vals):6.2f} "
              f"{sum(1 for r in rows if r['late']):2d}", flush=True)
    for line in validity_report(results)[2]:
        print(line, flush=True)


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


def _write_row(writer, fh, name, stroke, before, after, dx, dy, gain, row):
    writer.writerow(dict(
        block=name, sensitivity=row.get("sensitivity", ""),
        speed_mm_s=stroke["speed"], axis=stroke["axis"],
        rep=stroke["rep"], length_mm=stroke["length_mm"],
        duration_s=stroke["duration_s"],
        before_x=before[0], before_y=before[1],
        after_x=after[0], after_y=after[1], dx=dx, dy=dy,
        net_travel_px=row["net_travel"], gain_px_per_mm=gain,
        edge=row["edge"], clamped=row["clamped"],
        clamp_reason=row["clamp_reason"],
        cross_axis=row.get("cross_axis", False),
        lateness_p50_ms=row["lateness_p50_ms"],
        lateness_p95_ms=row["lateness_p95_ms"],
        lateness_max_ms=row["lateness_max_ms"], late=row["late"],
        event_mono_s=";".join(f"{t:.6f}" for t in row["events"]),
        lateness_ms=";".join(f"{v:.3f}" for v in row["lateness_ms"])))
    fh.flush()


def _flush_block(block_rows, writer, fh):
    groups = {}
    for r in block_rows:
        groups.setdefault((r["block"], r["speed"], r["axis"]), []).append(r)
    for rows in groups.values():
        mark_clamped(rows)
    for r in block_rows:
        _write_row(writer, fh, r["block"], r, r["before"], r["after"],
                   r["dx"], r["dy"], r["gain"], r)
        flags = []
        if r["clamped"]:
            flags.append(f"CLAMPED({r['clamp_reason']})")
        if r.get("cross_axis", False):
            other = r["dy"] if r["axis"] == "horizontal" else r["dx"]
            flags.append(f"CROSS_AXIS(other={other:.1f}px)")
        if r["late"]:
            flags.append(f"LATE(max={r['lateness_max_ms']:.1f}ms)")
        note = " " + " ".join(flags) if flags else ""
        print(f"  {r['block']} speed={r['speed']:5.1f} "
              f"axis={r['axis']:10s} rep={r['rep']}/{REPS} "
              f"cursor {r['before']}->{r['after']} "
              f"d=({r['dx']},{r['dy']}) gain={r['gain']:.3f} px/mm{note}",
              flush=True)
    fh.flush()


def _run_probe_real(args, clock=time.monotonic, sleep=time.sleep):
    if not preflight():
        return 2

    size = get_screen_size()
    pos = get_cursorpos()
    print(f"screen size: {size[0]}x{size[1]}; cursor: {pos}", flush=True)
    if not in_centre(pos, size):
        print("note: initial cursor is outside the central region; it will be "
              "re-centred before the first stroke", flush=True)

    all_blocks = build_blocks(getattr(args, "sensitivity",
                                       SENSITIVITY_DEFAULT))
    by_name = {b[0]: b for b in all_blocks}
    names = [b[0] for b in all_blocks] if args.block == "all" else [args.block]
    blocks = [by_name[n] for n in names]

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
            for name, opt, value, stroke_mm in blocks:
                strokes = plan_strokes(length_mm=stroke_mm)
                if name == "sensitivity":
                    print(f"\nBLOCK {name} sensitivity={value} "
                          f"stroke_length_mm={SENSITIVITY_STROKE_MM:g}", flush=True)
                else:
                    print(f"\nBLOCK {name}", flush=True)
                remove_options()
                apply_option(opt, value)
                pad = make_pad()
                block_rows = []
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
                                centre_cursor(size)
                                run_stroke(pad, warmup_stroke(stroke["speed"],
                                                              stroke["axis"]),
                                           deadline, clock=clock, sleep=sleep)
                                last_key = key
                            pad.update([], False)
                            sleep(PRE_S)
                            before = centre_cursor(size)
                            events, lateness = run_stroke(
                                pad, stroke, deadline, clock=clock, sleep=sleep)
                            sleep(SETTLE_S)
                            after = get_cursorpos()
                            dx, dy = after[0] - before[0], after[1] - before[1]
                            axis_delta = (dx if stroke["axis"] == "horizontal"
                                          else dy)
                            gain = axis_delta / stroke["length_mm"]
                            net_travel = math.hypot(dx, dy)
                            edge = near_edge(after, size)
                            cross_axis = is_cross_axis(stroke["axis"], dx, dy)
                            lat_max = max(lateness) if lateness else 0.0
                            row = dict(
                                block=name,
                                sensitivity=(value if name == "sensitivity" else ""),
                                speed=stroke["speed"],
                                axis=stroke["axis"], rep=stroke["rep"],
                                length_mm=stroke["length_mm"],
                                duration_s=stroke["duration_s"],
                                before=before, after=after, dx=dx, dy=dy,
                                net_travel=net_travel, gain=gain, edge=edge,
                                clamped=False, clamp_reason="",
                                cross_axis=cross_axis,
                                events=events, lateness_ms=lateness,
                                lateness_p50_ms=_percentile(lateness, 0.5),
                                lateness_p95_ms=_percentile(lateness, 0.95),
                                lateness_max_ms=lat_max,
                                late=(lat_max > LATE_MS))
                            block_rows.append(row)
                            results.append(row)
                    except ProbeTimeout:
                        timeout = True
                        print(f"TIMEOUT: block {name} hit the {TIMEOUT_S:.0f} s "
                              "limit; partial block kept", flush=True)
                        break
                finally:
                    _flush_block(block_rows, writer, fh)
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
        all_blocks = build_blocks(getattr(args, "sensitivity",
                                           SENSITIVITY_DEFAULT))
        by_name = {b[0]: b for b in all_blocks}
        names = [b[0] for b in all_blocks] if args.block == "all" else [args.block]
        blocks = [by_name[n] for n in names]
        print("DRY RUN: no touchpad, no hyprctl commands; every planned "
              "movecursor is listed", flush=True)
        for name, opt, value, stroke_mm in blocks:
            strokes = plan_strokes(length_mm=stroke_mm)
            if opt is None:
                print(f"BLOCK {name}: default settings (hyprctl reload)", flush=True)
            else:
                print(f"BLOCK {name}: hyprctl keyword "
                      f"'device[{DEVICE}]:{opt}' {value}", flush=True)
            last_key = None
            moves = 0
            for s in strokes:
                key = (s["speed"], s["axis"])
                if key != last_key:
                    w = warmup_stroke(s["speed"], s["axis"])
                    print(f"  movecursor->screen centre, then warm-up "
                          f"speed={s['speed']:5.1f} mm/s "
                          f"axis={s['axis']:10s} length={w['length_mm']:.1f} mm "
                          f"duration={w['duration_s']:.3f} s", flush=True)
                    moves += 1
                    last_key = key
                print(f"  movecursor->screen centre, then stroke "
                      f"speed={s['speed']:5.1f} mm/s axis={s['axis']:10s} "
                      f"rep={s['rep']}/{REPS} length={s['length_mm']:.0f} mm "
                      f"duration={s['duration_s']:.3f} s", flush=True)
                moves += 1
            print(f"  planned movecursor calls per block: {moves}; "
                  f"planned strokes per block: {len(strokes)}; "
                  f"hard timeout per block: {TIMEOUT_S:.0f} s", flush=True)
        print(f"blocks: {len(blocks)}", flush=True)
        return 0
    with _signal_guard():
        return _run_probe_real(args, clock=clock, sleep=sleep)


def main():
    ap = argparse.ArgumentParser(description="hands-free pointer gain probe (proposal)")
    ap.add_argument("--dry-run", action="store_true",
                    help="only print the planned strokes and moves; no touchpad, "
                         "no hyprctl")
    ap.add_argument("--block",
                    choices=("all",) + tuple(b[0] for b in build_blocks()),
                    default="all", help="which block to run (default all; each block "
                                        "has its own 60 s hard timeout)")
    ap.add_argument("--sensitivity", type=float,
                    default=SENSITIVITY_DEFAULT,
                    help="value for the sensitivity block "
                         f"(default {SENSITIVITY_DEFAULT:g})")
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
