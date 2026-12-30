"""Offline tests for scripts/uninstall.sh.

Fake commands (systemctl, hyprctl, sudo, pgrep, dpkg, journalctl, id) and a
temporary HOME and etc root are used. The real user files are never touched.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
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
    '\n'
)
WLAYOUT_BLOCK = '\t"custom/campad",\n'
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
    "}\n"
)
UDEV_RULE = 'KERNEL=="uinput", SUBSYSTEM=="misc", GROUP="input", MODE="0660"\n'

KEYBINDS_BEFORE = (
    "# User keybinds\n"
    "bind = SUPER, Q, killactive,\n"
    "bind = SUPER, E, exec, $scriptsDir/LaunchFileManager.sh\n"
    "bind = SUPER, R, exec, $scriptsDir/LaunchTerminal.sh\n"
    "\n"
)
KEYBINDS_AFTER = KEYBINDS_BEFORE + "\n" + (
    "bind = SUPER, T, togglefloating,\n"
)
KEYBINDS_BEFORE = KEYBINDS_BEFORE + KEYBINDS_BLOCK
KEYBINDS_BEFORE = KEYBINDS_BEFORE + "\nbind = SUPER, T, togglefloating,\n"

SETTINGS_BEFORE = (
    "# Hyprland settings\n"
    "input {\n"
    "  kb_layout = us\n"
    "}\n"
    "\n"
)
SETTINGS_AFTER = SETTINGS_BEFORE
SETTINGS_BEFORE = SETTINGS_BEFORE + SETTINGS_BLOCK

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
WMOD_AFTER = WMOD_BASE + "}\n"
WMOD_BEFORE = WMOD_BASE + WMOD_BLOCK + "}"
WMOD_AFTER = WMOD_AFTER[:-1]  # no trailing newline, like the real file

WLAYOUT_BASE = (
    "{\n"
    '"modules-left": [\n'
    '\t"hyprland/workspaces",\n'
    "],\n"
    "\n"
    '"modules-right": [\n'
    '\t"tray",\n'
)
WLAYOUT_AFTER = WLAYOUT_BASE + '\t"network#speed",\n\t"group/audio",\n],\n}\n'
WLAYOUT_BEFORE = WLAYOUT_BASE + WLAYOUT_BLOCK + '\t"network#speed",\n\t"group/audio",\n],\n}\n'

WCSS_BASE = "#other {\n  color: red;\n}\n"
WCSS_BEFORE = WCSS_BASE + WCSS_BLOCK
WCSS_AFTER = WCSS_BASE

GESTURES = [
    "   gesture = 3, horizontal, workspace",
    '   gesture = 3, up, dispatcher, exec, hyprctl keyword cursor:zoom_factor "1.5"',
    '   gesture = 3, down, dispatcher, exec, hyprctl keyword cursor:zoom_factor "0.6"',
    "   gesture = 4, up, dispatcher, exec, $scriptsDir/OverviewToggle.sh",
    "   gesture = 4, down, float",
]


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
    """Strip // and /* */ comments and trailing commas, then parse JSON."""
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
    """Map relative path to type, mode, size, mtime_ns and sha256/target."""
    result = {}
    if not os.path.exists(root):
        return result
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith("campad-uninstall-backup-")
        )
        for name in sorted(dirnames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root)
            st = os.lstat(full)
            result[rel] = ("dir", stat.S_IMODE(st.st_mode), st.st_mtime_ns)
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root)
            st = os.lstat(full)
            if stat.S_ISLNK(st.st_mode):
                result[rel] = ("link", os.readlink(full), st.st_mtime_ns)
            else:
                result[rel] = (
                    "file",
                    stat.S_IMODE(st.st_mode),
                    st.st_size,
                    st.st_mtime_ns,
                    _sha(full),
                )
    return result


