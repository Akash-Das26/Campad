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
| `--purge-backups` | Also delete campad `.bak-*` backups (backed up first). |
| `--force` | Delete campad scripts and unit files even when they differ from the repo copy or the unit example with paths filled in. |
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
   `~/campad-uninstall-backup-DATE` (mode 700, outside `~/.local/share/campad`)
   and writes a `MANIFEST` with the sha256 and path of each original file.
   `--purge-data` never touches this folder. The path is printed at the end.
4. Removes the four unit files and the five campad scripts only if they are
   identical to the repo copy (or the unit example with the checkout path
   filled in). A modified file is reported and skipped unless `--force`.
   Then runs `systemctl --user daemon-reload` and `reset-failed`.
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
   A different file is reported and skipped. It then runs
   `sudo udevadm control --reload-rules` and
   `sudo udevadm trigger --name-match=uinput`, and shows `ls -l /dev/uinput`.
   Each `sudo` command is shown before it runs, after one confirmation.
8. `--purge-data` prints sizes and counts, asks you to type `campad`, then
   deletes `~/.local/share/campad` and `~/.cache/campad`.
9. `--remove-venv` deletes the repo's `.venv`.
10. `--dev-extras` removes the development extras after its own confirmation.
11. Verification pass: no campad unit files or enabled units, no campad bind
    in `hyprctl binds`, no `campad-virtual-touchpad` device, no campad lines
    in the edited files, no `custom/campad` in the Waybar files, no campad
    udev or modules-load file with `--system`, plus a summary and the list of
    manual steps still left.

Running `--apply` twice changes nothing the second time: absent items are
reported as already gone and no new backup folder is made.

## Report only, never modified

- `~/.config/hypr/configs/SystemSettings.conf`: the gesture lines 108-112 were
  there before campad. The script reports whether each line is active and
  lists leftover `SystemSettings.conf.bak-campad-trial*` files.
- The development extras are reported without `--dev-extras`.

## Never automatic: do these by hand

The script prints these commands and the risk but never runs them:

```bash
sudo gpasswd -d USER input     # only if you are in the input group
sudo rmmod uinput              # other tools may use it
sudo apt remove libinput-tools # only if dpkg says it is installed
sudo apt remove v4l-utils      # only if dpkg says it is installed
```

Replace `USER` with your user name. The udev package lines appear only for
packages that `dpkg -s` reports as installed.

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

Defaults call the real commands. Tests live in `tests/test_uninstall.py` and
run with `scripts/run_tests.sh`.
