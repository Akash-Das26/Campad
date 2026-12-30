#!/bin/sh
# campad uninstaller. POSIX sh, offline. See docs/uninstall.md.
# Dry run by default: prints what would change and changes nothing.
# Never starts a campad unit and never kills processes it did not start.

set -u

usage() {
    cat <<'EOF'
Usage: scripts/uninstall.sh [OPTIONS]

Reverses the campad changes on this machine. Dry run by default.

Options:
  --dry-run        Print what would change and change nothing (default).
                   Never calls sudo or modifies any file.
  --apply          Apply the user-level uninstall. Asks to type "uninstall"
                   at a prompt unless --yes is given.
  --system         With --apply, also remove the system files and reload udev.
                   Shows each sudo command first and asks once for confirmation.
  --purge-data     Also delete ~/.local/share/campad and ~/.cache/campad after
                   printing sizes and asking to type the folder name "campad".
                   Never deletes the uninstall backup folder.
  --remove-venv    Remove the repo's .venv directory.
  --dev-extras     Also remove the development extras (git init.templateDir,
                   ~/.config/git/template, ~/.config/git/hooks, ~/.AGENTS.md)
                   after a separate confirmation. Without it they are reported.
  --purge-backups  Also delete campad .bak-* backups (after backing them up).
                   The dry run lists the files it would delete.
  --force          With --apply, delete campad scripts and unit files even when
                   they differ from the repo copy or the unit example with the
                   placeholder comment removed and paths filled in. They are
                   backed up first and then deleted, never replaced.
  --restore FOLDER Restore the files from a campad uninstall backup folder.
                   Verifies each file with the MANIFEST sha256, copies it back
                   with cp -p, then prints the reload commands.
  --yes            Skip the "uninstall" prompt for --apply.
  --help           Show this help.

Exit codes: 0 ok or nothing to do; 1 error; 2 refused (unexpected file
content or a campad.py process still running).
EOF
}

ORIG_ARGS=
for orig_a in "$@"; do
    case "$orig_a" in
        ''|*[!A-Za-z0-9_./:=+-]*) ORIG_ARGS="$ORIG_ARGS \"$orig_a\"" ;;
        *) ORIG_ARGS="$ORIG_ARGS $orig_a" ;;
    esac
done

APPLY=0
SYSTEM=0
PURGE_DATA=0
REMOVE_VENV=0
DEV_EXTRAS=0
FORCE=0
PURGE_BACKUPS=0
ASSUME_YES=0
RESTORE_DIR=

while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) APPLY=0 ;;
        --apply) APPLY=1 ;;
        --system) SYSTEM=1 ;;
        --purge-data) PURGE_DATA=1 ;;
        --remove-venv) REMOVE_VENV=1 ;;
        --dev-extras) DEV_EXTRAS=1 ;;
        --purge-backups) PURGE_BACKUPS=1 ;;
        --force) FORCE=1 ;;
        --restore)
            shift
            if [ $# -eq 0 ] || [ -z "$1" ]; then
                printf 'error: --restore needs a backup folder\n' >&2
                exit 1
            fi
            RESTORE_DIR=$1
            ;;
        --yes) ASSUME_YES=1 ;;
        --help|-h) usage; exit 0 ;;
        *)
            printf 'unknown option: %s\n' "$1" >&2
            usage >&2
            exit 1
            ;;
    esac
    shift
done

case "$0" in
    */*) script_dir=${0%/*} ;;
    *) script_dir=. ;;
esac
SCRIPT_DIR=$(CDPATH= cd -- "$script_dir" && pwd) || exit 1
REPO=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd) || exit 1
RERUN_CMD="sh \"$SCRIPT_DIR/uninstall.sh\"$ORIG_ARGS"
BACKUP_DIR=
BACKUP_CREATED=0
WARN_LIST=
add_warn() {
    if [ -z "$WARN_LIST" ]; then
        WARN_LIST=$1
    else
        WARN_LIST="$WARN_LIST
$1"
    fi
}
on_exit() {
    oe_rc=$?
    if [ "$oe_rc" -ne 0 ] && [ "$BACKUP_CREATED" -eq 1 ] && [ -n "$BACKUP_DIR" ]; then
        printf '\n== Run stopped early (exit %s) ==\n' "$oe_rc"
        printf 'Backup folder: %s\n' "$BACKUP_DIR"
        printf 'Restore the previous files with:\n'
        printf '  sh "%s/uninstall.sh" --restore "%s"\n' "$SCRIPT_DIR" "$BACKUP_DIR"
        printf 'Re-run the same command to finish:\n'
        printf '  %s\n' "$RERUN_CMD"
    fi
}
trap on_exit EXIT

if [ -z "${HOME:-}" ] || [ ! -d "$HOME" ]; then
    printf 'error: HOME is not set or is not a directory\n' >&2
    exit 1
fi

SYSTEMCTL=${CAMPAD_SYSTEMCTL:-systemctl}
HYPRCTL=${CAMPAD_HYPRCTL:-hyprctl}
SUDO=${CAMPAD_SUDO:-sudo}
PGREP=${CAMPAD_PGREP:-pgrep}
DPKG=${CAMPAD_DPKG:-dpkg}
ETC_ROOT=${CAMPAD_ETC_ROOT:-/}
if [ "$ETC_ROOT" = "/" ]; then
    ETC_PREFIX=
else
    ETC_PREFIX=${ETC_ROOT%/}
fi

UNITS="campad campad-full campad-fullnoclick campad-pointer"
DEVICE_NAME="campad-virtual-touchpad"
UDEV_RULE='KERNEL=="uinput", SUBSYSTEM=="misc", GROUP="input", MODE="0660"'

HYPR_DIR="$HOME/.config/hypr"
USER_CONF="$HYPR_DIR/UserConfigs"
CONFIGS_DIR="$HYPR_DIR/configs"
KEYBINDS="$USER_CONF/UserKeybinds.conf"
SETTINGS="$USER_CONF/UserSettings.conf"
HYPR_SCRIPTS="$HYPR_DIR/scripts"
SYSTEMD_USER="$HOME/.config/systemd/user"
WAYBAR="$HOME/.config/waybar"
WMOD="$WAYBAR/UserModules"
WLAYOUT="$WAYBAR/configs/TOP-Default-Laptop"
WCSS="$WAYBAR/style/Dark-Golden-Eclipse.css"
ARCHIVE="$HOME/.local/share/campad/archive_2026-12-27"
DATA_DIR="$HOME/.local/share/campad"
CACHE_DIR="$HOME/.cache/campad"
UDEV_FILE="$ETC_PREFIX/etc/udev/rules.d/60-campad-uinput.rules"
MODLOAD_FILE="$ETC_PREFIX/etc/modules-load.d/uinput.conf"
DEV_UINPUT="$ETC_PREFIX/dev/uinput"
GIT_TEMPLATE="$HOME/.config/git/template"
GIT_HOOKS="$HOME/.config/git/hooks"
AGENTS_FILE="$HOME/.AGENTS.md"

CAMPAD_SCRIPTS="campad-toggle.sh campad-mark.sh campad-menu.sh campad-modes.sh campad-status.sh"

say() { printf '%s\n' "$*"; }
info() { printf '  %s\n' "$*"; }
section() { printf '\n== %s ==\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

maybe_test_abort() {
    if [ "${CAMPAD_TEST_ABORT_AFTER:-}" = "$1" ]; then
        say "TEST: aborting after $1"
        exit 1
    fi
}

is_missing_unit_error() {
    printf '%s' "$1" | grep -qi -e 'not loaded' -e 'not found' -e 'not running' -e 'no such file' -e 'not active'
}

# Run a systemctl command that is harmless when the unit is not loaded or the
# service is not running. Missing-unit messages become warnings; any other
# failure returns 1 so the caller can treat it as fatal.
systemctl_soft() {
    cs_desc=$1
    shift
    cs_out=$("$SYSTEMCTL" "$@" 2>&1)
    cs_rc=$?
    if [ "$cs_rc" -eq 0 ]; then
        return 0
    fi
    if is_missing_unit_error "$cs_out"; then
        [ -n "$cs_out" ] || cs_out="unit not loaded"
        say "warning: $cs_desc: $cs_out (ignored)"
        add_warn "$cs_desc ignored: $cs_out"
        return 0
    fi
    [ -n "$cs_out" ] && say "error: $cs_desc: $cs_out"
    return 1
}

ANSWER=
prompt_read() {
    printf '%s' "$1"
    ANSWER=
    IFS= read -r ANSWER || ANSWER=
    printf '\n'
}

verb() {
    if [ "$APPLY" -eq 1 ]; then
        printf 'will %s\n' "$*"
    else
        printf 'would %s\n' "$*"
    fi
}

REMOVED_LIST=
SKIPPED_LIST=
add_removed() {
    if [ -z "$REMOVED_LIST" ]; then
        REMOVED_LIST=$1
    else
        REMOVED_LIST="$REMOVED_LIST
$1"
    fi
}
add_skipped() {
    if [ -z "$SKIPPED_LIST" ]; then
        SKIPPED_LIST=$1
    else
        SKIPPED_LIST="$SKIPPED_LIST
$1"
    fi
}

# Expected exact campad blocks (lines installed by campad).
KEYBINDS_BLOCK='##############
#  campad    #
##############
# SUPER+P is already taken (pseudo-tile), so the campad menu lives on SUPER+SHIFT+P
bindd = SUPER SHIFT, P, Campad mode menu, exec, $scriptsDir/campad-menu.sh'

SETTINGS_BLOCK='# campad: clicks come from the thumb+index pinch, never from taps
device[campad-virtual-touchpad]:tap-to-click = false
# campad: pointer gain, measured 1.8x at 0.3 (probes.md); remove to revert
device[campad-virtual-touchpad]:sensitivity = 0.3'

WMOD_BLOCK='  "custom/campad": {
    "return-type": "json",
    "exec": "$HOME/.config/hypr/scripts/campad-status.sh",
    "interval": 1,
    "format": "{}",
    "on-click": "$HOME/.config/hypr/scripts/campad-menu.sh",
    "on-click-right": "systemctl --user stop campad campad-full campad-fullnoclick campad-pointer",
    "tooltip": true,
    "escape": false
  }
'

WLAYOUT_BLOCK=$(printf '\t"custom/campad",')

WCSS_BLOCK='
/* --- campad status module --- */
#custom-campad {
  color: #fcba03;
  padding-top: 3px;
  padding-bottom: 3px;
  padding-right: 6px;
  padding-left: 6px;
}

