"""Offline tests for run_trial.py with fake child processes."""
import contextlib
import io
import json
import os
import signal
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_trial

FAKE_CAMPAD = r'''
import os, sys, time, signal
import numpy as np
args = sys.argv[1:]
ready = None
for i, a in enumerate(args):
    if a == "--ready-file":
        ready = args[i + 1]
pid_dir = os.environ.get("FAKE_PID_DIR")
if pid_dir:
    with open(os.path.join(pid_dir, "campad.pid"), "w") as fh:
        fh.write(str(os.getpid()))
argv_log = os.environ.get("FAKE_ARGV_LOG")
if argv_log:
    with open(argv_log, "w") as fh:
        fh.write("\n".join(args))
mode = os.environ.get("FAKE_CAMPAD_MODE", "ok")
rec = os.path.join(os.environ["CAMPAD_DATA_DIR"], "recordings")
os.makedirs(rec, exist_ok=True)
if mode == "crash_early":
    time.sleep(0.05)
    sys.exit(7)
if mode == "crash_mid":
    if ready:
        with open(ready, "w") as fh:
            fh.write("pid %d\n" % os.getpid())
    time.sleep(0.4)
    sys.exit(7)
stop = [False]
def on_sig(*_):
    stop[0] = True
signal.signal(signal.SIGINT, on_sig)
signal.signal(signal.SIGTERM, on_sig)
if mode == "never_ready":
    end = time.monotonic() + 30
    while not stop[0] and time.monotonic() < end:
        time.sleep(0.02)
    sys.exit(0)
if ready:
    with open(ready, "w") as fh:
        fh.write("pid %d\n" % os.getpid())
while not stop[0]:
    time.sleep(0.02)
path = os.path.join(rec, "live_%d.npz" % int(time.time() * 1000))
np.savez(path, partial=np.bool_(False), ts=np.arange(5, dtype=float))
'''

FAKE_CUES = r'''
import os, sys, time, json
args = sys.argv[1:]
pid_dir = os.environ.get("FAKE_PID_DIR")
if pid_dir:
    with open(os.path.join(pid_dir, "cues.pid"), "w") as fh:
        fh.write(str(os.getpid()))
argv_log = os.environ.get("FAKE_CUES_ARGV_LOG")
if argv_log:
    with open(argv_log, "w") as fh:
        fh.write("\n".join(args))
rec = os.path.join(os.environ["CAMPAD_DATA_DIR"], "recordings")
os.makedirs(rec, exist_ok=True)
path = os.path.join(rec, "cues_%d.json" % int(time.time() * 1000))
def write(partial, n):
    with open(path, "w") as fh:
        json.dump({"script_version": 1, "started": 0.0, "finished": 0.0,
                   "partial": partial,
                   "cues": [{"cue_id": i + 1, "type": "OUT", "text": "x",
                             "start": 0.0, "end": 1.0, "expect": {},
                             "phases": []} for i in range(n)]}, fh)
write(True, 0)
sleep_s = float(os.environ.get("FAKE_CUES_SLEEP", "0.2"))
try:
    time.sleep(sleep_s)
except KeyboardInterrupt:
    write(True, 0)
    sys.exit(130)
write(False, 2)
'''

FAKE_HYPR = r'''
import os, sys, time, signal
pid_dir = os.environ.get("FAKE_PID_DIR")
if pid_dir:
    with open(os.path.join(pid_dir, "hypr.pid"), "w") as fh:
        fh.write(str(os.getpid()))
argv_log = os.environ.get("FAKE_HYPR_ARGV_LOG")
if argv_log:
    with open(argv_log, "w") as fh:
        fh.write("\n".join(sys.argv[1:]))
rec = os.path.join(os.environ["CAMPAD_DATA_DIR"], "recordings")
os.makedirs(rec, exist_ok=True)
path = os.path.join(rec, "hypr_%d.log" % int(time.time() * 1000))
with open(path, "w") as fh:
    fh.write("1.000 workspace>>1\n")
stop = [False]
def on_sig(*_):
    stop[0] = True
signal.signal(signal.SIGINT, on_sig)
signal.signal(signal.SIGTERM, on_sig)
while not stop[0]:
    time.sleep(0.02)
'''

