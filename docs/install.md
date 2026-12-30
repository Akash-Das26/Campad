# Install

`scripts/install.sh` adds the campad files on this machine: the four systemd
user units, the Hyprland scripts, the campaign lines in the Hyprland and Waybar
files, and optionally the system udev and modules-load files. It is POSIX `sh`.
It never starts a campad unit, never enables a unit at login, never kills a
process, and never calls `sudo` in a dry run. It is the mirror of
[scripts/uninstall.sh](uninstall.md).

Dry run is the default. A dry run prints what would change and changes
nothing: it calls no `sudo`, no mutating `systemctl` or `hyprctl` command, and
creates no backup folder or temp file.

## Commands

```bash
scripts/install.sh --dry-run              # show what would change (read-only)
scripts/install.sh --apply                # user-level install (asks: type install)
scripts/install.sh --apply --system       # also write the system files (asks: type yes)
scripts/install.sh --apply --venv         # also create the repo .venv and pip install
scripts/install.sh --apply --force        # replace conflicting files after backup
scripts/install.sh --restore FOLDER       # not here: use uninstall.sh --restore FOLDER
```

## Options

| Option | Effect |
| ------ | ------ |
| `--dry-run` | Default. Print the plan and change nothing. Never calls `sudo`. |
| `--apply` | Apply the user-level install. Requires typing `install` unless `--yes`. |
| `--system` | With `--apply`, also write `/etc/udev/rules.d/60-campad-uinput.rules` and `/etc/modules-load.d/uinput.conf`, reload the udev rules and show `ls -l /dev/uinput`. Shows each `sudo` command first and asks once (type `yes`). |
| `--venv` | With `--apply`, run `python3 -m venv .venv` and `.venv/bin/pip install -r requirements.txt` (pip needs network). Without it the virtualenv is only reported. |
| `--force` | With `--apply`, replace existing scripts, unit files or system files that differ from the repo copy or the documented content after copying them to the backup folder. Without it a conflict refuses with code 2 and changes nothing. |
| `--yes` | Skip the `install` prompt for `--apply`. |
| `--help` | Show usage. |

Exit codes: `0` ok or nothing to do; `1` error; `2` refused (a conflicting
existing file, unexpected config content, or a `campad.py` process running).

## What it does, in order

1. Refuses with code 2 if a `campad.py` process is running; it never kills it.
2. Plans every change and refuses with code 2 before changing anything when:
   a script or unit exists with different content (unless `--force`), a system
   file exists with different content (unless `--force`), a config file has
   campad lines that do not match the expected block, or it is missing the
   anchor used for insertion.
3. With `--apply`, asks to type `install`, and with `--system` asks once to
   type `yes` for the system commands shown above.
4. Copies each existing file it will change into
   `~/campad-install-backup-YYYYMMDD-HHMMSS` (mode 700) and writes a `MANIFEST`
   with the sha256 and original absolute path (`# original: <path>` and
   `<sha256>  files/<path without the leading slash>`). The same layout as the
   uninstall backup, so `scripts/uninstall.sh --restore FOLDER` can restore it.
   The dry run prints the real backup path it would create.
5. Installs the four unit files from `systemd/*.service.example` into
   `~/.config/systemd/user/`, with `/path/to/Campad` replaced by the checkout
   path and the `# Replace ... with the checkout location.` comment removed,
   then runs `systemctl --user daemon-reload`.
6. Copies the five scripts (`campad-toggle.sh`, `campad-mark.sh`,
   `campad-menu.sh`, `campad-modes.sh`, `campad-status.sh`) into
   `~/.config/hypr/scripts/` (mode 755).
7. Edits the Hyprland and Waybar files surgically:
   - `~/.config/hypr/UserConfigs/UserKeybinds.conf`: appends the campad banner,
     comment and `SUPER+SHIFT+P` menu bind.
   - `~/.config/hypr/UserConfigs/UserSettings.conf`: appends the two comments,
     `tap-to-click = false` and `sensitivity = 0.3`.
   - `~/.config/waybar/UserModules`: inserts the `"custom/campad"` module
     object before the closing `}`.
   - `~/.config/waybar/configs/TOP-Default-Laptop`: inserts `"custom/campad",`
     after `"tray",` in `modules-right`.
   - `~/.config/waybar/style/Dark-Golden-Eclipse.css`: appends the campad CSS
     block.

   A block that is already present exactly once is left alone. After editing,
   the Waybar JSONC files are validated with comment and trailing-comma
   stripping; on failure the file is restored from the backup folder and the
   script exits 1. If any block is present but does not match the expected
   block, the file is refused with code 2 and nothing is changed.
