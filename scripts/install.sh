#!/bin/sh
# campad installer. POSIX sh. Dry run by default: prints what would change and
# changes nothing. Writes the user units, Hyprland scripts and config lines, and
# optionally the system udev/modules-load files. Never starts a campad unit,
# never kills processes, and never calls sudo in a dry run. See docs/install.md.

set -u

usage() {
    cat <<'EOF'
Usage: scripts/install.sh [OPTIONS]

Installs the campad user files and config lines on this machine. Dry run by
default.

Options:
  --dry-run        Print what would change and change nothing (default).
                   Never calls sudo or modifies any file.
  --apply          Apply the user-level install. Asks to type "install" at a
                   prompt unless --yes is given.
  --system         With --apply, also write the udev rule and modules-load
                   file and reload udev. Shows each sudo command first and
                   asks once for confirmation.
  --venv           With --apply, create the repo virtualenv and install
                   requirements.txt (uses python3 and pip; needs network for
                   pip). Without it the virtualenv is reported, not created.
  --force          With --apply, replace existing scripts, unit files or
                   system files that differ from the repo copy instead of
                   refusing. They are copied to the backup folder first.
  --yes            Skip the "install" prompt for --apply.
  --help           Show this help.

Exit codes: 0 ok or nothing to do; 1 error; 2 refused (conflicting existing
file, unexpected config content, or a campad.py process still running).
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
FORCE=0
ASSUME_YES=0
VENV=0

while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) APPLY=0 ;;
        --apply) APPLY=1 ;;
        --system) SYSTEM=1 ;;
        --venv) VENV=1 ;;
        --force) FORCE=1 ;;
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
RERUN_CMD="sh \"$SCRIPT_DIR/install.sh\"$ORIG_ARGS"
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
PYTHON_CMD=${CAMPAD_PYTHON:-python3}
ETC_ROOT=${CAMPAD_ETC_ROOT:-/}
if [ "$ETC_ROOT" = "/" ]; then
    ETC_PREFIX=
else
    ETC_PREFIX=${ETC_ROOT%/}
fi

UNITS="campad campad-full campad-fullnoclick campad-pointer"
UDEV_RULE='KERNEL=="uinput", SUBSYSTEM=="misc", GROUP="input", MODE="0660"'
MODLOAD_CONTENT='uinput'

HYPR_DIR="$HOME/.config/hypr"
USER_CONF="$HYPR_DIR/UserConfigs"
HYPR_SCRIPTS="$HYPR_DIR/scripts"
SYSTEMD_USER="$HOME/.config/systemd/user"
WAYBAR="$HOME/.config/waybar"
WMOD="$WAYBAR/UserModules"
WLAYOUT="$WAYBAR/configs/TOP-Default-Laptop"
WCSS="$WAYBAR/style/Dark-Golden-Eclipse.css"
UDEV_FILE="$ETC_PREFIX/etc/udev/rules.d/60-campad-uinput.rules"
MODLOAD_FILE="$ETC_PREFIX/etc/modules-load.d/uinput.conf"
DEV_UINPUT="$ETC_PREFIX/dev/uinput"
KEYBINDS="$USER_CONF/UserKeybinds.conf"
SETTINGS="$USER_CONF/UserSettings.conf"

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

