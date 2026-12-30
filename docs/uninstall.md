# Uninstall

`scripts/uninstall.sh` reverses the campad changes on this machine. It is
POSIX `sh`, uses no network, never starts a campad unit, never moves the
pointer, and never kills a process it did not start.

Dry run is the default. A dry run prints what would change and changes
nothing: it calls no `sudo`, no mutating `systemctl` or `hyprctl` command, and
creates no backup folder or temp file.

## Commands

```bash
scripts/uninstall.sh --dry-run              # show what would change (read-only)
scripts/uninstall.sh --apply                # user-level uninstall (asks: type uninstall)
scripts/uninstall.sh --apply --system       # also remove the system files (asks: type yes)
scripts/uninstall.sh --apply --purge-data   # also delete user data (asks: type campad)
scripts/uninstall.sh --apply --remove-venv  # also remove the repo .venv
scripts/uninstall.sh --apply --dev-extras   # also remove development extras (asks: type dev-extras)
scripts/uninstall.sh --apply --purge-backups # also delete campad .bak-* backups
scripts/uninstall.sh --restore ~/campad-uninstall-backup-YYYYMMDD-HHMMSS
```

## Options

| Option | Effect |
| ------ | ------ |
| `--dry-run` | Default. Print the plan and change nothing. Never calls `sudo`. |
| `--apply` | Apply the user-level tier. Requires typing `uninstall` unless `--yes`. |
| `--system` | With `--apply`, also remove the system files. Shows each `sudo` command first and asks once (type `yes`). |
| `--purge-data` | Also delete `~/.local/share/campad` and `~/.cache/campad`. Prints sizes and asks you to type `campad`. Never deletes the uninstall backup folder. |
| `--remove-venv` | Remove the repo's `.venv` directory. |
| `--dev-extras` | Include the development extras after a separate confirmation (type `dev-extras`): `git config --global init.templateDir`, `~/.config/git/template`, `~/.config/git/hooks`, `~/.AGENTS.md`. Without it they are only reported. |
| `--purge-backups` | Also delete campad `.bak-*` backups (backed up first). The dry run lists the files without deleting them. |
| `--force` | With `--apply`, delete campad scripts and unit files even when they differ from the repo copy or the unit example (with the placeholder comment removed and paths filled in). The files are first copied to the backup folder and then deleted. `--force` never replaces a file with the repo copy. |
| `--restore FOLDER` | Restore the files from an uninstall backup folder: verify each file's sha256 against `MANIFEST`, create parent directories, copy back with `cp -p` (using `sudo` only for paths outside `HOME` that are not writable), then print the reload commands. |
| `--yes` | Skip the `uninstall` prompt for `--apply`. |
| `--help` | Show usage. |

Exit codes: `0` ok or nothing to do; `1` error; `2` refused (unexpected file
content or a campad.py process still running).

## What it does, in order

1. Refuses with code 2 if a `campad.py` process is running; it prints the
   process and never kills it.
2. Stops and disables the four units
   (`campad`, `campad-full`, `campad-fullnoclick`, `campad-pointer`) with
   `systemctl --user disable --now` only when a unit is active or enabled.
   It then verifies that `campad-virtual-touchpad` is gone from
   `hyprctl devices`.
3. Before changing anything, copies every file it will modify or delete into
   `~/campad-uninstall-backup-YYYYMMDD-HHMMSS` (mode 700, outside
   `~/.local/share/campad`) and writes a `MANIFEST` with the sha256 and
   original absolute path of each file. Backup layout: `MANIFEST` has one
   `# original: <absolute path>` line and one
   `<sha256>  files/<path without the leading slash>` line per file; the copy
   is at `<backup folder>/files/<path without the leading slash>`. Verify with
   `cd <backup folder> && sha256sum -c MANIFEST`.
   `--purge-data` never touches this folder. The real path is printed in the
   dry run and at the end, together with a copy-pasteable restore recipe with
   the real folder path baked in.
4. Removes the four unit files and the five campad scripts only if they are
   identical to the repo copy or to the unit example normalised the same way
   on both sides (the `# Replace ... with the checkout location.` comment
   line is removed and `/path/to/Campad` is replaced by the checkout path).
   The older self-contained `campad-toggle.sh` handles all four modes and
   hard-codes the unit list; the repo copy sources `campad-modes.sh` and has
   the same four modes. SUPER+SHIFT+P calls `campad-menu.sh`, not the toggle.
   A modified file is reported and skipped unless `--force`; `--force` backs
   up the file and then deletes it. It never replaces a file with the repo
   copy. Then runs `systemctl --user daemon-reload` and `reset-failed`.
