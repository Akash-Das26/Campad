#!/usr/bin/env python3
"""One-command launcher for the scripted live trials (A, A2, B or B2) and free use.

    .venv/bin/python run_trial.py --script A
    .venv/bin/python run_trial.py --script A2
    .venv/bin/python run_trial.py --script B
    .venv/bin/python run_trial.py --script B2
    .venv/bin/python run_trial.py --script FREE --minutes 10

FREE mode runs no cues. It starts hypr_events.py (unless --no-hypr),
cursor_log.py (unless --no-cursor) and campad.py --max-contacts 2 --log
--log-events --ready-file, waits up to 25 s for the ready file, notifies
"campad on, free use, N minutes", waits N minutes (notifies when it stops
itself), then stops campad first, then cursor_log, then hypr_events, and
checks that the live log, cursor CSV and Hyprland log exist and are complete
(FREE has no cue JSON). It runs no analysis.

For scripted trials it prints the active Hyprland gesture lines (and warns for
A2 if lines 108-112 are active; it never edits the config), runs trial_cues.py,
stops campad first and checks the live log, cue JSON, cursor CSV and Hyprland
log. TASKS (script version 4) includes T1-T5 and two typed questions (T1
clicks, T5 double-clicks); the typed N is not truth. It runs no analysis.

`--libinput-log PATH` is optional (off by default). It never runs sudo: it
prints the exact command `sudo libinput debug-events > PATH 2>&1` for the user
to run in another terminal, and checks at the end that the file exists and
grew.

`--no-click` starts campad in pointer and scroll mode (PINCH_CLICK False): click
is always False, the pinch state is still computed and logged, and contacts,
counts, scroll and pointer behaviour are unchanged.
"""
import argparse
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CAMPAD = os.path.join(ROOT, "campad.py")
HYPR = os.path.join(HERE, "hypr_events.py")
CUES = os.path.join(HERE, "trial_cues.py")
CURSOR = os.path.join(HERE, "cursor_log.py")

READY_TIMEOUT_S = 25.0
STOP_TIMEOUT_S = 15.0
HYPR_STOP_TIMEOUT_S = 5.0
POLL_S = 0.05


def rec_dir():
    data = os.path.abspath(os.environ.get("CAMPAD_DATA_DIR")
                           or os.path.expanduser("~/.local/share/campad"))
    return os.path.join(data, "recordings")


def _snapshot(folder):
    try:
        return set(os.listdir(folder))
    except OSError:
        return set()


def _newest(cands):
    return max(cands, key=os.path.getmtime) if cands else None


def _libinput_size(path):
    try:
        return os.path.getsize(os.path.expanduser(path))
    except OSError:
        return None


def _new_files(folder, before):
    live = [p for p in glob.glob(os.path.join(folder, "live_*.npz"))
            if os.path.basename(p) not in before
            and not p.endswith("_partial.npz")]
    cues = [p for p in glob.glob(os.path.join(folder, "cues_*.json"))
            if os.path.basename(p) not in before]
    hypr = [p for p in glob.glob(os.path.join(folder, "hypr_*.log"))
            if os.path.basename(p) not in before]
    cursor = [p for p in glob.glob(os.path.join(folder, "cursor_*.csv"))
              if os.path.basename(p) not in before]
    return dict(live=_newest(live), cues=_newest(cues), hypr=_newest(hypr),
                cursor=_newest(cursor))


def _partial_live(folder, before):
    cands = [p for p in glob.glob(os.path.join(folder, "live_*_partial.npz"))
             if os.path.basename(p) not in before]
    return _newest(cands)


def _stop(proc, sig=signal.SIGINT, timeout=STOP_TIMEOUT_S):
    """Stop a child process and wait for it. Never raises."""
    if proc is None:
        return None
    if proc.poll() is not None:
        return proc.returncode
    try:
        proc.send_signal(sig)
    except (ProcessLookupError, OSError):
        pass
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        pass
    try:
        proc.terminate()
        return proc.wait(timeout=2.0)
    except (ProcessLookupError, OSError, subprocess.TimeoutExpired):
        pass
    try:
        proc.kill()
    except (ProcessLookupError, OSError):
        pass
    try:
        return proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        return None


def wait_ready(proc, ready_file, timeout=READY_TIMEOUT_S):
    """Wait for ready_file. Returns (ok, reason)."""
    deadline = time.monotonic() + float(timeout)
    while True:
        if os.path.exists(ready_file):
            return True, None
        rc = proc.poll()
        if rc is not None:
            return False, "campad exited with code %s before it was ready" % rc
        if time.monotonic() >= deadline:
            return False, ("campad did not create the ready file within %.0f s"
                           % timeout)
        time.sleep(POLL_S)