CHANGED_LIST=
SKIPPED_LIST=
add_changed() {
    if [ -z "$CHANGED_LIST" ]; then
        CHANGED_LIST=$1
    else
        CHANGED_LIST="$CHANGED_LIST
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

# Expected exact campad blocks (same lines the uninstall script removes).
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

WLAYOUT_LINE=$(printf '\t"custom/campad",')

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

show_block() {
    printf '%s\n' "$1" | sed 's/^/    | /'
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

# ---------- command wrappers ----------

unit_expected() {
    awk -v repo="$REPO" '
        /^# Replace .* with the checkout location\.$/ { next }
        { gsub(/\/path\/to\/Campad/, repo); print }
    ' "$REPO/systemd/$1.service.example"
}

# Same normalisation as the uninstall script: drop the placeholder comment
# line and fill in the checkout path on both sides.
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

unit_state() {
    us_path="$SYSTEMD_USER/$1.service"
    if [ ! -e "$us_path" ]; then
        printf 'absent\n'
        return 0
    fi
    us_example="$REPO/systemd/$1.service.example"
    if unit_matches_example "$us_example" "$us_path"; then
        printf 'installed\n'
    else
        printf 'conflict\n'
    fi
}

script_state() {
    ss_inst="$HYPR_SCRIPTS/$1"
    if [ ! -e "$ss_inst" ]; then
        printf 'absent\n'
        return 0
    fi
    if cmp -s "$ss_inst" "$REPO/scripts/$1"; then
        printf 'installed\n'
    else
        printf 'conflict\n'
    fi
}

udev_state() {
    if [ ! -e "$UDEV_FILE" ]; then
        printf 'absent\n'
    elif [ "$(cat "$UDEV_FILE" 2>/dev/null)" = "$UDEV_RULE" ]; then
        printf 'installed\n'
    else
        printf 'differ\n'
    fi
}

modload_state() {
    if [ ! -e "$MODLOAD_FILE" ]; then
        printf 'absent\n'
    elif [ "$(cat "$MODLOAD_FILE" 2>/dev/null)" = "$MODLOAD_CONTENT" ]; then
        printf 'installed\n'
    else
        printf 'differ\n'
    fi
}

next_backup_dir() {
    nbd_base="$HOME/campad-install-backup-$(date +%Y%m%d-%H%M%S)"
    nbd_dir=$nbd_base
    nbd_i=2
    while [ -e "$nbd_dir" ]; do
        nbd_dir="$nbd_base-$nbd_i"
        nbd_i=$((nbd_i + 1))
    done
    printf '%s\n' "$nbd_dir"
}

print_manual_steps() {
    section "What you must still do by hand (never automatic)"
    pm_user=$(id -un 2>/dev/null || printf '%s' "${USER:-unknown}")
    if [ ! -x "$REPO/.venv/bin/python" ]; then
        if [ "$VENV" -eq 0 ]; then
            say "Python virtualenv is missing in the checkout:"
            say "  python3 -m venv \"$REPO/.venv\""
            say "  \"$REPO/.venv/bin/pip\" install -r \"$REPO/requirements.txt\""
            say "  (or run this script again with --venv --apply)"
        fi
    fi
    pm_groups=$(id -nG 2>/dev/null || true)
    case " $pm_groups " in
        *" input "*)
            info "you are already in the input group"
            ;;
        *)
            say "Add your user to the input group for /dev/uinput:"
            say "  sudo usermod -aG input $pm_user"
            say "  Then log out and back in so the group change applies."
            ;;
    esac
    if [ ! -e "$DEV_UINPUT" ]; then
        say "Load the uinput module if it is not loaded at boot:"
        say "  sudo modprobe uinput"
    else
        info "now: $(ls -l "$DEV_UINPUT" 2>&1)"
    fi
    if [ "$SYSTEM" -eq 0 ]; then
        info "system udev and modules-load files: run with --system to install them"
    fi
    info "campad units are started on demand (SUPER+SHIFT+P or campad-toggle.sh); nothing is enabled at login"
}

print_undo_recipe() {
    if [ -n "$BACKUP_DIR" ]; then
        say "Backup folder (restore the previous files with uninstall.sh --restore): $BACKUP_DIR"
        say "  sh \"$SCRIPT_DIR/uninstall.sh\" --restore \"$BACKUP_DIR\""
    else
        say "Backup folder: none (no existing file was changed)"
    fi
    say "To remove the install later: scripts/uninstall.sh --apply (see docs/uninstall.md)."
}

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

section "B. systemd user unit files"
for plan_u in $UNITS; do
    plan_path="$SYSTEMD_USER/$plan_u.service"
    plan_state=$(unit_state "$plan_u")
    case "$plan_state" in
        absent) verb "install: $plan_path (from systemd/$plan_u.service.example, checkout path filled in)" ;;
        installed) info "$plan_path: already installed" ;;
        conflict)
            if [ "$FORCE" -eq 1 ]; then
                verb "replace after backup: $plan_path (differs from the unit example)"
            else
                say "REFUSE $plan_path: differs from systemd/$plan_u.service.example; use --force to replace it after backup"
                exit 2
            fi
            ;;
    esac
done

section "C. Hyprland scripts"
if [ ! -d "$HYPR_SCRIPTS" ]; then
    verb "create directory: $HYPR_SCRIPTS"