5. Edits the Hyprland and Waybar files surgically (not by restoring backups):
   - `~/.config/hypr/UserConfigs/UserKeybinds.conf`: the campad banner lines,
     comment and the `SUPER+SHIFT+P` menu bind.
   - `~/.config/hypr/UserConfigs/UserSettings.conf`: the two comments and the
     `tap-to-click = false` and `sensitivity = 0.3` lines.
   - `~/.config/waybar/UserModules`: the `"custom/campad"` module object.
   - `~/.config/waybar/configs/TOP-Default-Laptop`: the `"custom/campad",`
     layout entry.
   - `~/.config/waybar/style/Dark-Golden-Eclipse.css`: the campad CSS block.

   The exact lines to remove are compared with the earliest existing backup
   (the diff is shown) and must match exactly once. Any difference refuses
   that file with code 2 and leaves everything untouched. The Waybar JSONC
   files are validated after the edit with comment and trailing-comma
   stripping; on failure the file is restored from the new backup and the
   script exits 1.
6. Runs `hyprctl reload` and requires `hyprctl configerrors` to be empty;
   reloads Waybar with `systemctl --user reload waybar.service` and shows the
   last journal lines. On a failed check it prints how to restore from the
   backup folder.
7. With `--system`: removes `/etc/udev/rules.d/60-campad-uinput.rules` only
   if its content is exactly the documented rule line, and
   `/etc/modules-load.d/uinput.conf` only if its content is exactly `uinput`.
   A different file is refused (skipped) and kept. It then runs
   `sudo udevadm control --reload-rules` and
   `sudo udevadm trigger --name-match=uinput`, and shows `ls -l /dev/uinput`.
   Each `sudo` command is shown before it runs, after one confirmation.
8. `--purge-data` prints sizes and counts, asks you to type `campad`, then
   deletes `~/.local/share/campad` and `~/.cache/campad`.
9. `--remove-venv` deletes the repo's `.venv`.
10. `--dev-extras` removes the development extras after its own confirmation.
11. At the end `--apply` prints the restore recipe: a copy-pasteable
    `sh <checkout>/scripts/uninstall.sh --restore <real backup folder>`
    command plus `hyprctl reload`, `systemctl --user daemon-reload` and
    `systemctl --user reload waybar.service`. `--restore FOLDER` verifies
    every backup copy against the `MANIFEST` sha256 before copying anything; a
    mismatch aborts with code 1 and copies no file.
12. Verification pass: no campad unit files or enabled units, no campad bind
    in `hyprctl binds`, no `campad-virtual-touchpad` device, no campad lines
    in the edited files, no `custom/campad` in the Waybar files, no campad
    udev or modules-load file with `--system`, plus a summary and the list of
    manual steps still left.

Running `--apply` twice changes nothing the second time: absent items are
reported as already gone and no new backup folder is made.

## If a run stops early

When `--apply` exits non-zero after the backup folder exists (an error, a
failed check, or an interrupted run), an exit trap prints the backup folder
path, the exact restore command with that real path, and the command to re-run
to finish. A Waybar file that fails the JSONC check is restored from the backup
before the exit. Missing units or a Waybar that is not running become warnings
in the summary, not aborts. Restore with:

```sh
sh scripts/uninstall.sh --restore ~/campad-uninstall-backup-YYYYMMDD-HHMMSS
```

Then run the same `--apply` command again. If the first run already removed
some files, the second run removes the rest and the final tree matches a clean
run.

## Several backup folders

`--restore FOLDER` checks every `~/campad-uninstall-backup-*` and
`~/campad-install-backup-*` folder in `$HOME`. When another folder holds the
same original path with a different sha256, it prints a warning that names both
folders and gives the restore order: newest first, oldest last. The oldest copy
is the original. Restore the newest folder first and the oldest last.

## Report only, never modified

- `~/.config/hypr/configs/SystemSettings.conf`: the gesture lines 108-112 were
  there before campad. The script reports whether each line is active and
  lists leftover `SystemSettings.conf.bak-campad-trial*` files.
- The development extras are reported without `--dev-extras`.
- Other virtualenvs in `HOME` that contain `mediapipe` or `evdev` are
  reported with their size and a `rm -rf` command; the script never runs it.

## Never automatic: do these by hand

The script prints these commands and the risk but never runs them:

```bash
sudo gpasswd -d USER input     # only if you are in the input group
sudo rmmod uinput              # other tools may use it
sudo apt remove libinput-tools # only if dpkg says it is installed
sudo apt remove v4l-utils      # only if dpkg says it is installed
```

The script prints the real user name from `id -un` in place of `USER`. The
package lines appear only for packages that `dpkg -s` reports as installed.
These commands are only printed; they are never executed, and they never
appear in the `sudo` log.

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
| `CAMPAD_DPKG` | `dpkg` | `dpkg` command. |
| `CAMPAD_TEST_ABORT_AFTER` | unset | Test-only fault injection: exit 1 after the named step (`units`, `scripts`, `keybinds`, `settings`, `wmod`, `wlayout`, `wcss`, `waybar-reload`). |

Defaults call the real commands. Tests live in `tests/test_uninstall.py` and
run with `scripts/run_tests.sh`.
