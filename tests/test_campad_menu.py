"""Offline tests for scripts/campad-menu.sh."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(HERE, "scripts")
MENU = os.path.join(SCRIPTS, "campad-menu.sh")
MODES = os.path.join(SCRIPTS, "campad-modes.sh")
TOGGLE = os.path.join(SCRIPTS, "campad-toggle.sh")

UNITS = ("campad", "campad-full", "campad-fullnoclick", "campad-pointer")
STOP = "Stop campad"
MARK = "Mark unwanted moment"
MODE_ENTRIES = {
    "Pointer and scroll (no click)": ("campad-pointer", "pointer"),
    "Safe (2 fingers, camera click)": ("campad", "safe"),
    "Full (up to 4 fingers, camera click)": ("campad-full", "full"),
    "Full, no click (up to 4 fingers)": ("campad-fullnoclick", "full, no click"),
}
MODE_ORDER = [
    "Pointer and scroll (no click)",
    "Safe (2 fingers, camera click)",
    "Full (up to 4 fingers, camera click)",
    "Full, no click (up to 4 fingers)",
]
UNIT_LABELS = {
    "campad": "safe",
    "campad-full": "full",
    "campad-fullnoclick": "full, no click",
    "campad-pointer": "pointer",
}
STOP_LINE = "--user stop " + " ".join(UNITS)


def _write_exec(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class TestCampadMenu(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bindir = os.path.join(self.tmp.name, "bin")
        self.scripts = os.path.join(self.tmp.name, "scripts")
        os.makedirs(self.bindir)
        os.makedirs(self.scripts)
        # Copy the menu and the shared mapping together, with a fake mark script.
        shutil.copy2(MENU, os.path.join(self.scripts, "campad-menu.sh"))
        shutil.copy2(MODES, os.path.join(self.scripts, "campad-modes.sh"))
        os.chmod(os.path.join(self.scripts, "campad-menu.sh"), 0o755)
        _write_exec(
            os.path.join(self.scripts, "campad-mark.sh"),
            "#!/bin/sh\nprintf 'called\\n' >> \"$MARK_LOG\"\n",
        )
        self.menu = os.path.join(self.scripts, "campad-menu.sh")
        self.systemctl_log = os.path.join(self.tmp.name, "systemctl.txt")
        self.notify_log = os.path.join(self.tmp.name, "notify.txt")
        self.menu_entries = os.path.join(self.tmp.name, "entries.txt")
        self.menu_prompt = os.path.join(self.tmp.name, "prompt.txt")
        self.mark_log = os.path.join(self.tmp.name, "mark.txt")
        self.state = os.path.join(self.tmp.name, "state.txt")
        for path in (self.systemctl_log, self.notify_log, self.menu_entries,
                     self.menu_prompt, self.mark_log):
            open(path, "w", encoding="utf-8").close()
        _write_exec(
            os.path.join(self.bindir, "systemctl"),
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >> \"$SYSTEMCTL_LOG\"\n"
            "IFS= read -r current < \"$SYSTEMCTL_STATE\" 2>/dev/null || current=\n"
            "case \"$1 $2\" in\n"
            "  \"--user is-active\")\n"
            "    case \":$current:\" in *\":$4:\"*) exit 0 ;; esac\n"
            "    exit 3 ;;\n"
            "  \"--user stop\")\n"
            "    shift 2\n"
            "    for u in \"$@\"; do\n"
            "      [ \"$u\" = \"$current\" ] && current=\n"
            "    done\n"
            "    printf '%s\\n' \"$current\" > \"$SYSTEMCTL_STATE\" ;;\n"
            "  \"--user start\")\n"
            "    if [ \"$3\" != \"${FAIL_START_UNIT:-}\" ]; then\n"
            "      printf '%s\\n' \"$3\" > \"$SYSTEMCTL_STATE\"\n"
            "    fi ;;\n"
            "esac\n"
            "exit 0\n",
        )
        _write_exec(
            os.path.join(self.bindir, "notify-send"),
            "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$NOTIFY_LOG\"\n",
        )
        self.menu_cmd = os.path.join(self.bindir, "menu")
        _write_exec(
            self.menu_cmd,
            "#!/bin/sh\n"
            "printf '%s\\n' \"${CAMPAD_MENU_PROMPT:-}\" > \"$MENU_PROMPT_LOG\"\n"
            ": > \"$MENU_ENTRIES_LOG\"\n"
            "while IFS= read -r line; do printf '%s\\n' \"$line\" >> \"$MENU_ENTRIES_LOG\"; done\n"
            "if [ -n \"${MENU_CHOICE:-}\" ]; then printf '%s\\n' \"$MENU_CHOICE\"; fi\n"
            "exit \"${MENU_RC:-0}\"\n",
        )
        self.env = dict(os.environ)
        self.env["PATH"] = self.bindir + os.pathsep + self.env.get("PATH", "")
        self.env.update({
            "SYSTEMCTL_LOG": self.systemctl_log,
            "SYSTEMCTL_STATE": self.state,
            "NOTIFY_LOG": self.notify_log,
            "MENU_ENTRIES_LOG": self.menu_entries,
            "MENU_PROMPT_LOG": self.menu_prompt,
            "MARK_LOG": self.mark_log,
            "CAMPAD_MENU_CMD": self.menu_cmd,
        })
        for key in ("FAIL_START_UNIT", "MENU_CHOICE", "MENU_RC"):
            self.env.pop(key, None)

    def _reset(self, active=None, choice=None, menu_rc=None, fail_start=None):
        for path in (self.systemctl_log, self.notify_log, self.menu_entries,
                     self.menu_prompt, self.mark_log):
            open(path, "w", encoding="utf-8").close()
        with open(self.state, "w", encoding="utf-8") as fh:
            fh.write((active or "") + "\n")
        self.env["MENU_CHOICE"] = choice or ""
        self.env["MENU_RC"] = "" if menu_rc is None else str(menu_rc)
        if fail_start:
            self.env["FAIL_START_UNIT"] = fail_start
        else:
            self.env.pop("FAIL_START_UNIT", None)

    def _run(self, script=None, args=(), env=None, expect_rc=0):
        out = subprocess.run(["/bin/sh", self.menu if script is None else script]
                             + list(args), env=env or self.env,
                             capture_output=True, text=True, timeout=20)
        if expect_rc is not None:
            self.assertEqual(out.returncode, expect_rc, out.stderr)
        return out

    def _systemctl(self):
        return [line for line in _read(self.systemctl_log).splitlines() if line]

    def _notify(self):
        return _read(self.notify_log)

    def _entries(self):
        return [line for line in _read(self.menu_entries).splitlines() if line]

    def _prompt(self):
        return _read(self.menu_prompt).strip()

    def test_entries_and_prompt_when_off(self):
        self._reset(active=None, choice=MARK)
        self._run()
        self.assertEqual(self._entries(), MODE_ORDER + [MARK])
        self.assertEqual(self._prompt(), "campad: off")

    def test_entries_and_prompt_show_running_mode_and_stop(self):
        for unit, label in UNIT_LABELS.items():
            with self.subTest(unit=unit):
                self._reset(active=unit, choice=MARK)
                self._run()
                self.assertEqual(self._entries(), MODE_ORDER + [STOP, MARK])
                self.assertEqual(self._prompt(), "campad: " + label)

    def test_each_mode_choice_starts_exactly_its_unit_and_stops_others(self):
        for choice, (unit, label) in MODE_ENTRIES.items():
            with self.subTest(choice=choice):
                other = "campad-pointer" if unit != "campad-pointer" else "campad-full"
                self._reset(active=other, choice=choice)
                self._run()
                calls = self._systemctl()
                starts = [line for line in calls if line.startswith("--user start ")]
                self.assertEqual(starts, ["--user start " + unit], calls)
                self.assertIn(STOP_LINE, calls)
                self.assertIn("campad on (" + label + ")", self._notify())

    def test_stop_choice_stops_all_units_and_notifies(self):
        self._reset(active="campad-pointer", choice=STOP)
        self._run()
        calls = self._systemctl()
        self.assertIn(STOP_LINE, calls)
        self.assertFalse([line for line in calls if " start " in line], calls)
        self.assertIn("campad off", self._notify())
        self.assertEqual(self._entries(), MODE_ORDER + [STOP, MARK])

    def test_cancel_does_nothing(self):
        for menu_rc in (0, 1):
            with self.subTest(menu_rc=menu_rc):
                self._reset(active="campad-pointer", choice="", menu_rc=menu_rc)
                self._run(expect_rc=0)
                calls = self._systemctl()
                self.assertFalse([line for line in calls if " stop " in line], calls)
                self.assertFalse([line for line in calls if " start " in line], calls)
                self.assertEqual(self._notify(), "")

    def test_already_running_notifies_and_changes_nothing(self):
        for choice, (unit, label) in MODE_ENTRIES.items():
            with self.subTest(choice=choice):
                self._reset(active=unit, choice=choice)
                self._run()
                calls = self._systemctl()
                self.assertFalse([line for line in calls if " stop " in line], calls)
                self.assertFalse([line for line in calls if " start " in line], calls)
                self.assertIn("already running", self._notify())
                self.assertIn(label, self._notify())

    def test_start_failure_stops_unit_and_notifies_journal(self):
        self._reset(active=None, choice="Full (up to 4 fingers, camera click)",
                    fail_start="campad-full")
        self._run(expect_rc=1)
        calls = self._systemctl()
        self.assertIn("--user start campad-full", calls)
        self.assertIn("--user stop campad-full", calls)
        self.assertNotIn("--user start campad", calls)
        self.assertIn("campad-full", self._notify())
        self.assertIn("journalctl --user -u campad-full -n 20", self._notify())

    def test_mark_calls_mark_script_from_same_directory(self):
        self._reset(active="campad-pointer", choice=MARK)
        self._run()
        self.assertIn("called", _read(self.mark_log))
        calls = self._systemctl()
        self.assertFalse([line for line in calls if " stop " in line], calls)
        self.assertFalse([line for line in calls if " start " in line], calls)
        self.assertEqual(self._notify(), "")

    def test_no_menu_program_available_notifies_and_fails(self):
        self._reset(active=None)
        env = dict(self.env)
        env.pop("CAMPAD_MENU_CMD", None)
        env["PATH"] = self.bindir  # hides rofi and every other real menu program
        out = self._run(env=env, expect_rc=1)
        self.assertIn("No menu program", self._notify())
        self.assertEqual(out.stdout, "")
        calls = self._systemctl()
        self.assertFalse([line for line in calls if " start " in line], calls)

    def test_toggle_and_menu_use_the_same_mapping(self):
        cases = [
            ("--pointer", "Pointer and scroll (no click)", "campad-pointer"),
            ("--full", "Full (up to 4 fingers, camera click)", "campad-full"),
            ("--full-noclick", "Full, no click (up to 4 fingers)", "campad-fullnoclick"),
            ("", "Safe (2 fingers, camera click)", "campad"),
        ]
        for flag, entry, unit in cases:
            with self.subTest(flag=flag):
                self._reset(active=None)
                args = (flag,) if flag else ()
                self._run(script=TOGGLE, args=args)
                calls = self._systemctl()
                self.assertIn("--user start " + unit, calls)
                self.assertEqual(
                    [line for line in calls if line.startswith("--user start ")],
                    ["--user start " + unit], calls)
                self._reset(active=None, choice=entry)
                self._run()
                calls = self._systemctl()
                self.assertEqual(
                    [line for line in calls if line.startswith("--user start ")],
                    ["--user start " + unit], calls)


if __name__ == "__main__":
    unittest.main()
