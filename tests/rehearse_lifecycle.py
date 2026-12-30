#!/usr/bin/env python3
"""Lifecycle rehearsal on copies of the current real campad files.

Read-only on the real machine: it copies the current user files, the Waybar
archive and the two /etc files into a temporary HOME and etc root, then runs
the real scripts/install.sh and scripts/uninstall.sh against the copies with
fake systemctl, hyprctl, sudo, pgrep, dpkg and journalctl commands.

Scenarios: (a) uninstall then install round trip and diff, (b) install twice,
(c) uninstall twice, (d) Waybar files against the August originals, (e) restore
from the uninstall backup after the round trip, (f) fault injection.
"""
import difflib
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNINSTALL = os.path.join(REPO, "scripts", "uninstall.sh")
INSTALL = os.path.join(REPO, "scripts", "install.sh")
REAL_HOME = os.path.expanduser("~")
REAL_ETC = {
    "etc/udev/rules.d/60-campad-uinput.rules":
        "/etc/udev/rules.d/60-campad-uinput.rules",
    "etc/modules-load.d/uinput.conf": "/etc/modules-load.d/uinput.conf",
}
UNITS = ("campad", "campad-full", "campad-fullnoclick", "campad-pointer")
CAMPAD_SCRIPTS = ("campad-toggle.sh", "campad-mark.sh", "campad-menu.sh",
                  "campad-modes.sh", "campad-status.sh")
HYPR_FILES = (
    ".config/hypr/UserConfigs/UserKeybinds.conf",
    ".config/hypr/UserConfigs/UserSettings.conf",
    ".config/hypr/configs/SystemSettings.conf",
)
WAYBAR_FILES = (
    ".config/waybar/UserModules",
    ".config/waybar/configs/TOP-Default-Laptop",
    ".config/waybar/style/Dark-Golden-Eclipse.css",
)
ARCHIVE = ".local/share/campad/archive_2026-12-27"
BACKUP_PREFIXES = ("campad-uninstall-backup-", "campad-install-backup-")
FAULT_POINTS = ("units", "scripts", "keybinds", "settings", "wmod",
                "wlayout", "wcss", "waybar-reload")


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.chmod(path, mode)


def read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root):
    """Tree map: relative path -> (type, mode, content/link). No mtime."""
    result = {}
    if not os.path.exists(root):
        return result
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if not d.startswith(BACKUP_PREFIXES))
        for name in sorted(dirnames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root)
            result[rel] = ("dir", stat.S_IMODE(os.lstat(full).st_mode))
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root)
            st = os.lstat(full)
            if stat.S_ISLNK(st.st_mode):
                result[rel] = ("link", 0, os.readlink(full))
            else:
                result[rel] = ("file", stat.S_IMODE(st.st_mode),
                               read_bytes(full))
    return result