fi
for plan_name in $CAMPAD_SCRIPTS; do
    plan_path="$HYPR_SCRIPTS/$plan_name"
    plan_state=$(script_state "$plan_name")
    case "$plan_state" in
        absent) verb "install: $plan_path (mode 755)" ;;
        installed)
            info "$plan_path: already installed"
            if [ ! -x "$plan_path" ]; then
                verb "chmod 755: $plan_path"
            fi
            ;;
        conflict)
            if [ "$FORCE" -eq 1 ]; then
                verb "replace after backup: $plan_path (differs from the repo copy)"
            else
                say "REFUSE $plan_path: differs from the repo copy $REPO/scripts/$plan_name; use --force to replace it after backup"
                exit 2
            fi
            ;;
    esac
done

plan_edit() {
    pe_label=$1
    pe_file=$2
    pe_block=$3
    pe_n=$4
    pe_mode=$5
    if [ ! -e "$pe_file" ]; then
        say "$pe_label: $pe_file: absent"
        info "lines to add (exact):"
        show_block "$pe_block"
        verb "create: $pe_file with the campad lines"
        return 0
    fi
    if [ ! -f "$pe_file" ]; then
        say "REFUSE $pe_file: not a regular file"
        exit 2
    fi
    pe_count=$(block_count "$pe_file" "$pe_block" "$pe_n")
    if [ "$pe_count" -eq 1 ]; then
        info "$pe_label: $pe_file: already installed (campad lines present once)"
        return 0
    fi
    if [ "$pe_count" -gt 1 ]; then
        say "REFUSE $pe_file: expected campad block found $pe_count times (expected 1)"
        exit 2
    fi
    if grep -q -i campad "$pe_file" 2>/dev/null; then
        say "REFUSE $pe_file: campad lines are present but do not match the expected block; content differs"
        say "  current lines that mention campad:"
        grep -n -i campad "$pe_file" | sed 's/^/    | /' || true
        say "  expected lines:"
        show_block "$pe_block"
        exit 2
    fi
    case "$pe_mode" in
        wmod)
            if ! awk '/^[[:space:]]*}[[:space:]]*$/ { f = 1 } END { exit !f }' "$pe_file"; then
                say "REFUSE $pe_file: no closing '}' line to insert before"
                exit 2
            fi
            ;;
        layout)
            if ! grep -q -e '^[[:space:]]*"tray",[[:space:]]*$' \
                         -e '"modules-right"[[:space:]]*:[[:space:]]*\[' "$pe_file"; then
                say "REFUSE $pe_file: no \"tray\", line and no modules-right list to insert into"
                exit 2
            fi
            ;;
    esac
    say "$pe_label: $pe_file"
    info "lines to add (exact, once):"
    show_block "$pe_block"
    verb "edit: add the campad lines to $pe_file"
}

section "D. Hyprland config"
plan_edit "UserKeybinds.conf" "$KEYBINDS" "$KEYBINDS_BLOCK" 5 append
plan_edit "UserSettings.conf" "$SETTINGS" "$SETTINGS_BLOCK" 4 append

section "E. Waybar"
plan_edit "Waybar UserModules" "$WMOD" "$WMOD_BLOCK" 11 wmod
plan_edit "Waybar layout" "$WLAYOUT" "$WLAYOUT_LINE" 1 layout
plan_edit "Waybar CSS" "$WCSS" "$WCSS_BLOCK" 22 append

section "F. System files and devices"
PLAN_UDEV=$(udev_state)
PLAN_MOD=$(modload_state)
PLAN_UDEV_WRITE=0
PLAN_MOD_WRITE=0
case "$PLAN_UDEV" in
    absent)
        verb "write: $UDEV_FILE (documented uinput rule)"
        PLAN_UDEV_WRITE=1
        ;;
    installed) info "$UDEV_FILE: already installed (content matches the documented rule)" ;;
    differ)
        if [ "$FORCE" -eq 1 ]; then
            verb "replace after backup: $UDEV_FILE (content differs from the documented rule)"
            PLAN_UDEV_WRITE=1
        else
            say "REFUSE $UDEV_FILE: content differs from the documented rule line; use --force to replace it after backup"
            exit 2
        fi
        ;;
esac
case "$PLAN_MOD" in
    absent)
        verb "write: $MODLOAD_FILE (single line 'uinput')"
        PLAN_MOD_WRITE=1
        ;;
    installed) info "$MODLOAD_FILE: already installed (content is exactly 'uinput')" ;;
    differ)
        if [ "$FORCE" -eq 1 ]; then
            verb "replace after backup: $MODLOAD_FILE (content differs from the single line 'uinput')"
            PLAN_MOD_WRITE=1
        else
            say "REFUSE $MODLOAD_FILE: content differs from the single line 'uinput'; use --force to replace it after backup"
            exit 2
        fi
        ;;
