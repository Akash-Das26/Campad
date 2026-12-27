# Waybar module (optional)

Waybar only. Install `scripts/campad-status.sh` and `scripts/campad-modes.sh` to
`~/.config/hypr/scripts/` (mode 755). Hidden while campad is off; shows the icon
and short mode name while on. Left click opens the campad menu; right click stops
all four campad units.

## 1. Module (add to `~/.config/waybar/UserModules`)

```json
"custom/campad": {
  "return-type": "json",
  "exec": "$HOME/.config/hypr/scripts/campad-status.sh",
  "interval": 1,
  "format": "{}",
  "on-click": "$HOME/.config/hypr/scripts/campad-menu.sh",
  "on-click-right": "systemctl --user stop campad campad-full campad-fullnoclick campad-pointer",
  "tooltip": true,
  "escape": false
}
```

## 2. Layout (add next to `"tray"` in `modules-right` of `~/.config/waybar/config`)

```json
"tray",
"custom/campad",
```

## 3. Style (append to the active `~/.config/waybar/style.css`)

```css
#custom-campad { color: #fcba03; padding: 3px 6px; }
#custom-campad.off { padding: 0; margin: 0; min-width: 0; opacity: 0; }
#custom-campad.active { color: cyan; background: rgba(137, 180, 250, 0.25); border-radius: 8px; }
```

Reload with `systemctl --user reload waybar.service` (fallback: `kill -SIGUSR2 "$(pgrep -x waybar)"`).