class TestUninstall(unittest.TestCase):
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

        # Temp repo: scripts and unit examples, so comparisons work.
        os.makedirs(os.path.join(self.repo, "scripts"))
        os.makedirs(os.path.join(self.repo, "systemd"))
        for name in os.listdir(SCRIPTS):
            if name == "campad-toggle.sh" or name.startswith("campad-") or name == "uninstall.sh":
                if os.path.isfile(os.path.join(SCRIPTS, name)):
                    shutil.copy2(os.path.join(SCRIPTS, name),
                                 os.path.join(self.repo, "scripts", name))
        for name in os.listdir(SYSTEMD):
            shutil.copy2(os.path.join(SYSTEMD, name),
                         os.path.join(self.repo, "systemd", name))
        self.uninstall = os.path.join(self.repo, "scripts", "uninstall.sh")
        os.chmod(self.uninstall, 0o755)
        _write(os.path.join(self.repo, ".venv", "pyvenv.cfg"), "home = x\n")

        # Sanitised samples of the real file shapes.
        self.user_conf = os.path.join(self.home, ".config", "hypr", "UserConfigs")
        self.hypr_configs = os.path.join(self.home, ".config", "hypr", "configs")
        self.hypr_scripts = os.path.join(self.home, ".config", "hypr", "scripts")
        self.systemd_user = os.path.join(self.home, ".config", "systemd", "user")
        self.waybar = os.path.join(self.home, ".config", "waybar")
        self.data = os.path.join(self.home, ".local", "share", "campad")
        self.cache = os.path.join(self.home, ".cache", "campad")
        self.archive = os.path.join(self.data, "archive_2026-12-27")

        self.keybinds = os.path.join(self.user_conf, "UserKeybinds.conf")
        self.settings = os.path.join(self.user_conf, "UserSettings.conf")
        self.wmod = os.path.join(self.waybar, "UserModules")
        self.wlayout = os.path.join(self.waybar, "configs", "TOP-Default-Laptop")
        self.wcss = os.path.join(self.waybar, "style", "Dark-Golden-Eclipse.css")

        _write(self.keybinds, KEYBINDS_BEFORE)
        _write(self.settings, SETTINGS_BEFORE)
        _write(self.wmod, WMOD_BEFORE)
        _write(self.wlayout, WLAYOUT_BEFORE)
        _write(self.wcss, WCSS_BEFORE)
        _write(os.path.join(self.user_conf, "Other.conf"), "# other user file\n")
        _write(os.path.join(self.waybar, "configs", "Other"), '{"keep": true}\n')

        # Campad backups used for the diff and backup tests.
        _write(os.path.join(self.user_conf, "UserKeybinds.conf.bak-20261226"),
               "# Old keybinds\n#  campad    #\n")
        _write(os.path.join(self.user_conf, "UserSettings.conf.bak-20261224"),
               "# Hyprland settings\n")
        _write(os.path.join(self.archive, "UserModules.bak"),
               WMOD_BEFORE.replace(WMOD_BLOCK, ""))
        _write(os.path.join(self.archive, "TOP-Default-Laptop.bak"),
               WLAYOUT_BEFORE.replace(WLAYOUT_BLOCK, ""))
        _write(os.path.join(self.archive, "Dark-Golden-Eclipse.css.bak"),
               WCSS_BEFORE.replace(WCSS_BLOCK, ""))
        _write(os.path.join(self.archive, "revert_waybar.sh"),
               "#!/bin/sh\necho revert\n", 0o755)

        # SystemSettings.conf: lines 108-112 are the active gesture lines.
        sys_lines = ["# filler line %d" % n for n in range(1, 108)]
        sys_lines.extend(GESTURES)
        sys_lines.append("}")
        self.syssettings = os.path.join(self.hypr_configs, "SystemSettings.conf")
        self.syssettings_text = "\n".join(sys_lines) + "\n"
        _write(self.syssettings, self.syssettings_text)
        _write(os.path.join(self.hypr_configs,
                            "SystemSettings.conf.bak-campad-trial"),
               "old trial copy\n")
        _write(os.path.join(self.hypr_configs,
                            "SystemSettings.conf.bak-campad-1797591257"),
               "old copy\n")

        # Installed scripts match the repo copies.
        os.makedirs(self.hypr_scripts, exist_ok=True)
        for name in CAMPAD_SCRIPTS:
            shutil.copy2(os.path.join(self.repo, "scripts", name),
                         os.path.join(self.hypr_scripts, name))
        _write(os.path.join(self.hypr_scripts, "Other.sh"), "#!/bin/sh\n", 0o755)

        # Installed units match the examples with paths filled in.
        for unit in UNITS:
            example = os.path.join(self.repo, "systemd", unit + ".service.example")
            text = _read(example).replace("/path/to/Campad", self.repo)
            _write(os.path.join(self.systemd_user, unit + ".service"), text)
        _write(os.path.join(self.systemd_user, "other.service"), "[Unit]\n")

        # User data, cache, archive files.
        _write(os.path.join(self.data, "recordings", "live_1.npz"), "npz")
        _write(os.path.join(self.data, "recordings", "marks_1.txt"), "1.0\n")
        _write(os.path.join(self.data, "archive_2026-12-18", "campad-clean.bundle"), "x")
        _write(os.path.join(self.cache, "hand_landmarker.task"), "model")

        # System files.
        self.udev_file = os.path.join(
            self.etcroot, "etc", "udev", "rules.d", "60-campad-uinput.rules")
        self.mod_file = os.path.join(
            self.etcroot, "etc", "modules-load.d", "uinput.conf")
        self.dev_uinput = os.path.join(self.etcroot, "dev", "uinput")
        _write(self.udev_file, UDEV_RULE, 0o644)
        _write(self.mod_file, "uinput\n", 0o644)
        _write(self.dev_uinput, "", 0o660)

        # Development extras.
        self.gitconfig = os.path.join(self.home, ".gitconfig")
        _write(self.gitconfig,
               "[init]\n\ttemplateDir = %s\n" % os.path.join(
                   self.home, ".config", "git", "template"))
        self.git_template = os.path.join(self.home, ".config", "git", "template")
        self.git_hooks = os.path.join(self.home, ".config", "git", "hooks")
        self.agents = os.path.join(self.home, ".AGENTS.md")
        _write(os.path.join(self.git_template, "hooks", "commit-msg"), "#!/bin/sh\n", 0o755)
        _write(os.path.join(self.git_template, "hooks", "pre-push"), "#!/bin/sh\n", 0o755)
        _write(os.path.join(self.git_hooks, "pre-push"), "#!/bin/sh\n", 0o755)
        _write(self.agents, "notes\n")

        # Fake command state and logs.
        _write(os.path.join(self.state, "active"), "")
        _write(os.path.join(self.state, "enabled"), "")
        _write(os.path.join(self.state, "pkgs-installed"),
               "libinput-tools\nv4l-utils\n")
        for log in ("systemctl.log", "hyprctl.log", "sudo.log", "pgrep.log",
                    "dpkg.log", "journalctl.log", "notify.log"):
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
            "CAMPAD_DPKG": os.path.join(self.bindir, "dpkg"),
            "PATH": self.bindir + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
            "STATE_DIR": self.state,
            "SYSTEMCTL_LOG": os.path.join(self.logs, "systemctl.log"),
            "HYPRCTL_LOG": os.path.join(self.logs, "hyprctl.log"),
            "SUDO_LOG": os.path.join(self.logs, "sudo.log"),
            "PGREP_LOG": os.path.join(self.logs, "pgrep.log"),
            "DPKG_LOG": os.path.join(self.logs, "dpkg.log"),
            "JOURNALCTL_LOG": os.path.join(self.logs, "journalctl.log"),
            "NOTIFY_LOG": os.path.join(self.logs, "notify.log"),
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
  "--user is-active --quiet "*)
    unit=$4
    if grep -qx "$unit" "$STATE_DIR/active" 2>/dev/null; then exit 0; fi
    exit 3 ;;
  "--user is-enabled "*)
    unit=$3
    if grep -qx "$unit" "$STATE_DIR/enabled" 2>/dev/null; then
      printf 'enabled\\n'; exit 0
    fi
    printf 'disabled\\n'; exit 1 ;;
  "--user disable --now "*)
    if [ -n "${DISABLE_ERR:-}" ]; then
      printf '%s\\n' "$DISABLE_ERR" >&2
      exit 1
    fi
    unit=$4
    grep -vx "$unit" "$STATE_DIR/active" > "$STATE_DIR/active.tmp" 2>/dev/null || true
    mv "$STATE_DIR/active.tmp" "$STATE_DIR/active"
    grep -vx "$unit" "$STATE_DIR/enabled" > "$STATE_DIR/enabled.tmp" 2>/dev/null || true
    mv "$STATE_DIR/enabled.tmp" "$STATE_DIR/enabled"
    rm -f "$STATE_DIR/device-present"
    exit 0 ;;
  "--user daemon-reload")
    if [ -n "${DAEMON_RELOAD_ERR:-}" ]; then
      printf '%s\\n' "$DAEMON_RELOAD_ERR" >&2
      exit 1
    fi
    exit 0 ;;
  "--user reset-failed "*)
    if [ -n "${RESET_FAILED_ERR:-}" ]; then
      printf '%s\\n' "$RESET_FAILED_ERR" >&2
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
  devices)
    if [ -f "$STATE_DIR/device-present" ]; then
      printf '\\tcampad-virtual-touchpad: campad virtual touchpad\\n'
    fi
    printf '\\telan07d5:00-04f3:31ec-touchpad\\n'
    exit 0 ;;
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
        _write_exec(os.path.join(self.bindir, "dpkg"), """#!/bin/sh
printf '%s\\n' "$*" >> "$DPKG_LOG"
[ "$1" = "-s" ] || exit 1
if grep -qx "$2" "$STATE_DIR/pkgs-installed" 2>/dev/null; then
  printf 'Package: %s\\nStatus: install ok installed\\n' "$2"
  exit 0
fi
printf 'dpkg-query: package %s is not installed\\n' "$2" >&2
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
        _write_exec(os.path.join(self.bindir, "notify-send"), """#!/bin/sh
printf '%s\\n' "$*" >> "$NOTIFY_LOG"
exit 0
""")
        _write_exec(os.path.join(self.bindir, "id"), """#!/bin/sh
case "${1:-}" in
  -un) printf 'tester\\n' ;;
  -nG) printf 'tester input\\n' ;;
  *) printf 'uid=1000(tester) gid=1000(tester) groups=1000(tester),994(input)\\n' ;;