esac
if [ "$SYSTEM" -eq 0 ]; then
    info "system tier not requested (use --system with --apply); system files are not written"
else
    if [ "$PLAN_UDEV_WRITE" -eq 1 ] || [ "$PLAN_MOD_WRITE" -eq 1 ]; then
        say "System commands (shown first; requires --system):"
        [ "$PLAN_UDEV_WRITE" -eq 1 ] && say "  sudo tee $UDEV_FILE   # content: $UDEV_RULE"
        [ "$PLAN_MOD_WRITE" -eq 1 ] && say "  sudo tee $MODLOAD_FILE   # content: uinput"
        say "  sudo udevadm control --reload-rules"
        say "  sudo udevadm trigger --name-match=uinput"
        if [ "$APPLY" -eq 0 ]; then
            info "dry run: sudo is not called"
        fi
    else
        info "no system file to write"
    fi
fi
if [ -e "$DEV_UINPUT" ]; then
    info "now: $(ls -l "$DEV_UINPUT" 2>&1)"
else
    info "$DEV_UINPUT: absent"
fi

section "G. Repo virtualenv"
if [ -x "$REPO/.venv/bin/python" ]; then
    info "repo virtualenv: $REPO/.venv (present)"
    if [ "$VENV" -eq 1 ]; then
        verb "run: \"$PYTHON_CMD\" -m venv \"$REPO/.venv\""
        verb "run: \"$REPO/.venv/bin/pip\" install -r \"$REPO/requirements.txt\""
    else
        info "venv not requested; existing .venv stays"
    fi
else
    info "repo virtualenv: $REPO/.venv: absent"
    if [ "$VENV" -eq 1 ]; then
        verb "run: \"$PYTHON_CMD\" -m venv \"$REPO/.venv\""
        verb "run: \"$REPO/.venv/bin/pip\" install -r \"$REPO/requirements.txt\""
    else
        info "venv not requested (use --venv with --apply to create it)"
    fi
fi
info "checkout itself: $REPO"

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
    prompt_read "Type install to add the user-level campad changes: "
    if [ "$ANSWER" != "install" ]; then
        say "Aborted: confirmation was not given. Nothing was changed."
        exit 1
    fi
fi

SYSTEM_DO=0
if [ "$SYSTEM" -eq 1 ]; then
    if [ "$PLAN_UDEV_WRITE" -eq 1 ] || [ "$PLAN_MOD_WRITE" -eq 1 ]; then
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

# ---------- backup folder ----------

BACKUP_DIR=

BACKUP_DIR=

config_needs_edit() {
    [ -f "$1" ] && [ "$(block_count "$1" "$2" "$3")" -eq 0 ]
}

