#!/bin/sh
# Start/stop the campad user service.
# The camera is exclusive while campad runs, so it is started on demand rather
# than enabled at login. A notification makes the camera state visible.
#
# Default = safe mode (campad.service, --max-contacts 2: pointer, click, scroll).
# --full  = full mode (campad-full.service, up to 4 contacts: swipe, zoom,
#           overview, float binds reachable).

FULL=0
if [ "${1:-}" = "--full" ]; then
    FULL=1
elif [ -n "${1:-}" ]; then
    echo "usage: campad-toggle.sh [--full]" >&2
    exit 2
fi

if systemctl --user is-active --quiet campad || systemctl --user is-active --quiet campad-full; then
    systemctl --user stop campad campad-full
    notify-send -a campad -i input-touchpad "campad off" "Webcam touchpad stopped"
else
    if [ "$FULL" = 1 ]; then
        systemctl --user start campad-full
        notify-send -a campad -i input-touchpad "campad on (full)" "Webcam touchpad running, up to 4 contacts"
    else
        systemctl --user start campad
        notify-send -a campad -i input-touchpad "campad on (safe)" "Webcam touchpad running: pointer, click, scroll"
    fi
fi
