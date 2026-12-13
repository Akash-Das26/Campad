#!/bin/sh
# Start/stop the campad user service.
# The camera is exclusive while campad runs, so it is started on demand rather
# than enabled at login. A notification makes the camera state visible.

if systemctl --user is-active --quiet campad; then
    systemctl --user stop campad
    notify-send -a campad -i input-touchpad "campad off" "Webcam touchpad stopped"
else
    systemctl --user start campad
    notify-send -a campad -i input-touchpad "campad on" "Webcam touchpad running"
fi