backup_needed() {
    config_needs_edit "$KEYBINDS" "$KEYBINDS_BLOCK" 5 && return 0
    config_needs_edit "$SETTINGS" "$SETTINGS_BLOCK" 4 && return 0
    config_needs_edit "$WMOD" "$WMOD_BLOCK" 11 && return 0
    config_needs_edit "$WLAYOUT" "$WLAYOUT_LINE" 1 && return 0
    config_needs_edit "$WCSS" "$WCSS_BLOCK" 22 && return 0
    for bn_u in $UNITS; do
        if [ "$(unit_state "$bn_u")" = conflict ] && [ "$FORCE" -eq 1 ]; then
            return 0
        fi
    done
    for bn_s in $CAMPAD_SCRIPTS; do
        if [ "$(script_state "$bn_s")" = conflict ] && [ "$FORCE" -eq 1 ]; then
            return 0
        fi
    done
    if [ "$SYSTEM_DO" -eq 1 ] && [ "$FORCE" -eq 1 ]; then
        [ "$PLAN_UDEV_WRITE" -eq 1 ] && [ -e "$UDEV_FILE" ] && return 0
        [ "$PLAN_MOD_WRITE" -eq 1 ] && [ -e "$MODLOAD_FILE" ] && return 0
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

backup_config_if_editing() {
    if config_needs_edit "$1" "$2" "$3"; then
        backup_file "$1"
    fi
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
    backup_config_if_editing "$KEYBINDS" "$KEYBINDS_BLOCK" 5
    backup_config_if_editing "$SETTINGS" "$SETTINGS_BLOCK" 4
    backup_config_if_editing "$WMOD" "$WMOD_BLOCK" 11
    backup_config_if_editing "$WLAYOUT" "$WLAYOUT_LINE" 1
    backup_config_if_editing "$WCSS" "$WCSS_BLOCK" 22
    for bf_u in $UNITS; do
        if [ "$(unit_state "$bf_u")" = conflict ] && [ "$FORCE" -eq 1 ]; then
            backup_file "$SYSTEMD_USER/$bf_u.service"
        fi
    done
    for bf_s in $CAMPAD_SCRIPTS; do
        if [ "$(script_state "$bf_s")" = conflict ] && [ "$FORCE" -eq 1 ]; then
            backup_file "$HYPR_SCRIPTS/$bf_s"
        fi
    done
    if [ "$SYSTEM_DO" -eq 1 ] && [ "$FORCE" -eq 1 ]; then
        [ "$PLAN_UDEV_WRITE" -eq 1 ] && [ -e "$UDEV_FILE" ] && backup_file "$UDEV_FILE"
        [ "$PLAN_MOD_WRITE" -eq 1 ] && [ -e "$MODLOAD_FILE" ] && backup_file "$MODLOAD_FILE"
    fi
    say "MANIFEST written: $BACKUP_DIR/MANIFEST"
else
    say "backup folder: none (no existing file is changed)"
fi

# ---------- apply: execution ----------

section "Applying"

UNIT_CHANGED=0
for ap_u in $UNITS; do
    ap_path="$SYSTEMD_USER/$ap_u.service"
    ap_state=$(unit_state "$ap_u")
    case "$ap_state" in
        absent|conflict)
            if [ "$ap_state" = conflict ] && [ "$FORCE" -ne 1 ]; then
                say "skipped (differs; use --force): $ap_path"
                add_skipped "$ap_path (differs; use --force to replace)"
                continue
            fi
            mkdir -p "$SYSTEMD_USER" || die "cannot create $SYSTEMD_USER"
            unit_expected "$ap_u" > "$ap_path" || die "cannot write $ap_path"
            chmod 644 "$ap_path" || die "cannot chmod $ap_path"
            if [ "$ap_state" = conflict ]; then
                say "replaced: $ap_path"
                add_changed "replaced: $ap_path"
            else
                say "installed: $ap_path"
                add_changed "installed: $ap_path"
            fi
            UNIT_CHANGED=1
            ;;
    esac
done
if [ "$UNIT_CHANGED" -eq 1 ]; then
    say "run: systemctl --user daemon-reload"
    if ! dr_out=$("$SYSTEMCTL" --user daemon-reload 2>&1); then
        [ -n "$dr_out" ] && say "error: systemctl --user daemon-reload: $dr_out"
        die "systemctl --user daemon-reload failed"
    fi
fi
maybe_test_abort units

mkdir -p "$HYPR_SCRIPTS" || die "cannot create $HYPR_SCRIPTS"
for ap_s in $CAMPAD_SCRIPTS; do
    ap_path="$HYPR_SCRIPTS/$ap_s"
    ap_state=$(script_state "$ap_s")
    case "$ap_state" in
        absent|conflict)
            if [ "$ap_state" = conflict ] && [ "$FORCE" -ne 1 ]; then
                say "skipped (differs; use --force): $ap_path"
                add_skipped "$ap_path (differs; use --force to replace)"
                continue
            fi
            cp "$REPO/scripts/$ap_s" "$ap_path" || die "cannot copy $ap_path"
            chmod 755 "$ap_path" || die "cannot chmod $ap_path"
            if [ "$ap_state" = conflict ]; then
                say "replaced: $ap_path"
                add_changed "replaced: $ap_path"
            else
                say "installed: $ap_path"
                add_changed "installed: $ap_path"
            fi
            ;;
        installed)
            if [ ! -x "$ap_path" ]; then
                chmod 755 "$ap_path" || die "cannot chmod $ap_path"
                say "chmod 755: $ap_path"
                add_changed "chmod 755: $ap_path"
            fi
            ;;
    esac
done
maybe_test_abort scripts

