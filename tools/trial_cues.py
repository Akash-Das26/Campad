#!/usr/bin/env python3
"""Scripted live-trial cue tool for Campad.

Prints each cue large in the terminal, sends a short notification with
notify-send when available, and writes wall-clock cue start/end times to
~/.local/share/campad/recordings/cues_<epoch>.json.

    .venv/bin/python trial_cues.py --script A
    .venv/bin/python trial_cues.py --script B --with-4finger --with-vertical
    .venv/bin/python trial_cues.py --fake-clock --script A   # offline test

Offline only: it never opens the camera or the touchpad.
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time

DEFAULT_DIR = os.path.join(os.path.expanduser("~/.local/share/campad"), "recordings")
DEFAULT_READY_PATH = os.path.join(DEFAULT_DIR, "campad.ready")


def campad_log_processes():
    """Running processes whose command line has campad.py and --log."""
    found = []
    if not os.path.isdir("/proc"):
        return found
    try:
        names = os.listdir("/proc")
    except OSError:
        return found
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open(os.path.join("/proc", name, "cmdline"), "rb") as fh:
                parts = [p.decode("utf-8", "replace")
                         for p in fh.read().split(b"\0") if p]
        except OSError:
            continue
        if any("campad.py" in p for p in parts) and "--log" in parts:
            found.append((int(name), parts))
    return found


def ready_reason(ready_file=None, force=False):
    """None when a trial may start, else the reason to refuse."""
    if force:
        return None
    path = ready_file or DEFAULT_READY_PATH
    if os.path.exists(path):
        return None
    if campad_log_processes():
        return None
    return ("no ready file at %s and no running campad.py with --log; "
            "start campad first (with --ready-file) or pass --force" % path)


def cue(cid, ctype, text, duration, expect=None, phases=None, ask=None):
    out = dict(cue_id=cid, type=ctype, text=text, duration=float(duration),
               expect=dict(expect or {}),
               phases=[dict(text=t, duration=float(d)) for t, d in (phases or [(text, duration)])])
    if ask is not None:
        out["ask"] = dict(ask)
    return out


def script_tasks():
    """Session C/D, task-structured (pre-registered in trial_criteria.md).

    T1-T4 stay in the registered order. T5 (added for session D) is a 10 s
    GET READY phase followed by a 60 s DOUBLE-CLICK phase, then a typed-N
    prompt. Script version 4.
    """
    out = []

    def add(ctype, text, duration, ask=None, phases=None):
        out.append(cue(len(out) + 1, ctype, text, duration, ask=ask, phases=phases))
    add("T1 CLICK",
        "Click on purpose, about 20 times, anywhere on an empty workspace. Count your clicks.",
        120, ask=dict(text="How many clicks did you make on purpose?", timeout=60.0))
    add("T2 NO-CLICK",
        "Move the pointer and scroll with two fingers. Do NOT click.", 120)
    add("T3 NATURAL",
        "Use the computer as usual with the camera pointer. Press the mark key when something unwanted happens.",
        180)
    add("T4 REST", "Hands off, in your lap, out of the frame.", 45)
    t5 = ("Double-click 10 times: two quick clicks each, about 3 s "
          "between doubles. Count your doubles.")
    out.append(cue(len(out) + 1, "T5 DOUBLE-CLICK", t5, 70.0,
                   phases=[("GET READY: " + t5, 10.0),
                           ("DOUBLE-CLICK: " + t5, 60.0)],
                   ask=dict(text="How many double-clicks did you make?",
                            timeout=60.0)))
    return out


def script_a():
    out = []
    n = [0]

    def add(ctype, text, duration, expect=None, phases=None):
        n[0] += 1
        out.append(cue(n[0], ctype, text, duration, expect, phases))
    add("OUT", "OUT: hand down and out of view", 6)
    for k in range(3):
        add("ENTER", "ENTER natural: index up, hold 3 s, lower out", 8, {"contacts": 1},
            [("ENTER: RAISE INDEX - HOLD 3 s", 3), ("LOWER OUT", 5)])
    for k in range(2):
        add("HOLD STILL", "HOLD STILL: index up, do not move", 8, {"contacts": 1, "jitter": True})
    add("POINTER", "POINTER: slow square, index up", 8, {"contacts": 1})
    for k in range(3):
        add("CLUTCH", "CLUTCH: fist -> index -> move -> fist -> reposition", 10, {"contacts": 1},
            [("FIST (clutch)", 2), ("INDEX UP - MOVE SLOWLY", 5), ("FIST - REPOSITION", 3)])
    for k in range(3):
        add("CLICK", "CLICK once: pinch, then open the pinch fully", 3,
            {"presses": 1, "releases": 1})
    for k in range(2):
        add("DOUBLE-CLICK", "DOUBLE-CLICK: pinch, open, pinch, open", 3,
            {"presses": 2, "releases": 2})
    for k in range(3):
        add("DRAG", "DRAG right: pinch, drag right, OPEN PINCH in HOLD, lower", 8,
            {"presses": 1, "releases": 1, "release_in_hold": True},
            [("PINCH + DRAG RIGHT (a third of the box)", 3),
             ("HOLD: OPEN THE PINCH FULLY", 2), ("LOWER OUT", 3)])
    for k in range(3):
        add("SCROLL", "SCROLL: 2 fingers UP", 4,
            {"contacts": 2, "libinput": "scroll", "direction": "up"})
    for k in range(3):
        add("SCROLL", "SCROLL: 2 fingers DOWN", 4,
            {"contacts": 2, "libinput": "scroll", "direction": "down"})
    add("OUT", "OUT: hand down and out of view", 6)
    return out


def script_a2():
    """Script A plus SWEEP (x2) and DISTRACTOR (x2), before the final OUT."""
    cues = script_a()
    cues.pop()                                      # remove the final OUT
    n = len(cues)

    def add(ctype, text, duration, expect=None, phases=None):
        nonlocal n
        n += 1
        cues.append(cue(n, ctype, text, duration, expect, phases))
    for _ in range(2):
        add("SWEEP",
            "SWEEP: slowly from the left edge of the box to the right edge, then top to bottom",
            10, {"contacts": 1},
            [("SWEEP LEFT EDGE TO RIGHT EDGE (slow)", 5),
             ("SWEEP TOP EDGE TO BOTTOM EDGE (slow)", 5)])
    for _ in range(2):
        add("DISTRACTOR",
            "DISTRACTOR: other hand enters the box for 3 s while working hand holds the pointer still, then leaves",
            6, {"contacts": 1},
            [("HOLD STILL (working hand)", 1.5),
             ("OTHER HAND ENTERS - HOLD 3 s", 3),
             ("OTHER HAND LEAVES", 1.5)])
    add("OUT", "OUT: hand down and out of view", 6)
    return cues


def script_b(with_4finger=False, with_vertical=False):
    out = []
    n = [0]

    def add(ctype, text, duration, expect=None, phases=None):
        n[0] += 1
        out.append(cue(n[0], ctype, text, duration, expect, phases))
    add("OUT", "OUT: hand down and out of view", 6)
    for label, nf in (("2 fingers", 2), ("3 fingers", 3), ("open hand", 4)):
        for k in range(2):
            add("ENTER",
                f"ENTER {label}: raise, hold 2 s, lower, do NOT move sideways", 6,
                {"contacts": nf},
                [(f"RAISE {label} - HOLD 2 s - DO NOT MOVE", 3), ("LOWER OUT", 3)])
    for k in range(3):
        add("SWIPE3", "SWIPE3 LEFT: 3 fingers up, swipe left", 4,
            {"contacts": 3, "swipe": "left", "workspace_event": True})
    for k in range(3):
        add("SWIPE3", "SWIPE3 RIGHT: 3 fingers up, swipe right", 4,
            {"contacts": 3, "swipe": "right", "workspace_event": True})
    if with_vertical:
        for d in ("up", "down"):
            for k in range(3):
                add("SWIPE3", f"SWIPE3 {d.upper()}: 3 fingers up, swipe {d}", 4,
                    {"contacts": 3, "swipe": d})
    if with_4finger:
        for d in ("left", "right"):
            for k in range(3):
                add("SWIPE4", f"SWIPE4 {d.upper()}: 4 fingers up, swipe {d}", 4,
                    {"contacts": 4, "swipe": d})
    add("HOLD STILL", "HOLD STILL: 3 fingers up, do not move", 8,
        {"contacts": 3, "jitter": True})
    add("OUT", "RESTING OUT: hand down, out of view", 10)
    return out


def script_b2(with_4finger=False, with_vertical=False):
    """Script B2 keeps the script B cues; scoring uses the Trial v2 rules."""
    return script_b(with_4finger, with_vertical)


def banner(text, width=72):
    line = "=" * width
    pad = max((width - len(text) - 4) // 2, 0)
    return "\n%s\n%s  %s\n%s\n" % (line, " " * pad, text.upper(), line)


def make_notifier(enabled=True):
    exe = shutil.which("notify-send") if enabled else None

    def notify(text):
        if not exe:
            return False
        try:
            subprocess.run([exe, "-t", "1800", "CAMPAD TRIAL", text],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=2, check=False)
            return True
        except Exception:                                  # noqa: BLE001
            return False
    return notify


def write_json(path, obj):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder or ".", prefix=".cues_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def terminal_asker(question, timeout):
    """Read one line from stdin within timeout seconds. None on timeout or EOF."""
    import select
    sys.stdout.write("    >>> %s (answer within %d s, then Enter) <<<\n"
                     % (question, int(timeout)))
    sys.stdout.flush()
    deadline = time.monotonic() + float(timeout)
    try:
        fd = sys.stdin.fileno()
    except (OSError, ValueError, AttributeError):
        return None
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            sys.stdout.write("    (no answer: time is up)\n")
            sys.stdout.flush()
            return None
        try:
            ready, _, _ = select.select([fd], [], [], min(remaining, 0.5))
        except (OSError, ValueError):
            return None
        if not ready:
            continue
        line = sys.stdin.readline()
        if line == "":
            return None
        return line.rstrip("\n")


def run_plan(cues, out_path=None, clock=time.time, sleep=time.sleep,
             notify=None, printer=print, script_version=1, asker=None):
    """Play a cue plan. Clock and sleep can be fakes for tests.

    The cue JSON is written at start, after every cue, and in the finally block
    (on Ctrl-C or an error it stays marked partial=True).
    """
    notify = notify or (lambda _t: False)
    started = float(clock())
    if out_path is None:
        out_path = os.path.join(DEFAULT_DIR, "cues_%d.json" % int(started))
    recorded = []
    partial = True

    def snapshot():
        return dict(script_version=int(script_version), started=started,
                    finished=float(clock()), partial=partial, cues=recorded)
    try:
        write_json(out_path, snapshot())
        for c in cues:
            c0 = float(clock())
            phases = []
            for ph in c["phases"]:
                printer(banner(ph["text"]))
                notify(ph["text"])
                p0 = float(clock())
                remaining = float(ph["duration"])
                while remaining > 1e-6:
                    left = max(int(math.ceil(remaining - 1e-9)), 0)
                    printer("    >>> TIME LEFT: %2d s  |  %s <<<"
                            % (left, ph["text"].upper()))
                    step = min(1.0, remaining)
                    sleep(step)
                    remaining -= step
                phases.append(dict(text=ph["text"], start=p0, end=float(clock()),
                                   duration=ph["duration"]))
            c1 = float(clock())
            item = dict(cue_id=c["cue_id"], type=c["type"], text=c["text"],
                        start=c0, end=c1, expect=dict(c["expect"]), phases=phases)
            ask = c.get("ask")
            if ask:
                q = ask["text"]
                tout = float(ask.get("timeout", 60.0))
                asked_at = float(clock())
                printer(banner(q))
                notify(q)
                if asker is None:
                    raw, status = None, "timeout"
                else:
                    raw = asker(q, tout)
                    status = "timeout"
                if raw is not None:
                    stripped = raw.strip()
                    if stripped == "":
                        status = "empty"
                    elif stripped.isdigit():
                        status = "answered"
                    else:
                        status = "invalid"
                answered_at = float(clock())
                n_ans = int(raw.strip()) if status == "answered" else None
                shown = (raw.strip() if status in ("answered", "invalid")
                         else "no answer")
                item["answer"] = dict(question=q, asked_at=asked_at,
                                      answered_at=answered_at, timeout=tout,
                                      text=shown, n=n_ans, status=status)
                printer("    answer: %s" % shown)
            recorded.append(item)
            write_json(out_path, snapshot())
            printer("  cue %d (%s) done: %.2f s" % (c["cue_id"], c["type"], c1 - c0))
        partial = False
    finally:
        data = snapshot()
        data["partial"] = partial
        write_json(out_path, data)
        printer("cues saved: %s" % out_path)
    return data, out_path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Scripted live-trial cue tool")
    ap.add_argument("--script", choices=("A", "A2", "B", "B2", "TASKS"), default="A")
    ap.add_argument("--with-4finger", action="store_true",
                    help="script B: add 4-finger left/right swipe cues")
    ap.add_argument("--with-vertical", action="store_true",
                    help="script B: add 3-finger up/down swipe cues")
    ap.add_argument("--out", default=None, help="output cues JSON path")
    ap.add_argument("--no-notify", action="store_true", help="do not call notify-send")
    ap.add_argument("--ready-file", default=None,
                    help="ready file written by campad (default %s)" % DEFAULT_READY_PATH)
    ap.add_argument("--force", action="store_true",
                    help="start even when no ready file or campad process is found")
    ap.add_argument("--fake-clock", action="store_true",
                    help="offline test: no waits, simulated wall clock")
    args = ap.parse_args(argv)
    if not args.fake_clock:
        why = ready_reason(args.ready_file, args.force)
        if why:
            print("trial_cues: refused to start: " + why, file=sys.stderr)
            return 3
    if args.script == "A2" and (args.with_4finger or args.with_vertical):
        ap.error("--with-4finger/--with-vertical are only for script B/B2")
    if args.script == "A":
        cues = script_a()
    elif args.script == "A2":
        cues = script_a2()
    elif args.script == "B":
        cues = script_b(args.with_4finger, args.with_vertical)
    elif args.script == "TASKS":
        if args.with_4finger or args.with_vertical:
            ap.error("--with-4finger/--with-vertical are only for script B/B2")
        cues = script_tasks()
    else:
        cues = script_b2(args.with_4finger, args.with_vertical)
    version = 2 if args.script in ("A2", "B2") else (4 if args.script == "TASKS" else 1)
    total = sum(c["duration"] for c in cues)
    ask_total = sum(float((c.get("ask") or {}).get("timeout", 60.0))
                    for c in cues if c.get("ask"))
    print("script %s: %d cues, %.1f s total" % (args.script, len(cues), total))
    if ask_total:
        print("  typed-answer prompts: up to %.1f s more; max total %.1f s"
              % (ask_total, total + ask_total))
    notify = make_notifier(not args.no_notify and not args.fake_clock)
    if args.fake_clock:
        state = {"t": 1700000000.0}

        def fake_clock():
            return state["t"]

        def fake_sleep(dt):
            state["t"] += float(dt)
        data, path = run_plan(cues, out_path=args.out, clock=fake_clock,
                              sleep=fake_sleep, notify=lambda _t: False,
                              printer=lambda _t: None, script_version=version,
                              asker=None)
        print("fake-clock run saved: %s (%d cues)" % (path, len(data["cues"])))
        return 0
    try:
        run_plan(cues, out_path=args.out, notify=notify, script_version=version,
                 asker=terminal_asker if args.script == "TASKS" else None)
    except KeyboardInterrupt:
        print("\nstopped by user; partial cue file saved")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
