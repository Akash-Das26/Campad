#!/usr/bin/env python3
"""Read-only cursor position logger for the scripted live trials.

    .venv/bin/python cursor_log.py
    .venv/bin/python cursor_log.py --interval 0.05 --out /tmp/cursor.csv

It samples `hyprctl cursorpos` at about 20 Hz and writes wall-clock times and
cursor pixels to ~/.local/share/campad/recordings/cursor_<epoch>.csv. It never
sends a dispatch, setcursor or keyword request: the only command it runs is
`hyprctl cursorpos`, which reads the pointer position. It does not open the
camera or the touchpad. Stop it with Ctrl-C, SIGTERM or SIGHUP. Each row is
flushed to the file as soon as it is written.

Offline test: pass --hyprctl PATH to a fake executable and --duration SECONDS.
"""
import argparse
import csv
import os
import signal
import subprocess
import sys
import time

DEFAULT_DIR = os.path.join(os.path.expanduser("~/.local/share/campad"), "recordings")
DEFAULT_INTERVAL = 0.05          # 20 Hz


def default_dir():
    data = os.path.abspath(os.environ.get("CAMPAD_DATA_DIR")
                           or os.path.expanduser("~/.local/share/campad"))
    return os.path.join(data, "recordings")


def cursor_path(epoch, rec_dir=None):
    """Unique cursor_<epoch>.csv path (never overwrites an existing file)."""
    folder = rec_dir or default_dir()
    epoch = int(epoch)
    while True:
        path = os.path.join(folder, "cursor_%d.csv" % epoch)
        if not os.path.exists(path):
            return path
        epoch += 1


def parse_cursorpos(text):
    """Parse `hyprctl cursorpos` output ('x,y') into (x, y) ints, or None."""
    if not text:
        return None
    line = text.strip().splitlines()[0].strip() if text.strip() else ""
    parts = [p.strip() for p in line.split(",")]
    if len(parts) != 2:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return None


def read_cursorpos(hyprctl="hyprctl", timeout=1.0):
    """Run the read-only `hyprctl cursorpos` command and return (x, y) or None."""
    try:
        out = subprocess.run([hyprctl, "cursorpos"], capture_output=True,
                             text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return parse_cursorpos(out.stdout)


class CursorLogger:
    """Sample the cursor at a fixed rate and write a CSV with wall-clock times."""

    def __init__(self, out=None, interval=DEFAULT_INTERVAL, hyprctl="hyprctl",
                 rec_dir=None, clock=time.time, monotonic=time.monotonic):
        self.started = float(clock())
        self.out = out or cursor_path(self.started, rec_dir)
        self.interval = max(float(interval), 0.001)
        self.hyprctl = hyprctl
        self.clock = clock
        self.monotonic = monotonic

    def run(self, max_seconds=None):
        """Sample until stopped or max_seconds. Returns number of samples."""
        folder = os.path.dirname(self.out)
        if folder:
            os.makedirs(folder, mode=0o700, exist_ok=True)
        stop = False

        def on_signal(*_):
            nonlocal stop
            stop = True

        old = {}
        names = [signal.SIGINT, signal.SIGTERM]
        if hasattr(signal, "SIGHUP"):
            names.append(signal.SIGHUP)
        for name in names:
            try:
                old[name] = signal.getsignal(name)
                signal.signal(name, on_signal)
            except (ValueError, OSError):
                pass
        count = 0
        t_end = None if max_seconds is None else self.monotonic() + float(max_seconds)
        next_t = self.monotonic()
        try:
            with open(self.out, "w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow(["wall_time", "x", "y"])
                fh.flush()
                while not stop:
                    if t_end is not None and self.monotonic() >= t_end:
                        break
                    pos = read_cursorpos(self.hyprctl)
                    if pos is not None:
                        writer.writerow(["%.3f" % float(self.clock()), pos[0], pos[1]])
                        fh.flush()
                        count += 1
                    next_t += self.interval
                    delay = next_t - self.monotonic()
                    if delay > 0:
                        time.sleep(delay)
                    else:
                        next_t = self.monotonic()
        finally:
            for name, handler in old.items():
                try:
                    signal.signal(name, handler)
                except (ValueError, OSError):
                    pass
        return count


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only cursor position logger")
    ap.add_argument("--out", default=None,
                    help="output CSV (default: ~/.local/share/campad/recordings/cursor_<epoch>.csv)")
    ap.add_argument("--interval", type=float, default=DEFAULT_INTERVAL,
                    help="sample interval in seconds (default %.2f = 20 Hz)" % DEFAULT_INTERVAL)
    ap.add_argument("--hyprctl", default="hyprctl",
                    help="hyprctl executable (default: hyprctl; tests may pass a fake)")
    ap.add_argument("--duration", type=float, default=None,
                    help="stop after N seconds (default: until stopped)")
    args = ap.parse_args(argv)
    log = CursorLogger(out=args.out, interval=args.interval, hyprctl=args.hyprctl)
    print("cursor -> %s" % log.out, flush=True)
    try:
        n = log.run(max_seconds=args.duration)
    except OSError as exc:
        print("cursor_log: %s" % exc, file=sys.stderr)
        return 1
    print("wrote %d samples to %s" % (n, log.out), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