append_block_to() {
    ab_file=$1
    ab_block=$2
    ab_tmp=$(mktemp "${TMPDIR:-/tmp}/campad-install.XXXXXX") || return 1
    if [ -s "$ab_file" ] && [ -n "$(tail -c 1 "$ab_file" 2>/dev/null)" ]; then
        { cat "$ab_file"; printf '\n'; } > "$ab_tmp" || { rm -f "$ab_tmp"; return 1; }
    else
        if [ -f "$ab_file" ]; then
            cat "$ab_file" > "$ab_tmp" || { rm -f "$ab_tmp"; return 1; }
        else
            : > "$ab_tmp" || { rm -f "$ab_tmp"; return 1; }
        fi
    fi
    printf '%s' "$ab_block" >> "$ab_tmp" || { rm -f "$ab_tmp"; return 1; }
    if [ -n "$(printf '%s' "$ab_block" | tail -c 1 2>/dev/null)" ]; then
        printf '\n' >> "$ab_tmp" || { rm -f "$ab_tmp"; return 1; }
    fi
    cat "$ab_tmp" > "$ab_file" || { rm -f "$ab_tmp"; return 1; }
    rm -f "$ab_tmp"
    return 0
}

insert_wmod_block() {
    iw_file=$1
    iw_block=$2
    iw_tmp=$(mktemp "${TMPDIR:-/tmp}/campad-install.XXXXXX") || return 1
    iw_ends_nl=1
    if [ -n "$(tail -c 1 "$iw_file" 2>/dev/null)" ]; then
        iw_ends_nl=0
    fi
    CAMPAD_BLOCK="$iw_block" CAMPAD_ENDS_NL="$iw_ends_nl" awk '
        { line[++n] = $0 }
        END {
            last = 0
            for (i = 1; i <= n; i++) {
                if (line[i] ~ /^[[:space:]]*}[[:space:]]*$/) last = i
            }
            if (last == 0) exit 1
            for (i = 1; i < last; i++) print line[i]
            printf "%s", ENVIRON["CAMPAD_BLOCK"]
            printf "\n"
            for (i = last; i <= n; i++) {
                if (i < n || ENVIRON["CAMPAD_ENDS_NL"] == "1") {
                    printf "%s\n", line[i]
                } else {
                    printf "%s", line[i]
                }
            }
        }' "$iw_file" > "$iw_tmp" || { rm -f "$iw_tmp"; return 1; }
    cat "$iw_tmp" > "$iw_file" || { rm -f "$iw_tmp"; return 1; }
    rm -f "$iw_tmp"
    return 0
}

insert_layout_line() {
    il_file=$1
    il_line=$2
    il_tmp=$(mktemp "${TMPDIR:-/tmp}/campad-install.XXXXXX") || return 1
    il_ends_nl=1
    if [ -n "$(tail -c 1 "$il_file" 2>/dev/null)" ]; then
        il_ends_nl=0
    fi
    CAMPAD_LINE="$il_line" CAMPAD_ENDS_NL="$il_ends_nl" awk '
        { line[++n] = $0 }
        END {
            anchor = 0
            for (i = 1; i <= n; i++) {
                if (line[i] ~ /^[[:space:]]*"tray",[[:space:]]*$/) { anchor = i; break }
            }
            if (anchor == 0) {
                for (i = 1; i <= n; i++) {
                    if (line[i] ~ /"modules-right"[[:space:]]*:[[:space:]]*\[/) { anchor = i; break }
                }
            }
            if (anchor == 0) exit 1
            for (i = 1; i <= n; i++) {
                if (i < n || ENVIRON["CAMPAD_ENDS_NL"] == "1") {
                    printf "%s\n", line[i]
                } else {
                    printf "%s", line[i]
                }
                if (i == anchor) {
                    printf "%s\n", ENVIRON["CAMPAD_LINE"]
                }
            }
        }' "$il_file" > "$il_tmp" || { rm -f "$il_tmp"; return 1; }
    cat "$il_tmp" > "$il_file" || { rm -f "$il_tmp"; return 1; }
    rm -f "$il_tmp"
    return 0
}

restore_one() {
    ro_file=$1
    ro_rel=${ro_file#/}
    ro_src="$BACKUP_DIR/files/$ro_rel"
    if [ -n "$BACKUP_DIR" ] && [ -f "$ro_src" ]; then
        cp -p "$ro_src" "$ro_file" || true
        say "restored $ro_file from the backup folder"
    else
        rm -f "$ro_file"
        say "removed newly created $ro_file"
    fi
}

apply_edit() {
    ae_label=$1
    ae_file=$2
    ae_block=$3
    ae_n=$4
    ae_mode=$5
    if [ -f "$ae_file" ] && [ "$(block_count "$ae_file" "$ae_block" "$ae_n")" -eq 1 ]; then
        return 1
    fi
    if [ ! -e "$ae_file" ]; then
        mkdir -p "$(dirname "$ae_file")" || die "cannot create directory for $ae_file"
        case "$ae_mode" in
            append)
                append_block_to "$ae_file" "$ae_block" || die "cannot write $ae_file"
                ;;
            wmod)
                { printf '{\n\n'; printf '%s' "$ae_block"; printf '\n}\n'; } > "$ae_file" ||
                    die "cannot write $ae_file"
                ;;
            layout)
                { printf '{\n"modules-right": [\n'; printf '\t"custom/campad",\n'; printf ']\n}\n'; } > "$ae_file" ||
                    die "cannot write $ae_file"
                ;;
        esac
        say "created: $ae_file"
        add_changed "created: $ae_file"
        return 0
    fi
    case "$ae_mode" in
        append) append_block_to "$ae_file" "$ae_block" || die "cannot edit $ae_file" ;;
        wmod) insert_wmod_block "$ae_file" "$ae_block" || die "cannot edit $ae_file" ;;
        layout) insert_layout_line "$ae_file" "$ae_block" || die "cannot edit $ae_file" ;;
    esac
    say "edited: $ae_file"
    add_changed "edited: $ae_file"
    return 0
}

