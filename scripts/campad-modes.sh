#!/bin/sh
# Shared campad mode-to-unit mapping. Source this file; do not run it.
# The toggle, menu and status scripts all use this table.

CAMPAD_UNITS="campad campad-full campad-fullnoclick campad-pointer"

# campad_unit_for_mode MODE -> systemd unit name.
# MODE is one of: safe, full, fullnoclick, pointer.
campad_unit_for_mode() {
    case "${1:-}" in
        safe) printf '%s\n' campad ;;
        full) printf '%s\n' campad-full ;;
        fullnoclick) printf '%s\n' campad-fullnoclick ;;
        pointer) printf '%s\n' campad-pointer ;;
        *) return 2 ;;
    esac
}

# campad_mode_for_unit UNIT -> short mode name (safe, full, fullnoclick, pointer).
campad_mode_for_unit() {
    case "${1:-}" in
        campad) printf '%s\n' safe ;;
        campad-full) printf '%s\n' full ;;
        campad-fullnoclick) printf '%s\n' fullnoclick ;;
        campad-pointer) printf '%s\n' pointer ;;
        *) return 2 ;;
    esac
}

# campad_mode_label MODE -> prompt label; "off" for an empty or unknown mode.
campad_mode_label() {
    case "${1:-}" in
        safe) printf '%s\n' safe ;;
        full) printf '%s\n' full ;;
        fullnoclick) printf '%s\n' "full, no click" ;;
        pointer) printf '%s\n' pointer ;;
        *) printf '%s\n' off ;;
    esac
}