esac
""")

    def _run(self, *args, input_text="", extra_env=None, expect_rc=None):
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        out = subprocess.run(
            ["/bin/sh", self.uninstall] + list(args),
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
            if name.startswith("campad-uninstall-backup-")
        )

    def _set_state(self, active=(), enabled=(), device=False, running=None,
                   pkgs=None):
        _write(os.path.join(self.state, "active"),
               "".join(u + "\n" for u in active))
        _write(os.path.join(self.state, "enabled"),
               "".join(u + "\n" for u in enabled))
        dev = os.path.join(self.state, "device-present")
        if device:
            _write(dev, "1\n")
        elif os.path.exists(dev):
            os.remove(dev)
        run = os.path.join(self.state, "pgrep-running")
        if running:
            _write(run, running + "\n")
        elif os.path.exists(run):
            os.remove(run)
        if pkgs is not None:
            _write(os.path.join(self.state, "pkgs-installed"),
                   "".join(p + "\n" for p in pkgs))

    # ---------- dry run ----------

    def test_dry_run_changes_nothing_and_never_calls_sudo(self):
        self._set_state(active=("campad-pointer",),
                        enabled=("campad-pointer",), device=True)
        before_home = _snapshot(self.home)
        before_etc = _snapshot(self.etcroot)
        before_repo = _snapshot(self.repo)
        out = self._run("--dry-run", expect_rc=0)
        self.assertEqual(before_home, _snapshot(self.home))
        self.assertEqual(before_etc, _snapshot(self.etcroot))
        self.assertEqual(before_repo, _snapshot(self.repo))
        self.assertEqual(self._backup_dirs(), [])
        self.assertEqual(self._log("sudo.log"), [])
        self.assertIn("would run: systemctl --user disable --now campad-pointer", out.stdout)
        self.assertIn("would remove:", out.stdout)
        self.assertIn("would edit:", out.stdout)
        self.assertIn("Nothing was changed", out.stdout)
        for call in self._log("systemctl.log"):
            self.assertNotIn("disable", call)
            self.assertNotIn("reload", call)
            self.assertNotIn("daemon-reload", call)
        for call in self._log("hyprctl.log"):
            self.assertNotIn("reload", call)

    # ---------- apply ----------

    def test_apply_removes_exactly_campad_and_keeps_other_bytes(self):
        self._set_state()
        keybinds_sha = _sha(self.keybinds)
        settings_sha = _sha(self.settings)
        wmod_sha = _sha(self.wmod)
        wlayout_sha = _sha(self.wlayout)
        wcss_sha = _sha(self.wcss)
        out = self._run("--apply", input_text="uninstall\n", expect_rc=0)
        self.assertEqual(_read(self.keybinds), KEYBINDS_AFTER)
        self.assertEqual(_read(self.settings), SETTINGS_AFTER)
        self.assertEqual(_read(self.wmod), WMOD_AFTER)
        self.assertEqual(_read(self.wlayout), WLAYOUT_AFTER)
        self.assertEqual(_read(self.wcss), WCSS_AFTER)
        self.assertEqual(_read(os.path.join(self.user_conf, "Other.conf")),
                         "# other user file\n")
        self.assertEqual(_read(os.path.join(self.waybar, "configs", "Other")),
                         '{"keep": true}\n')
        for name in CAMPAD_SCRIPTS:
            self.assertFalse(os.path.exists(os.path.join(self.hypr_scripts, name)), name)
        self.assertTrue(os.path.exists(os.path.join(self.hypr_scripts, "Other.sh")))
        for unit in UNITS:
            self.assertFalse(os.path.exists(
                os.path.join(self.systemd_user, unit + ".service")), unit)
        self.assertTrue(os.path.exists(os.path.join(self.systemd_user, "other.service")))
        self.assertTrue(os.path.exists(self.syssettings))
        self.assertEqual(_read(self.syssettings), self.syssettings_text)
        self.assertTrue(os.path.exists(self.data))
        self.assertTrue(os.path.exists(self.cache))
        self.assertTrue(os.path.exists(self.udev_file))
        self.assertTrue(os.path.exists(self.mod_file))
        self.assertTrue(os.path.exists(os.path.join(self.repo, ".venv")))
        self.assertTrue(os.path.exists(self.agents))
        # Backup folder, MANIFEST and copies.
        dirs = self._backup_dirs()
        self.assertEqual(len(dirs), 1, dirs)
        backup = os.path.join(self.home, dirs[0])
        self.assertEqual(stat.S_IMODE(os.stat(backup).st_mode), 0o700)
        manifest = _read(os.path.join(backup, "MANIFEST"))
        self.assertIn("# original: " + self.keybinds, manifest)
        self.assertIn(keybinds_sha + "  files/" + self.keybinds.lstrip("/"), manifest)
        self.assertIn(settings_sha + "  files/" + self.settings.lstrip("/"), manifest)
        self.assertIn(wmod_sha + "  files/" + self.wmod.lstrip("/"), manifest)
        self.assertIn(wlayout_sha + "  files/" + self.wlayout.lstrip("/"), manifest)
        self.assertIn(wcss_sha + "  files/" + self.wcss.lstrip("/"), manifest)
        self.assertEqual(_read(os.path.join(backup, "files", self.keybinds.lstrip("/"))),
                         KEYBINDS_BEFORE)
        self.assertIn("Backup folder", out.stdout)
        self.assertIn(backup, out.stdout)
        # Reloads ran and were logged.
        self.assertIn("--user daemon-reload", self._log("systemctl.log"))
        self.assertTrue(any(c.endswith("reset-failed " + " ".join(UNITS))
                            for c in self._log("systemctl.log")), self._log("systemctl.log"))
        self.assertIn("reload", self._log("hyprctl.log"))
        self.assertIn("--user reload waybar.service", self._log("systemctl.log"))
        self.assertTrue(any("waybar.service" in c for c in self._log("journalctl.log")))
        # No sudo without --system.
        self.assertEqual(self._log("sudo.log"), [])

    def test_declined_apply_confirmation_changes_nothing(self):
        self._set_state(active=("campad",), enabled=("campad",))
        before = _snapshot(self.home)
        out = self._run("--apply", input_text="no\n", expect_rc=1)
        self.assertEqual(before, _snapshot(self.home))
        self.assertIn("Aborted", out.stdout)
        self.assertEqual(self._backup_dirs(), [])

    def test_apply_stops_and_disables_units_then_verifies_device_gone(self):
        self._set_state(active=("campad-pointer", "campad-full"),
                        enabled=("campad-full", "campad"), device=True)
        out = self._run("--apply", "--yes", expect_rc=0)
        calls = self._log("systemctl.log")
        self.assertIn("--user disable --now campad-pointer", calls)
        self.assertIn("--user disable --now campad-full", calls)
        self.assertIn("--user disable --now campad", calls)
        self.assertEqual(_read(os.path.join(self.state, "active")), "")
        self.assertEqual(_read(os.path.join(self.state, "enabled")), "")
        self.assertIn("device campad-virtual-touchpad: gone", out.stdout)
        self.assertIn("ok: no campad bind in hyprctl binds", out.stdout)

    def test_device_still_present_after_stop_is_an_error(self):
        self._set_state(active=("campad",), enabled=("campad",), device=True)
        # The fake systemctl removes device-present on disable, so use a
        # hyprctl wrapper that always reports the device for this test.
        wrapper = os.path.join(self.bindir, "hyprctl-keep")
        _write_exec(wrapper, """#!/bin/sh
