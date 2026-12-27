#!/bin/sh
# Start/stop the campad user service.
# The camera is exclusive while campad runs, so it is started on demand rather
# than enabled at login. A notification makes the camera state visible.
#
# Default          = safe mode (campad.service, --max-contacts 2: pointer, click, scroll).
# --full           = full mode (campad-full.service, up to 4 contacts: swipe, zoom,
#                    overview, float binds reachable).
# --full-noclick   = full mode with no camera click (campad-fullnoclick.service,
#                    --no-click, no --max-contacts: up to 4 contacts; click with
#                    the physical touchpad or the keyboard).
# --pointer        = pointer and scroll mode (campad-pointer.service, --max-contacts 2
#                    --no-click: no camera click; click with the physical touchpad or
#                    the keyboard).

MODE=safe
if [ "${1:-}" = "--full" ]; then
    MODE=full
elif [ "${1:-}" = "--full-noclick" ]; then
    MODE=fullnoclick
elif [ "${1:-}" = "--pointer" ]; then
    MODE=pointer
elif [ -n "${1:-}" ]; then
    echo "usage: campad-toggle.sh [--full|--full-noclick|--pointer]" >&2
    exit 2
fi

UNITS="campad campad-full campad-fullnoclick campad-pointer"
active=
for u in $UNITS; do
    if systemctl --user is-active --quiet "$u"; then
        active=1
        break
    fi
done

if [ -n "$active" ]; then
    systemctl --user stop $UNITS
    notify-send -a campad -i input-touchpad "campad off" "Webcam touchpad stopped"
else
    if [ "$MODE" = full ]; then
        systemctl --user start campad-full
        notify-send -a campad -i input-touchpad "campad on (full)" "Webcam touchpad running, up to 4 contacts"
    elif [ "$MODE" = fullnoclick ]; then
        systemctl --user start campad-fullnoclick
        notify-send -a campad -i input-touchpad "campad on (full, no click)" "Webcam touchpad running: up to 4 contacts, no camera click"
    elif [ "$MODE" = pointer ]; then
        systemctl --user start campad-pointer
        notify-send -a campad -i input-touchpad "campad on (pointer)" "Webcam touchpad running: pointer and scroll, no camera click"
    else
        systemctl --user start campad
        notify-send -a campad -i input-touchpad "campad on (safe)" "Webcam touchpad running: pointer, click, scroll"
    fi
fi
