"""Offline tests for scripts/install.sh.

Fake commands (systemctl, hyprctl, sudo, pgrep, journalctl, id, python3) and a
temporary HOME and etc root are used. The real user files are never touched.
"""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(HERE, "scripts")
SYSTEMD = os.path.join(HERE, "systemd")
UNITS = ("campad", "campad-full", "campad-fullnoclick", "campad-pointer")
CAMPAD_SCRIPTS = (
    "campad-toggle.sh",
    "campad-mark.sh",
    "campad-menu.sh",
    "campad-modes.sh",
    "campad-status.sh",
)

KEYBINDS_BLOCK = (
    "##############\n"
    "#  campad    #\n"
    "##############\n"
    "# SUPER+P is already taken (pseudo-tile), so the campad menu lives on SUPER+SHIFT+P\n"
    "bindd = SUPER SHIFT, P, Campad mode menu, exec, $scriptsDir/campad-menu.sh\n"
)
SETTINGS_BLOCK = (
    "# campad: clicks come from the thumb+index pinch, never from taps\n"
    "device[campad-virtual-touchpad]:tap-to-click = false\n"
    "# campad: pointer gain, measured 1.8x at 0.3 (probes.md); remove to revert\n"
    "device[campad-virtual-touchpad]:sensitivity = 0.3\n"
)
WMOD_BLOCK = (
    '  "custom/campad": {\n'
    '    "return-type": "json",\n'
    '    "exec": "$HOME/.config/hypr/scripts/campad-status.sh",\n'
    '    "interval": 1,\n'
    '    "format": "{}",\n'
    '    "on-click": "$HOME/.config/hypr/scripts/campad-menu.sh",\n'
    '    "on-click-right": "systemctl --user stop campad campad-full campad-fullnoclick campad-pointer",\n'
    '    "tooltip": true,\n'
    '    "escape": false\n'
    '  }\n'
)
WLAYOUT_LINE = '\t"custom/campad",'
WCSS_BLOCK = (
    "\n"
    "/* --- campad status module --- */\n"
    "#custom-campad {\n"
    "  color: #fcba03;\n"
    "  padding-top: 3px;\n"
    "  padding-bottom: 3px;\n"
    "  padding-right: 6px;\n"
    "  padding-left: 6px;\n"
    "}\n"
    "\n"
    "#custom-campad.off {\n"
    "  padding: 0;\n"
    "  margin: 0;\n"
    "  min-width: 0;\n"
    "  opacity: 0;\n"
    "}\n"
    "\n"
    "#custom-campad.active {\n"
    "  color: cyan;\n"
    "  background: rgba(137, 180, 250, 0.25);\n"
    "  border-radius: 8px;\n"
    "}"
)
UDEV_RULE = 'KERNEL=="uinput", SUBSYSTEM=="misc", GROUP="input", MODE="0660"\n'

KEYBINDS_BASE = (
    "# User keybinds\n"
    "bind = SUPER, Q, killactive,\n"
    "bind = SUPER, T, togglefloating,\n"
)
SETTINGS_BASE = (
    "# Hyprland settings\n"
    "input {\n"
    "  kb_layout = us\n"
    "}\n"
    "\n"
)
WMOD_BASE = (
    "//* ---- header ---- *//\n"
    "/* Waybar Modules Extras */\n"
    "\n"
    "{\n"
    '  "custom/other": {\n'
    '    "format": "x"\n'
    "  },\n"
    "\n"
)
WMOD_BASE_FULL = WMOD_BASE + "}"
WLAYOUT_BASE_FULL = (
    "{\n"
    '"modules-left": [\n'
    '\t"hyprland/workspaces",\n'
    "],\n"
    "\n"
    '"modules-right": [\n'
    '\t"tray",\n'
    '\t"network#speed",\n'
    '\t"group/audio",\n'
    "],\n"
    "}\n"
)
WCSS_BASE = "#other {\n  color: red;\n}\n"

KEYBINDS_DONE = KEYBINDS_BASE + KEYBINDS_BLOCK
SETTINGS_DONE = SETTINGS_BASE + SETTINGS_BLOCK
WMOD_DONE = WMOD_BASE + WMOD_BLOCK + "\n}"
WLAYOUT_DONE = WLAYOUT_BASE_FULL.replace(
    '\t"tray",\n', '\t"tray",\n' + WLAYOUT_LINE + "\n"
)
WCSS_DONE = WCSS_BASE + WCSS_BLOCK + "\n"


def _write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    if mode is not None:
        os.chmod(path, mode)