#custom-campad.off {
  padding: 0;
  margin: 0;
  min-width: 0;
  opacity: 0;
}

#custom-campad.active {
  color: cyan;
  background: rgba(137, 180, 250, 0.25);
  border-radius: 8px;
}'

# ---------- block helpers ----------

block_count() {
    CAMPAD_BLOCK="$2" CAMPAD_BLOCK_N="$3" awk '
        BEGIN {
            n = ENVIRON["CAMPAD_BLOCK_N"] + 0
            split(ENVIRON["CAMPAD_BLOCK"], want, "\n")
            count = 0
        }
        { line[NR] = $0 }
        END {
            for (i = 1; i + n - 1 <= NR; i++) {
                ok = 1
                for (j = 1; j <= n; j++) {
                    if (line[i + j - 1] != want[j]) { ok = 0; break }
                }
                if (ok) count++
            }
            print count
        }' "$1"
}

block_remove_into() {
    # Remove the first exact block occurrence; write exact bytes to $4.
    br_ends_nl=1
    if [ -n "$(tail -c 1 "$1" 2>/dev/null)" ]; then
        br_ends_nl=0
    fi
    CAMPAD_BLOCK="$2" CAMPAD_BLOCK_N="$3" CAMPAD_ENDS_NL="$br_ends_nl" awk '
        BEGIN {
            n = ENVIRON["CAMPAD_BLOCK_N"] + 0
            split(ENVIRON["CAMPAD_BLOCK"], want, "\n")
        }
        { line[NR] = $0 }
        END {
            removed = 0
            k = 0
            for (i = 1; i <= NR; i++) {
                if (!removed && i + n - 1 <= NR) {
                    ok = 1
                    for (j = 1; j <= n; j++) {
                        if (line[i + j - 1] != want[j]) { ok = 0; break }
                    }
                    if (ok) { i += n - 1; removed = 1; continue }
                }
                out[++k] = line[i]
            }
            for (i = 1; i <= k; i++) {
                if (i < k || ENVIRON["CAMPAD_ENDS_NL"] == "1") {
                    printf "%s\n", out[i]
                } else {
                    printf "%s", out[i]
                }
            }
        }' "$1" > "$4"
}

show_block() {
    printf '%s\n' "$1" | sed 's/^/    | /'
}

report_mismatch() {
    rm_file=$1
    rm_block=$2
    say "  expected lines to remove (exact, once):"
    show_block "$rm_block"
    say "  current lines that mention campad:"
    grep -n -i campad "$rm_file" 2>/dev/null | sed 's/^/    | /' || true
    printf '%s\n' "$rm_block" | while IFS= read -r rm_line; do
        [ -n "$rm_line" ] || continue
        rm_c=$(grep -F -x -c -- "$rm_line" "$rm_file" 2>/dev/null || true)
        if [ "${rm_c:-0}" -eq 0 ]; then
            say "  line differs or is missing: $rm_line"
        fi
    done
}

jsonc_check() {
    python3 - "$1" <<'PY'
import json
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as fh:
    text = fh.read()

def strip_comments(s):
    out = []
    i = 0
    n = len(s)
    in_str = False
    esc = False
    while i < n:
        c = s[i]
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
        if c == "/" and i + 1 < n and s[i + 1] == "/":
            while i < n and s[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "*":
            i += 2
            while i + 1 < n and not (s[i] == "*" and s[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)

def strip_trailing_commas(s):
    out = []
    i = 0
    n = len(s)
    in_str = False
    esc = False
    while i < n:
        c = s[i]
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
        if c == ",":
            j = i + 1
            while j < n and s[j] in " \t\r\n":
                j += 1
            if j < n and s[j] in "}]":
                i += 1
                continue
        out.append(c)
        i += 1
    return "".join(out)

json.loads(strip_trailing_commas(strip_comments(text)))
PY
}

earliest_backup() {
    ls -1tr "$1/$2".bak-* 2>/dev/null | head -n 1 || true
}

# ---------- command wrappers ----------

unit_is_active() {
    "$SYSTEMCTL" --user is-active --quiet "$1" >/dev/null 2>&1
}

unit_is_enabled() {
    uie_out=$("$SYSTEMCTL" --user is-enabled "$1" 2>/dev/null) || true
    case "$uie_out" in
        enabled*) return 0 ;;
        *) return 1 ;;
    esac
}

device_present() {
    "$HYPRCTL" devices 2>/dev/null | grep -q -i "$DEVICE_NAME"
}

config_should_edit() {
    [ -f "$1" ] && [ "$(block_count "$1" "$2" "$3")" -eq 1 ]
}

