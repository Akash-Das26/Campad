#!/bin/sh
# Waybar custom module for campad. Prints one JSON line.
# Active: icon and short mode name, class "active", tooltip with the unit name.
# Off: icon only, class "off" (styled dim), tooltip "campad off".

case "$0" in
    */*) script_dir=${0%/*} ;;
    *) script_dir=. ;;
esac
SCRIPT_DIR=$(CDPATH= cd -- "$script_dir" && pwd) || exit 2
. "$SCRIPT_DIR/campad-modes.sh"

ICON="󰄀"

running_unit=
for u in $CAMPAD_UNITS; do
    if systemctl --user is-active --quiet "$u"; then
        running_unit=$u
        break
    fi
done

if [ -z "$running_unit" ]; then
    printf '{"text":"%s","class":"off","tooltip":"campad off"}\n' "$ICON"
    exit 0
fi

mode=$(campad_mode_for_unit "$running_unit")
case "$mode" in
    fullnoclick) short="full-noclick" ;;
    *) short=$mode ;;
esac

printf '{"text":"%s %s","class":"active","tooltip":"campad: %s (%s)"}\n' \
    "$ICON" "$short" "$short" "$running_unit"
exit 0
