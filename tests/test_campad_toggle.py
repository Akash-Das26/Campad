"""Offline tests for scripts/campad-toggle.sh and the unit examples."""
import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(HERE, "scripts", "campad-toggle.sh")
UNITS = ("campad", "campad-full", "campad-fullnoclick", "campad-pointer")


def _write_exec(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


class TestCampadToggle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        # Stub systemctl: log every call and report the chosen unit active.
        _write_exec(
            os.path.join(bindir, "systemctl"),
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >> \"$SYSTEMCTL_LOG\"\n"
            "if [ \"$1\" = --user ] && [ \"$2\" = is-active ]; then\n"
            "    unit=\"$4\"\n"
            "    case \":$ACTIVE_UNITS:\" in\n"
            "        *\":$unit:\"*) exit 0 ;;\n"
            "    esac\n"
            "    exit 3\n"
            "fi\n"
            "exit 0\n",
        )
        _write_exec(
            os.path.join(bindir, "notify-send"),
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >> \"$NOTIFY_LOG\"\n",
        )
        self.systemctl_log = os.path.join(self.tmp.name, "systemctl.txt")
        self.notify_log = os.path.join(self.tmp.name, "notify.txt")
        for path in (self.systemctl_log, self.notify_log):
            open(path, "w", encoding="utf-8").close()
        self.env = dict(os.environ)
        self.env["PATH"] = bindir + os.pathsep + self.env.get("PATH", "")
        self.env["SYSTEMCTL_LOG"] = self.systemctl_log
        self.env["NOTIFY_LOG"] = self.notify_log
        self.env["ACTIVE_UNITS"] = ""

    def _run(self, *args, active=None, expect_rc=0):
        env = dict(self.env)
        env["ACTIVE_UNITS"] = active or ""
        out = subprocess.run(["sh", SCRIPT] + list(args), env=env,
                             capture_output=True, text=True, timeout=20)
        if expect_rc is not None:
            self.assertEqual(out.returncode, expect_rc, out.stderr)
        return out

    def _systemctl(self):
        with open(self.systemctl_log, encoding="utf-8") as fh:
            return [line for line in fh.read().splitlines() if line]

    def _notify(self):
        with open(self.notify_log, encoding="utf-8") as fh:
            return fh.read()

    def _started(self, unit):
        return "--user start " + unit in self._systemctl()

    def test_default_starts_safe(self):
        self._run()
        self.assertTrue(any(line.endswith("start campad") for line in self._systemctl()),
                        self._systemctl())
        self.assertIn("campad on (safe)", self._notify())

    def test_full_starts_full(self):
        self._run("--full")
        self.assertTrue(self._started("campad-full"), self._systemctl())
        self.assertIn("campad on (full)", self._notify())

    def test_full_noclick_starts_fullnoclick(self):
        self._run("--full-noclick")
        self.assertTrue(self._started("campad-fullnoclick"), self._systemctl())
        self.assertFalse(self._started("campad-pointer"), self._systemctl())
        self.assertFalse(self._started("campad-full"), self._systemctl())
        self.assertIn("campad on (full, no click)", self._notify())
        self.assertIn("no camera click", self._notify())

    def test_pointer_starts_pointer(self):
        self._run("--pointer")
        self.assertTrue(self._started("campad-pointer"), self._systemctl())
        self.assertIn("campad on (pointer)", self._notify())

    def test_toggle_stops_every_unit_for_each_active_unit(self):
        stop_line = "--user stop " + " ".join(UNITS)
        for active in UNITS:
            with self.subTest(active=active):
                open(self.systemctl_log, "w", encoding="utf-8").close()
                open(self.notify_log, "w", encoding="utf-8").close()
                for arg in ((), ("--full",), ("--full-noclick",), ("--pointer",)):
                    open(self.systemctl_log, "w", encoding="utf-8").close()
                    open(self.notify_log, "w", encoding="utf-8").close()
                    self._run(*arg, active=active)
                    self.assertIn(stop_line, self._systemctl(), (active, arg))
                    self.assertFalse(
                        [line for line in self._systemctl() if " start " in line],
                        (active, arg))
                    self.assertIn("campad off", self._notify(), (active, arg))

    def test_toggle_checks_all_four_units(self):
        self._run()
        checks = [line for line in self._systemctl() if " is-active " in line]
        self.assertEqual(len(checks), 4, checks)
        for unit in UNITS:
            self.assertTrue(any(line.endswith("is-active --quiet " + unit)
                                for line in checks), (unit, checks))

    def test_bad_option_usage(self):
        out = self._run("--nope", expect_rc=2)
        self.assertIn("usage: campad-toggle.sh", out.stderr)
        self.assertIn("--full-noclick", out.stderr)
        self.assertEqual(self._systemctl(), [])
        self.assertEqual(self._notify(), "")

    def test_unit_examples(self):
        units = {
            "campad.service.example": ("--max-contacts", "2"),
            "campad-full.service.example": (),
            "campad-fullnoclick.service.example": ("--no-click",),
            "campad-pointer.service.example": ("--max-contacts", "2", "--no-click"),
        }
        for name, flags in units.items():
            with self.subTest(unit=name):
                path = os.path.join(HERE, "systemd", name)
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                exec_lines = [line for line in text.splitlines()
                              if line.startswith("ExecStart=")]
                self.assertEqual(len(exec_lines), 1, exec_lines)
                exec_line = exec_lines[0]
                parts = exec_line.split()
                self.assertIn("campad.py", exec_line)
                for flag in flags:
                    self.assertIn(flag, parts)
                if name == "campad-fullnoclick.service.example":
                    self.assertIn("--no-click", exec_line.split())
                    self.assertNotIn("--max-contacts", exec_line.split())
                self.assertIn("WorkingDirectory=/path/to/Campad", text)
                self.assertIn("WantedBy=graphical-session.target", text)


if __name__ == "__main__":
    unittest.main()