8. Runs `hyprctl reload`, requires `hyprctl configerrors` to be empty, reloads
   Waybar with `systemctl --user reload waybar.service` and shows the last
   journal lines. Reloads run only when something changed.
9. With `--system`: writes the udev rule and the modules-load file through
   `sudo tee` (each command shown first), then runs
   `sudo udevadm control --reload-rules` and
   `sudo udevadm trigger --name-match=uinput`, and shows `ls -l /dev/uinput`.
10. With `--venv`: runs `python3 -m venv .venv` and
    `.venv/bin/pip install -r requirements.txt` (shown before running).
11. Verification pass: all four units present, all five scripts present and
    executable, every campad block present exactly once, both Waybar files
    valid JSONC, and with `--system` the udev and modules-load content match.
12. Summary, the manual steps left, and the backup folder with the restore
    command.

Running `--apply` twice changes nothing the second time: present items are
reported as already installed and no new backup folder is made.

## If a run stops early

When `--apply` exits non-zero after the backup folder exists (an error, a
failed check, or an interrupted run), an exit trap prints the backup folder
path, the exact restore command with that real path, and the command to re-run
to finish. A Waybar file that fails the JSONC check is restored from the backup
(if the file existed) or removed (if it was new) before the exit. Missing
services or a Waybar that is not running become warnings in the summary, not
aborts. Restore the previous files with:

```sh
sh scripts/uninstall.sh --restore ~/campad-install-backup-YYYYMMDD-HHMMSS
```

Then run the same `--apply` command again. If the first run already installed
some items, the second run installs the rest and the final tree matches a clean
run.

## Several backup folders

`--restore FOLDER` checks every `~/campad-uninstall-backup-*` and
`~/campad-install-backup-*` folder in `$HOME`. When another folder holds the
same original path with a different sha256, it prints a warning that names both
folders and gives the restore order: newest first, oldest last. The oldest copy
is the original. Restore the newest folder first and the oldest last.

## Never automatic: do these by hand

The script prints these commands and never runs them:

```bash
sudo usermod -aG USER input   # only when USER is not in the input group; log out and back in after
sudo modprobe uinput          # only when /dev/uinput is absent
python3 -m venv "$REPO/.venv" # only when .venv is missing and --venv was not given
"$REPO/.venv/bin/pip" install -r "$REPO/requirements.txt"
```

The printed `usermod` line uses the real user name from `id -un`.

## Undo

Install backups use the same `MANIFEST` layout as the uninstall backup.
Restore an install backup with:

```bash
sh scripts/uninstall.sh --restore ~/campad-install-backup-YYYYMMDD-HHMMSS
```

To remove campad: `scripts/uninstall.sh --apply` (see
[docs/uninstall.md](uninstall.md)).

## Test hooks (environment)

The script respects `HOME` everywhere and accepts these overrides for the
offline tests:

| Variable | Default | Use |
| -------- | ------- | --- |
| `CAMPAD_ETC_ROOT` | `/` | Prefix for `/etc/...` and `/dev/uinput`. |
| `CAMPAD_SYSTEMCTL` | `systemctl` | `systemctl` command. |
| `CAMPAD_HYPRCTL` | `hyprctl` | `hyprctl` command. |
| `CAMPAD_SUDO` | `sudo` | `sudo` command. |
| `CAMPAD_PGREP` | `pgrep` | `pgrep` command. |
| `CAMPAD_PYTHON` | `python3` | Python used by `--venv`. |
| `CAMPAD_TEST_ABORT_AFTER` | unset | Test-only fault injection: exit 1 after the named step (`units`, `scripts`, `keybinds`, `settings`, `wmod`, `wlayout`, `wcss`, `waybar-reload`). |

Defaults call the real commands. Tests live in `tests/test_install.py` and run
with `scripts/run_tests.sh`.