def notify(msg, timeout=3.0):
    """Show a desktop notification with notify-send when it is available."""
    exe = shutil.which("notify-send")
    if not exe:
        return False
    try:
        subprocess.run([exe, "-a", "campad", msg], capture_output=True,
                       timeout=timeout, check=False)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def verify_files(folder, before, need_hypr=True, need_cursor=True, need_cues=True):
    """Check the new trial files and return (ok, report lines)."""
    found = _new_files(folder, before)
    lines = []
    ok = True
    live = found.get("live")
    if not live:
        part = _partial_live(folder, before)
        ok = False
        lines.append("live log: MISSING" +
                     (" (partial file left: %s)" % part if part else ""))
    else:
        size = os.path.getsize(live)
        try:
            import numpy as np
            with np.load(live, allow_pickle=False) as d:
                partial = bool(d["partial"]) if "partial" in d.files else False
                frames = int(len(d["ts"])) if "ts" in d.files else 0
        except Exception as exc:                # noqa: BLE001
            partial, frames = True, 0
            lines.append("live log: %s (%d bytes) CANNOT READ: %r" % (live, size, exc))
        else:
            if partial or frames <= 0:
                ok = False
                lines.append("live log: %s (%d bytes) PARTIAL or empty" % (live, size))
            else:
                lines.append("live log: %s (%d bytes, complete, %d frames)"
                             % (live, size, frames))
    cues = found.get("cues")
    if not need_cues:
        pass
    elif not cues:
        ok = False
        lines.append("cues: MISSING")
    else:
        size = os.path.getsize(cues)
        try:
            with open(cues, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            n = len(data.get("cues", []))
            partial = bool(data.get("partial", False))
        except Exception as exc:                # noqa: BLE001
            ok = False
            lines.append("cues: %s (%d bytes) CANNOT READ: %r" % (cues, size, exc))
        else:
            if partial:
                ok = False
                lines.append("cues: %s (%d bytes) PARTIAL, %d completed cues"
                             % (cues, size, n))
            else:
                lines.append("cues: %s (%d bytes, complete, %d cues)" % (cues, size, n))
    hypr = found.get("hypr")
    if need_hypr:
        if not hypr:
            ok = False
            lines.append("hypr log: MISSING")
        else:
            lines.append("hypr log: %s (%d bytes)" % (hypr, os.path.getsize(hypr)))
    cursor = found.get("cursor")
    if need_cursor:
        if not cursor:
            ok = False
            lines.append("cursor log: MISSING")
        else:
            lines.append("cursor log: %s (%d bytes)" % (cursor, os.path.getsize(cursor)))
    return ok, lines


def hypr_config_path():
    env = os.environ.get("HYPRLAND_CONFIG")
    if env:
        return env
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        p = os.path.join(xdg, "hypr", "hyprland.conf")
        if os.path.exists(p):
            return p
    return os.path.expanduser("~/.config/hypr/hyprland.conf")


def gesture_lines(config_path=None):
    """Active (non-comment) Hyprland config lines that mention 'gesture'."""
    path = config_path or hypr_config_path()
    out = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh, 1):
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                if "gesture" in s.lower():
                    out.append((n, s))
    except OSError:
        return None
    return out


def print_gesture_lines(script, config_path=None):
    """Print active gesture lines; warn for A2 if lines 108-112 are active."""
    path = config_path or hypr_config_path()
    lines = gesture_lines(path)
    if lines is None:
        print("run_trial: Hyprland config not found (%s); gesture lines not checked"
              % path, flush=True)
        return []
    if not lines:
        print("run_trial: no active Hyprland gesture lines in %s" % path, flush=True)
        return []
    print("run_trial: active Hyprland gesture lines in %s:" % path, flush=True)
    for n, s in lines:
        print("  %d: %s" % (n, s), flush=True)
    if script == "A2":
        risky = [(n, s) for n, s in lines if 108 <= n <= 112]
        if risky:
            print("run_trial: WARNING: active gesture line(s) at 108-112 for A2; "
                  "a stray 3-finger swipe can switch workspace under the cue "
                  "terminal. The launcher does not edit the config.", flush=True)
    return lines


def _term_handler(*_):
    raise KeyboardInterrupt


