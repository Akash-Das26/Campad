#!/bin/sh
# Append one wall-clock timestamp to the newest live session's marks file.
# Reads or sends nothing else (apart from the optional "mark" notification).

data="${CAMPAD_DATA_DIR:-$HOME/.local/share/campad}"
rec="$data/recordings"
mkdir -p "$rec" 2>/dev/null

latest=$(ls -1t "$rec"/live_*.npz 2>/dev/null | grep -v '_partial\.npz$' | head -n 1)
if [ -n "$latest" ]; then
    base=$(basename "$latest" .npz)
    epoch=${base#live_}
    out="$rec/marks_${epoch}.txt"
else
    out="$rec/marks_fallback.txt"
fi

printf '%.3f\n' "$(date +%s.%N)" >> "$out"

if command -v notify-send >/dev/null 2>&1; then
    notify-send -a campad "mark" >/dev/null 2>&1 || true
fi
