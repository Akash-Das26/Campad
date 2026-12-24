#!/bin/sh
# Append one wall-clock timestamp to the running session's marks file.
# Reads or sends nothing else (apart from the notification).
#
# While campad runs, the session exists only as live_<epoch>_partial.npz
# (written every 10 s). It counts as running if that file's mtime is at most
# 30 s old and no complete live_<epoch>.npz exists yet. Without a running
# session the mark goes to marks_fallback.txt.

data="${CAMPAD_DATA_DIR:-$HOME/.local/share/campad}"
rec="$data/recordings"
log="$rec/marks_errors.log"

fail() {
    printf '%s mark FAILED: %s\n' "$(LC_ALL=C date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" >> "$log" 2>/dev/null || true
    if command -v notify-send >/dev/null 2>&1; then
        notify-send -a campad "mark FAILED: $1" >/dev/null 2>&1 || true
    fi
    exit 1
}

mkdir -p "$rec" 2>/dev/null || fail "cannot create $rec"

out="$rec/marks_fallback.txt"
latest=$(ls -1t "$rec"/live_*_partial.npz 2>/dev/null | head -n 1)
if [ -n "$latest" ]; then
    mtime=$(stat -c %Y "$latest" 2>/dev/null || echo 0)
    now=$(date +%s)
    age=$(( now - mtime ))
    if [ "$age" -le 30 ]; then
        base=$(basename "$latest" _partial.npz)
        epoch=${base#live_}
        # A complete log with the same epoch means the session has ended.
        if [ ! -e "$rec/live_${epoch}.npz" ]; then
            out="$rec/marks_${epoch}.txt"
        fi
    fi
fi

ts=$(LC_ALL=C date +%s.%N) || fail "date failed"
LC_ALL=C printf '%.3f\n' "$ts" >> "$out" 2>/dev/null || fail "cannot write $out"

if command -v notify-send >/dev/null 2>&1; then
    notify-send -a campad "mark -> $(basename "$out")" >/dev/null 2>&1 || true
fi
