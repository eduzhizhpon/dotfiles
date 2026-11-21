#!/usr/bin/env bash

[ -f ~/.device/.env ] && source ~/.device/.env
if [ -z "$DEVICE" ]; then
    DEVICE="scarlet"
fi

JSON_CONF="$HOME/.config/my-wm/configs/$DEVICE.json"
DEVICE_MONITOR_CONF="$HOME/.config/sway/configs/$DEVICE.conf"

# --- 1) If device has JSON config, use it ---
if [ -f "$JSON_CONF" ]; then
    echo "Loading JSON monitor config: $JSON_CONF"
    
    # Process outputs (mode, position, transform)
    jq -r '.monitors | to_entries[] | .key as $k | .value | (if .mode then " mode \(.mode)" else "" end) + (if .position then " position \(.position)" else "" end) + (if .transform then " transform \(.transform)" else "" end) | if length > 0 then "output \($k)" + . else empty end' "$JSON_CONF" | \
    while read -r cmd; do
        echo "$cmd"
        swaymsg "$cmd"
    done

    # Process relative side positioning (e.g. "side": "left" or "right")
    primary_mon=$(jq -r '.monitors | to_entries[] | select(.value.primary == true) | .key' "$JSON_CONF" | head -n 1)
    [ -z "$primary_mon" ] && primary_mon="eDP-1"
    primary_width=$(swaymsg -t get_outputs | jq -r ".[] | select(.name == \"$primary_mon\") | .current_mode.width // 1920" | head -n 1)
    [ -z "$primary_width" ] || [ "$primary_width" = "null" ] && primary_width=1920

    while IFS="|" read -r mon side; do
        [ -z "$mon" ] && continue
        # Check if monitor is currently connected/active
        if swaymsg -t get_outputs | jq -e ".[] | select(.name == \"$mon\" and .active == true)" >/dev/null 2>&1; then
            mon_width=$(swaymsg -t get_outputs | jq -r ".[] | select(.name == \"$mon\") | .current_mode.width // 1920" | head -n 1)
            [ -z "$mon_width" ] || [ "$mon_width" = "null" ] && mon_width=1920
            if [ "$side" = "left" ]; then
                swaymsg "output $mon position 0 0"
                swaymsg "output $primary_mon position $mon_width 0"
            elif [ "$side" = "right" ]; then
                swaymsg "output $primary_mon position 0 0"
                swaymsg "output $mon position $primary_width 0"
            fi
        else
            swaymsg "output $primary_mon position 0 0"
        fi
    done < <(jq -r '.monitors | to_entries[] | select(.value.side != null and .value.position == null) | "\(.key)|\(.value.side)"' "$JSON_CONF")

    # Process workspaces
    jq -r '.monitors | to_entries[] | .key as $k | .value | select(.workspaces != null) | .workspaces[] | "workspace \(. | tostring) output \($k)"' "$JSON_CONF" | \
    while read -r cmd; do
        echo "$cmd"
        swaymsg "$cmd"
    done
    
    exit 0
fi

# --- 2) If device has its own fallback conf, use it ---
if [ -f "$DEVICE_MONITOR_CONF" ]; then
    echo "Loading per-device monitor config: $DEVICE_MONITOR_CONF"
    while IFS= read -r line; do
        # Skip blank lines and comments
        [[ -z "$line" || "$line" =~ ^# ]] && continue
        echo "$line"
        swaymsg "$line"
    done < "$DEVICE_MONITOR_CONF"
    exit 0
fi

# --- 2) Fallback: auto-detect and place second monitor to the right ---
echo "Using fallback layout (auto-resolution, right side)"

# Get all active outputs
outputs=($(swaymsg -t get_outputs | jq -r '.[] | select(.active == true).name'))

if [ ${#outputs[@]} -eq 1 ]; then
    # Only 1 monitor → nothing to do
    echo "Only one monitor detected; no layout needed."
    exit 0
fi

# Assume first is primary
PRIMARY="${outputs[0]}"

# Apply auto-res for primary
swaymsg "output $PRIMARY mode current position 0 0"

X_OFFSET=$(swaymsg -t get_outputs | jq -r '.[] | select(.active == true) | .current_mode.width' | head -1)

# Apply auto-res and right positioning to the rest
for OUTPUT in "${outputs[@]:1}"; do
    swaymsg "output $OUTPUT mode current position $X_OFFSET 0"
done