HYPR_EDITED=0
WAYBAR_EDITED=0
if apply_edit "UserKeybinds.conf" "$KEYBINDS" "$KEYBINDS_BLOCK" 5 append; then
    HYPR_EDITED=1
    maybe_test_abort keybinds
fi
if apply_edit "UserSettings.conf" "$SETTINGS" "$SETTINGS_BLOCK" 4 append; then
    HYPR_EDITED=1
    maybe_test_abort settings
fi
if apply_edit "Waybar UserModules" "$WMOD" "$WMOD_BLOCK" 11 wmod; then
    WAYBAR_EDITED=1
    if ! jsonc_check "$WMOD"; then
        say "error: Waybar UserModules is not valid JSONC after editing"
        restore_one "$WMOD"
        exit 1
    fi
    say "ok: Waybar UserModules is valid JSONC"
    maybe_test_abort wmod
fi
if apply_edit "Waybar layout" "$WLAYOUT" "$WLAYOUT_LINE" 1 layout; then
    WAYBAR_EDITED=1
    if ! jsonc_check "$WLAYOUT"; then
        say "error: Waybar layout is not valid JSONC after editing"
        restore_one "$WLAYOUT"
        exit 1
    fi
    say "ok: Waybar layout is valid JSONC"
    maybe_test_abort wlayout
fi
if apply_edit "Waybar CSS" "$WCSS" "$WCSS_BLOCK" 22 append; then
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

if [ "$VENV" -eq 1 ]; then
    section "Python virtualenv"
    say "run: $PYTHON_CMD -m venv $REPO/.venv"
    "$PYTHON_CMD" -m venv "$REPO/.venv" || die "python3 -m venv failed"
    if [ -x "$REPO/.venv/bin/pip" ]; then
        say "run: $REPO/.venv/bin/pip install -r $REPO/requirements.txt"
        "$REPO/.venv/bin/pip" install -r "$REPO/requirements.txt" ||
            die "pip install -r requirements.txt failed"
    else
        say "FAIL: $REPO/.venv/bin/pip not found after venv creation"
        FAILED=1
    fi
    if [ -x "$REPO/.venv/bin/python" ]; then
        add_changed "created: $REPO/.venv"
    fi
fi

if [ "$SYSTEM_DO" -eq 1 ]; then
    section "System tier"
    run_sudo_tee() {
        rst_target=$1
        rst_content=$2
        say "run: sudo tee $rst_target"
        printf '%s\n' "$rst_content" | "$SUDO" tee "$rst_target" ||
            die "sudo tee $rst_target failed"
    }
    if [ "$PLAN_UDEV_WRITE" -eq 1 ]; then
        run_sudo_tee "$UDEV_FILE" "$UDEV_RULE"
        say "installed: $UDEV_FILE"
        add_changed "$UDEV_FILE"
    fi
    if [ "$PLAN_MOD_WRITE" -eq 1 ]; then
        run_sudo_tee "$MODLOAD_FILE" "$MODLOAD_CONTENT"
        say "installed: $MODLOAD_FILE"
        add_changed "$MODLOAD_FILE"
    fi
    if [ "$PLAN_UDEV_WRITE" -eq 1 ] || [ "$PLAN_MOD_WRITE" -eq 1 ]; then
        say "run: sudo udevadm control --reload-rules"
        "$SUDO" udevadm control --reload-rules || die "sudo udevadm control --reload-rules failed"
        say "run: sudo udevadm trigger --name-match=uinput"
        "$SUDO" udevadm trigger --name-match=uinput || die "sudo udevadm trigger --name-match=uinput failed"
    else
        say "no system file to write; udev not reloaded"
    fi
    if [ -e "$DEV_UINPUT" ]; then
        say "ls -l $DEV_UINPUT:"
        ls -l "$DEV_UINPUT" 2>&1 | sed 's/^/  /'
    else
        say "$DEV_UINPUT: absent"
    fi
