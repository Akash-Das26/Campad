"""Offline tests for scripts/campad-mark.sh in temp data folders."""
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(HERE, "scripts", "campad-mark.sh")


class TestCampadMark(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = os.path.join(self.tmp.name, "data")
        self.rec = os.path.join(self.data, "recordings")
        os.makedirs(self.rec)
        # Stub notify-send so the test never shows a desktop notification.
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        stub = os.path.join(bindir, "notify-send")
        with open(stub, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$NOTIFY_LOG\"\n")
        os.chmod(stub, os.stat(stub).st_mode | stat.S_IEXEC)
        self.notify_log = os.path.join(self.tmp.name, "notify.txt")
        self.env = dict(os.environ)
        self.env["CAMPAD_DATA_DIR"] = self.data
        self.env["PATH"] = bindir + os.pathsep + self.env.get("PATH", "")
        self.env["NOTIFY_LOG"] = self.notify_log

    def _touch(self, name, age_s):
        path = os.path.join(self.rec, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x")
        t = time.time() - age_s
        os.utime(path, (t, t))
        return path

    def _run(self, expect_rc=0, **env_extra):
        env = dict(self.env)
        env.update(env_extra)
        out = subprocess.run(["sh", SCRIPT], env=env, capture_output=True,
                             text=True, timeout=20)
        if expect_rc is not None:
            self.assertEqual(out.returncode, expect_rc, out.stderr)
        return out

    def _notify(self):
        if not os.path.exists(self.notify_log):
            return ""
        with open(self.notify_log, encoding="utf-8") as fh:
            return fh.read()

    def _marks_files(self):
        return sorted(n for n in os.listdir(self.rec) if n.startswith("marks_"))

    def _lines(self, name):
        with open(os.path.join(self.rec, name), encoding="utf-8") as fh:
            return fh.read().split()

    def test_running_session_uses_running_epoch(self):
        # Older complete logs plus a partial updated seconds ago (running).
        self._touch("live_1000.npz", 3600)
        self._touch("live_2000.npz", 120)
        self._touch("live_3000_partial.npz", 3)
        self._run()
        self.assertEqual(self._marks_files(), ["marks_3000.txt"])
        self.assertEqual(len(self._lines("marks_3000.txt")), 1)
        self.assertFalse(os.path.exists(os.path.join(self.rec, "marks_fallback.txt")))
        self.assertTrue(os.path.exists(self.notify_log))

    def test_stale_partial_and_no_session_uses_fallback(self):
        self._touch("live_1000.npz", 7200)
        self._touch("live_3000_partial.npz", 3600)
        self._run()
        self.assertEqual(self._marks_files(), ["marks_fallback.txt"])
        self.assertEqual(len(self._lines("marks_fallback.txt")), 1)

    def test_both_present_fresh_partial_wins(self):
        self._touch("live_900_partial.npz", 7200)      # stale partial
        self._touch("live_1000.npz", 600)              # complete log
        self._touch("live_4000_partial.npz", 2)        # running session
        self._touch("live_5000.npz", 1)                # complete, newer mtime
        self._run()
        self.assertEqual(self._marks_files(), ["marks_4000.txt"])

    def test_only_old_partial_and_newest_partial_chosen(self):
        self._touch("live_2000_partial.npz", 20)
        self._touch("live_3000_partial.npz", 5)
        self._run()
        self.assertEqual(self._marks_files(), ["marks_3000.txt"])

    def test_fresh_complete_file_without_partial_uses_fallback(self):
        # A complete file appears at clean exit; no session is running.
        self._touch("live_2000.npz", 2)
        self._run()
        self.assertEqual(self._marks_files(), ["marks_fallback.txt"])

    def test_ended_session_leaves_both_files_and_uses_fallback(self):
        # A clean exit leaves the complete log and the last partial file.
        self._touch("live_4000.npz", 5)
        self._touch("live_4000_partial.npz", 5)
        self._run()
        self.assertEqual(self._marks_files(), ["marks_fallback.txt"])

    def test_partial_just_over_30s_uses_fallback(self):
        self._touch("live_3000_partial.npz", 33)
        self._run()
        self.assertEqual(self._marks_files(), ["marks_fallback.txt"])

    def test_timestamp_format_and_append(self):
        self._touch("live_3000_partial.npz", 1)
        t0 = time.time()
        self._run()
        self._run()
        lines = self._lines("marks_3000.txt")
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertRegex(line, r"^[0-9]+\.[0-9]{3}$")
            self.assertLess(abs(float(line) - t0), 5.0)
        self.assertLessEqual(float(lines[0]), float(lines[1]))

    def test_creates_recordings_folder(self):
        os.rmdir(self.rec)
        self._run()
        self.assertEqual(self._marks_files(), ["marks_fallback.txt"])

    def test_success_notification_names_file(self):
        self._touch("live_3000_partial.npz", 1)
        self._run()
        self.assertIn("-a campad mark -> marks_3000.txt", self._notify())

    def test_no_session_notification_names_fallback(self):
        self._run()
        self.assertIn("-a campad mark -> marks_fallback.txt", self._notify())

    def test_unwritable_data_dir_fails_with_notification(self):
        out = self._run(expect_rc=1, CAMPAD_DATA_DIR="/dev/null/x")
        self.assertEqual(out.stdout, "")
        self.assertIn("mark FAILED: cannot create", self._notify())

    def test_output_path_is_directory_fails_and_logs_error(self):
        self._touch("live_3000_partial.npz", 1)
        os.mkdir(os.path.join(self.rec, "marks_3000.txt"))
        self._run(expect_rc=1)
        with open(os.path.join(self.rec, "marks_errors.log"), encoding="utf-8") as fh:
            err = fh.read()
        self.assertRegex(err, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z mark FAILED: cannot write ")
        self.assertIn("marks_3000.txt", err)
        self.assertIn("mark FAILED: cannot write", self._notify())
        self.assertNotIn("mark ->", self._notify())


if __name__ == "__main__":
    unittest.main()