def _write_exec(path, text):
    _write(path, text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def _jsonc_load(path):
    text = _read(path)
    out = []
    i = 0
    in_str = False
    esc = False
    while i < len(text):
        c = text[i]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < len(text) and text[i + 1] == "/":
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < len(text) and text[i + 1] == "*":
            i += 2
            while i + 1 < len(text) and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    s = "".join(out)
    res = []
    i = 0
    in_str = False
    esc = False
    while i < len(s):
        c = s[i]
        if in_str:
            res.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            res.append(c)
            i += 1
            continue
        if c == ",":
            j = i + 1
            while j < len(s) and s[j] in " \t\r\n":
                j += 1
            if j < len(s) and s[j] in "}]":
                i += 1
                continue
        res.append(c)
        i += 1
    return json.loads("".join(res))


def _snapshot(root):
    result = {}
    if not os.path.exists(root):
        return result
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if not d.startswith("campad-install-backup-")
            and not d.startswith("campad-uninstall-backup-")
        )
        for name in sorted(dirnames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root)
            st = os.lstat(full)
            result[rel] = ("dir", stat.S_IMODE(st.st_mode))
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root)
            st = os.lstat(full)
            result[rel] = (
                "file",
                stat.S_IMODE(st.st_mode),
                st.st_size,
                _sha(full),
            )
    return result


