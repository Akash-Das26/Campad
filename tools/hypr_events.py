#!/usr/bin/env python3
"""Read-only logger for the Hyprland event socket.

    .venv/bin/python hypr_events.py                 # until Ctrl-C / SIGTERM
    .venv/bin/python hypr_events.py --duration 120  # stop after 120 s

It connects to Hyprland's event socket (`.socket2.sock`, read-only) and never
sends a command or a dispatch request. Each event line is written with a wall
clock timestamp (Unix epoch, 3 decimals) to
~/.local/share/campad/recordings/hypr_<epoch>.log. Window titles in `activewindow`
events are replaced by `<redacted>` by default (`--keep-titles` keeps them).

Offline only; it does not change Hyprland. To test with a fake socket use
--socket PATH and --out FILE.
"""
import argparse
import glob
import json
import os
import signal
import socket
import subprocess
import sys
import time


def socket_path(sig=None, xdg=None):
    """Find Hyprland's read-only event socket (newest one if several)."""
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") if sig is None else sig
    xdg = os.environ.get("XDG_RUNTIME_DIR") if xdg is None else xdg
    cand = []
    if sig:
        if xdg:
            cand.append(os.path.join(xdg, "hypr", sig, ".socket2.sock"))
        cand.append(os.path.join("/tmp/hypr", sig, ".socket2.sock"))
    if xdg:
        cand += glob.glob(os.path.join(xdg, "hypr", "*", ".socket2.sock"))
    cand += glob.glob("/tmp/hypr/*/.socket2.sock")
    seen = []
    for p in cand:
        if p not in seen and os.path.exists(p):
            seen.append(p)
    if not seen:
        return cand[0] if cand else None
    return max(seen, key=os.path.getmtime)


def log_path_for(epoch, rec_dir=None):
    if rec_dir is None:
        rec_dir = os.path.join(os.path.expanduser("~/.local/share/campad"), "recordings")
    return os.path.join(rec_dir, "hypr_%d.log" % int(epoch))


def active_workspace(hyprctl="hyprctl", timeout=2.0):
    """Return the active workspace id from a read-only hyprctl query.

    The only command ever run is `hyprctl activeworkspace -j`.  It never
    dispatches or changes anything.  Returns None when the query fails.
    """
    try:
        out = subprocess.run([hyprctl, "activeworkspace", "-j"],
                             capture_output=True, text=True, timeout=timeout,
                             check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        return int(json.loads(out.stdout)["id"])
    except (ValueError, TypeError, KeyError):
        return None


def workspace_id_from_event(line):
    """Workspace id from workspace>>id or workspacev2>>id,name, else None."""
    for prefix in ("workspacev2>>", "workspace>>"):
        if line.startswith(prefix):
            first = line[len(prefix):].split(",", 1)[0].strip()
            try:
                return int(first)
            except ValueError:
                return None
    return None


def redact_line(line):
    """Keep only the window class in activewindow events; hide the title."""
    if not line.startswith("activewindow>>"):
        return line
    prefix, payload = line.split(">>", 1)
    if "," not in payload:
        return line
    cls, _title = payload.split(",", 1)
    return "%s>>%s,<redacted>" % (prefix, cls)


class HyprEventLogger:
    """Read lines from an AF_UNIX stream socket and write timestamped lines."""

    def __init__(self, path=None, out=None, rec_dir=None, clock=time.time,
                 redact_titles=True, hyprctl="hyprctl"):
        self.path = path or socket_path()
        self.started = float(clock())
        self.out = out or log_path_for(self.started, rec_dir)
        self.clock = clock
        self.redact_titles = bool(redact_titles)
        self.hyprctl = hyprctl
        self.start_workspace = None
        self.workspace_id = None
        self.previous_workspace_id = None

    def run(self, max_seconds=None):
        """Connect, read until EOF/stop/max_seconds. Returns number of lines."""
        if not self.path:
            raise OSError("no Hyprland event socket path (set HYPRLAND_INSTANCE_SIGNATURE)")
        folder = os.path.dirname(self.out)
        if folder:
            os.makedirs(folder, mode=0o700, exist_ok=True)
        stop = False

        def on_signal(*_):
            nonlocal stop
            stop = True

        old = {}
        for name in (signal.SIGINT, signal.SIGTERM):
            try:
                old[name] = signal.getsignal(name)
                signal.signal(name, on_signal)
            except (ValueError, OSError):
                pass
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        count = 0
        t_end = None if max_seconds is None else time.monotonic() + float(max_seconds)
        try:
            sock.settimeout(0.25)
            sock.connect(self.path)
            buf = b""
            with open(self.out, "a", encoding="utf-8") as fh:
                start_ws = active_workspace(self.hyprctl)
                if start_ws is not None:
                    self.start_workspace = start_ws
                    self.workspace_id = start_ws
                    fh.write("# start_workspace %d\n" % start_ws)
                    fh.flush()
                while not stop:
                    if t_end is not None and time.monotonic() >= t_end:
                        break
                    try:
                        chunk = sock.recv(4096)
                    except socket.timeout:
                        continue
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        line = raw.decode("utf-8", "replace").strip()
                        if not line:
                            continue
                        if self.redact_titles:
                            line = redact_line(line)
                        fh.write("%.3f %s\n" % (float(self.clock()), line))
                        fh.flush()
                        count += 1
                        ws = workspace_id_from_event(line)
                        if ws is not None:
                            self.previous_workspace_id = self.workspace_id
                            self.workspace_id = ws
                # A comment line records when the logger stopped, so the scorer
                # can tell whether the log covers a cue window.
                fh.write("# stopped %.3f\n" % float(self.clock()))
                fh.flush()
        finally:
            try:
                sock.close()
            except OSError:
                pass
            for name, handler in old.items():
                try:
                    signal.signal(name, handler)
                except (ValueError, OSError):
                    pass
        return count


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only Hyprland event logger")
    ap.add_argument("--socket", default=None, help="event socket path (default: Hyprland .socket2.sock)")
    ap.add_argument("--out", default=None, help="output log (default: ~/.local/share/campad/recordings/hypr_<epoch>.log)")
    ap.add_argument("--duration", type=float, default=None, help="stop after N seconds (default: until stopped)")
    ap.add_argument("--redact-titles", dest="redact_titles", action="store_true", default=True,
                    help="keep only the window class in activewindow events (default)")
    ap.add_argument("--keep-titles", dest="redact_titles", action="store_false",
                    help="write full window titles (do not commit the log)")
    ap.add_argument("--hyprctl", default="hyprctl",
                    help="hyprctl executable for the read-only activeworkspace query")
    args = ap.parse_args(argv)
    if args.out and not args.socket and not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        ap.error("no socket path found: set HYPRLAND_INSTANCE_SIGNATURE")
    log = HyprEventLogger(path=args.socket, out=args.out,
                          redact_titles=args.redact_titles,
                          hyprctl=args.hyprctl)
    print("hypr events -> %s" % log.out)
    try:
        n = log.run(max_seconds=args.duration)
    except OSError as exc:
        print("hypr_events: %s" % exc, file=sys.stderr)
        return 1
    print("wrote %d events to %s" % (n, log.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
