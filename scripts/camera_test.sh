#!/usr/bin/env bash
# Proposed wrapper for ONE camera-control test run (pre-registered 2026-12-22
# 17:18 IST; NOT run yet). Offline proposal only.
#
# What it does:
#   1. Saves all controls of the camera node with `v4l2-ctl --list-ctrls`.
#   2. Applies one control setting.
#   3. Runs `calibrate.py --placement2 --dry-run --save-video --note "..."`.
#   4. Restores the saved controls on EXIT/INT/TERM (auto_exposure back to its
#      saved value, 3), then writes `--list-ctrls` again and shows a diff.
#
# Usage:
#   scripts/camera_test.sh "<setting>" "<note>"
#
# Examples (one run each, in front lighting):
#   scripts/camera_test.sh "backlight_compensation=1" "front lamp, BLC on"
#   scripts/camera_test.sh "auto_exposure=1,exposure_time_absolute=40,gain=0" "front lamp, manual 4 ms"
#   scripts/camera_test.sh "auto_exposure=1,exposure_time_absolute=80,gain=0" "front lamp, manual 8 ms"
#   scripts/camera_test.sh "auto_exposure=1,exposure_time_absolute=160,gain=0" "front lamp, manual 16 ms"
#
# Baseline arm: plain calibrate.py --placement2 --dry-run --save-video --note
# "front lamp, baseline (BLC 0, auto exposure)".
#
# The saved and after files go to ${CAM_SAVE_DIR:-~/.local/share/campad/camera_test}/.
# To check that the camera is back to normal:
#   v4l2-ctl -d /dev/video0 --list-ctrls > after.txt
#   diff -u ctrls_before_<stamp>.txt after.txt      # expect no differences
set -u -o pipefail

DEV="${CAM_DEV:-/dev/video0}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PY:-$REPO/.venv/bin/python}"
SAVE_DIR="${CAM_SAVE_DIR:-$HOME/.local/share/campad/camera_test}"
CONTROLS="backlight_compensation auto_exposure exposure_time_absolute gain brightness"

usage() {
    echo "usage: $0 \"<v4l2-ctl set-ctrl value>\" \"<note>\"" >&2
    echo "  e.g. $0 \"backlight_compensation=1\" \"front lamp, BLC on\"" >&2
    echo "  e.g. $0 \"auto_exposure=1,exposure_time_absolute=80,gain=0\" \"front lamp, manual 8 ms\"" >&2
}

if [ "$#" -ne 2 ]; then
    usage
    exit 2
fi
setting="$1"
note="$2"

if [ ! -x "$PY" ]; then
    echo "error: python not found at $PY" >&2
    exit 2
fi
if ! command -v v4l2-ctl >/dev/null 2>&1; then
    echo "error: v4l2-ctl not found" >&2
    exit 2
fi

mkdir -p "$SAVE_DIR" && chmod 700 "$SAVE_DIR" || exit 2
stamp="$(date +%Y%m%d_%H%M%S)"
before="$SAVE_DIR/ctrls_before_${stamp}.txt"
after="$SAVE_DIR/ctrls_after_${stamp}.txt"
video_log="$SAVE_DIR/run_${stamp}.txt"

v4l2-ctl -d "$DEV" --list-ctrls > "$before" || {
    echo "error: cannot read controls from $DEV" >&2
    exit 2
}

orig_value() {
    # First "value=N" on the line for control $1 in the saved file.
    awk -v name="$1" '
        $1 == name {
            for (i = 1; i <= NF; i++) {
                if ($i ~ /^value=/) {
                    v = $i
                    sub(/^value=/, "", v)
                    sub(/[^0-9-].*$/, "", v)
                    print v
                    exit
                }
            }
        }' "$before"
}

orig_blc="$(orig_value backlight_compensation)"
orig_auto="$(orig_value auto_exposure)"
orig_exp="$(orig_value exposure_time_absolute)"
orig_gain="$(orig_value gain)"
orig_bright="$(orig_value brightness)"

for pair in "backlight_compensation=$orig_blc" "auto_exposure=$orig_auto" \
            "exposure_time_absolute=$orig_exp" "gain=$orig_gain" \
            "brightness=$orig_bright"; do
    case "$pair" in
        *=) echo "error: could not read original value for ${pair%%=*}" >&2
            exit 2 ;;
    esac
done

restore() {
    local rc=$?
    trap - EXIT INT TERM
    echo ""
    echo "restoring controls from $before (original auto_exposure=$orig_auto):"
    # Exposure first while still in manual mode, then gain, BLC, brightness,
    # and auto_exposure last so it returns to its saved value (3).
    v4l2-ctl -d "$DEV" --set-ctrl="exposure_time_absolute=$orig_exp" \
        || echo "WARN: restore exposure_time_absolute failed" >&2
    v4l2-ctl -d "$DEV" --set-ctrl="gain=$orig_gain" \
        || echo "WARN: restore gain failed" >&2
    v4l2-ctl -d "$DEV" --set-ctrl="backlight_compensation=$orig_blc" \
        || echo "WARN: restore backlight_compensation failed" >&2
    v4l2-ctl -d "$DEV" --set-ctrl="brightness=$orig_bright" \
        || echo "WARN: restore brightness failed" >&2
    v4l2-ctl -d "$DEV" --set-ctrl="auto_exposure=$orig_auto" \
        || echo "WARN: restore auto_exposure failed" >&2
    if v4l2-ctl -d "$DEV" --list-ctrls > "$after"; then
        echo "controls after restore: $after"
        diff -u "$before" "$after" || echo "WARN: controls differ from the saved state (see diff above)" >&2
    else
        echo "WARN: cannot read controls after restore" >&2
    fi
    exit "$rc"
}

trap restore EXIT INT TERM

echo "control state saved: $before"
echo "applying: $setting on $DEV"
if ! v4l2-ctl -d "$DEV" --set-ctrl="$setting"; then
    echo "error: could not apply setting: $setting" >&2
    exit 2
fi

echo "running: $PY $REPO/tools/calibrate.py --placement2 --dry-run --save-video --note \"$note\""
"$PY" "$REPO/tools/calibrate.py" --placement2 --dry-run --save-video --note "$note" 2>&1 \
    | tee "$video_log"
rc=${PIPESTATUS[0]}
echo "calibrate.py exit status: $rc"
exit "$rc"