class TestInstall(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._make_fixture(self.tmp.name)

    def _reset_fixture(self):
        for d in (self.home, self.etcroot, self.repo, self.bindir,
                  self.state, self.logs):
            shutil.rmtree(d, ignore_errors=True)
        self._make_fixture(self.tmp.name)

    def _make_fixture(self, root):
        self.home = os.path.join(root, "home")
        self.etcroot = os.path.join(root, "etcroot")
        self.repo = os.path.join(root, "repo")
        self.bindir = os.path.join(root, "bin")
        self.state = os.path.join(root, "state")
        self.logs = os.path.join(root, "logs")
        for d in (self.home, self.etcroot, self.repo, self.bindir,
                  self.state, self.logs):
            os.makedirs(d)

        # Temp repo: scripts, unit examples, requirements, uninstall.sh for
        # the round trip test.
        os.makedirs(os.path.join(self.repo, "scripts"))
        os.makedirs(os.path.join(self.repo, "systemd"))
        for name in os.listdir(SCRIPTS):
            full = os.path.join(SCRIPTS, name)
            if os.path.isfile(full) and (
                name == "uninstall.sh" or name == "install.sh"
                or name == "campad-toggle.sh" or name.startswith("campad-")
            ):
                shutil.copy2(full, os.path.join(self.repo, "scripts", name))
        for name in os.listdir(SYSTEMD):
            shutil.copy2(os.path.join(SYSTEMD, name),
                         os.path.join(self.repo, "systemd", name))
        _write(os.path.join(self.repo, "requirements.txt"), "evdev\n")
        self.install_script = os.path.join(self.repo, "scripts", "install.sh")
        self.uninstall_script = os.path.join(self.repo, "scripts", "uninstall.sh")
        os.chmod(self.install_script, 0o755)
        os.chmod(self.uninstall_script, 0o755)

        self.user_conf = os.path.join(self.home, ".config", "hypr", "UserConfigs")
        self.hypr_scripts = os.path.join(self.home, ".config", "hypr", "scripts")
        self.systemd_user = os.path.join(self.home, ".config", "systemd", "user")
        self.waybar = os.path.join(self.home, ".config", "waybar")
        self.keybinds = os.path.join(self.user_conf, "UserKeybinds.conf")
        self.settings = os.path.join(self.user_conf, "UserSettings.conf")
        self.wmod = os.path.join(self.waybar, "UserModules")
        self.wlayout = os.path.join(self.waybar, "configs", "TOP-Default-Laptop")
        self.wcss = os.path.join(self.waybar, "style", "Dark-Golden-Eclipse.css")

        _write(self.keybinds, KEYBINDS_BASE)
        _write(self.settings, SETTINGS_BASE)
        _write(self.wmod, WMOD_BASE_FULL)
        _write(self.wlayout, WLAYOUT_BASE_FULL)
        _write(self.wcss, WCSS_BASE)
        _write(os.path.join(self.user_conf, "Other.conf"), "# other user file\n")
        _write(os.path.join(self.waybar, "configs", "Other"), '{"keep": true}\n')

        self.udev_file = os.path.join(
            self.etcroot, "etc", "udev", "rules.d", "60-campad-uinput.rules")
        self.mod_file = os.path.join(
            self.etcroot, "etc", "modules-load.d", "uinput.conf")
        self.dev_uinput = os.path.join(self.etcroot, "dev", "uinput")
        os.makedirs(os.path.dirname(self.udev_file), exist_ok=True)
        os.makedirs(os.path.dirname(self.mod_file), exist_ok=True)
        _write(self.dev_uinput, "", 0o660)

        for log in ("systemctl.log", "hyprctl.log", "sudo.log", "pgrep.log",
                    "journalctl.log", "python.log", "pip.log"):
            _write(os.path.join(self.logs, log), "")
        self._install_fakes()

        self.env = dict(os.environ)
        self.env.update({
            "HOME": self.home,
            "CAMPAD_ETC_ROOT": self.etcroot,
            "CAMPAD_SYSTEMCTL": os.path.join(self.bindir, "systemctl"),
            "CAMPAD_HYPRCTL": os.path.join(self.bindir, "hyprctl"),
            "CAMPAD_SUDO": os.path.join(self.bindir, "sudo"),
            "CAMPAD_PGREP": os.path.join(self.bindir, "pgrep"),
            "CAMPAD_PYTHON": os.path.join(self.bindir, "python3"),
            "REAL_PYTHON": sys.executable,
            "PATH": self.bindir + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
            "STATE_DIR": self.state,
            "SYSTEMCTL_LOG": os.path.join(self.logs, "systemctl.log"),
            "HYPRCTL_LOG": os.path.join(self.logs, "hyprctl.log"),
            "SUDO_LOG": os.path.join(self.logs, "sudo.log"),
            "PGREP_LOG": os.path.join(self.logs, "pgrep.log"),
            "JOURNALCTL_LOG": os.path.join(self.logs, "journalctl.log"),
            "PY_LOG": os.path.join(self.logs, "python.log"),
            "PIP_LOG": os.path.join(self.logs, "pip.log"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
            "LC_ALL": "C",
        })
        for key in ("RELOAD_RC", "CAMPAD_ALLOW_BIG_CHANGE"):
            self.env.pop(key, None)

    def _install_fakes(self):
        _write_exec(os.path.join(self.bindir, "systemctl"), """#!/bin/sh
printf '%s\\n' "$*" >> "$SYSTEMCTL_LOG"
case "$*" in
  "--user daemon-reload")
    if [ -n "${DAEMON_RELOAD_ERR:-}" ]; then
      printf '%s\\n' "$DAEMON_RELOAD_ERR" >&2
      exit 1
    fi
    exit 0 ;;
  "--user reload waybar.service")
    if [ -n "${WAYBAR_RELOAD_ERR:-}" ]; then
      printf '%s\\n' "$WAYBAR_RELOAD_ERR" >&2
      exit 1
    fi
    exit "${RELOAD_RC:-0}" ;;
  *)
    exit 0 ;;
esac
""")
        _write_exec(os.path.join(self.bindir, "hyprctl"), """#!/bin/sh
printf '%s\\n' "$*" >> "$HYPRCTL_LOG"
case "$1" in
  binds)
    if grep -q campad "$HOME/.config/hypr/UserConfigs/UserKeybinds.conf" 2>/dev/null; then
      printf '\\tdescription: Campad mode menu\\n'
    fi
    printf '\\tdescription: other bind\\n'
    exit 0 ;;
  configerrors)
    if [ -f "$STATE_DIR/configerrors" ]; then cat "$STATE_DIR/configerrors"; fi
    exit 0 ;;
  *)
    exit 0 ;;
esac
""")
        _write_exec(os.path.join(self.bindir, "sudo"), """#!/bin/sh
printf '%s\\n' "$*" >> "$SUDO_LOG"
printf 'SUDO-RAN: %s\\n' "$*"
case "$1" in
  tee)
    shift
    cat > "$1" ;;
  rm)
    shift
    [ "${1:-}" = "-f" ] && shift
    for f in "$@"; do rm -f "$f"; done ;;
  cp|mkdir)
    exec "$@" ;;
esac
exit 0
""")
        _write_exec(os.path.join(self.bindir, "pgrep"), """#!/bin/sh
printf '%s\\n' "$*" >> "$PGREP_LOG"
if [ -f "$STATE_DIR/pgrep-running" ]; then
  cat "$STATE_DIR/pgrep-running"
  exit 0
fi
exit 1
""")
        _write_exec(os.path.join(self.bindir, "journalctl"), """#!/bin/sh
printf '%s\\n' "$*" >> "$JOURNALCTL_LOG"
if [ -n "${JOURNALCTL_RC:-}" ]; then
  printf 'journalctl: error\\n' >&2
  exit "$JOURNALCTL_RC"
fi
printf -- '-- waybar log line --\\n'
exit 0
""")
        _write_exec(os.path.join(self.bindir, "id"), """#!/bin/sh
case "${1:-}" in
  -un) printf 'tester\\n' ;;
  -nG)
    if [ -f "$STATE_DIR/groups" ]; then cat "$STATE_DIR/groups"
    else printf 'tester input\\n'; fi ;;
  *) printf 'uid=1000(tester) gid=1000(tester) groups=1000(tester),994(input)\\n' ;;
esac
""")
        _write_exec(os.path.join(self.bindir, "python3"), """#!/bin/sh
if [ "${1:-}" = "-" ]; then
  exec "$REAL_PYTHON" "$@"
fi
printf '%s\\n' "$*" >> "$PY_LOG"
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then
  d=$3
  mkdir -p "$d/bin"
  cat > "$d/bin/pip" <<'EOF'
#!/bin/sh
printf '%s\\n' "$*" >> "$PIP_LOG"
exit 0
EOF
  chmod +x "$d/bin/pip"
  printf '#!/bin/sh\\nexit 0\\n' > "$d/bin/python"
  chmod +x "$d/bin/python"
fi
exit 0
""")

    def _run(self, *args, input_text="", extra_env=None, expect_rc=None,
             script=None):
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        out = subprocess.run(
            ["/bin/sh", script or self.install_script] + list(args),
            env=env, input=input_text, capture_output=True, text=True,
            timeout=60, cwd=self.repo,
        )
        if expect_rc is not None:
            self.assertEqual(out.returncode, expect_rc,
                             "rc=%s\nSTDOUT:\n%s\nSTDERR:\n%s" % (
                                 out.returncode, out.stdout, out.stderr))
        return out

    def _log(self, name):
        return [line for line in _read(os.path.join(self.logs, name)).splitlines()
                if line]

    def _backup_dirs(self):
        return sorted(
            name for name in os.listdir(self.home)
            if name.startswith("campad-install-backup-")
        )

    def _expected_unit(self, unit):
        example = _read(os.path.join(self.repo, "systemd", unit + ".service.example"))
        lines = [l for l in example.splitlines(True)
                 if not l.startswith("# Replace ")]
        return "".join(lines).replace("/path/to/Campad", self.repo)

    # ---------- dry run ----------

    def test_dry_run_changes_nothing_and_never_calls_sudo(self):
        before_home = _snapshot(self.home)
        before_etc = _snapshot(self.etcroot)
        before_repo = _snapshot(self.repo)
        out = self._run("--dry-run", "--system", "--venv", expect_rc=0)
        self.assertEqual(before_home, _snapshot(self.home))
        self.assertEqual(before_etc, _snapshot(self.etcroot))
        self.assertEqual(before_repo, _snapshot(self.repo))
        self.assertEqual(self._backup_dirs(), [])
        self.assertEqual(self._log("sudo.log"), [])
        self.assertIn("would install: " + os.path.join(self.systemd_user, "campad-pointer.service"), out.stdout)
        self.assertIn("would edit: add the campad lines to " + self.keybinds, out.stdout)
        self.assertIn("would write: " + self.udev_file, out.stdout)
        self.assertIn("would run: \"", out.stdout)
        self.assertIn("Nothing was changed", out.stdout)
        self.assertNotIn("DATE", out.stdout)
        lines = [l for l in out.stdout.splitlines()
                 if l.startswith("Backup folder that apply would create: ")]
        self.assertEqual(len(lines), 1, out.stdout)
        path = lines[0].split(": ", 1)[1].rsplit(" (mode 700)", 1)[0]
        self.assertTrue(path.startswith(self.home + "/"), path)
        self.assertRegex(path, r"campad-install-backup-\d{8}-\d{6}(-\d+)?$")
        self.assertFalse(os.path.exists(path))
        for call in self._log("systemctl.log"):
            self.assertNotIn("daemon-reload", call)
            self.assertNotIn("reload", call)
        for call in self._log("hyprctl.log"):
            self.assertNotIn("reload", call)

    # ---------- apply ----------

    def test_apply_installs_units_scripts_and_config_lines(self):
        keybinds_sha = _sha(self.keybinds)
        out = self._run("--apply", input_text="install\n", expect_rc=0)
        for unit in UNITS:
            path = os.path.join(self.systemd_user, unit + ".service")
            self.assertTrue(os.path.isfile(path), path)
            self.assertEqual(_read(path), self._expected_unit(unit))
        for name in CAMPAD_SCRIPTS:
            path = os.path.join(self.hypr_scripts, name)
            self.assertEqual(_read(path), _read(os.path.join(self.repo, "scripts", name)))
            self.assertTrue(os.access(path, os.X_OK), name)
        self.assertEqual(_read(self.keybinds), KEYBINDS_DONE)
        self.assertEqual(_read(self.settings), SETTINGS_DONE)
        self.assertEqual(_read(self.wmod), WMOD_DONE)
        self.assertEqual(_read(self.wlayout), WLAYOUT_DONE)
        self.assertEqual(_read(self.wcss), WCSS_DONE)
        self.assertEqual(_read(os.path.join(self.user_conf, "Other.conf")),
                         "# other user file\n")
        self.assertEqual(_read(os.path.join(self.waybar, "configs", "Other")),
                         '{"keep": true}\n')
        # Backup holds only the five existing config files.
        dirs = self._backup_dirs()
        self.assertEqual(len(dirs), 1, dirs)
        backup = os.path.join(self.home, dirs[0])
        self.assertEqual(stat.S_IMODE(os.stat(backup).st_mode), 0o700)
        manifest = _read(os.path.join(backup, "MANIFEST"))
        self.assertIn("# original: " + self.keybinds, manifest)
        self.assertIn(keybinds_sha + "  files/" + self.keybinds.lstrip("/"), manifest)
        self.assertNotIn(self.systemd_user, manifest)
        check = subprocess.run(["sha256sum", "-c", "MANIFEST"], cwd=backup,
                               capture_output=True, text=True, timeout=30)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertEqual(_read(os.path.join(backup, "files",
                                            self.keybinds.lstrip("/"))),
                         KEYBINDS_BASE)
        self.assertIn("Backup folder", out.stdout)
        self.assertIn(backup, out.stdout)
        # Reloads ran and were logged, but no sudo and no unit start.
        self.assertIn("--user daemon-reload", self._log("systemctl.log"))
        self.assertIn("--user reload waybar.service", self._log("systemctl.log"))
        self.assertIn("reload", self._log("hyprctl.log"))
        self.assertFalse([c for c in self._log("systemctl.log")
                          if "start" in c or "enable" in c], self._log("systemctl.log"))
        self.assertEqual(self._log("sudo.log"), [])
        self.assertIn("ok: all four campad unit files are present", out.stdout)
        self.assertIn("ok: all five campad scripts are present", out.stdout)
        self.assertIn("ok: campad lines are present exactly once", out.stdout)
        self.assertIn("ok: Waybar UserModules is valid JSONC", out.stdout)
        self.assertIn("ok: Waybar layout is valid JSONC", out.stdout)

    def test_declined_apply_confirmation_changes_nothing(self):
        before = _snapshot(self.home)
        before_etc = _snapshot(self.etcroot)
        out = self._run("--apply", input_text="no\n", expect_rc=1)
        self.assertIn("Aborted", out.stdout)
        self.assertEqual(before, _snapshot(self.home))
        self.assertEqual(before_etc, _snapshot(self.etcroot))
        self.assertEqual(self._backup_dirs(), [])
        self.assertEqual(self._log("sudo.log"), [])

    def test_running_twice_changes_nothing_the_second_time(self):
        self._run("--apply", "--yes", expect_rc=0)
        after_first = _snapshot(self.home)
        dirs_first = self._backup_dirs()
        calls_after_first = len(self._log("systemctl.log"))
        hypr_after_first = len(self._log("hyprctl.log"))
        out = self._run("--apply", "--yes", expect_rc=0)
        self.assertEqual(after_first, _snapshot(self.home))
        self.assertEqual(self._backup_dirs(), dirs_first)
        new_calls = self._log("systemctl.log")[calls_after_first:]
        self.assertFalse([c for c in new_calls if "reload" in c or "daemon" in c],
                         new_calls)
        new_hypr = self._log("hyprctl.log")[hypr_after_first:]
        self.assertFalse([c for c in new_hypr if "reload" in c], new_hypr)
        self.assertIn("already installed", out.stdout)
        self.assertIn("nothing", out.stdout.lower())
        self.assertIn("Backup folder: none", out.stdout)

    def test_conflicting_script_and_unit_refused_without_force(self):
        _write(os.path.join(self.hypr_scripts, "campad-toggle.sh"),
               "#!/bin/sh\n# old local copy\n", 0o755)
        _write(os.path.join(self.systemd_user, "campad.service"),
               "[Unit]\nDescription=local unit\n")
        before = _snapshot(self.home)
        out = self._run("--apply", "--yes", expect_rc=2)
        self.assertIn("REFUSE", out.stdout)
        self.assertIn("use --force", out.stdout)
        self.assertEqual(before, _snapshot(self.home))
        self.assertEqual(self._backup_dirs(), [])
        self.assertEqual(self._log("sudo.log"), [])

    def test_force_replaces_conflicts_and_backs_them_up(self):
        toggle = os.path.join(self.hypr_scripts, "campad-toggle.sh")
        unit_path = os.path.join(self.systemd_user, "campad.service")
        _write(toggle, "#!/bin/sh\n# old local copy\n", 0o755)
        _write(unit_path, "[Unit]\nDescription=local unit\n")
        out = self._run("--apply", "--yes", "--force", expect_rc=0)
        self.assertEqual(_read(toggle), _read(os.path.join(self.repo, "scripts",
                                                           "campad-toggle.sh")))
        self.assertEqual(_read(unit_path), self._expected_unit("campad"))
        dirs = self._backup_dirs()
        self.assertEqual(len(dirs), 1)
        backup = os.path.join(self.home, dirs[0])
        self.assertEqual(_read(os.path.join(backup, "files", toggle.lstrip("/"))),
                         "#!/bin/sh\n# old local copy\n")
        self.assertEqual(_read(os.path.join(backup, "files", unit_path.lstrip("/"))),
                         "[Unit]\nDescription=local unit\n")
        self.assertIn("replaced: " + toggle, out.stdout)
        self.assertIn("replaced: " + unit_path, out.stdout)

    def test_config_with_campad_lines_but_wrong_block_refuses_code_2(self):
        _write(self.keybinds,
               KEYBINDS_BASE + KEYBINDS_BLOCK.replace("Campad mode menu", "Campad menu EDITED"))
        before = _snapshot(self.home)
        out = self._run("--apply", "--yes", expect_rc=2)
        self.assertIn("REFUSE", out.stdout)
        self.assertIn(self.keybinds, out.stdout)
        self.assertEqual(before, _snapshot(self.home))
        self.assertEqual(self._backup_dirs(), [])

    def test_existing_installed_blocks_are_not_duplicated(self):
        _write(self.keybinds, KEYBINDS_DONE)
        _write(self.settings, SETTINGS_DONE)
        _write(self.wmod, WMOD_DONE)
        _write(self.wlayout, WLAYOUT_DONE)
        _write(self.wcss, WCSS_DONE)
        before = _snapshot(self.home)
        out = self._run("--apply", "--yes", expect_rc=0)
        self.assertEqual(_read(self.keybinds), KEYBINDS_DONE)
        self.assertEqual(_read(self.settings), SETTINGS_DONE)
        self.assertEqual(_read(self.wmod), WMOD_DONE)
        self.assertEqual(_read(self.wlayout), WLAYOUT_DONE)
        self.assertEqual(_read(self.wcss), WCSS_DONE)
        self.assertIn("already installed", out.stdout)
        # Only the units and scripts are new; no config file is rewritten.
        new_files = set(_snapshot(self.home)) - set(before)
        self.assertFalse([f for f in new_files if "UserKeybinds" in f], new_files)
        self.assertIn("Backup folder: none", out.stdout)
        self.assertEqual(self._backup_dirs(), [])

    def test_waybar_json_stays_valid_after_install(self):
        self._run("--apply", "--yes", expect_rc=0)
        data = _jsonc_load(self.wmod)
        self.assertIn("custom/other", data)
        self.assertIn("custom/campad", data)
        layout = _jsonc_load(self.wlayout)
        self.assertIn("custom/campad", layout["modules-right"])
        self.assertIn("network#speed", layout["modules-right"])

    def test_running_campad_process_refuses_with_code_2(self):
        _write(os.path.join(self.state, "pgrep-running"),
               "4242 .venv/bin/python campad.py\n")
        before = _snapshot(self.home)
        out = self._run("--apply", "--yes", expect_rc=2)
        self.assertIn("REFUSE", out.stdout)
        self.assertIn("4242", out.stdout)
        self.assertEqual(before, _snapshot(self.home))
        self.assertEqual(self._backup_dirs(), [])
        dry = self._run("--dry-run", expect_rc=2)
        self.assertIn("REFUSE", dry.stdout)

    # ---------- system tier ----------

    def test_system_tier_not_called_without_flag(self):
        out = self._run("--apply", "--yes", expect_rc=0)
        self.assertEqual(self._log("sudo.log"), [])
        self.assertFalse(os.path.exists(self.udev_file))
        self.assertFalse(os.path.exists(self.mod_file))
        self.assertIn("system tier not requested", out.stdout)

    def test_system_tier_shows_each_sudo_command_first_and_asks_once(self):
        out = self._run("--apply", "--yes", "--system",
                        input_text="yes\n", expect_rc=0)
        expected = [
            "tee " + self.udev_file,
            "tee " + self.mod_file,
            "udevadm control --reload-rules",
            "udevadm trigger --name-match=uinput",
        ]
        self.assertEqual(self._log("sudo.log"), expected)
        for line in expected:
            shown = "run: sudo " + line
            marker = "SUDO-RAN: " + line
            self.assertIn(shown, out.stdout)
            self.assertIn(marker, out.stdout)
            self.assertLess(out.stdout.index(shown), out.stdout.index(marker),
                            "not shown before running: " + line)
        self.assertEqual(_read(self.udev_file), UDEV_RULE)
        self.assertEqual(_read(self.mod_file), "uinput\n")
        self.assertIn("ok: udev rule and modules-load file match", out.stdout)
        self.assertIn("ls -l " + self.dev_uinput, out.stdout)
        # Manual steps are printed only, never run with sudo.
        for call in self._log("sudo.log"):
            self.assertNotIn("usermod", call)
            self.assertNotIn("gpasswd", call)
            self.assertNotIn("modprobe", call)
            self.assertNotIn("apt", call)

    def test_system_tier_needs_confirmation(self):
        out = self._run("--apply", "--yes", "--system",
                        input_text="no\n", expect_rc=0)
        self.assertEqual(self._log("sudo.log"), [])
        self.assertFalse(os.path.exists(self.udev_file))
        self.assertFalse(os.path.exists(self.mod_file))
        self.assertIn("System tier skipped", out.stdout)

    def test_system_content_mismatch_refused_unless_force(self):
        _write(self.udev_file, "# a different rule\n", 0o644)
        before = _snapshot(self.etcroot)
        out = self._run("--apply", "--yes", "--system",
                        input_text="yes\n", expect_rc=2)
        self.assertIn("REFUSE", out.stdout)
        self.assertEqual(before, _snapshot(self.etcroot))
        self.assertEqual(self._log("sudo.log"), [])
        out = self._run("--apply", "--yes", "--system", "--force",
                        input_text="yes\n", expect_rc=0)
        self.assertEqual(_read(self.udev_file), UDEV_RULE)
        dirs = self._backup_dirs()
        self.assertEqual(len(dirs), 1)
        backup = os.path.join(self.home, dirs[0])
        self.assertEqual(_read(os.path.join(backup, "files",
                                            self.udev_file.lstrip("/"))),
                         "# a different rule\n")
        self.assertIn("will replace after backup: " + self.udev_file, out.stdout)

    def test_existing_matching_system_files_are_not_rewritten(self):
        _write(self.udev_file, UDEV_RULE, 0o644)
        _write(self.mod_file, "uinput\n", 0o644)
        out = self._run("--apply", "--yes", "--system", input_text="",
                        expect_rc=0)
        self.assertIn("already installed", out.stdout)
        self.assertEqual(self._log("sudo.log"), [])

    # ---------- venv and manual steps ----------

    def test_venv_not_created_without_flag(self):
        out = self._run("--apply", "--yes", expect_rc=0)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".venv")))
        self.assertEqual(self._log("python.log"), [])
        self.assertIn("python3 -m venv", out.stdout)
        self.assertIn("venv not requested", out.stdout)

    def test_venv_flag_creates_venv_and_runs_pip(self):
        out = self._run("--apply", "--yes", "--venv", expect_rc=0)
        self.assertIn("-m venv " + os.path.join(self.repo, ".venv"),
                      self._log("python.log"))
        pip = os.path.join(self.repo, ".venv", "bin", "pip")
        self.assertEqual(self._log("pip.log"),
                         ["install -r " + os.path.join(self.repo, "requirements.txt")])
        self.assertTrue(os.path.isfile(pip))
        self.assertIn("created: " + os.path.join(self.repo, ".venv"), out.stdout)
        self.assertEqual(self._log("sudo.log"), [])

    def test_manual_steps_use_real_user_and_group(self):
        _write(os.path.join(self.state, "groups"), "tester wheel\n")
        os.remove(self.dev_uinput)
        out = self._run("--dry-run", expect_rc=0)
        self.assertIn("sudo usermod -aG input tester", out.stdout)
        self.assertIn("sudo modprobe uinput", out.stdout)
        self.assertIn("log out and back in", out.stdout)

    def test_manual_steps_when_group_and_module_present(self):
        out = self._run("--dry-run", expect_rc=0)
        self.assertIn("you are already in the input group", out.stdout)
        self.assertNotIn("sudo modprobe uinput", out.stdout)
        self.assertNotIn("sudo usermod", out.stdout)

    # ---------- round trip with uninstall.sh ----------

    def test_install_then_uninstall_restores_original_tree(self):
        before_home = _snapshot(self.home)
        before_etc = _snapshot(self.etcroot)
        self._run("--apply", "--yes", "--system", input_text="yes\n",
                  expect_rc=0)
        self.assertEqual(_read(self.keybinds), KEYBINDS_DONE)
        out = self._run("--apply", "--yes", "--system", input_text="yes\n",
                        expect_rc=0, script=self.uninstall_script)
        self.assertIn("Backup folder", out.stdout)
        before_home_files = {k: v for k, v in before_home.items() if v[0] != "dir"}
        after_home_files = {k: v for k, v in _snapshot(self.home).items()
                            if v[0] != "dir"}
        self.assertEqual(before_home_files, after_home_files)
        before_etc_files = {k: v for k, v in before_etc.items() if v[0] != "dir"}
        after_etc_files = {k: v for k, v in _snapshot(self.etcroot).items()
                           if v[0] != "dir"}
        self.assertEqual(before_etc_files, after_etc_files)

    def test_help_and_unknown_option(self):
        help_out = self._run("--help", expect_rc=0)
        self.assertIn("--dry-run", help_out.stdout)
        self.assertIn("--system", help_out.stdout)
        self.assertIn("--venv", help_out.stdout)
        self.assertIn("--force", help_out.stdout)
        self.assertIn("Never calls sudo", help_out.stdout)
        bad = self._run("--nope", expect_rc=1)
        self.assertIn("unknown option", bad.stderr)

    # ---------- failure semantics (step 1) ----------

    def test_daemon_reload_permission_denied_is_fatal_exit_1(self):
        out = self._run("--apply", "--yes",
                        extra_env={"DAEMON_RELOAD_ERR":
                                   "Failed to reload daemon: Permission denied"},
                        expect_rc=1)
        self.assertIn("Permission denied", out.stdout)
        self.assertIn("Run stopped early (exit 1)", out.stdout)
        self.assertIn("--restore", out.stdout)

    def test_waybar_not_running_is_a_warning_and_exit_0(self):
        out = self._run("--apply", "--yes",
                        extra_env={"WAYBAR_RELOAD_ERR":
                                   "Unit waybar.service not loaded."},
                        expect_rc=0)
        self.assertIn("warning: systemctl --user reload waybar.service", out.stdout)
        summary = out.stdout.split("== Summary ==", 1)[1]
        self.assertIn("Waybar reload ignored", summary)
        self.assertIn("not loaded", summary)
        self.assertNotIn("FAIL:", out.stdout)

    def test_waybar_reload_permission_denied_is_fatal_exit_1(self):
        out = self._run("--apply", "--yes",
                        extra_env={"WAYBAR_RELOAD_ERR":
                                   "Failed to reload waybar.service: Permission denied"},
                        expect_rc=1)
        self.assertIn("FAIL: systemctl --user reload waybar.service failed", out.stdout)
        self.assertIn("Permission denied", out.stdout)

    def test_journalctl_failure_is_a_warning_and_exit_0(self):
        out = self._run("--apply", "--yes",
                        extra_env={"JOURNALCTL_RC": "1"}, expect_rc=0)
        self.assertIn("warning: journalctl", out.stdout)
        summary = out.stdout.split("== Summary ==", 1)[1]
        self.assertIn("journalctl failed (ignored)", summary)

    # ---------- early-exit safety (step 2) ----------

    def test_fault_injection_prints_recipe_and_second_run_finishes(self):
        for point in ("units", "scripts", "keybinds", "settings", "wmod",
                      "wlayout", "wcss", "waybar-reload"):
            with self.subTest(point=point):
                self._reset_fixture()
                self._run("--apply", "--yes", expect_rc=0)
                clean_home = _snapshot(self.home)
                clean_etc = _snapshot(self.etcroot)

                self._reset_fixture()
                out = self._run("--apply", "--yes",
                                extra_env={"CAMPAD_TEST_ABORT_AFTER": point},
                                expect_rc=1)
                self.assertIn("TEST: aborting after " + point, out.stdout)
                self.assertIn("Run stopped early (exit 1)", out.stdout)
                bp = [l for l in out.stdout.splitlines()
                      if l.startswith("Backup folder: ")]
                self.assertEqual(len(bp), 1, out.stdout)
                backup = bp[0].split(": ", 1)[1]
                self.assertTrue(os.path.isdir(backup), backup)
                script_dir = os.path.dirname(self.install_script)
                self.assertIn('sh "%s/uninstall.sh" --restore "%s"' %
                              (script_dir, backup), out.stdout)
                self.assertIn("Re-run the same command to finish:", out.stdout)
                self.assertIn('sh "%s" --apply --yes' % self.install_script,
                              out.stdout)

                out2 = self._run("--apply", "--yes", expect_rc=0)
                self.assertNotIn("Run stopped early", out2.stdout)
                self.assertEqual(clean_home, _snapshot(self.home))
                self.assertEqual(clean_etc, _snapshot(self.etcroot))

    # ---------- restore order (step 3) ----------

    def _craft_backup(self, name, path, content):
        d = os.path.join(self.home, name)
        rel = path.lstrip("/")
        _write(os.path.join(d, "files", rel), content, 0o644)
        sha = hashlib.sha256(content.encode()).hexdigest()
        _write(os.path.join(d, "MANIFEST"),
               "# original: %s\n%s  files/%s\n" % (path, sha, rel))
        return d

    def test_restore_warns_when_install_and_uninstall_backups_differ(self):
        old = self._craft_backup("campad-uninstall-backup-20261229-100000",
                                 self.keybinds, "old copy\n")
        new = self._craft_backup("campad-install-backup-20261229-110000",
                                 self.keybinds, "new copy\n")
        out = self._run("--restore", new, expect_rc=0, script=self.uninstall_script)
        self.assertIn("WARN: backup folders hold " + self.keybinds, out.stdout)
        self.assertIn(
            "restore order (newest first, oldest last; the oldest copy is the original)",
            out.stdout)
        i_new = out.stdout.index(new + "  sha")
        i_old = out.stdout.index(old + "  sha")
        self.assertLess(i_new, i_old)
        self.assertEqual(_read(self.keybinds), "new copy\n")


if __name__ == "__main__":
    unittest.main()