class Harness:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.home = os.path.join(self.root, "home")
        self.etcroot = os.path.join(self.root, "etcroot")
        self.bindir = os.path.join(self.root, "bin")
        self.state = os.path.join(self.root, "state")
        self.logs = os.path.join(self.root, "logs")
        self.gitconfig = os.path.join(self.root, "gitconfig")
        self.reset()

    def reset(self):
        for d in (self.home, self.etcroot, self.bindir, self.state, self.logs):
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d)
        if os.path.exists(self.gitconfig):
            os.remove(self.gitconfig)
        write(self.gitconfig, "")
        self._copy_real_files()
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
            "GIT_CONFIG_GLOBAL": self.gitconfig,
            "GIT_CONFIG_NOSYSTEM": "1",
            "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
            "LC_ALL": "C",
        })
        for key in ("RELOAD_RC", "CAMPAD_ALLOW_BIG_CHANGE",
                    "CAMPAD_TEST_ABORT_AFTER"):
            self.env.pop(key, None)

    def _copy(self, src, rel):
        dst = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)

    def _copy_real_files(self):
        for unit in UNITS:
            self._copy(os.path.join(REAL_HOME, ".config/systemd/user",
                                    unit + ".service"),
                       ".config/systemd/user/" + unit + ".service")
        for name in CAMPAD_SCRIPTS:
            self._copy(os.path.join(REAL_HOME, ".config/hypr/scripts", name),
                       ".config/hypr/scripts/" + name)
        for rel in HYPR_FILES + WAYBAR_FILES:
            self._copy(os.path.join(REAL_HOME, rel), rel)
        shutil.copytree(os.path.join(REAL_HOME, ARCHIVE),
                        os.path.join(self.home, ARCHIVE))
        for rel, real in REAL_ETC.items():
            dst = os.path.join(self.etcroot, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(real, dst)
        write(os.path.join(self.etcroot, "dev", "uinput"), "", 0o660)

    def _install_fakes(self):
        write(os.path.join(self.bindir, "systemctl"), """#!/bin/sh
printf '%s\\n' "$*" >> "$SYSTEMCTL_LOG"
case "$*" in
  "--user is-active --quiet "*) exit 3 ;;
  "--user is-enabled "*) printf 'disabled\\n'; exit 1 ;;
  "--user disable --now "*) exit 0 ;;
  "--user daemon-reload") exit 0 ;;
  "--user reset-failed "*) exit 0 ;;
  "--user reload waybar.service") exit 0 ;;
  *) exit 0 ;;
esac
""", 0o755)
        write(os.path.join(self.bindir, "hyprctl"), """#!/bin/sh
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
  configerrors) exit 0 ;;
  *) exit 0 ;;
esac
""", 0o755)
        write(os.path.join(self.bindir, "sudo"), """#!/bin/sh
printf '%s\\n' "$*" >> "$SUDO_LOG"
printf 'SUDO-RAN: %s\\n' "$*"
case "$1" in
  tee) shift; cat > "$1"; chmod 644 "$1" ;;
  rm)
    shift
    [ "${1:-}" = "-f" ] && shift
    for f in "$@"; do rm -f "$f"; done ;;
  cp|mkdir) exec "$@" ;;
esac
exit 0
""", 0o755)
        write(os.path.join(self.bindir, "pgrep"), """#!/bin/sh
printf '%s\\n' "$*" >> "$PGREP_LOG"
exit 1
""", 0o755)
        write(os.path.join(self.bindir, "dpkg"), """#!/bin/sh
printf '%s\\n' "$*" >> "$DPKG_LOG"
exit 1
""", 0o755)
        write(os.path.join(self.bindir, "journalctl"), """#!/bin/sh
printf '%s\\n' "$*" >> "$JOURNALCTL_LOG"
printf -- '-- waybar log line --\\n'
exit 0
""", 0o755)
        write(os.path.join(self.bindir, "id"), """#!/bin/sh
case "${1:-}" in
  -un) printf 'tester\\n' ;;
  -nG) printf 'tester input\\n' ;;
  *) printf 'uid=1000(tester) gid=1000(tester) groups=1000(tester),994(input)\\n' ;;
esac
""", 0o755)

    def run(self, script, *args, input_text="", extra_env=None, expect_rc=0):
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        out = subprocess.run(["/bin/sh", script] + list(args), env=env,
                             input=input_text, capture_output=True, text=True,
                             timeout=120, cwd=REPO)
        if expect_rc is not None and out.returncode != expect_rc:
            print("UNEXPECTED RC %s (wanted %s): %s %s" %
                  (out.returncode, expect_rc, script, " ".join(args)))
            print(out.stdout)
            print(out.stderr)
            raise SystemExit(1)
        return out

    def tree(self):
        return (snapshot(self.home), snapshot(self.etcroot))

    def backup_dirs(self):
        return sorted(n for n in os.listdir(self.home)
                      if n.startswith(BACKUP_PREFIXES))

    def close(self):
        self.tmp.cleanup()


def tree_diff(start, end, home_a, home_b):
    """Print differing files between two (home, etc) snapshot pairs."""
    diffs = 0
    for label, a, b in (("home", start[0], end[0]), ("etc", start[1], end[1])):
        for rel in sorted(set(a) | set(b)):
            if a.get(rel) == b.get(rel):
                continue
            diffs += 1
            print("DIFF %s/%s" % (label, rel))
            va, vb = a.get(rel), b.get(rel)
            if va is None or vb is None:
                print("  only in %s" % (label if va else label))
                continue
            if va[0] == "file" and vb[0] == "file":
                ta = va[2].decode("utf-8", "replace").splitlines()
                tb = vb[2].decode("utf-8", "replace").splitlines()
                print("  mode %o -> %o" % (va[1], vb[1]))
                for line in difflib.unified_diff(
                        ta, tb, fromfile="start/" + rel, tofile="end/" + rel,
                        lineterm=""):
                    print("  " + line)
            else:
                print("  %r -> %r" % (va[:2], vb[:2]))
    return diffs


def first_line(path, pattern):
    if not os.path.exists(path):
        return "absent"
    rx = re.compile(pattern)
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, line in enumerate(fh, 1):
            if rx.search(line):
                return "line %d" % n
    return "absent"


BLOCKS = (
    (".config/hypr/UserConfigs/UserKeybinds.conf", r"^##############$"),
    (".config/hypr/UserConfigs/UserSettings.conf", r"^# campad: clicks come"),
    (".config/waybar/UserModules", r'"custom/campad"\s*:'),
    (".config/waybar/configs/TOP-Default-Laptop", r'"custom/campad",'),
    (".config/waybar/style/Dark-Golden-Eclipse.css",
     r"/\* --- campad status module --- \*/"),
)


def show_positions(home, title):
    print("-- %s: campad block positions --" % title)
    pos = {}
    for rel, pat in BLOCKS:
        pos[rel] = first_line(os.path.join(home, rel), pat)
        print("  %-52s %s" % (rel, pos[rel]))
    return pos


def show_position_changes(start, end):
    print("-- campad block positions: start -> after round trip --")
    for rel, _pat in BLOCKS:
        print("  %-52s %s -> %s" % (rel, start[rel], end[rel]))


def main():
    print("REAL_HOME=%s" % REAL_HOME)
    print("REPO=%s" % REPO)
    h = Harness()

    # ---- (a) uninstall then install round trip ----
    print("\n===== (a) uninstall --apply --force --system, then install --apply --system =====")
    start = h.tree()
    start_pos = show_positions(h.home, "start")
    un_out = h.run(UNINSTALL, "--apply", "--yes", "--force", "--system",
                   input_text="yes\n")
    print("\n----- raw output: uninstall -----")
    print(un_out.stdout)
    un_backup = None
    for line in un_out.stdout.splitlines():
        if line.startswith("Backup folder (printed for restore): "):
            un_backup = line.split(": ", 1)[1]
    print("uninstall backup: %s" % un_backup)
    print("-- (d) Waybar files after uninstall vs archive originals --")
    for rel, bak in ((".config/waybar/UserModules", "UserModules.bak"),
                     (".config/waybar/configs/TOP-Default-Laptop",
                      "TOP-Default-Laptop.bak"),
                     (".config/waybar/style/Dark-Golden-Eclipse.css",
                      "Dark-Golden-Eclipse.css.bak")):
        cur = read_bytes(os.path.join(h.home, rel))
        orig = read_bytes(os.path.join(h.home, ARCHIVE, bak))
        print("  %-52s cmp %s" % (rel, "equal" if cur == orig else "DIFFER"))
    inst_out = h.run(INSTALL, "--apply", "--yes", "--system",
                     input_text="yes\n")
    print("\n----- raw output: install -----")
    print(inst_out.stdout)
    end = h.tree()
    print("\n-- (a) tree comparison start vs after round trip --")
    diffs = tree_diff(start, end, h.home, h.home)
    print("total differing entries: %d" % diffs)
    end_pos = show_positions(h.home, "after round trip")
    show_position_changes(start_pos, end_pos)

    # ---- (b) install twice ----
    print("\n===== (b) install twice =====")
    before = h.tree()
    before_backups = h.backup_dirs()
    b_out = h.run(INSTALL, "--apply", "--yes", "--system", input_text="")
    after = h.tree()
    print("second install rc=0, tree equal=%s, new backup folders=%s" % (
        before == after, sorted(set(h.backup_dirs()) - set(before_backups))))
    for line in b_out.stdout.splitlines():
        if line.startswith("Installed or changed by this run:") or \
                line.startswith("  - nothing") or line.startswith("Backup folder:"):
            print("  " + line)
    print("-- (b) tree comparison --")
    tree_diff(before, after, h.home, h.home)

    # ---- (e) restore from the uninstall backup after the round trip ----
    print("\n===== (e) restore from the uninstall backup after the round trip =====")
    res_out = h.run(UNINSTALL, "--restore", un_backup)
    print(res_out.stdout)
    restored = h.tree()
    print("-- (e) tree comparison start vs restored --")
    diffs = tree_diff(start, restored, h.home, h.home)
    print("total differing entries: %d, tree_equal=%s" % (diffs, start == restored))

    # ---- (c) uninstall twice ----
    print("\n===== (c) uninstall twice =====")
    h.reset()
    c_out1 = h.run(UNINSTALL, "--apply", "--yes", "--force", "--system",
                   input_text="yes\n")
    snap1 = h.tree()
    backups1 = h.backup_dirs()
    c_out2 = h.run(UNINSTALL, "--apply", "--yes", "--force", "--system",
                   input_text="")
    snap2 = h.tree()
    print("second uninstall rc=0, tree equal=%s, new backup folders=%s" % (
        snap1 == snap2, sorted(set(h.backup_dirs()) - set(backups1))))
    for line in c_out2.stdout.splitlines():
        if line.startswith("Removed or changed") or line.startswith("  - nothing") \
                or line.startswith("Backup folder:"):
            print("  " + line)
    tree_diff(snap1, snap2, h.home, h.home)

    # ---- (f) fault injection from step 2 ----
    print("\n===== (f) fault injection (step 2) =====")
    for script, args, input_text in (
            (UNINSTALL, ("--apply", "--yes", "--force", "--system"), "yes\n"),
            (INSTALL, ("--apply", "--yes", "--system"), "yes\n")):
        name = os.path.basename(script)

        def base():
            h.reset()
            if script is INSTALL:
                h.run(UNINSTALL, "--apply", "--yes", "--force", "--system",
                      input_text="yes\n")

        for point in FAULT_POINTS:
            base()
            h.run(script, *args, input_text=input_text)
            clean = h.tree()
            base()
            out = h.run(script, *args, input_text=input_text,
                        extra_env={"CAMPAD_TEST_ABORT_AFTER": point},
                        expect_rc=1)
            bp = [l for l in out.stdout.splitlines()
                  if l.startswith("Backup folder: ")]
            backup = bp[0].split(": ", 1)[1] if bp else ""
            recipe_ok = (
                "Run stopped early (exit 1)" in out.stdout
                and backup and os.path.isdir(backup)
                and ('sh "%s/uninstall.sh" --restore "%s"' %
                     (os.path.dirname(script), backup)) in out.stdout
                and "Re-run the same command to finish:" in out.stdout
                and ('sh "%s" %s' % (script, " ".join(args))) in out.stdout
            )
            h.run(script, *args, input_text=input_text)
            final = h.tree()
            print("%-12s point=%-13s abort_rc=1 recipe_ok=%s rerun_rc=0 equal_to_clean=%s" %
                  (name, point, recipe_ok, final == clean))
            if not recipe_ok or final != clean:
                print(out.stdout)
                tree_diff(clean, final, h.home, h.home)
                raise SystemExit(1)

    h.close()
    print("\nREHEARSAL_DONE")


if __name__ == "__main__":
    main()