script_action() {
    sa_name=$1
    sa_inst="$HYPR_SCRIPTS/$sa_name"
    if [ ! -e "$sa_inst" ]; then
        printf 'absent\n'
        return 0
    fi
    if [ -f "$REPO/scripts/$sa_name" ] && cmp -s "$sa_inst" "$REPO/scripts/$sa_name"; then
        printf 'delete\n'
        return 0
    fi
    if [ "$FORCE" -eq 1 ]; then
        printf 'delete\n'
    else
        printf 'skip\n'
    fi
}

# Installed units may keep the "# Replace ... with the checkout location."
# comment line or may not. Normalise both sides the same way: delete that
# placeholder comment line and fill in the checkout path.
unit_matches_example() {
    ume_example=$1
    ume_installed=$2
    awk -v repo="$REPO" '
        function norm(s,   l) {
            l = s
            gsub(/\/path\/to\/Campad/, repo, l)
            return l
        }
        FILENAME == ARGV[1] {
            l = norm($0)
            if (l ~ /^# Replace .* with the checkout location\.$/) next
            n++; a[n] = l
            next
        }
        {
            l = norm($0)
            if (l ~ /^# Replace .* with the checkout location\.$/) next
            m++; b[m] = l
        }
        END {
            if (n != m) exit 1
            for (i = 1; i <= n; i++) {
                if (a[i] != b[i]) exit 1
            }
            exit 0
        }' "$ume_example" "$ume_installed"
}

unit_action() {
    ua_unit=$1
    ua_path="$SYSTEMD_USER/$ua_unit.service"
    if [ ! -e "$ua_path" ]; then
        printf 'absent\n'
        return 0
    fi
    ua_example="$REPO/systemd/$ua_unit.service.example"
    if [ -f "$ua_example" ] && unit_matches_example "$ua_example" "$ua_path"; then
        printf 'delete\n'
        return 0
    fi
    if [ "$FORCE" -eq 1 ]; then
        printf 'delete\n'
    else
        printf 'skip\n'
    fi
}

udev_action() {
    if [ ! -e "$UDEV_FILE" ]; then
        printf 'absent\n'
    elif [ "$(cat "$UDEV_FILE" 2>/dev/null)" = "$UDEV_RULE" ]; then
        printf 'match\n'
    else
        printf 'differ\n'
    fi
}

modload_action() {
    if [ ! -e "$MODLOAD_FILE" ]; then
        printf 'absent\n'
    elif [ "$(cat "$MODLOAD_FILE" 2>/dev/null)" = "uinput" ]; then
        printf 'match\n'
    else
        printf 'differ\n'
    fi
}

show_sizes() {
    for ss_dir in "$DATA_DIR" "$CACHE_DIR"; do
        if [ ! -e "$ss_dir" ]; then
            info "$ss_dir: absent (already gone)"
            continue
        fi
        du -sh "$ss_dir" 2>/dev/null | sed 's/^/  /' || true
        for ss_child in "$ss_dir"/*; do
            [ -e "$ss_child" ] || continue
            if [ -d "$ss_child" ]; then
                ss_count=$(find "$ss_child" -type f 2>/dev/null | wc -l | tr -d ' ')
                info "  $(basename "$ss_child"): $ss_count files"
            else
                info "  $(basename "$ss_child"): file"
            fi
        done
    done
}

list_campad_backups() {
    for lb_file in "$USER_CONF"/UserKeybinds.conf.bak-* \
                   "$USER_CONF"/UserSettings.conf.bak-* \
                   "$HYPR_SCRIPTS"/campad-*.bak-* \
                   "$CONFIGS_DIR"/SystemSettings.conf.bak-campad-*; do
        if [ -e "$lb_file" ]; then
            printf '%s\n' "$lb_file"
        fi
    done
}

print_manual_steps() {
    section "What you must still do by hand (never automatic)"
    pm_user=$(id -un 2>/dev/null || printf '%s' "${USER:-unknown}")
    pm_groups=$(id -nG 2>/dev/null || true)
    case " $pm_groups " in
        *" input "*)
            say "Leave the input group (you were in it before campad):"
            say "  sudo gpasswd -d $pm_user input"
            say "  Risk: any other tool that needs /dev/uinput or input devices may stop working."
            ;;
        *)
            info "you are not in the input group (nothing to remove)"
            ;;
    esac
    say "Unload the uinput module if nothing else needs it:"
    say "  sudo rmmod uinput"
    say "  Risk: other tools that use uinput will fail until it is loaded again."
    for pm_pkg in libinput-tools v4l-utils; do
        if "$DPKG" -s "$pm_pkg" >/dev/null 2>&1; then
            say "Remove the package if you do not need it:"
            say "  sudo apt remove $pm_pkg"
            say "  Risk: removes the package; other programs may use it."
        else
            info "$pm_pkg: not installed"
        fi
    done
}

print_restore_recipe() {
    if [ -n "$BACKUP_DIR" ]; then
        say "Restore recipe (verifies each MANIFEST sha256, copies back with cp -p, then reloads):"
        say "  sh \"$SCRIPT_DIR/uninstall.sh\" --restore \"$BACKUP_DIR\""
        say "  hyprctl reload"
        say "  systemctl --user daemon-reload"
        say "  systemctl --user reload waybar.service"
        say "Backup layout: $BACKUP_DIR/MANIFEST has '# original: <absolute path>' lines and"
        say "  '<sha256>  files/<path without the leading slash>' lines (verify with: cd \"$BACKUP_DIR\" && sha256sum -c MANIFEST)."
    else
        say "No backup folder was made (nothing was changed)."
    fi
}

print_restore_help() {
    print_restore_recipe
}

# Warn when folders in HOME hold the same original path with different sha256.
# Folder names carry the timestamp, so newest sorts last; restore newest first
# and the oldest last (the oldest copy is the original).
print_backup_order_warnings() {
    pw_target=$1
    pw_list=$(mktemp "${TMPDIR:-/tmp}/campad-order.XXXXXX") || return 0
    : > "$pw_list"
    for pw_dir in "$HOME"/campad-uninstall-backup-* "$HOME"/campad-install-backup-*; do
        [ -d "$pw_dir" ] || continue
        [ -f "$pw_dir/MANIFEST" ] || continue
        awk -v d="$pw_dir" '
            BEGIN {
                name = d
                sub(/^.*\/campad-(uninstall|install)-backup-/, "", name)
            }
            /^[0-9a-f]+  files\// {
                sha = $1
                rel = $0
                sub(/^[0-9a-f]+  files\//, "", rel)
                printf "%s\t%s\t%s\t%s\n", "/" rel, name, d, sha
            }' "$pw_dir/MANIFEST" >> "$pw_list"
    done
    sort -t "	" -k1,1 -k2,2 "$pw_list" | awk -F "	" -v target="$pw_target" '
        function flush(   i, same, has_target) {
            if (n == 0) return
            same = 1
            for (i = 2; i <= n; i++) if (shas[i] != shas[1]) same = 0
            if (same) return
            has_target = 0
            for (i = 1; i <= n; i++) if (dirs[i] == target) has_target = 1
            if (!has_target) return
            printf "WARN: backup folders hold %s with different sha256:\n", path
            printf "  restore order (newest first, oldest last; the oldest copy is the original):\n"
            for (i = n; i >= 1; i--) printf "    %s  sha %s\n", dirs[i], shas[i]
            printf "  To get a clean original, restore the newest first and the oldest last.\n"
        }
        {
            if ($1 != path && n) { flush(); n = 0 }
            path = $1
            n++
            dirs[n] = $3
            shas[n] = $4
        }
        END { flush() }
    ' | while IFS= read -r pw_line; do say "$pw_line"; done
    rm -f "$pw_list"
}

do_restore() {
    dr_dir=$1
    if [ ! -d "$dr_dir" ]; then
        die "restore folder not found: $dr_dir"
    fi
    if [ ! -f "$dr_dir/MANIFEST" ]; then
        die "no MANIFEST in restore folder: $dr_dir"
    fi
    section "Restore from $dr_dir"
    print_backup_order_warnings "$dr_dir"
    dr_bad=0
    while IFS= read -r dr_line; do
        case "$dr_line" in
            ''|'#'*) continue ;;
        esac
        case "$dr_line" in
            *"  "*) ;;
            *)
                say "FAIL: malformed MANIFEST line: $dr_line"
                dr_bad=1
                continue
                ;;
        esac
        dr_sum=${dr_line%%  *}
        dr_mrel=${dr_line#*  }
        case "$dr_mrel" in
            files/*) ;;
            *)
                say "FAIL: MANIFEST path is not under files/: $dr_mrel"
                dr_bad=1
                continue
                ;;
        esac
        dr_src="$dr_dir/$dr_mrel"
        if [ ! -f "$dr_src" ]; then
            say "FAIL: backup file missing: $dr_src"
            dr_bad=1
            continue
        fi
        dr_actual=$(sha256sum "$dr_src" | awk '{print $1}')
        if [ "$dr_actual" != "$dr_sum" ]; then
            say "FAIL: checksum mismatch for $dr_src (expected $dr_sum, got $dr_actual)"
            dr_bad=1
        else
            say "ok: checksum $dr_sum  $dr_src"
        fi
    done < "$dr_dir/MANIFEST"
    if [ "$dr_bad" -ne 0 ]; then
        say "Restore aborted: checksum verification failed. No file was copied."
        return 1
    fi
    while IFS= read -r dr_line; do
        case "$dr_line" in
            ''|'#'*) continue ;;
        esac
        dr_mrel=${dr_line#*  }
        dr_src="$dr_dir/$dr_mrel"
        dr_path="/${dr_mrel#files/}"
        dr_parent=$(dirname "$dr_path")
        case "$dr_path" in
            "$HOME"/*)
                say "run: cp -p \"$dr_src\" \"$dr_path\""
                mkdir -p "$dr_parent" || die "cannot create $dr_parent"
                cp -p "$dr_src" "$dr_path" || die "cannot restore $dr_path"
                ;;
            *)
                if [ -d "$dr_parent" ] && [ -w "$dr_parent" ]; then
                    say "run: cp -p \"$dr_src\" \"$dr_path\""
                    cp -p "$dr_src" "$dr_path" || die "cannot restore $dr_path"
                else
                    say "run: sudo mkdir -p \"$dr_parent\""
                    "$SUDO" mkdir -p "$dr_parent" || die "sudo mkdir -p $dr_parent failed"
                    say "run: sudo cp -p \"$dr_src\" \"$dr_path\""
                    "$SUDO" cp -p "$dr_src" "$dr_path" || die "sudo cp -p $dr_path failed"
                fi
                ;;
        esac
        say "restored: $dr_path"
    done < "$dr_dir/MANIFEST"
    if [ -f "$dr_dir/git-init-templateDir.txt" ]; then
        say "Note: git init.templateDir was also unset; restore it by hand if needed:"
        sed 's/^/  /' "$dr_dir/git-init-templateDir.txt"
    fi
    say "Restore complete. Now run:"
    say "  hyprctl reload"
    say "  systemctl --user daemon-reload"
    say "  systemctl --user reload waybar.service"
    return 0
}

next_backup_dir() {
    nbd_base="$HOME/campad-uninstall-backup-$(date +%Y%m%d-%H%M%S)"
    nbd_dir=$nbd_base
    nbd_i=2
    while [ -e "$nbd_dir" ]; do
        nbd_dir="$nbd_base-$nbd_i"
        nbd_i=$((nbd_i + 1))
    done
    printf '%s\n' "$nbd_dir"
}

if [ -n "$RESTORE_DIR" ]; then
    if [ "$APPLY" -eq 1 ] || [ "$SYSTEM" -eq 1 ] || [ "$PURGE_DATA" -eq 1 ] || [ "$DEV_EXTRAS" -eq 1 ] || [ "$FORCE" -eq 1 ]; then
        die "--restore cannot be combined with --apply or other change options"
    fi
    do_restore "$RESTORE_DIR"
    exit $?
fi

# ---------- planning (read-only in both modes) ----------

section "A. Running state"
PROC_OUT=$("$PGREP" -af 'campad[.]py' 2>/dev/null || true)
if [ -n "$PROC_OUT" ]; then
    say "REFUSE: a campad.py process is running:"
    printf '%s\n' "$PROC_OUT" | sed 's/^/  /'
    say "Stop it yourself first. This script never kills processes it did not start."
    exit 2
fi
info "no campad.py process is running"

UNITS_TO_STOP=
for plan_u in $UNITS; do
    if unit_is_active "$plan_u" || unit_is_enabled "$plan_u"; then
        UNITS_TO_STOP="$UNITS_TO_STOP $plan_u"
    fi
done
UNITS_TO_STOP=${UNITS_TO_STOP# }
if [ -n "$UNITS_TO_STOP" ]; then
    for plan_u in $UNITS_TO_STOP; do
        verb "run: systemctl --user disable --now $plan_u"
    done
else
    info "the four units are inactive and disabled (already off)"
fi
if device_present; then
    if [ "$APPLY" -eq 1 ]; then
        info "device $DEVICE_NAME: present now; it must be gone after stopping the units"
    else
        info "device $DEVICE_NAME: present now (would verify it is gone after stopping the units)"
    fi
else
    info "device $DEVICE_NAME: absent"
fi

section "B. systemd user unit files"
for plan_u in $UNITS; do
    plan_path="$SYSTEMD_USER/$plan_u.service"
    plan_state=$(unit_action "$plan_u")
    case "$plan_state" in
        absent) info "$plan_path: already gone" ;;
        skip)
            say "SKIPPED (modified; differs from systemd/$plan_u.service.example with the placeholder comment removed and paths filled in; use --force to delete it after backup): $plan_path"
            add_skipped "$plan_path (modified; use --force to delete after backup)"
            ;;
        delete) verb "remove: $plan_path" ;;
    esac
done

section "C. Hyprland scripts"
for plan_name in $CAMPAD_SCRIPTS; do
    plan_path="$HYPR_SCRIPTS/$plan_name"
    plan_state=$(script_action "$plan_name")
    case "$plan_state" in
        absent) info "$plan_path: already gone" ;;
        skip)
            say "SKIPPED (modified; differs from the repo copy; use --force to delete it after backup): $plan_path"
            add_skipped "$plan_path (modified; use --force to delete after backup)"
            ;;
        delete) verb "remove: $plan_path" ;;
    esac
done

KEYBINDS_BAK=$(earliest_backup "$USER_CONF" "UserKeybinds.conf")
SETTINGS_BAK=$(earliest_backup "$USER_CONF" "UserSettings.conf")
WMOD_BAK="$ARCHIVE/UserModules.bak"
WLAYOUT_BAK="$ARCHIVE/TOP-Default-Laptop.bak"
WCSS_BAK="$ARCHIVE/Dark-Golden-Eclipse.css.bak"

plan_edit() {
    pe_label=$1
    pe_file=$2
    pe_block=$3
    pe_n=$4
    pe_bak=$5
    if [ ! -e "$pe_file" ]; then
        info "$pe_label: $pe_file: absent (already gone)"
        return 0
    fi
    if [ ! -f "$pe_file" ]; then
        say "REFUSE $pe_file: not a regular file"
        exit 2
    fi
    pe_count=$(block_count "$pe_file" "$pe_block" "$pe_n")
    if [ "$pe_count" -eq 1 ]; then
        say "$pe_label: $pe_file"
        info "lines to remove (exact, once):"
        show_block "$pe_block"
        if [ -n "$pe_bak" ] && [ -f "$pe_bak" ]; then
            info "diff against earliest backup ($pe_bak):"
            diff -u "$pe_bak" "$pe_file" | sed 's/^/    | /' || true
        fi
        verb "edit: remove the campad lines from $pe_file"
        return 0
    fi
    if [ "$pe_count" -eq 0 ]; then
        if grep -q -i campad "$pe_file" 2>/dev/null; then
            say "REFUSE $pe_file: campad lines are present but do not match the expected block; content differs"
            report_mismatch "$pe_file" "$pe_block"
            exit 2
        fi
        info "$pe_label: $pe_file: already gone (no campad lines)"
        return 0
    fi
    say "REFUSE $pe_file: expected campad block found $pe_count times (expected 1)"
    report_mismatch "$pe_file" "$pe_block"
    exit 2
}

section "D. Hyprland config"
plan_edit "UserKeybinds.conf" "$KEYBINDS" "$KEYBINDS_BLOCK" 5 "$KEYBINDS_BAK"
plan_edit "UserSettings.conf" "$SETTINGS" "$SETTINGS_BLOCK" 4 "$SETTINGS_BAK"
info "gesture lines in configs/SystemSettings.conf are report-only (not modified):"
if [ -f "$CONFIGS_DIR/SystemSettings.conf" ]; then
    sed -n '108,112p' "$CONFIGS_DIR/SystemSettings.conf" |
        awk '{ if ($0 ~ /^[[:space:]]*#/ || $0 ~ /^[[:space:]]*$/) print "  line " NR + 107 ": not active"; else print "  line " NR + 107 ": active" }'
else
    info "  $CONFIGS_DIR/SystemSettings.conf: absent"
fi
LEFT_TRIAL=$(find "$CONFIGS_DIR" -maxdepth 1 -name 'SystemSettings.conf.bak-campad-trial*' 2>/dev/null | sort)
if [ -n "$LEFT_TRIAL" ]; then
    info "leftover *.bak-campad-trial files (report only, left untouched):"
    printf '%s\n' "$LEFT_TRIAL" | sed 's/^/    /'
else
    info "no leftover *.bak-campad-trial files"
fi

section "E. Waybar"
plan_edit "Waybar UserModules" "$WMOD" "$WMOD_BLOCK" 11 "$WMOD_BAK"
plan_edit "Waybar layout" "$WLAYOUT" "$WLAYOUT_BLOCK" 1 "$WLAYOUT_BAK"
plan_edit "Waybar CSS" "$WCSS" "$WCSS_BLOCK" 22 "$WCSS_BAK"
if [ -f "$ARCHIVE/revert_waybar.sh" ]; then
    if [ "$APPLY" -eq 1 ] && [ "$PURGE_DATA" -eq 1 ]; then
        info "revert script $ARCHIVE/revert_waybar.sh is inside ~/.local/share/campad (removed only with --purge-data if confirmed)"
    else
        info "revert script present: $ARCHIVE/revert_waybar.sh (left untouched unless --purge-data is confirmed)"
    fi
else
    info "revert script: absent"
fi

section "F. System files and devices"
plan_udev=$(udev_action)
plan_mod=$(modload_action)
case "$plan_udev" in
    absent) info "$UDEV_FILE: absent (already gone)" ;;
    match) verb "remove: $UDEV_FILE (content matches the documented rule)" ;;
    differ)
        say "SKIPPED (refused: content differs from the documented rule line): $UDEV_FILE"
        add_skipped "$UDEV_FILE (content differs; not removed)"
        ;;
esac
case "$plan_mod" in
    absent) info "$MODLOAD_FILE: absent (already gone)" ;;
    match) verb "remove: $MODLOAD_FILE (content is exactly 'uinput')" ;;
    differ)
        say "SKIPPED (refused: content differs from the single line 'uinput'): $MODLOAD_FILE"
        add_skipped "$MODLOAD_FILE (content differs; not removed)"
        ;;
esac
if [ "$SYSTEM" -eq 0 ]; then
    info "system tier not requested (use --system with --apply); system files stay"
else
    if [ "$plan_udev" = match ] || [ "$plan_mod" = match ]; then
        say "System commands (shown first; requires --system):"
        [ "$plan_udev" = match ] && say "  sudo rm -f $UDEV_FILE"
        [ "$plan_mod" = match ] && say "  sudo rm -f $MODLOAD_FILE"
        say "  sudo udevadm control --reload-rules"
        say "  sudo udevadm trigger --name-match=uinput"
        if [ "$APPLY" -eq 0 ]; then
            info "dry run: sudo is not called"
        fi
    else
        info "no system file to remove"
    fi
fi
if [ -e "$DEV_UINPUT" ]; then
    info "now: $(ls -l "$DEV_UINPUT" 2>&1)"
else
    info "$DEV_UINPUT: absent"
fi

section "G. User data"
show_sizes
if [ "$PURGE_DATA" -eq 0 ]; then
    info "purge-data not requested; data and cache stay"
else
    verb "delete: $DATA_DIR and $CACHE_DIR after typing campad at the prompt"
fi
if [ "$PURGE_BACKUPS" -eq 1 ]; then
    info "campad .bak-* backups that --purge-backups would delete (after backing them up):"
    PB_LIST=$(list_campad_backups)
    if [ -n "$PB_LIST" ]; then
        printf '%s\n' "$PB_LIST" | while IFS= read -r pb_f; do
            [ -n "$pb_f" ] || continue
            verb "delete backup: $pb_f"
        done
    else
        info "  none"
    fi
else
    info "purge-backups not requested; campad .bak-* backups stay"
fi

section "H. Repo side"
if [ -e "$REPO/.venv" ]; then
    info "repo virtualenv: $REPO/.venv ($(du -sh "$REPO/.venv" 2>/dev/null | awk '{print $1}'))"
    if [ "$REMOVE_VENV" -eq 1 ]; then
        verb "remove: $REPO/.venv"
    else
        info "remove-venv not requested; .venv stays"
    fi
else
    info "repo virtualenv: $REPO/.venv: absent"
fi
VV_HITS=$(find "$HOME" -maxdepth 5 -name pyvenv.cfg 2>/dev/null | sort | while IFS= read -r vv_cfg; do
    vv_dir=${vv_cfg%/pyvenv.cfg}
    [ "$vv_dir" = "$REPO/.venv" ] && continue
    if find "$vv_dir" -maxdepth 5 \( -name mediapipe -o -name evdev \) -print -quit 2>/dev/null | grep -q .; then
        printf '%s\n' "$vv_dir"
    fi
done)
if [ -n "$VV_HITS" ]; then
    printf '%s\n' "$VV_HITS" | while IFS= read -r vv_dir; do
        [ -n "$vv_dir" ] || continue
        vv_size=$(du -sh "$vv_dir" 2>/dev/null | awk '{print $1}')
        info "other virtualenv with mediapipe or evdev in HOME: $vv_dir ($vv_size); report only, not removed"
        info "  rm -rf \"$vv_dir\""
    done
else
    info "other virtualenvs with mediapipe or evdev in HOME: none"
fi
info "checkout itself: $REPO (never removed by this script)"

section "I. Development extras (report only unless --dev-extras)"
DEV_GIT_VALUE=$(git config --global --get init.templateDir 2>/dev/null || true)
if [ -n "$DEV_GIT_VALUE" ]; then
    info "git config --global init.templateDir = $DEV_GIT_VALUE"
else
    info "git config --global init.templateDir: not set"
fi
for dev_path in "$GIT_TEMPLATE" "$GIT_HOOKS" "$AGENTS_FILE"; do
    if [ -e "$dev_path" ]; then
        info "present: $dev_path"
    else
        info "absent: $dev_path"
    fi
done
info "these were set up while developing, not by running campad"
if [ "$DEV_EXTRAS" -eq 0 ]; then
    info "dev-extras not requested; only reported"
else
    verb "remove the development extras after typing dev-extras at a separate prompt"
fi

print_manual_steps

if [ "$APPLY" -eq 0 ]; then
    section "Dry run complete"
    say "Nothing was changed. No backup folder was created. sudo was not called."
    say "Backup folder that apply would create: $(next_backup_dir) (mode 700)"
    exit 0
fi

# ---------- apply: confirmations ----------

section "Confirmations"
if [ "$ASSUME_YES" -eq 0 ]; then
    prompt_read "Type uninstall to remove the user-level campad changes: "
    if [ "$ANSWER" != "uninstall" ]; then
        say "Aborted: confirmation was not given. Nothing was changed."
        exit 1
    fi
fi

SYSTEM_DO=0
if [ "$SYSTEM" -eq 1 ]; then
    if [ "$plan_udev" = match ] || [ "$plan_mod" = match ]; then
        prompt_read "Type yes to run the system commands shown above: "
        if [ "$ANSWER" = "yes" ]; then
            SYSTEM_DO=1
        else
            say "System tier skipped: confirmation was not given."
            add_skipped "system tier (confirmation not given)"
        fi
    else
        SYSTEM_DO=1
    fi
fi

PURGE_DO=0
if [ "$PURGE_DATA" -eq 1 ] && { [ -e "$DATA_DIR" ] || [ -e "$CACHE_DIR" ]; }; then
    prompt_read "Type campad to delete ~/.local/share/campad and ~/.cache/campad: "
    if [ "$ANSWER" = "campad" ]; then
        PURGE_DO=1
    else
        say "purge-data skipped: confirmation was not given."
        add_skipped "purge-data (confirmation not given)"
    fi
fi

DEV_DO=0
if [ "$DEV_EXTRAS" -eq 1 ]; then
    if [ -n "$DEV_GIT_VALUE" ] || [ -e "$GIT_TEMPLATE" ] || [ -e "$GIT_HOOKS" ] || [ -e "$AGENTS_FILE" ]; then
        prompt_read "Type dev-extras to remove the development extras: "
        if [ "$ANSWER" = "dev-extras" ]; then
            DEV_DO=1
        else
            say "dev-extras skipped: confirmation was not given."
            add_skipped "dev-extras (confirmation not given)"
        fi
    fi
fi

# ---------- backup folder ----------

backup_needed() {
    config_should_edit "$KEYBINDS" "$KEYBINDS_BLOCK" 5 && return 0
    config_should_edit "$SETTINGS" "$SETTINGS_BLOCK" 4 && return 0
    config_should_edit "$WMOD" "$WMOD_BLOCK" 11 && return 0
    config_should_edit "$WLAYOUT" "$WLAYOUT_BLOCK" 1 && return 0
    config_should_edit "$WCSS" "$WCSS_BLOCK" 22 && return 0
    for bn_u in $UNITS; do
        [ "$(unit_action "$bn_u")" = delete ] && return 0
    done
    for bn_s in $CAMPAD_SCRIPTS; do
        [ "$(script_action "$bn_s")" = delete ] && return 0
    done
    if [ "$SYSTEM_DO" -eq 1 ]; then
        [ "$plan_udev" = match ] && return 0
        [ "$plan_mod" = match ] && return 0
    fi
    if [ "$PURGE_BACKUPS" -eq 1 ] && [ -n "$(list_campad_backups)" ]; then
        return 0
    fi
    if [ "$DEV_DO" -eq 1 ]; then
        [ -e "$GIT_TEMPLATE" ] && return 0
        [ -e "$GIT_HOOKS" ] && return 0
        [ -e "$AGENTS_FILE" ] && return 0
    fi
    return 1
}

backup_file() {
    bf_src=$1
    [ -f "$bf_src" ] || return 0
    bf_rel=${bf_src#/}
    bf_dst="$BACKUP_DIR/files/$bf_rel"
    mkdir -p "$(dirname "$bf_dst")" || exit 1
    cp -p "$bf_src" "$bf_dst" || exit 1
    bf_sum=$(sha256sum "$bf_src" | awk '{print $1}')
    printf '# original: %s\n' "$bf_src" >> "$BACKUP_DIR/MANIFEST"
    printf '%s  files/%s\n' "$bf_sum" "$bf_rel" >> "$BACKUP_DIR/MANIFEST"
}

make_backup_dir() {
    mb_dir=$(next_backup_dir)
    mkdir "$mb_dir" || die "cannot create backup folder $mb_dir"
    chmod 700 "$mb_dir" || die "cannot chmod 700 $mb_dir"
    : > "$mb_dir/MANIFEST" || die "cannot write MANIFEST"
    chmod 600 "$mb_dir/MANIFEST" || true
    BACKUP_DIR=$mb_dir
    BACKUP_CREATED=1
}

section "Backup"
if backup_needed; then
    make_backup_dir
    say "backup folder: $BACKUP_DIR (mode 700)"
    for bf_file in "$KEYBINDS" "$SETTINGS" "$WMOD" "$WLAYOUT" "$WCSS"; do
        backup_file "$bf_file"
    done
    for bf_u in $UNITS; do
        if [ "$(unit_action "$bf_u")" = delete ]; then
            backup_file "$SYSTEMD_USER/$bf_u.service"
        fi
    done
    for bf_s in $CAMPAD_SCRIPTS; do
        if [ "$(script_action "$bf_s")" = delete ]; then
            backup_file "$HYPR_SCRIPTS/$bf_s"
        fi
    done
    if [ "$SYSTEM_DO" -eq 1 ]; then
        [ "$plan_udev" = match ] && backup_file "$UDEV_FILE"
        [ "$plan_mod" = match ] && backup_file "$MODLOAD_FILE"
    fi
    if [ "$PURGE_BACKUPS" -eq 1 ]; then
        for bf_bak in $(list_campad_backups); do
            backup_file "$bf_bak"
        done
    fi
    if [ "$DEV_DO" -eq 1 ]; then
        for bf_dir in "$GIT_TEMPLATE" "$GIT_HOOKS"; do
            if [ -d "$bf_dir" ]; then
                find "$bf_dir" -type f 2>/dev/null | while IFS= read -r bf_devf; do
                    backup_file "$bf_devf"
                done
            fi
        done
        [ -e "$AGENTS_FILE" ] && backup_file "$AGENTS_FILE"
        if [ -n "$DEV_GIT_VALUE" ]; then
            printf 'git config --global init.templateDir %s\n' "$DEV_GIT_VALUE" > "$BACKUP_DIR/git-init-templateDir.txt"
        fi
    fi
    say "MANIFEST written: $BACKUP_DIR/MANIFEST"
else
    say "backup folder: none (no files to change)"
fi

# ---------- apply: execution ----------

section "Applying"
UNIT_CHANGED=0
for ap_u in $UNITS; do
    if unit_is_active "$ap_u" || unit_is_enabled "$ap_u"; then
        say "run: systemctl --user disable --now $ap_u"
        if ! systemctl_soft "systemctl --user disable --now $ap_u" --user disable --now "$ap_u"; then
            die "systemctl --user disable --now $ap_u failed"
        fi
        UNIT_CHANGED=1
        add_removed "unit stopped and disabled: $ap_u"
        say "done: unit stopped and disabled: $ap_u"
    fi
done
if device_present; then
    die "$DEVICE_NAME is still present in hyprctl devices after stopping the units"
fi
say "device $DEVICE_NAME: gone from hyprctl devices"

for ap_u in $UNITS; do
    ap_path="$SYSTEMD_USER/$ap_u.service"
    ap_state=$(unit_action "$ap_u")
    case "$ap_state" in
        delete)
            rm -f "$ap_path" || die "cannot remove $ap_path"
            say "removed: $ap_path"
            UNIT_CHANGED=1
            add_removed "$ap_path"
            ;;
        skip) say "skipped (modified; use --force): $ap_path" ;;
    esac
        done
if [ "$UNIT_CHANGED" -eq 1 ]; then
    say "run: systemctl --user daemon-reload"
    if ! dr_out=$("$SYSTEMCTL" --user daemon-reload 2>&1); then
        [ -n "$dr_out" ] && say "error: systemctl --user daemon-reload: $dr_out"
        die "systemctl --user daemon-reload failed"
    fi
    say "run: systemctl --user reset-failed $UNITS"
    if ! systemctl_soft "systemctl --user reset-failed" --user reset-failed $UNITS; then
        say "warning: systemctl --user reset-failed failed (ignored)"
        add_warn "systemctl --user reset-failed: ignored"
    fi
fi
maybe_test_abort units

for ap_s in $CAMPAD_SCRIPTS; do
    ap_path="$HYPR_SCRIPTS/$ap_s"
    ap_state=$(script_action "$ap_s")
    case "$ap_state" in
        delete)
            rm -f "$ap_path" || die "cannot remove $ap_path"
            say "removed: $ap_path"
            add_removed "$ap_path"
            ;;
        skip) say "skipped (modified; use --force): $ap_path" ;;
    esac
done
maybe_test_abort scripts

edit_config() {
    ec_label=$1
    ec_file=$2
    ec_block=$3
    ec_n=$4
    if ! config_should_edit "$ec_file" "$ec_block" "$ec_n"; then
        return 1
    fi
    ec_tmp=$(mktemp "${BACKUP_DIR:-${TMPDIR:-/tmp}}/edit.XXXXXX") || die "cannot create temp file"
    if ! block_remove_into "$ec_file" "$ec_block" "$ec_n" "$ec_tmp"; then
        rm -f "$ec_tmp"
        die "cannot edit $ec_file"
    fi
    if ! cat "$ec_tmp" > "$ec_file"; then
        rm -f "$ec_tmp"
        die "cannot write $ec_file"
    fi
    rm -f "$ec_tmp"
    say "edited: $ec_file"
    add_removed "edited: $ec_file"
    return 0
}

restore_one() {
    ro_file=$1
    ro_rel=${ro_file#/}
    ro_src="$BACKUP_DIR/files/$ro_rel"
    if [ -f "$ro_src" ]; then
        cp -p "$ro_src" "$ro_file" || true
        say "restored $ro_file from the backup folder"
    else
        say "backup copy missing for $ro_file; backup folder: $BACKUP_DIR"
    fi
}

HYPR_EDITED=0
if edit_config "UserKeybinds.conf" "$KEYBINDS" "$KEYBINDS_BLOCK" 5; then
    HYPR_EDITED=1
    maybe_test_abort keybinds
fi
if edit_config "UserSettings.conf" "$SETTINGS" "$SETTINGS_BLOCK" 4; then
    HYPR_EDITED=1
    maybe_test_abort settings
fi

WAYBAR_EDITED=0
if edit_config "Waybar UserModules" "$WMOD" "$WMOD_BLOCK" 11; then
    WAYBAR_EDITED=1
    if ! jsonc_check "$WMOD"; then
        say "error: Waybar UserModules is not valid JSONC after editing"
        restore_one "$WMOD"
        exit 1
    fi
    say "ok: Waybar UserModules is valid JSONC"
    maybe_test_abort wmod
fi
if edit_config "Waybar layout" "$WLAYOUT" "$WLAYOUT_BLOCK" 1; then
    WAYBAR_EDITED=1
    if ! jsonc_check "$WLAYOUT"; then
        say "error: Waybar layout is not valid JSONC after editing"
        restore_one "$WLAYOUT"
        exit 1
    fi
    say "ok: Waybar layout is valid JSONC"
    maybe_test_abort wlayout
fi
if edit_config "Waybar CSS" "$WCSS" "$WCSS_BLOCK" 22; then
    WAYBAR_EDITED=1
    maybe_test_abort wcss
fi

if [ "$HYPR_EDITED" -eq 1 ]; then
    say "run: hyprctl reload"
    if ! hr_out=$("$HYPRCTL" reload 2>&1); then
        [ -n "$hr_out" ] || hr_out="hyprctl reload returned non-zero"
        say "warning: hyprctl reload: $hr_out (ignored)"
        add_warn "hyprctl reload ignored: $hr_out"
    fi
    HYPR_ERRS=$("$HYPRCTL" configerrors 2>&1 || true)
    if printf '%s' "$HYPR_ERRS" | grep -q '[^[:space:]]'; then
        say "FAIL: hyprctl configerrors is not empty:"
        printf '%s\n' "$HYPR_ERRS" | sed 's/^/  /'
        exit 1
    fi
    say "hyprctl configerrors: empty"
fi

FAILED=0
if [ "$WAYBAR_EDITED" -eq 1 ]; then
    say "run: systemctl --user reload waybar.service"
    wb_out=$("$SYSTEMCTL" --user reload waybar.service 2>&1)
    wb_rc=$?
    if [ "$wb_rc" -eq 0 ]; then
        say "journalctl --user -u waybar.service -n 10:"
        jc_out=$(journalctl --user -u waybar.service -n 10 --no-pager 2>&1)
        jc_rc=$?
        if [ "$jc_rc" -ne 0 ]; then
            say "warning: journalctl --user -u waybar.service failed (ignored): $jc_out"
            add_warn "journalctl failed (ignored): $jc_out"
        elif [ -n "$jc_out" ]; then
            printf '%s\n' "$jc_out" | sed 's/^/  /'
        fi
    elif is_missing_unit_error "$wb_out"; then
        say "warning: systemctl --user reload waybar.service: $wb_out (Waybar is not running; ignored)"
        add_warn "Waybar reload ignored: $wb_out"
    else
        say "FAIL: systemctl --user reload waybar.service failed: $wb_out"
        FAILED=1
    fi
fi
maybe_test_abort waybar-reload

if [ "$PURGE_BACKUPS" -eq 1 ]; then
    for ap_bak in $(list_campad_backups); do
        rm -f "$ap_bak" || die "cannot remove $ap_bak"
        say "removed backup: $ap_bak"
        add_removed "$ap_bak"
    done
fi

if [ "$SYSTEM_DO" -eq 1 ]; then
    section "System tier"
    run_sudo() {
        say "run: sudo $*"
        "$SUDO" "$@" || die "sudo $* failed"
    }
    if [ "$plan_udev" = match ]; then
        run_sudo rm -f "$UDEV_FILE"
        say "removed: $UDEV_FILE"
        add_removed "$UDEV_FILE"
    fi
    if [ "$plan_mod" = match ]; then
        run_sudo rm -f "$MODLOAD_FILE"
        say "removed: $MODLOAD_FILE"
        add_removed "$MODLOAD_FILE"
    fi
    if [ "$plan_udev" = match ] || [ "$plan_mod" = match ]; then
        run_sudo udevadm control --reload-rules
        run_sudo udevadm trigger --name-match=uinput
    else
        say "no system file matched; udev not reloaded"
    fi
    if [ -e "$DEV_UINPUT" ]; then
        say "ls -l $DEV_UINPUT:"
        ls -l "$DEV_UINPUT" 2>&1 | sed 's/^/  /'
    else
        say "$DEV_UINPUT: absent"
    fi
fi

if [ "$PURGE_DO" -eq 1 ]; then
    section "Purging user data"
    for ap_dir in "$DATA_DIR" "$CACHE_DIR"; do
        case "$ap_dir" in
            ""|"/"|"$HOME") die "refusing to remove unsafe path: $ap_dir" ;;
        esac
        if [ -e "$ap_dir" ]; then
            rm -rf "$ap_dir" || die "cannot remove $ap_dir"
            say "removed: $ap_dir"
            add_removed "$ap_dir"
        else
            say "already gone: $ap_dir"
        fi
    done
fi

if [ "$REMOVE_VENV" -eq 1 ]; then
    section "Removing repo virtualenv"
    if [ -e "$REPO/.venv" ]; then
        rm -rf "$REPO/.venv" || die "cannot remove $REPO/.venv"
        say "removed: $REPO/.venv"
        add_removed "$REPO/.venv"
    else
        say "already gone: $REPO/.venv"
    fi
fi

if [ "$DEV_DO" -eq 1 ]; then
    section "Removing development extras"
    if [ -n "$DEV_GIT_VALUE" ]; then
        git config --global --unset init.templateDir 2>/dev/null || die "git config --unset init.templateDir failed"
        say "unset: git config --global init.templateDir (was $DEV_GIT_VALUE)"
        add_removed "git config --global init.templateDir"
    fi
    for ap_dev in "$GIT_TEMPLATE" "$GIT_HOOKS" "$AGENTS_FILE"; do
        if [ -e "$ap_dev" ]; then
            rm -rf "$ap_dev" || die "cannot remove $ap_dev"
            say "removed: $ap_dev"
            add_removed "$ap_dev"
        else
            say "already gone: $ap_dev"
        fi
    done
fi

# ---------- verification ----------

section "Verification"
VERIFY_FAIL=0
REMAIN_UNITS=
for ver_u in $UNITS; do
    if [ -e "$SYSTEMD_USER/$ver_u.service" ]; then
        REMAIN_UNITS="$REMAIN_UNITS $ver_u.service"
    fi
done
if [ -z "$REMAIN_UNITS" ]; then
    say "ok: no campad unit files in ~/.config/systemd/user"
else
    say "note: unit files still present (skipped, use --force):$REMAIN_UNITS"
fi
ENABLED_UNITS=
for ver_u in $UNITS; do
    if unit_is_enabled "$ver_u"; then
        ENABLED_UNITS="$ENABLED_UNITS $ver_u"
    fi
done
if [ -z "$ENABLED_UNITS" ]; then
    say "ok: no campad unit is enabled"
else
    say "FAIL: still enabled:$ENABLED_UNITS"
    VERIFY_FAIL=1
fi
if "$HYPRCTL" binds 2>/dev/null | grep -q -i campad; then
    say "FAIL: a campad bind is still in hyprctl binds"
    VERIFY_FAIL=1
else
    say "ok: no campad bind in hyprctl binds"
fi
if device_present; then
    say "FAIL: $DEVICE_NAME is still in hyprctl devices"
    VERIFY_FAIL=1
else
    say "ok: no $DEVICE_NAME device"
fi
VERIFY_LINES_FAIL=0
for ver_f in "$KEYBINDS" "$SETTINGS" "$WMOD" "$WLAYOUT" "$WCSS"; do
    if [ -f "$ver_f" ] && grep -q -i campad "$ver_f" 2>/dev/null; then
        say "FAIL: campad lines remain in $ver_f"
        VERIFY_LINES_FAIL=1
        VERIFY_FAIL=1
    fi
done
if [ "$VERIFY_LINES_FAIL" -eq 0 ]; then
    say "ok: no campad lines left in the edited Hyprland and Waybar files"
fi
for ver_w in "$WMOD" "$WLAYOUT" "$WCSS"; do
    if [ -f "$ver_w" ] && grep -q -i -e 'custom/campad' -e 'custom-campad' "$ver_w" 2>/dev/null; then
        say "FAIL: custom/campad remains in $ver_w"
        VERIFY_FAIL=1
    fi
done
if [ "$VERIFY_LINES_FAIL" -eq 0 ]; then
    say "ok: no custom/campad in the Waybar files"
fi
if [ "$SYSTEM" -eq 1 ]; then
    if [ -e "$UDEV_FILE" ] || [ -e "$MODLOAD_FILE" ]; then
        say "note: system file still present (skipped or not confirmed):"
        [ -e "$UDEV_FILE" ] && say "  $UDEV_FILE"
        [ -e "$MODLOAD_FILE" ] && say "  $MODLOAD_FILE"
    else
        say "ok: no campad udev or modules-load file"
    fi
fi
if [ "$PURGE_DO" -eq 1 ]; then
    if [ ! -e "$DATA_DIR" ] && [ ! -e "$CACHE_DIR" ]; then
        say "ok: ~/.local/share/campad and ~/.cache/campad are gone"
    else
        say "FAIL: data or cache directory still exists"
        VERIFY_FAIL=1
    fi
fi
if [ "$REMOVE_VENV" -eq 1 ]; then
    if [ ! -e "$REPO/.venv" ]; then
        say "ok: repo .venv is gone"
    else
        say "FAIL: repo .venv still exists"
        VERIFY_FAIL=1
    fi
fi
STILL_SCRIPTS=
for ver_s in $CAMPAD_SCRIPTS; do
    if [ -e "$HYPR_SCRIPTS/$ver_s" ]; then
        STILL_SCRIPTS="$STILL_SCRIPTS $ver_s"
    fi
done
if [ -n "$STILL_SCRIPTS" ]; then
    say "note: campad scripts still present (skipped, use --force or delete by hand):$STILL_SCRIPTS"
else
    say "ok: no campad scripts in ~/.config/hypr/scripts"
fi

section "Summary"
say "Removed or changed by this run:"
if [ -n "$REMOVED_LIST" ]; then
    printf '%s\n' "$REMOVED_LIST" | sed 's/^/  - /'
else
    say "  - nothing"
fi
say "Skipped:"
if [ -n "$SKIPPED_LIST" ]; then
    printf '%s\n' "$SKIPPED_LIST" | sed 's/^/  - /'
else
    say "  - nothing"
fi
say "Warnings:"
if [ -n "$WARN_LIST" ]; then
    printf '%s\n' "$WARN_LIST" | sed 's/^/  - /'
else
    say "  - none"
fi
print_manual_steps
if [ -n "$BACKUP_DIR" ]; then
    say "Backup folder (printed for restore): $BACKUP_DIR"
else
    say "Backup folder: none (nothing to back up)"
fi
print_restore_recipe
if [ "$FAILED" -eq 1 ] || [ "$VERIFY_FAIL" -eq 1 ]; then
    exit 1
fi
exit 0
