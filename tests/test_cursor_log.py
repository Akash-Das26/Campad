"""Offline tests for cursor_log.py with a fake hyprctl executable."""
import csv
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cursor_log

FAKE_HYPRCTL = r'''#!/usr/bin/env python3
import os, sys
log = os.environ.get("FAKE_HYPRCTL_ARGV")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(" ".join(sys.argv[1:]) + "\n")
print("100,200")
'''


class TestCursorLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake = os.path.join(self.tmp.name, "fake_hyprctl.py")
        with open(self.fake, "w", encoding="utf-8") as fh:
            fh.write(FAKE_HYPRCTL)
        os.chmod(self.fake, os.stat(self.fake).st_mode | stat.S_IEXEC)
        self.argv_log = os.path.join(self.tmp.name, "argv.txt")
        self._old = os.environ.get("FAKE_HYPRCTL_ARGV")
        os.environ["FAKE_HYPRCTL_ARGV"] = self.argv_log
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self._old is None:
            os.environ.pop("FAKE_HYPRCTL_ARGV", None)
        else:
            os.environ["FAKE_HYPRCTL_ARGV"] = self._old

    def test_parse_cursorpos(self):
        self.assertEqual(cursor_log.parse_cursorpos("100,200\n"), (100, 200))
        self.assertEqual(cursor_log.parse_cursorpos("100, 200"), (100, 200))
        self.assertIsNone(cursor_log.parse_cursorpos(""))
        self.assertIsNone(cursor_log.parse_cursorpos("nope"))
        self.assertIsNone(cursor_log.parse_cursorpos("1,2,3"))

    def test_read_cursorpos_is_read_only(self):
        self.assertEqual(cursor_log.read_cursorpos(self.fake), (100, 200))
        with open(self.argv_log, encoding="utf-8") as fh:
            calls = fh.read().splitlines()
        self.assertEqual(calls, ["cursorpos"])

    def test_logger_writes_csv_and_only_calls_cursorpos(self):
        out = os.path.join(self.tmp.name, "cursor_test.csv")
        log = cursor_log.CursorLogger(out=out, interval=0.02, hyprctl=self.fake)
        n = log.run(max_seconds=0.12)
        self.assertGreaterEqual(n, 2)
        with open(out, encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(rows[0], ["wall_time", "x", "y"])
        self.assertGreaterEqual(len(rows) - 1, 2)
        for row in rows[1:]:
            self.assertEqual(len(row), 3)
            float(row[0])
            self.assertEqual((int(row[1]), int(row[2])), (100, 200))
        with open(self.argv_log, encoding="utf-8") as fh:
            calls = fh.read().splitlines()
        self.assertTrue(calls)
        self.assertTrue(all(c == "cursorpos" for c in calls), calls)

    def _wait_rows(self, out, want, timeout=10.0, proc=None):
        """Poll the CSV until it has `want` rows (header included); no fixed sleep."""
        rows = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with open(out, encoding="utf-8") as fh:
                    rows = list(csv.reader(fh))
            except OSError:
                rows = []
            if len(rows) >= want:
                return rows
            if proc is not None and proc.poll() is not None:
                return rows
            time.sleep(0.02)          # poll interval, not a fixed wait
        return rows

    def _wait_exit(self, proc, timeout=10.0):
        """Poll for the child exit with a timeout; no fixed sleep."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rc = proc.poll()
            if rc is not None:
                return rc
            time.sleep(0.02)          # poll interval, not a fixed wait
        proc.kill()
        try:
            proc.communicate(timeout=5)
        except Exception:             # noqa: BLE001 - best effort cleanup
            pass
        self.fail("child process did not exit within %.1f s" % timeout)

    def test_sighup_stops_cleanly(self):
        out = os.path.join(self.tmp.name, "cursor_hup.csv")
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "tools", "cursor_log.py")
        proc = subprocess.Popen([sys.executable, script, "--out", out,
                                 "--interval", "0.02", "--hyprctl", self.fake],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        self.addCleanup(proc.kill)
        # Ready = header + first data row (signal handlers are installed before
        # the CSV is opened and the first row is flushed).
        rows = self._wait_rows(out, 2, timeout=10.0, proc=proc)
        if len(rows) < 2:
            proc.kill()
            _o, err = proc.communicate(timeout=5)
            self.fail("logger was not ready (no first row): %s" % err)
        proc.send_signal(signal.SIGHUP)
        rc = self._wait_exit(proc, timeout=10.0)
        stdout, stderr = proc.communicate(timeout=5)
        proc.wait(timeout=5)
        self.assertEqual(rc, 0, stderr)
        self.assertIn("wrote ", stdout)
        with open(out, encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(rows[0], ["wall_time", "x", "y"])
        self.assertGreaterEqual(len(rows) - 1, 1)
        float(rows[-1][0])

    def test_rows_are_flushed_while_running(self):
        out = os.path.join(self.tmp.name, "cursor_flush.csv")
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "tools", "cursor_log.py")
        proc = subprocess.Popen([sys.executable, script, "--out", out,
                                 "--interval", "0.05", "--hyprctl", self.fake],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        self.addCleanup(proc.kill)
        rows = self._wait_rows(out, 2, timeout=10.0, proc=proc)
        if len(rows) < 2:
            proc.kill()
            _o, err = proc.communicate(timeout=5)
            self.fail("logger was not ready (no first row): %s" % err)
        self.assertIsNone(proc.poll(), "logger ended before the check")
        self.assertEqual(rows[1], [rows[1][0], "100", "200"])
        proc.terminate()
        rc = self._wait_exit(proc, timeout=10.0)
        stdout, stderr = proc.communicate(timeout=5)
        self.assertEqual(rc, 0, stderr)

    def test_cursor_path_unique(self):
        p1 = cursor_log.cursor_path(123, self.tmp.name)
        self.assertEqual(os.path.basename(p1), "cursor_123.csv")
        open(p1, "w").close()
        p2 = cursor_log.cursor_path(123, self.tmp.name)
        self.assertNotEqual(p1, p2)


if __name__ == "__main__":
    unittest.main()