FAKE_CURSOR = r'''
import os, sys, time, signal
pid_dir = os.environ.get("FAKE_PID_DIR")
if pid_dir:
    with open(os.path.join(pid_dir, "cursor.pid"), "w") as fh:
        fh.write(str(os.getpid()))
rec = os.path.join(os.environ["CAMPAD_DATA_DIR"], "recordings")
os.makedirs(rec, exist_ok=True)
path = os.path.join(rec, "cursor_%d.csv" % int(time.time() * 1000))
with open(path, "w") as fh:
    fh.write("wall_time,x,y\n1.000,100,200\n")
stop = [False]
def on_sig(*_):
    stop[0] = True
signal.signal(signal.SIGINT, on_sig)
signal.signal(signal.SIGTERM, on_sig)
while not stop[0]:
    time.sleep(0.02)
'''


class TestRunTrial(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.scripts = os.path.join(self.tmp.name, "scripts")
        os.makedirs(self.scripts)
        self.rec = os.path.join(self.tmp.name, "data", "recordings")
        os.makedirs(self.rec)
        self.pid_dir = os.path.join(self.tmp.name, "pids")
        os.makedirs(self.pid_dir)
        self.argv_log = os.path.join(self.tmp.name, "argv.txt")
        self.cues_argv_log = os.path.join(self.tmp.name, "cues_argv.txt")
        self.hypr_argv_log = os.path.join(self.tmp.name, "hypr_argv.txt")
        self.files = {}
        for name, src in (("campad.py", FAKE_CAMPAD),
                          ("trial_cues.py", FAKE_CUES),
                          ("hypr_events.py", FAKE_HYPR),
                          ("cursor_log.py", FAKE_CURSOR)):
            p = os.path.join(self.scripts, name)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(src)
            self.files[name] = p
        env = mock.patch.dict(os.environ, {
            "CAMPAD_DATA_DIR": os.path.join(self.tmp.name, "data"),
            "FAKE_PID_DIR": self.pid_dir,
            "FAKE_ARGV_LOG": self.argv_log,
            "FAKE_CUES_ARGV_LOG": self.cues_argv_log,
            "FAKE_HYPR_ARGV_LOG": self.hypr_argv_log,
        })
        env.start()
        self.addCleanup(env.stop)
        for attr, name in (("CAMPAD", "campad.py"), ("CUES", "trial_cues.py"),
                           ("HYPR", "hypr_events.py"), ("CURSOR", "cursor_log.py")):
            p = mock.patch.object(run_trial, attr, self.files[name])
            p.start()
            self.addCleanup(p.stop)
        self.notes = []
        pn = mock.patch.object(run_trial, "notify",
                               side_effect=lambda msg: self.notes.append(msg) or True)
        pn.start()
        self.addCleanup(pn.stop)

    def _pids(self):
        out = []
        for name in os.listdir(self.pid_dir):
            with open(os.path.join(self.pid_dir, name)) as fh:
                out.append(int(fh.read().strip()))
        return out

    def _alive(self, pid):
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False

    def _assert_no_children(self):
        for pid in self._pids():
            self.assertFalse(self._alive(pid), "child %d still running" % pid)

    def _run(self, script="A", **kw):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = run_trial.run_trial(script, **kw)
        return rc, out.getvalue(), err.getvalue()

    def test_ready_on_time_script_a(self):
        rc, out, err = self._run("A", ready_timeout=5.0)
        self.assertEqual(rc, 0, err)
        self.assertIn("live log:", out)
        self.assertIn("cues:", out)
        self.assertIn("hypr log:", out)
        self.assertIn("cursor log:", out)
        self.assertIn("complete", out)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertIn("--max-contacts", argv)
        self.assertEqual(argv[argv.index("--max-contacts") + 1], "2")
        self.assertIn("--log", argv)
        self.assertIn("--ready-file", argv)
        self._assert_no_children()

    def test_script_b_has_no_max_contacts_cap(self):
        rc, out, err = self._run("B", ready_timeout=5.0)
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertNotIn("--max-contacts", argv)
        self._assert_no_children()

    def test_script_a2_uncapped_and_script_version(self):
        rc, out, err = self._run("A2", ready_timeout=5.0)
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertNotIn("--max-contacts", argv)
        with open(self.cues_argv_log) as fh:
            cargv = fh.read().splitlines()
        self.assertIn("--script", cargv)
        self.assertEqual(cargv[cargv.index("--script") + 1], "A2")
        self._assert_no_children()

    def test_hypr_logger_runs_without_duration(self):
        rc, out, err = self._run("A", ready_timeout=5.0)
        self.assertEqual(rc, 0, err)
        with open(self.hypr_argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertNotIn("--duration", argv)
        self._assert_no_children()

    def test_script_b2_keeps_script_b_and_flags(self):
        rc, out, err = self._run("B2", ready_timeout=5.0, with_4finger=True)
        self.assertEqual(rc, 0, err)
        with open(self.cues_argv_log) as fh:
            cargv = fh.read().splitlines()
        self.assertEqual(cargv[cargv.index("--script") + 1], "B2")
        self.assertIn("--with-4finger", cargv)
        self._assert_no_children()

    def test_sticky_hand_flag_is_passed_only_when_asked(self):
        rc, out, err = self._run("A", ready_timeout=5.0, sticky_hand=True)
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertIn("--sticky-hand", argv)
        self._assert_no_children()
        rc, out, err = self._run("A", ready_timeout=5.0)
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertNotIn("--sticky-hand", argv)
        self._assert_no_children()

    def test_confidence_flags_pass_to_campad(self):
        rc, out, err = self._run("A", ready_timeout=5.0, detect_conf=0.4,
                                 presence_conf=0.3, tracking_conf=0.3)
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        for flag, val in (("--detect-conf", "0.4"), ("--presence-conf", "0.3"),
                          ("--tracking-conf", "0.3")):
            self.assertIn(flag, argv)
            self.assertEqual(argv[argv.index(flag) + 1], val)
        self._assert_no_children()
        rc, out, err = self._run("A", ready_timeout=5.0)
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        for flag, val in (("--detect-conf", "0.6"), ("--presence-conf", "0.5"),
                          ("--tracking-conf", "0.5")):
            self.assertIn(flag, argv)
            self.assertEqual(argv[argv.index(flag) + 1], val)
        self._assert_no_children()

    def test_main_confidence_flags_forwarded(self):
        seen = {}

        def fake(script, **kw):
            seen["script"] = script
            seen.update(kw)
            return 0
        old = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, old)
        with mock.patch.object(run_trial, "run_trial", fake):
            rc = run_trial.main(["--script", "A", "--detect-conf", "0.4",
                                 "--presence-conf", "0.3", "--tracking-conf", "0.3"])
            self.assertEqual(rc, 0)
            self.assertEqual(seen["detect_conf"], 0.4)
            self.assertEqual(seen["presence_conf"], 0.3)
            self.assertEqual(seen["tracking_conf"], 0.3)
            rc = run_trial.main(["--script", "A"])
            self.assertEqual(rc, 0)
            self.assertEqual(seen["detect_conf"], 0.6)
            self.assertEqual(seen["presence_conf"], 0.5)
            self.assertEqual(seen["tracking_conf"], 0.5)
        with mock.patch.object(run_trial, "run_trial", fake):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    run_trial.main(["--detect-conf", "0"])
            self.assertEqual(cm.exception.code, 2)

    def test_no_click_flag_passed_only_when_asked(self):
        rc, out, err = self._run("A", ready_timeout=5.0, no_click=True)
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertIn("--no-click", argv)
        rc, out, err = self._run("A", ready_timeout=5.0)
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertNotIn("--no-click", argv)
        self._assert_no_children()

    def test_main_no_click_forwarded(self):
        seen = {}

        def fake(script, **kw):
            seen["script"] = script
            seen.update(kw)
            return 0
        old = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, old)
        with mock.patch.object(run_trial, "run_trial", fake):
            rc = run_trial.main(["--script", "TASKS", "--no-click"])
            self.assertEqual(rc, 0)
            self.assertTrue(seen["no_click"])
            rc = run_trial.main(["--script", "TASKS"])
            self.assertEqual(rc, 0)
            self.assertFalse(seen["no_click"])

    def test_no_cursor_skips_cursor_log(self):
        rc, out, err = self._run("A", ready_timeout=5.0, no_cursor=True)
        self.assertEqual(rc, 0, err)
        self.assertNotIn("cursor log:", out)
        self._assert_no_children()

    def test_gesture_lines_and_a2_warning(self):
        cfg = os.path.join(self.tmp.name, "hyprland.conf")
        lines = ["# comment"] * 107
        lines += ["gesture = 3, horizontal, workspace",
                  "# gesture = 4, horizontal, workspace",
                  "bind = SUPER, 1, workspace, 1",
                  "gesture = 3, up, workspace",
                  "gesture = 4, down, workspace"]
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = run_trial.print_gesture_lines("A2", cfg)
        text = out.getvalue()
        self.assertEqual([n for n, _ in got], [108, 111, 112])
        self.assertIn("108: gesture = 3, horizontal, workspace", text)
        self.assertIn("WARNING", text)
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            run_trial.print_gesture_lines("A", cfg)
        self.assertNotIn("WARNING", out2.getvalue())
        # Commented lines 108-112 are not active, so no A2 warning.
        lines[107] = "# gesture = 3, horizontal, workspace"
        lines[110] = "# gesture = 3, up, workspace"
        lines[111] = "# gesture = 4, down, workspace"
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        out3 = io.StringIO()
        with contextlib.redirect_stdout(out3):
            run_trial.print_gesture_lines("A2", cfg)
        self.assertNotIn("WARNING", out3.getvalue())

    def test_ready_never_appears_aborts_and_kills_children(self):
        os.environ["FAKE_CAMPAD_MODE"] = "never_ready"
        rc, out, err = self._run("A", ready_timeout=0.4)
        self.assertEqual(rc, 1)
        self.assertIn("ABORT", err)
        self._assert_no_children()
        self.assertFalse(any(f.startswith("cues_") for f in os.listdir(self.rec)))

    def test_campad_crash_mid_trial(self):
        os.environ["FAKE_CAMPAD_MODE"] = "crash_mid"
        os.environ["FAKE_CUES_SLEEP"] = "5"
        rc, out, err = self._run("A", ready_timeout=5.0)
        self.assertNotEqual(rc, 0)
        self.assertIn("campad exited mid-trial", err)
        self._assert_no_children()

    def test_free_mode_no_cues_and_notifications(self):
        rc, out, err = self._run("FREE", ready_timeout=5.0, minutes=0.005)
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertIn("--max-contacts", argv)
        self.assertEqual(argv[argv.index("--max-contacts") + 1], "2")
        self.assertIn("--log", argv)
        self.assertIn("--log-events", argv)
        self.assertIn("--ready-file", argv)
        self.assertIn("live log:", out)
        self.assertIn("complete", out)
        self.assertNotIn("cues:", out)
        self.assertIn("hypr log:", out)
        self.assertIn("cursor log:", out)
        self.assertEqual(self.notes, ["campad on, free use, 0.005 minutes",
                                      "campad off, free use ended"])
        self.assertFalse(any(f.startswith("cues_") for f in os.listdir(self.rec)))
        self.assertFalse(os.path.exists(self.cues_argv_log))
        self._assert_no_children()

    def test_free_mode_note_passed_and_printed(self):
        rc, out, err = self._run("FREE", ready_timeout=5.0, minutes=0.005,
                                 note="baseline")
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertIn("--note", argv)
        self.assertEqual(argv[argv.index("--note") + 1], "baseline")
        self.assertIn("run_trial: note: baseline", out)
        self._assert_no_children()

    def test_note_only_for_free(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            run_trial.main(["--script", "A", "--note", "x"])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("--note is only for script FREE or TASKS", err.getvalue())

    def test_tasks_mode_safe_mode_note_and_cues(self):
        rc, out, err = self._run("TASKS", ready_timeout=5.0,
                                 note="SESSION-C: task-structured")
        self.assertEqual(rc, 0, err)
        with open(self.argv_log) as fh:
            argv = fh.read().splitlines()
        self.assertIn("--max-contacts", argv)
        self.assertEqual(argv[argv.index("--max-contacts") + 1], "2")
        self.assertIn("--note", argv)
        self.assertEqual(argv[argv.index("--note") + 1],
                         "SESSION-C: task-structured")
        self.assertIn("--log", argv)
        self.assertIn("--log-events", argv)
        self.assertIn("--ready-file", argv)
        with open(self.cues_argv_log) as fh:
            cargv = fh.read().splitlines()
        self.assertEqual(cargv[cargv.index("--script") + 1], "TASKS")
        self.assertIn("live log:", out)
        self.assertIn("cues:", out)
        self.assertIn("hypr log:", out)
        self.assertIn("cursor log:", out)
        self.assertIn("complete", out)
        self.assertIn("run_trial: note: SESSION-C: task-structured", out)
        self.assertIn("typed N is not truth", out)
        self._assert_no_children()

    def test_libinput_log_prints_command_and_checks_growth(self):
        lib = os.path.join(self.tmp.name, "libinput_sessionD.txt")
        with mock.patch.object(run_trial, "_libinput_size", side_effect=[10, 25]):
            rc, out, err = self._run("TASKS", ready_timeout=5.0,
                                     libinput_log=lib)
        self.assertEqual(rc, 0, err)
        self.assertIn("sudo libinput debug-events > %s 2>&1" % lib, out)
        self.assertIn("run_trial never runs it", out)
        self.assertIn("libinput log: %s (25 bytes, grew by 15)" % lib, out)
        self._assert_no_children()

    def test_libinput_log_missing_or_not_growing_fails(self):
        lib = os.path.join(self.tmp.name, "libinput_sessionD.txt")
        rc, out, err = self._run("TASKS", ready_timeout=5.0, libinput_log=lib)
        self.assertEqual(rc, 1)
        self.assertIn("MISSING or did not grow", out)
        with open(lib, "w") as fh:
            fh.write("no growth\n")
        rc, out, err = self._run("TASKS", ready_timeout=5.0, libinput_log=lib)
        self.assertEqual(rc, 1)
        self.assertIn("MISSING or did not grow", out)
        self._assert_no_children()

    def test_main_libinput_log_forwarded(self):
        seen = {}

        def fake(script, **kw):
            seen["script"] = script
            seen.update(kw)
            return 0
        old = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, old)
        with mock.patch.object(run_trial, "run_trial", fake):
            rc = run_trial.main(["--script", "TASKS",
                                 "--libinput-log", "/tmp/libinput_x.txt"])
            self.assertEqual(rc, 0)
            self.assertEqual(seen["libinput_log"], "/tmp/libinput_x.txt")
            rc = run_trial.main(["--script", "TASKS"])
            self.assertEqual(rc, 0)
            self.assertIsNone(seen["libinput_log"])

    def test_tasks_ready_never_appears_aborts_and_kills_children(self):
        os.environ["FAKE_CAMPAD_MODE"] = "never_ready"
        rc, out, err = self._run("TASKS", ready_timeout=0.4)
        self.assertEqual(rc, 1)
        self.assertIn("ABORT", err)
        self._assert_no_children()
        self.assertFalse(any(f.startswith("cues_") for f in os.listdir(self.rec)))

    def test_tasks_campad_crash_mid_run(self):
        os.environ["FAKE_CAMPAD_MODE"] = "crash_mid"
        os.environ["FAKE_CUES_SLEEP"] = "5"
        rc, out, err = self._run("TASKS", ready_timeout=5.0)
        self.assertNotEqual(rc, 0)
        self.assertIn("campad exited mid-trial", err)
        self._assert_no_children()

    def test_tasks_ctrl_c_during_cues(self):
        os.environ["FAKE_CUES_SLEEP"] = "5"
        old = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, old)

        def send_int():
            time.sleep(0.8)
            os.kill(os.getpid(), signal.SIGINT)
        th = threading.Thread(target=send_int, daemon=True)
        th.start()
        rc, out, err = self._run("TASKS", ready_timeout=5.0)
        th.join(timeout=2.0)
        self.assertEqual(rc, 130, err)
        self.assertIn("interrupted", err)
        self._assert_no_children()
        cues = [f for f in os.listdir(self.rec) if f.startswith("cues_")]
        self.assertEqual(len(cues), 1)
        with open(os.path.join(self.rec, cues[0]), encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertTrue(data["partial"])

    def test_free_mode_waits_for_minutes(self):
        t0 = time.monotonic()
        rc, out, err = self._run("FREE", ready_timeout=5.0, minutes=0.01)
        dt = time.monotonic() - t0
        self.assertEqual(rc, 0, err)
        self.assertGreaterEqual(dt, 0.5)
        self.assertLess(dt, 10.0)
        self._assert_no_children()

    def test_free_mode_crash_stops_children(self):
        os.environ["FAKE_CAMPAD_MODE"] = "crash_mid"
        rc, out, err = self._run("FREE", ready_timeout=5.0, minutes=5.0)
        self.assertEqual(rc, 1)
        self.assertIn("campad exited mid-free-use", err)
        self._assert_no_children()

    def test_free_mode_ready_timeout_stops_children(self):
        os.environ["FAKE_CAMPAD_MODE"] = "never_ready"
        rc, out, err = self._run("FREE", ready_timeout=0.4, minutes=5.0)
        self.assertEqual(rc, 1)
        self.assertIn("ABORT", err)
        self._assert_no_children()

    def test_free_mode_ctrl_c_stops_children(self):
        old = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, old)

        def send_int():
            time.sleep(0.7)
            os.kill(os.getpid(), signal.SIGINT)
        th = threading.Thread(target=send_int, daemon=True)
        th.start()
        rc, out, err = self._run("FREE", ready_timeout=5.0, minutes=5.0)
        th.join(timeout=2.0)
        self.assertEqual(rc, 130, err)
        self.assertIn("interrupted", err)
        self._assert_no_children()

    def test_ctrl_c_during_cues(self):
        os.environ["FAKE_CUES_SLEEP"] = "5"
        old = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, old)

        def send_int():
            time.sleep(0.8)
            os.kill(os.getpid(), signal.SIGINT)
        th = threading.Thread(target=send_int, daemon=True)
        th.start()
        rc, out, err = self._run("A", ready_timeout=5.0)
        th.join(timeout=2.0)
        self.assertEqual(rc, 130, err)
        self.assertIn("interrupted", err)
        self._assert_no_children()
        cues = [f for f in os.listdir(self.rec) if f.startswith("cues_")]
        self.assertEqual(len(cues), 1)
        with open(os.path.join(self.rec, cues[0]), encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertTrue(data["partial"])


if __name__ == "__main__":
    unittest.main()