fi

# ---------- verification ----------

section "Verification"
VERIFY_FAIL=0
VERIFY_UNITS_FAIL=0
for ver_u in $UNITS; do
    if [ ! -f "$SYSTEMD_USER/$ver_u.service" ]; then
        say "FAIL: unit file missing: $SYSTEMD_USER/$ver_u.service"
        VERIFY_UNITS_FAIL=1
        VERIFY_FAIL=1
    fi
done
if [ "$VERIFY_UNITS_FAIL" -eq 0 ]; then
    say "ok: all four campad unit files are present in ~/.config/systemd/user"
fi
VERIFY_SCRIPTS_FAIL=0
for ver_s in $CAMPAD_SCRIPTS; do
    if [ ! -x "$HYPR_SCRIPTS/$ver_s" ]; then
        say "FAIL: script missing or not executable: $HYPR_SCRIPTS/$ver_s"
        VERIFY_SCRIPTS_FAIL=1
        VERIFY_FAIL=1
    fi
done
if [ "$VERIFY_SCRIPTS_FAIL" -eq 0 ]; then
    say "ok: all five campad scripts are present and executable in ~/.config/hypr/scripts"
fi

VERIFY_LINES_FAIL=0
ver_check_block() {
    vc_file=$1
    vc_block=$2
    vc_n=$3
    if [ ! -f "$vc_file" ]; then
        say "FAIL: file missing: $vc_file"
        VERIFY_LINES_FAIL=1
        VERIFY_FAIL=1
        return 0
    fi
    vc_count=$(block_count "$vc_file" "$vc_block" "$vc_n")
    if [ "$vc_count" -ne 1 ]; then
        say "FAIL: expected campad block found $vc_count times in $vc_file (expected 1)"
        VERIFY_LINES_FAIL=1
        VERIFY_FAIL=1
    fi
}
ver_check_block "$KEYBINDS" "$KEYBINDS_BLOCK" 5
ver_check_block "$SETTINGS" "$SETTINGS_BLOCK" 4
ver_check_block "$WMOD" "$WMOD_BLOCK" 11
ver_check_block "$WLAYOUT" "$WLAYOUT_LINE" 1
ver_check_block "$WCSS" "$WCSS_BLOCK" 22
if [ "$VERIFY_LINES_FAIL" -eq 0 ]; then
    say "ok: campad lines are present exactly once in the Hyprland and Waybar files"
fi
if [ -f "$WMOD" ] && jsonc_check "$WMOD"; then
    say "ok: Waybar UserModules is valid JSONC"
else
    say "FAIL: Waybar UserModules is not valid JSONC"
    VERIFY_FAIL=1
fi
if [ -f "$WLAYOUT" ] && jsonc_check "$WLAYOUT"; then
    say "ok: Waybar layout is valid JSONC"
else
    say "FAIL: Waybar layout is not valid JSONC"
    VERIFY_FAIL=1
fi
if [ "$SYSTEM_DO" -eq 1 ]; then
    if [ "$(udev_state)" = installed ] && [ "$(modload_state)" = installed ]; then
        say "ok: udev rule and modules-load file match the documented content"
    else
        say "FAIL: system udev or modules-load file is missing or has different content"
        VERIFY_FAIL=1
    fi
elif [ "$SYSTEM" -eq 1 ]; then
    info "system tier not confirmed; system files not checked"
fi

section "Summary"
say "Installed or changed by this run:"
if [ -n "$CHANGED_LIST" ]; then
    printf '%s\n' "$CHANGED_LIST" | sed 's/^/  - /'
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
print_undo_recipe
if [ "$FAILED" -eq 1 ] || [ "$VERIFY_FAIL" -eq 1 ]; then
    exit 1
fi
exit 0
