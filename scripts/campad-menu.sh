#!/bin/sh
# Campad mode menu.
# The camera is exclusive while campad runs, so only one unit may run at a
# time. A choice stops every campad unit, then starts the chosen one and
# waits up to 3 s for it to become active.
#
# CAMPAD_MENU_CMD overrides the menu program (used by tests): it is run as a
# shell command with the entries on stdin and CAMPAD_MENU_PROMPT in the
# environment. Otherwise the first available of rofi (-dmenu -i), wofi
# (--dmenu), fuzzel (--dmenu), tofi, bemenu, dmenu is used.

case "$0" in
    */*) script_dir=${0%/*} ;;
    *) script_dir=. ;;
esac
SCRIPT_DIR=$(CDPATH= cd -- "$script_dir" && pwd) || exit 2
. "$SCRIPT_DIR/campad-modes.sh"

notify() {
    if command -v notify-send >/dev/null 2>&1; then
        notify-send -a campad -i input-touchpad "$@" >/dev/null 2>&1 || true
    fi
}

if [ -n "${CAMPAD_MENU_CMD:-}" ]; then
    menu_mode=override
elif command -v rofi >/dev/null 2>&1; then
    menu_mode=rofi
elif command -v wofi >/dev/null 2>&1; then
    menu_mode=wofi
elif command -v fuzzel >/dev/null 2>&1; then
    menu_mode=fuzzel
elif command -v tofi >/dev/null 2>&1; then
    menu_mode=tofi
elif command -v bemenu >/dev/null 2>&1; then
    menu_mode=bemenu
elif command -v dmenu >/dev/null 2>&1; then
    menu_mode=dmenu
else
    notify "campad menu failed" "No menu program found (rofi, wofi, fuzzel, tofi, bemenu, dmenu)"
    exit 1
fi

running_unit=
for u in $CAMPAD_UNITS; do
    if systemctl --user is-active --quiet "$u"; then
        running_unit=$u
        break
    fi
done

running_mode=
if [ -n "$running_unit" ]; then
    running_mode=$(campad_mode_for_unit "$running_unit")
fi
prompt="campad: $(campad_mode_label "$running_mode")"

ENTRY_POINTER="Pointer and scroll (no click)"
ENTRY_SAFE="Safe (2 fingers, camera click)"
ENTRY_FULL="Full (up to 4 fingers, camera click)"
ENTRY_FULLNOCLICK="Full, no click (up to 4 fingers)"
ENTRY_STOP="Stop campad"
ENTRY_MARK="Mark unwanted moment"

entries="$ENTRY_POINTER
$ENTRY_SAFE
$ENTRY_FULL
$ENTRY_FULLNOCLICK"
if [ -n "$running_unit" ]; then
    entries="$entries
$ENTRY_STOP"
fi
entries="$entries
$ENTRY_MARK"

CAMPAD_MENU_PROMPT=$prompt
export CAMPAD_MENU_PROMPT

case "$menu_mode" in
    override)
        choice=$(printf '%s\n' "$entries" | sh -c "$CAMPAD_MENU_CMD")
        ;;
    rofi)
        choice=$(printf '%s\n' "$entries" | rofi -dmenu -i -p "$prompt")
        ;;
    wofi)
        choice=$(printf '%s\n' "$entries" | wofi --dmenu -p "$prompt")
        ;;
    fuzzel)
        choice=$(printf '%s\n' "$entries" | fuzzel --dmenu --prompt "$prompt")
        ;;
    tofi)
        choice=$(printf '%s\n' "$entries" | tofi --prompt-text "$prompt")
        ;;
    bemenu)
        choice=$(printf '%s\n' "$entries" | bemenu -p "$prompt")
        ;;
    dmenu)
        choice=$(printf '%s\n' "$entries" | dmenu -i -p "$prompt")
        ;;
esac

if [ -z "$choice" ]; then
    exit 0
fi

mode=
case "$choice" in
    "$ENTRY_POINTER") mode=pointer ;;
    "$ENTRY_SAFE") mode=safe ;;
    "$ENTRY_FULL") mode=full ;;
    "$ENTRY_FULLNOCLICK") mode=fullnoclick ;;
    "$ENTRY_STOP") mode=stop ;;
    "$ENTRY_MARK") mode=mark ;;
    *) exit 0 ;;
esac

if [ "$mode" = mark ]; then
    "$SCRIPT_DIR/campad-mark.sh"
    exit $?
fi

if [ "$mode" = stop ]; then
    systemctl --user stop $CAMPAD_UNITS
    notify "campad off" "Webcam touchpad stopped"
    exit 0
fi

unit=$(campad_unit_for_mode "$mode") || exit 2

if [ -n "$running_unit" ] && [ "$running_unit" = "$unit" ]; then
    notify "campad: $(campad_mode_label "$mode") already running" "Nothing changed"
    exit 0
fi

systemctl --user stop $CAMPAD_UNITS
systemctl --user start "$unit"
tries=0
while [ "$tries" -lt 15 ]; do
    if systemctl --user is-active --quiet "$unit"; then
        case "$mode" in
            pointer)
                notify "campad on (pointer)" "Webcam touchpad running: pointer and scroll, no camera click"
                ;;
            safe)
                notify "campad on (safe)" "Webcam touchpad running: pointer, click, scroll"
                ;;
            full)
                notify "campad on (full)" "Webcam touchpad running, up to 4 contacts"
                ;;
            fullnoclick)
                notify "campad on (full, no click)" "Webcam touchpad running: up to 4 contacts, no camera click"
                ;;
        esac
        exit 0
    fi
    sleep 0.2
    tries=$((tries + 1))
done

systemctl --user stop "$unit"
notify "campad failed to start: $unit" "Check: journalctl --user -u $unit -n 20"
exit 1
