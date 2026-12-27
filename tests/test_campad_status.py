"""Offline tests for scripts/campad-status.sh."""
import json
import os
import stat
import subprocess
import tempfile
import unittest
import shutil

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(HERE, "scripts")
STATUS = os.path.join(SCRIPTS, "campad-status.sh")
MODES = os.path.join(SCRIPTS, "campad-modes.sh")

UNITS = ("campad", "campad-full", "campad-fullnoclick", "campad-pointer")
SHORT = {
    "campad": "safe",
    "campad-full": "full",
    "campad-fullnoclick": "full-noclick",
    "campad-pointer": "pointer",
}


def _write_exec(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class TestCampadStatus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bindir = os.path.join(self.tmp.name, "bin")
        self.scripts = os.path.join(self.tmp.name, "scripts")
        os.makedirs(self.bindir)
        os.makedirs(self.scripts)
        shutil.copy2(STATUS, os.path.join(self.scripts, "campad-status.sh"))
        shutil.copy2(MODES, os.path.join(self.scripts, "campad-modes.sh"))
        self.status = os.path.join(self.scripts, "campad-status.sh")
        self.systemctl_log = os.path.join(self.tmp.name, "systemctl.txt")
        open(self.systemctl_log, "w", encoding="utf-8").close()
        _write_exec(
            os.path.join(self.bindir, "systemctl"),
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
        self.env = dict(os.environ)
        self.env["PATH"] = self.bindir + os.pathsep + self.env.get("PATH", "")
        self.env["SYSTEMCTL_LOG"] = self.systemctl_log
        self.env["ACTIVE_UNITS"] = ""

    def _run(self, active=None):
        env = dict(self.env)
        env["ACTIVE_UNITS"] = active or ""
        out = subprocess.run(["/bin/sh", self.status], env=env,
                             capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = [line for line in out.stdout.splitlines() if line]
        self.assertEqual(len(lines), 1, out.stdout)
        return json.loads(lines[0])

    def _systemctl(self):
        return [line for line in _read(self.systemctl_log).splitlines() if line]

    def test_off_shows_dim_class_and_icon_only(self):
        open(self.systemctl_log, "w", encoding="utf-8").close()
        data = self._run()
        self.assertEqual(data["class"], "off")
        self.assertTrue(data["text"].strip())
        self.assertEqual(len(data["text"].split()), 1, data["text"])
        self.assertEqual(data["tooltip"], "campad off")
        calls = self._systemctl()
        self.assertFalse([line for line in calls if " stop " in line], calls)
        self.assertFalse([line for line in calls if " start " in line], calls)

    def test_off_checks_all_four_units(self):
        open(self.systemctl_log, "w", encoding="utf-8").close()
        self._run()
        checks = [line for line in self._systemctl() if " is-active " in line]
        self.assertEqual(len(checks), 4, checks)
        for unit in UNITS:
            self.assertIn("--user is-active --quiet " + unit, checks)

    def test_each_active_unit_shows_mode_short_name_and_tooltip(self):
        for unit, short in SHORT.items():
            with self.subTest(unit=unit):
                open(self.systemctl_log, "w", encoding="utf-8").close()
                data = self._run(active=unit)
                icon = self._run()["text"].strip()
                self.assertEqual(data["class"], "active")
                parts = data["text"].split()
                self.assertEqual(parts, [icon, short], data["text"])
                self.assertIn(unit, data["tooltip"])
                calls = self._systemctl()
                self.assertFalse([line for line in calls if " stop " in line], calls)
                self.assertFalse([line for line in calls if " start " in line], calls)


if __name__ == "__main__":
    unittest.main()