if [ "$1" = devices ]; then
  printf '\\tcampad-virtual-touchpad: still here\\n'
  exit 0
fi
exec "$REAL_HYPRCTL" "$@"
""")
        env2 = dict(self.env)
        env2["REAL_HYPRCTL"] = self.env["CAMPAD_HYPRCTL"]
        env2["CAMPAD_HYPRCTL"] = wrapper
        out = subprocess.run(["/bin/sh", self.uninstall, "--apply", "--yes"],
                             env=env2, capture_output=True, text=True,
                             timeout=60, cwd=self.repo)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("still present", out.stdout + out.stderr)
        # Unit files were not removed before the device check failed.
        self.assertTrue(os.path.exists(
            os.path.join(self.systemd_user, "campad.service")))

    def test_unexpected_config_edit_refuses_file_with_code_2(self):
        text = _read(self.keybinds).replace(
            "Campad mode menu", "Campad mode menu EDITED")
        _write(self.keybinds, text)
        before = _snapshot(self.home)
        out = self._run("--apply", "--yes", expect_rc=2)
        self.assertIn("REFUSE", out.stdout)
        self.assertIn(self.keybinds, out.stdout)
        self.assertEqual(_read(self.keybinds), text)
        self.assertEqual(before, _snapshot(self.home))
        self.assertEqual(self._backup_dirs(), [])
        self.assertEqual(self._log("sudo.log"), [])

    def test_extra_copy_of_config_block_refuses_with_code_2(self):
        _write(self.settings, SETTINGS_BEFORE + "\n" + SETTINGS_BLOCK)
        before = _snapshot(self.home)
        out = self._run("--apply", "--yes", expect_rc=2)
        self.assertIn("REFUSE", out.stdout)
        self.assertEqual(before, _snapshot(self.home))

    def test_modified_script_and_unit_are_skipped_without_force(self):
        toggle = os.path.join(self.hypr_scripts, "campad-toggle.sh")
        with open(toggle, "a", encoding="utf-8") as fh:
            fh.write("# local edit\n")
        unit_path = os.path.join(self.systemd_user, "campad.service")
        with open(unit_path, "a", encoding="utf-8") as fh:
            fh.write("# local edit\n")
        out = self._run("--apply", "--yes", expect_rc=0)
        self.assertTrue(os.path.exists(toggle))
        self.assertTrue(os.path.exists(unit_path))
        self.assertIn("SKIPPED", out.stdout)
        self.assertIn("use --force", out.stdout)
        self.assertFalse(os.path.exists(
            os.path.join(self.hypr_scripts, "campad-menu.sh")))
        self.assertFalse(os.path.exists(
            os.path.join(self.systemd_user, "campad-full.service")))
        self.assertEqual(self._log("sudo.log"), [])

    def test_force_removes_modified_script_and_unit(self):
        toggle = os.path.join(self.hypr_scripts, "campad-toggle.sh")
        with open(toggle, "a", encoding="utf-8") as fh:
            fh.write("# local edit\n")
        unit_path = os.path.join(self.systemd_user, "campad.service")
        with open(unit_path, "a", encoding="utf-8") as fh:
            fh.write("# local edit\n")
        out = self._run("--apply", "--yes", "--force", expect_rc=0)
        self.assertFalse(os.path.exists(toggle))
        self.assertFalse(os.path.exists(unit_path))
        self.assertIn("removed", out.stdout)
        dirs = self._backup_dirs()
        self.assertEqual(len(dirs), 1)
        backup = os.path.join(self.home, dirs[0])
        self.assertTrue(os.path.exists(
            os.path.join(backup, "files", toggle.lstrip("/"))))

    def test_waybar_json_stays_valid_with_trailing_commas(self):
        self._set_state()
        self._run("--apply", "--yes", expect_rc=0)
        data = _jsonc_load(self.wmod)
        self.assertIn("custom/other", data)
        self.assertNotIn("custom/campad", data)
        layout = _jsonc_load(self.wlayout)
        self.assertIn("modules-right", layout)
        self.assertNotIn("custom/campad", layout["modules-right"])
        self.assertIn("network#speed", layout["modules-right"])

    def test_waybar_invalid_json_after_edit_is_restored_and_exits_1(self):
        broken = WMOD_BEFORE[:-1]  # remove the final closing brace
        _write(self.wmod, broken)
        out = self._run("--apply", "--yes", expect_rc=1)
        self.assertIn("not valid JSONC", out.stdout)
        self.assertIn("restored", out.stdout)
        self.assertEqual(_read(self.wmod), broken)

    def test_running_twice_changes_nothing_the_second_time(self):
        self._set_state(active=("campad-pointer",), enabled=("campad-pointer",),
                        device=True)
        self._run("--apply", "--yes", expect_rc=0)
        after_first = _snapshot(self.home)
        calls_after_first = len(self._log("systemctl.log"))
        sudo_after_first = len(self._log("sudo.log"))
        dirs_first = self._backup_dirs()
        out = self._run("--apply", "--yes", expect_rc=0)
        self.assertEqual(after_first, _snapshot(self.home))
        self.assertEqual(self._backup_dirs(), dirs_first)
        new_calls = self._log("systemctl.log")[calls_after_first:]
        self.assertFalse([c for c in new_calls if "disable" in c], new_calls)
        self.assertFalse([c for c in new_calls if "reload" in c], new_calls)
        self.assertEqual(len(self._log("sudo.log")), sudo_after_first)
        self.assertIn("already gone", out.stdout)
        self.assertIn("nothing", out.stdout.lower())

    def test_running_campad_process_refuses_with_code_2(self):
        self._set_state(running="4242 .venv/bin/python campad.py")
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
        self._set_state()
        out = self._run("--apply", "--yes", expect_rc=0)
        self.assertEqual(self._log("sudo.log"), [])
        self.assertTrue(os.path.exists(self.udev_file))
        self.assertTrue(os.path.exists(self.mod_file))
        self.assertIn("system tier not requested", out.stdout)

    def test_system_tier_shows_each_sudo_command_first_and_asks_once(self):
        self._set_state()
        out = self._run("--apply", "--yes", "--system",
                        input_text="yes\n", expect_rc=0)
        sudo_calls = self._log("sudo.log")
        expected = [
            "rm -f " + self.udev_file,
            "rm -f " + self.mod_file,
            "udevadm control --reload-rules",
            "udevadm trigger --name-match=uinput",
        ]
        self.assertEqual(sudo_calls, expected)
        for line in expected:
            shown = "run: sudo " + line
            marker = "SUDO-RAN: " + line
            self.assertIn(shown, out.stdout)
            self.assertIn(marker, out.stdout)
            self.assertLess(out.stdout.index(shown), out.stdout.index(marker),
                            "not shown before running: " + line)
        self.assertFalse(os.path.exists(self.udev_file))
        self.assertFalse(os.path.exists(self.mod_file))
        self.assertIn("ls -l " + self.dev_uinput, out.stdout)
        # Manual steps are printed only, never run with sudo.
        self.assertIn("sudo gpasswd -d tester input", out.stdout)
        self.assertIn("sudo rmmod uinput", out.stdout)
        self.assertIn("sudo apt remove libinput-tools", out.stdout)
        self.assertIn("sudo apt remove v4l-utils", out.stdout)
        for call in sudo_calls:
            self.assertNotIn("gpasswd", call)
            self.assertNotIn("rmmod", call)
            self.assertNotIn("apt", call)

    def test_system_tier_needs_confirmation(self):
        self._set_state()
        out = self._run("--apply", "--yes", "--system",
                        input_text="no\n", expect_rc=0)
        self.assertEqual(self._log("sudo.log"), [])
        self.assertTrue(os.path.exists(self.udev_file))
        self.assertTrue(os.path.exists(self.mod_file))
        self.assertIn("System tier skipped", out.stdout)

    def test_system_content_mismatch_is_skipped(self):
        self._set_state()
        _write(self.udev_file, UDEV_RULE + "# extra\n")
        _write(self.mod_file, "uinput\nother\n")
        out = self._run("--apply", "--yes", "--system",
                        input_text="yes\n", expect_rc=0)
        self.assertTrue(os.path.exists(self.udev_file))
        self.assertTrue(os.path.exists(self.mod_file))
        self.assertIn("SKIPPED", out.stdout)
        self.assertEqual(self._log("sudo.log"), [])
        self.assertIn("note: system file still present", out.stdout)

    def test_system_files_absent_is_already_gone(self):
        self._set_state()
        os.remove(self.udev_file)
        os.remove(self.mod_file)
        out = self._run("--apply", "--yes", "--system",
                        input_text="", expect_rc=0)
        self.assertIn("already gone", out.stdout)
        self.assertEqual(self._log("sudo.log"), [])

    def test_only_one_system_file_matching_runs_only_its_removal(self):
        self._set_state()
        _write(self.udev_file, "# different rule\n")
        out = self._run("--apply", "--yes", "--system",
                        input_text="yes\n", expect_rc=0)
        self.assertEqual(self._log("sudo.log"), [
            "rm -f " + self.mod_file,
            "udevadm control --reload-rules",
            "udevadm trigger --name-match=uinput",
        ])
        self.assertTrue(os.path.exists(self.udev_file))
        self.assertFalse(os.path.exists(self.mod_file))
        self.assertIn("SKIPPED", out.stdout)

    # ---------- purge data / venv / dev extras ----------

    def test_purge_data_requires_typed_folder_name(self):
        self._set_state()
        out = self._run("--apply", "--yes", "--purge-data",
                        input_text="wrong\n", expect_rc=0)
        self.assertTrue(os.path.exists(self.data))
        self.assertTrue(os.path.exists(self.cache))
        self.assertIn("purge-data skipped", out.stdout)
        self.assertIn("M", out.stdout)

    def test_purge_data_deletes_data_and_cache_but_never_backup(self):
        self._set_state()
        out = self._run("--apply", "--yes", "--purge-data",
                        input_text="campad\n", expect_rc=0)
        self.assertFalse(os.path.exists(self.data))
        self.assertFalse(os.path.exists(self.cache))
        self.assertIn("removed: " + self.data, out.stdout)
        dirs = self._backup_dirs()
        self.assertEqual(len(dirs), 1)
        backup = os.path.join(self.home, dirs[0])
        self.assertTrue(os.path.exists(backup))
        self.assertTrue(os.path.exists(
            os.path.join(backup, "files", self.keybinds.lstrip("/"))))
        self.assertTrue(os.path.exists(os.path.join(backup, "MANIFEST")))

    def test_purge_data_absent_reports_already_gone(self):
        self._set_state()
        shutil.rmtree(self.data)
        shutil.rmtree(self.cache)
        out = self._run("--apply", "--yes", "--purge-data",
                        input_text="", expect_rc=0)
        self.assertIn("already gone", out.stdout)

    def test_remove_venv_only_with_flag(self):
        self._set_state()
        self._run("--apply", "--yes", expect_rc=0)
        self.assertTrue(os.path.exists(os.path.join(self.repo, ".venv")))

    def test_remove_venv_deletes_repo_venv(self):
        self._set_state()
        out = self._run("--apply", "--yes", "--remove-venv", expect_rc=0)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".venv")))
        self.assertIn("removed: " + os.path.join(self.repo, ".venv"), out.stdout)

    def test_dev_extras_reported_only_without_flag(self):
        self._set_state()
        before_agents = _read(self.agents)
        out = self._run("--apply", "--yes", expect_rc=0)
        self.assertTrue(os.path.exists(self.agents))
        self.assertTrue(os.path.exists(self.git_template))
        self.assertTrue(os.path.exists(self.git_hooks))
        self.assertIn("init.templateDir", out.stdout)
        self.assertIn("report only", out.stdout)
        self.assertEqual(before_agents, _read(self.agents))
        cfg = _read(self.gitconfig)
        self.assertIn("templateDir", cfg)

    def test_dev_extras_requires_own_confirmation(self):
        self._set_state()
        out = self._run("--apply", "--yes", "--dev-extras",
                        input_text="no\n", expect_rc=0)
        self.assertTrue(os.path.exists(self.agents))
        self.assertTrue(os.path.exists(self.git_template))
        self.assertTrue(os.path.exists(self.git_hooks))
        self.assertIn("dev-extras skipped", out.stdout)
        self.assertIn("templateDir", _read(self.gitconfig))

    def test_dev_extras_removed_after_own_confirmation_and_backed_up(self):
        self._set_state()
        out = self._run("--apply", "--yes", "--dev-extras",
                        input_text="dev-extras\n", expect_rc=0)
        self.assertFalse(os.path.exists(self.agents))
        self.assertFalse(os.path.exists(self.git_template))
        self.assertFalse(os.path.exists(self.git_hooks))
        self.assertNotIn("templateDir", _read(self.gitconfig))
        self.assertIn("unset: git config --global init.templateDir", out.stdout)
        backup = os.path.join(self.home, self._backup_dirs()[0])
        self.assertTrue(os.path.exists(
            os.path.join(backup, "files", self.agents.lstrip("/"))))
        self.assertTrue(os.path.exists(os.path.join(backup, "git-init-templateDir.txt")))

    def test_dev_extras_dry_run_never_writes(self):
        self._set_state()
        before = _snapshot(self.home)
        out = self._run("--dry-run", "--dev-extras", expect_rc=0)
        self.assertEqual(before, _snapshot(self.home))
        self.assertIn("would remove the development extras", out.stdout)

    # ---------- report-only checks and printed commands ----------

    def test_gesture_lines_are_report_only_and_never_written(self):
        self._set_state()
        before = _read(self.syssettings)
        out = self._run("--apply", "--yes", expect_rc=0)
        self.assertEqual(_read(self.syssettings), before)
        self.assertIn("line 108: active", out.stdout)
        self.assertIn("line 112: active", out.stdout)
        self.assertIn("SystemSettings.conf.bak-campad-trial", out.stdout)
        self.assertIn("report-only", out.stdout)
        # The report-only campad trial backups stay.
        self.assertTrue(os.path.exists(os.path.join(
            self.hypr_configs, "SystemSettings.conf.bak-campad-trial")))
        self.assertTrue(os.path.exists(os.path.join(
            self.hypr_configs, "SystemSettings.conf.bak-campad-1797591257")))

    def test_commented_gesture_line_is_reported_not_active(self):
        text = self.syssettings_text.replace(
            "   gesture = 4, down, float", "   # gesture = 4, down, float")
        _write(self.syssettings, text)
        out = self._run("--dry-run", expect_rc=0)
        self.assertIn("line 112: not active", out.stdout)
        self.assertEqual(_read(self.syssettings), text)

    def test_apt_lines_only_for_installed_packages(self):
        self._set_state(pkgs=("libinput-tools",))
        out = self._run("--dry-run", expect_rc=0)
        self.assertIn("sudo apt remove libinput-tools", out.stdout)
        self.assertNotIn("sudo apt remove v4l-utils", out.stdout)
        self.assertIn("v4l-utils: not installed", out.stdout)

    def test_purge_backups_flag_deletes_campad_backups_only(self):
        self._set_state()
        trial = os.path.join(self.hypr_configs,
                             "SystemSettings.conf.bak-campad-trial")
        out = self._run("--apply", "--yes", "--purge-backups", expect_rc=0)
        self.assertFalse(os.path.exists(trial))
        self.assertIn("removed backup", out.stdout)
        backup = os.path.join(self.home, self._backup_dirs()[0])
        self.assertTrue(os.path.exists(
            os.path.join(backup, "files", trial.lstrip("/"))))

    def test_unit_without_placeholder_comment_matches_example(self):
        pointer = os.path.join(self.systemd_user, "campad-pointer.service")
        example = os.path.join(self.repo, "systemd", "campad-pointer.service.example")
        text = _read(example).replace("/path/to/Campad", self.repo)
        lines = [l for l in text.splitlines(True)
                 if not l.startswith("# Replace ")]
        _write(pointer, "".join(lines))
        out = self._run("--dry-run", expect_rc=0)
        self.assertNotIn("SKIPPED", out.stdout)
        self.assertIn("would remove: " + pointer, out.stdout)

    def test_dry_run_prints_real_backup_path_not_date_placeholder(self):
        out = self._run("--dry-run", expect_rc=0)
        self.assertNotIn("DATE", out.stdout)
        lines = [l for l in out.stdout.splitlines()
                 if l.startswith("Backup folder that apply would create: ")]
        self.assertEqual(len(lines), 1, out.stdout)
        path = lines[0].split(": ", 1)[1].rsplit(" (mode 700)", 1)[0]
        self.assertTrue(path.startswith(self.home + "/"), path)
        self.assertRegex(path, r"campad-uninstall-backup-\d{8}-\d{6}(-\d+)?$")
        self.assertFalse(os.path.exists(path))

    def test_dry_run_purge_backups_lists_files_without_deleting(self):
        trial = os.path.join(self.hypr_configs,
                             "SystemSettings.conf.bak-campad-trial")
        before = _snapshot(self.home)
        out = self._run("--dry-run", "--purge-backups", expect_rc=0)
        self.assertIn("would delete backup: " + trial, out.stdout)
        keybinds_bak = os.path.join(self.user_conf,
                                    "UserKeybinds.conf.bak-20261226")
        self.assertIn("would delete backup: " + keybinds_bak, out.stdout)
        self.assertTrue(os.path.exists(trial))
        self.assertTrue(os.path.exists(keybinds_bak))
        self.assertEqual(before, _snapshot(self.home))
        self.assertEqual(self._backup_dirs(), [])

    def test_other_venv_with_mediapipe_is_reported_only(self):
        venv = os.path.join(self.home, "othervenv")
        _write(os.path.join(venv, "pyvenv.cfg"), "home = /usr/bin\n")
        _write(os.path.join(venv, "lib", "python3.11", "site-packages",
                            "mediapipe", "__init__.py"), "# pkg\n")
        before_home = _snapshot(self.home)
        out = self._run("--dry-run", expect_rc=0)
        self.assertIn("other virtualenv with mediapipe or evdev in HOME: " + venv,
                      out.stdout)
        self.assertIn('rm -rf "' + venv + '"', out.stdout)
        self.assertIn("report only, not removed", out.stdout)
        self.assertEqual(before_home, _snapshot(self.home))

    def test_restore_round_trip_verifies_and_copies_back(self):
        self._set_state(active=("campad",), enabled=("campad",), device=True)
        before_home = _snapshot(self.home)
        before_etc = _snapshot(self.etcroot)
        self._run("--apply", "--yes", "--system", input_text="yes\n",
                  expect_rc=0)
        dirs = self._backup_dirs()
        self.assertEqual(len(dirs), 1)
        backup = os.path.join(self.home, dirs[0])
        check = subprocess.run(["sha256sum", "-c", "MANIFEST"], cwd=backup,
                               capture_output=True, text=True, timeout=30)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("OK", check.stdout)
        out = self._run("--restore", backup, expect_rc=0)
        self.assertIn("ok: checksum ", out.stdout)
        self.assertIn("restored: " + self.keybinds, out.stdout)
        self.assertIn("restored: " + self.udev_file, out.stdout)
        self.assertIn("Restore complete", out.stdout)
        self.assertIn("hyprctl reload", out.stdout)
        self.assertIn("systemctl --user daemon-reload", out.stdout)
        self.assertIn("systemctl --user reload waybar.service", out.stdout)
        after_home = {k: v for k, v in _snapshot(self.home).items()
                      if v[0] != "dir"}
        before_home_files = {k: v for k, v in before_home.items()
                             if v[0] != "dir"}
        self.assertEqual(before_home_files, after_home)
        before_etc_files = {k: v for k, v in before_etc.items()
                            if v[0] != "dir"}
        after_etc_files = {k: v for k, v in _snapshot(self.etcroot).items()
                           if v[0] != "dir"}
        self.assertEqual(before_etc_files, after_etc_files)

    def test_restore_refuses_checksum_mismatch_and_copies_nothing(self):
        self._set_state()
        self._run("--apply", "--yes", expect_rc=0)
        backup = os.path.join(self.home, self._backup_dirs()[0])
        backed = os.path.join(backup, "files", self.keybinds.lstrip("/"))
        with open(backed, "a", encoding="utf-8") as fh:
            fh.write("tampered\n")
        current = _read(self.keybinds)
        out = self._run("--restore", backup, expect_rc=1)
        self.assertIn("checksum mismatch", out.stdout)
        self.assertIn("No file was copied", out.stdout)
        self.assertEqual(_read(self.keybinds), current)

    def test_usage_and_help(self):
        help_out = self._run("--help", expect_rc=0)
        self.assertIn("--dry-run", help_out.stdout)
        self.assertIn("--system", help_out.stdout)
        self.assertIn("--purge-data", help_out.stdout)
        self.assertIn("--purge-backups", help_out.stdout)
        self.assertIn("--restore", help_out.stdout)
        self.assertIn("never replaced", help_out.stdout)
        bad = self._run("--nope", expect_rc=1)
        self.assertIn("unknown option", bad.stderr)

    def test_unexpected_file_content_refusal_in_waybar(self):
        text = _read(self.wlayout).replace(
            '"custom/campad",', '"custom/campad-edited",')
        _write(self.wlayout, text)
        before = _snapshot(self.home)
        out = self._run("--apply", "--yes", expect_rc=2)
        self.assertIn("REFUSE", out.stdout)
        self.assertIn(self.wlayout, out.stdout)
        self.assertEqual(before, _snapshot(self.home))

    def test_css_block_unexpected_count_refuses(self):
        _write(self.wcss, WCSS_BEFORE + WCSS_BLOCK)
        before = _snapshot(self.home)
        out = self._run("--apply", "--yes", expect_rc=2)
        self.assertIn("REFUSE", out.stdout)
        self.assertEqual(before, _snapshot(self.home))

    # ---------- failure semantics (step 1) ----------

    def test_reset_failed_unit_not_loaded_is_a_warning_and_exit_0(self):
        self._set_state(active=("campad",), enabled=("campad",), device=True)
        out = self._run(
            "--apply", "--yes",
            extra_env={"RESET_FAILED_ERR":
                       "Failed to reset failed state of unit campad.service: "
                       "Unit campad.service not loaded."},
            expect_rc=0)
        self.assertIn("warning: systemctl --user reset-failed", out.stdout)
        self.assertIn("Unit campad.service not loaded", out.stdout)
        self.assertIn("Warnings:", out.stdout)
        summary = out.stdout.split("== Summary ==", 1)[1]
        self.assertIn("reset-failed", summary)
        self.assertIn("not loaded", summary)
        self.assertIn("ok: no campad unit files", out.stdout)

    def test_disable_unit_not_loaded_is_a_warning_and_exit_0(self):
        self._set_state(active=("campad",), device=False)
        out = self._run(
            "--apply", "--yes",
            extra_env={"DISABLE_ERR":
                       "Failed to disable unit: Unit campad.service not loaded."},
            expect_rc=0)
        self.assertIn("warning: systemctl --user disable --now campad", out.stdout)
        summary = out.stdout.split("== Summary ==", 1)[1]
        self.assertIn("disable --now campad", summary)
        self.assertIn("not loaded", summary)

    def test_waybar_not_running_is_a_warning_and_exit_0(self):
        self._set_state()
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
        self._set_state()
        out = self._run("--apply", "--yes",
                        extra_env={"WAYBAR_RELOAD_ERR":
                                   "Failed to reload waybar.service: Permission denied"},
                        expect_rc=1)
        self.assertIn("FAIL: systemctl --user reload waybar.service failed", out.stdout)
        self.assertIn("Permission denied", out.stdout)

    def test_daemon_reload_permission_denied_is_fatal_exit_1(self):
        self._set_state(active=("campad",), device=False)
        out = self._run("--apply", "--yes",
                        extra_env={"DAEMON_RELOAD_ERR":
                                   "Failed to reload daemon: Permission denied"},
                        expect_rc=1)
        self.assertIn("Permission denied", out.stdout)
        self.assertIn("Run stopped early (exit 1)", out.stdout)
        self.assertIn("--restore", out.stdout)

    def test_disable_permission_denied_is_fatal_exit_1(self):
        self._set_state(active=("campad",), device=False)
        out = self._run("--apply", "--yes",
                        extra_env={"DISABLE_ERR":
                                   "Failed to disable unit: Permission denied"},
                        expect_rc=1)
        self.assertIn("Permission denied", out.stdout)
        self.assertIn("Run stopped early (exit 1)", out.stdout)

    def test_journalctl_failure_is_a_warning_and_exit_0(self):
        self._set_state()
        out = self._run("--apply", "--yes",
                        extra_env={"JOURNALCTL_RC": "1"}, expect_rc=0)
        self.assertIn("warning: journalctl", out.stdout)
        summary = out.stdout.split("== Summary ==", 1)[1]
        self.assertIn("journalctl failed (ignored)", summary)

    # ---------- early-exit safety (step 2) ----------

    def _tree(self, root):
        tree = {}
        for rel, val in _snapshot(root).items():
            top = rel.split(os.sep)[0]
            if top.startswith("campad-uninstall-backup-") or top.startswith("campad-install-backup-"):
                continue
            if val[0] == "file":
                tree[rel] = ("file", val[1], val[2], val[4])
            elif val[0] == "link":
                tree[rel] = ("link", val[1])
            else:
                tree[rel] = (val[0], val[1])
        return tree

    def test_fault_injection_prints_recipe_and_second_run_finishes(self):
        for point in ("units", "scripts", "keybinds", "settings", "wmod",
                      "wlayout", "wcss", "waybar-reload"):
            with self.subTest(point=point):
                self._reset_fixture()
                self._set_state(active=("campad",), enabled=("campad",),
                                device=True)
                self._run("--apply", "--yes", expect_rc=0)
                clean_home = self._tree(self.home)
                clean_etc = self._tree(self.etcroot)

                self._reset_fixture()
                self._set_state(active=("campad",), enabled=("campad",),
                                device=True)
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
                script_dir = os.path.dirname(self.uninstall)
                self.assertIn('sh "%s/uninstall.sh" --restore "%s"' %
                              (script_dir, backup), out.stdout)
                self.assertIn("Re-run the same command to finish:", out.stdout)
                self.assertIn('sh "%s" --apply --yes' % self.uninstall,
                              out.stdout)

                out2 = self._run("--apply", "--yes", expect_rc=0)
                self.assertNotIn("Run stopped early", out2.stdout)
                self.assertEqual(clean_home, self._tree(self.home))
                self.assertEqual(clean_etc, self._tree(self.etcroot))

    # ---------- restore order (step 3) ----------

    def _craft_backup(self, name, path, content):
        d = os.path.join(self.home, name)
        rel = path.lstrip("/")
        _write(os.path.join(d, "files", rel), content, 0o644)
        sha = hashlib.sha256(content.encode()).hexdigest()
        _write(os.path.join(d, "MANIFEST"),
               "# original: %s\n%s  files/%s\n" % (path, sha, rel))
        return d

    def test_restore_warns_when_backups_hold_same_path_with_different_sha(self):
        old = self._craft_backup("campad-uninstall-backup-20261229-100000",
                                 self.keybinds, "old copy\n")
        new = self._craft_backup("campad-uninstall-backup-20261229-110000",
                                 self.keybinds, "new copy\n")
        out = self._run("--restore", new, expect_rc=0)
        self.assertIn("WARN: backup folders hold " + self.keybinds, out.stdout)
        self.assertIn(
            "restore order (newest first, oldest last; the oldest copy is the original)",
            out.stdout)
        i_warn = out.stdout.index("WARN: backup folders hold")
        i_new = out.stdout.index(new + "  sha")
        i_old = out.stdout.index(old + "  sha")
        self.assertLess(i_warn, i_new)
        self.assertLess(i_new, i_old)
        self.assertEqual(_read(self.keybinds), "new copy\n")

    def test_restore_order_warning_can_name_an_install_backup(self):
        old = self._craft_backup("campad-uninstall-backup-20261229-100000",
                                 self.keybinds, "old copy\n")
        new = self._craft_backup("campad-install-backup-20261229-120000",
                                 self.keybinds, "installed copy\n")
        out = self._run("--restore", old, expect_rc=0)
        self.assertIn("WARN: backup folders hold " + self.keybinds, out.stdout)
        i_new = out.stdout.index(new + "  sha")
        i_old = out.stdout.index(old + "  sha")
        self.assertLess(i_new, i_old)
        self.assertEqual(_read(self.keybinds), "old copy\n")

    def test_restore_no_order_warning_when_shas_match(self):
        self._craft_backup("campad-uninstall-backup-20261229-100000",
                           self.keybinds, "same copy\n")
        new = self._craft_backup("campad-uninstall-backup-20261229-110000",
                                 self.keybinds, "same copy\n")
        out = self._run("--restore", new, expect_rc=0)
        self.assertNotIn("WARN: backup folders hold", out.stdout)


if __name__ == "__main__":
    unittest.main()