def run_trial(script, with_4finger=False, with_vertical=False, no_hypr=False,
              ready_timeout=READY_TIMEOUT_S, sticky_hand=False, no_cursor=False,
              hypr_config=None, minutes=10.0, detect_conf=0.6, presence_conf=0.5,
              tracking_conf=0.5, note="", libinput_log=None, no_click=False):
    folder = rec_dir()
    before = _snapshot(folder)
    lib_before = _libinput_size(libinput_log) if libinput_log else None
    if libinput_log:
        print("run_trial: optional libinput logger. Run this exact command in "
              "another terminal (it needs sudo; run_trial never runs it):", flush=True)
        print("  sudo libinput debug-events > %s 2>&1" % libinput_log, flush=True)
        print("run_trial: start it before the session; stop it with Ctrl+C after "
              "the session.", flush=True)
    ready_dir = tempfile.mkdtemp(prefix="campad_trial_")
    ready_file = os.path.join(ready_dir, "ready")
    hypr = cursor = campad = cues = None
    interrupted = False
    abort_reason = None
    campad_crashed = False
    cues_rc = None
    if script not in ("FREE", "TASKS"):
        print_gesture_lines(script, hypr_config)
    try:
        if not no_hypr:
            hypr = subprocess.Popen([sys.executable, HYPR], start_new_session=True)
        if not no_cursor:
            cursor = subprocess.Popen([sys.executable, CURSOR], start_new_session=True)
        cmd = [sys.executable, CAMPAD]
        if script in ("A", "FREE", "TASKS"):
            cmd += ["--max-contacts", "2"]
        if sticky_hand:
            cmd.append("--sticky-hand")
        if no_click:
            cmd.append("--no-click")
        cmd += ["--detect-conf", "%g" % detect_conf,
                "--presence-conf", "%g" % presence_conf,
                "--tracking-conf", "%g" % tracking_conf]
        if note:
            cmd += ["--note", note]
        cmd += ["--log", "--log-events", "--ready-file", ready_file]
        campad = subprocess.Popen(cmd, start_new_session=True)
        ok, why = wait_ready(campad, ready_file, ready_timeout)
        if not ok:
            abort_reason = why
            print("run_trial: ABORT: %s" % why, file=sys.stderr, flush=True)
        elif script == "FREE":
            print("run_trial: campad is ready; free use for %g minutes" % minutes,
                  flush=True)
            notify("campad on, free use, %g minutes" % minutes)
            deadline = time.monotonic() + max(float(minutes), 0.0) * 60.0
            while time.monotonic() < deadline:
                if campad.poll() is not None:
                    campad_crashed = True
                    print("run_trial: campad exited mid-free-use with code %s"
                          % campad.returncode, file=sys.stderr, flush=True)
                    break
                time.sleep(POLL_S)
            if not campad_crashed and campad.poll() is None:
                notify("campad off, free use ended")
                print("run_trial: free use time is over; stopping campad",
                      flush=True)
        else:
            print("run_trial: campad is ready; starting script %s cues" % script,
                  flush=True)
            if script == "TASKS":
                print("run_trial: TASKS asks two typed questions in this terminal "
                      "(T1 clicks, T5 double-clicks); the typed N is not truth.",
                      flush=True)
            ccmd = [sys.executable, CUES, "--script", script,
                    "--ready-file", ready_file]
            if script in ("B", "B2"):
                if with_4finger:
                    ccmd.append("--with-4finger")
                if with_vertical:
                    ccmd.append("--with-vertical")
            cues = subprocess.Popen(ccmd, start_new_session=True)
            while cues.poll() is None:
                if campad.poll() is not None:
                    campad_crashed = True
                    print("run_trial: campad exited mid-trial with code %s; "
                          "stopping cues" % campad.returncode,
                          file=sys.stderr, flush=True)
                    _stop(cues, signal.SIGINT, 5.0)
                    break
                time.sleep(POLL_S)
            if cues.poll() is None:
                _stop(cues, signal.SIGINT, 5.0)
            cues_rc = cues.returncode
            if cues_rc not in (None, 0) and not campad_crashed:
                print("run_trial: trial_cues exited with code %s" % cues_rc,
                      file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        interrupted = True
        if script == "FREE":
            print("run_trial: interrupted; stopping campad, then cursor_log and hypr_events",
                  file=sys.stderr, flush=True)
        else:
            print("run_trial: interrupted; stopping cues, then campad and hypr_events",
                  file=sys.stderr, flush=True)
        if cues is not None and cues.poll() is None:
            _stop(cues, signal.SIGINT, 5.0)
        if cues is not None:
            cues_rc = cues.returncode
    finally:
        # Always stop campad first, then cursor_log, then hypr_events; never
        # leave children.
        _stop(campad, signal.SIGINT, STOP_TIMEOUT_S)
        _stop(cursor, signal.SIGINT, HYPR_STOP_TIMEOUT_S)
        _stop(hypr, signal.SIGINT, HYPR_STOP_TIMEOUT_S)
        if cues is not None and cues.poll() is None:
            _stop(cues, signal.SIGINT, 5.0)
        shutil.rmtree(ready_dir, ignore_errors=True)
    print("run_trial: checking saved files", flush=True)
    ok, lines = verify_files(folder, before, need_hypr=not no_hypr,
                             need_cursor=not no_cursor, need_cues=(script != "FREE"))
    for line in lines:
        print("  " + line, flush=True)
    if libinput_log:
        size = _libinput_size(libinput_log)
        if size is not None and (lib_before is None or size > lib_before):
            print("  libinput log: %s (%d bytes%s)"
                  % (libinput_log, size,
                     "" if lib_before is None else ", grew by %d" % (size - lib_before)),
                  flush=True)
        else:
            ok = False
            print("  libinput log: %s MISSING or did not grow (start the printed "
                  "command before the session)" % libinput_log, flush=True)
    if note:
        print("run_trial: note: %s" % note, flush=True)
    if abort_reason is not None:
        return 1
    if interrupted:
        return 130
    if campad_crashed:
        return 1
    if cues_rc not in (None, 0):
        return cues_rc if isinstance(cues_rc, int) and 0 < cues_rc < 126 else 1
    return 0 if ok else 1


def main(argv=None):
    signal.signal(signal.SIGTERM, _term_handler)
    ap = argparse.ArgumentParser(description="One-command scripted trial or free-use launcher")
    ap.add_argument("--script", choices=("A", "A2", "B", "B2", "FREE", "TASKS"), default="A")
    ap.add_argument("--minutes", type=float, default=10.0,
                    help="FREE mode duration in minutes (default 10)")
    ap.add_argument("--with-4finger", action="store_true",
                    help="script B/B2: add 4-finger swipe cues")
    ap.add_argument("--with-vertical", action="store_true",
                    help="script B/B2: add vertical 3-finger swipe cues")
    ap.add_argument("--no-hypr", action="store_true",
                    help="do not start hypr_events.py")
    ap.add_argument("--no-cursor", action="store_true",
                    help="do not start cursor_log.py")
    ap.add_argument("--sticky-hand", action="store_true",
                    help="pass --sticky-hand to campad (HAND_STICKY, default OFF)")
    ap.add_argument("--no-click", action="store_true",
                    help="pass --no-click to campad (pointer and scroll mode: "
                         "PINCH_CLICK False, no camera clicks; pinch still logged)")
    ap.add_argument("--hypr-config", default=None,
                    help="Hyprland config path for the gesture-line check "
                         "(default: $HYPRLAND_CONFIG or ~/.config/hypr/hyprland.conf)")
    ap.add_argument("--ready-timeout", type=float, default=READY_TIMEOUT_S,
                    help="seconds to wait for campad's ready file (default %.0f)"
                         % READY_TIMEOUT_S)
    ap.add_argument("--detect-conf", type=float, default=0.6,
                    help="HandLandmarker min_hand_detection_confidence (default 0.6)")
    ap.add_argument("--presence-conf", type=float, default=0.5,
                    help="HandLandmarker min_hand_presence_confidence (default 0.5)")
    ap.add_argument("--tracking-conf", type=float, default=0.5,
                    help="HandLandmarker min_tracking_confidence (default 0.5)")
    ap.add_argument("--note", default="",
                    help="FREE/TASKS setup note (saved in the live log metadata and "
                         "printed at the end), e.g. 'baseline' or 'screen tilted forward'")
    ap.add_argument("--libinput-log", default=None,
                    help="optional path of the libinput debug-events log; run_trial "
                         "prints the sudo command for you to run in another "
                         "terminal and checks that the file grows (it never runs sudo)")
    args = ap.parse_args(argv)
    for name in ("detect_conf", "presence_conf", "tracking_conf"):
        val = getattr(args, name)
        if not (0.0 < val <= 1.0):
            ap.error("--%s must be in (0, 1]" % name.replace("_", "-"))
    if args.script in ("A", "A2") and (args.with_4finger or args.with_vertical):
        ap.error("--with-4finger/--with-vertical are only for script B/B2")
    if args.script != "FREE" and args.minutes != 10.0:
        ap.error("--minutes is only for script FREE")
    if args.script == "FREE" and args.minutes <= 0:
        ap.error("--minutes must be > 0")
    if args.note and args.script not in ("FREE", "TASKS"):
        ap.error("--note is only for script FREE or TASKS")
    return run_trial(args.script, with_4finger=args.with_4finger,
                     with_vertical=args.with_vertical, no_hypr=args.no_hypr,
                     ready_timeout=args.ready_timeout,
                     sticky_hand=args.sticky_hand, no_cursor=args.no_cursor,
                     hypr_config=args.hypr_config, minutes=args.minutes,
                     detect_conf=args.detect_conf,
                     presence_conf=args.presence_conf,
                     tracking_conf=args.tracking_conf, note=args.note,
                     libinput_log=args.libinput_log, no_click=args.no_click)


if __name__ == "__main__":
    raise SystemExit(main())
