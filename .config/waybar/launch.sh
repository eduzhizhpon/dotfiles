#!/usr/bin/env bash

[ -f ~/.device/.env ] && source ~/.device/.env
if [ -z "$DEVICE" ]; then
  DEVICE="scarlet"
fi

waybar_path="$HOME/.config/waybar"

exec 200>/tmp/waybar-launch.lock
flock -n 200 || exit 0

systemctl --user import-environment DISPLAY WAYLAND_DISPLAY SWAYSOCK HYPRLAND_INSTANCE_SIGNATURE XDG_CURRENT_DESKTOP 2>/dev/null || true

killall -q waybar mwm-waybar-peek 2>/dev/null || true
while pgrep -x waybar >/dev/null || pgrep -x mwm-waybar-peek >/dev/null; do sleep 0.1; done
sleep 0.5

# Detect WM
if [[ "$XDG_CURRENT_DESKTOP" == *"Hyprland"* ]]; then
  wm="hyprland"
elif [[ "$XDG_CURRENT_DESKTOP" == *"sway"* ]]; then
  wm="sway"
else
  # Fallback detection
  if pgrep -x "hyprland" >/dev/null; then
    wm="hyprland"
  elif pgrep -x "sway" >/dev/null; then
    wm="sway"
  fi
fi

echo "Detected WM: $wm"

style_path="$waybar_path/style.css"
common_modules_path="$waybar_path/modules.json"
wm_config_dir="$waybar_path/configs/$wm"
wm_modules_path="$wm_config_dir/modules.json"
primary_config_path="$wm_config_dir/primary.json"
secondary_config_path="$wm_config_dir/secondary.json"
generated_config_path="/tmp/waybar-config.jsonc"
primary_monitor_path="$HOME/.config/my-wm/configs/$DEVICE.json"

echo "using waybar config $DEVICE" > /tmp/waybar-config-info

# Load and merge modules
common_modules="{}"
[ -f "$common_modules_path" ] && common_modules=$(cat "$common_modules_path")

wm_modules="{}"
[ -f "$wm_modules_path" ] && wm_modules=$(cat "$wm_modules_path")

modules_config=$(jq -s '.[0] * .[1]' <(echo "$common_modules") <(echo "$wm_modules"))

# Load layout configs
primary_specific_config="{}"
[ -f "$primary_config_path" ] && primary_specific_config=$(cat "$primary_config_path")

secondary_specific_config="{}"
[ -f "$secondary_config_path" ] && secondary_specific_config=$(cat "$secondary_config_path")

# Get monitor info
monitors=()
detected_primary=""

if [[ "$wm" == "hyprland" ]]; then
  mapfile -t monitors < <(hyprctl monitors -j | jq -r '.[] | .name')
  detected_primary=$(hyprctl monitors -j | jq -r '.[] | select(.focused == true) | .name')
elif [[ "$wm" == "sway" ]]; then
  mapfile -t monitors < <(swaymsg -t get_outputs | jq -r '.[] | select(.active == true) | .name')
  detected_primary=$(swaymsg -t get_outputs | jq -r '.[] | select(.active == true and .focused == true) | .name')
fi

configs="[]"

base_config=$(jq -s '.[0] * .[1]' <(echo "$modules_config") <(echo "$primary_specific_config"))

# Dynamically discover and inject modular toolbar buttons (toolbar/*/button.json)
toolbar_dir="$waybar_path/toolbar"
toolbar_script="$waybar_path/scripts/mwm-toolbar"
if [ -d "$toolbar_dir" ] && [ -x "$toolbar_script" ]; then
  for domain_dir in "$toolbar_dir"/*; do
    [ -d "$domain_dir" ] || continue
    btn_json="$domain_dir/button.json"
    [ -f "$btn_json" ] || continue
    domain_name=$(basename "$domain_dir")

    mod_name=$(jq -r '.module_name // ("custom/" + .id)' "$btn_json")
    pos=$(jq -r '.position // "group/hardware"' "$btn_json")
    before_mod=$(jq -r '.before // empty' "$btn_json")
    waybar_def=$(jq -c '.waybar // {}' "$btn_json")

    if "$toolbar_script" check "$domain_name" 2>/dev/null; then
      # 1. Inject or override module definition
      base_config=$(echo "$base_config" | jq --arg mod "$mod_name" --argjson def "$waybar_def" '.[$mod] = $def')

      # 2. Ensure module is present in its target container (group/* or modules-*)
      if [[ "$pos" == group/* ]]; then
        base_config=$(echo "$base_config" | jq --arg grp "$pos" --arg mod "$mod_name" --arg before "$before_mod" '
          if (.[$grp].modules // [] | index($mod)) != null then .
          elif ($before != "" and ((.[$grp].modules // []) | index($before)) != null) then
            (.[$grp].modules | index($before)) as $idx |
            .[$grp].modules = (.[$grp].modules[:$idx] + [$mod] + .[$grp].modules[$idx:])
          else
            .[$grp].modules = ((.[$grp].modules // []) + [$mod])
          end
        ')
      else
        base_config=$(echo "$base_config" | jq --arg arr "$pos" --arg mod "$mod_name" --arg before "$before_mod" '
          if (.[$arr] // [] | index($mod)) != null then .
          elif ($before != "" and ((.[$arr] // []) | index($before)) != null) then
            (.[$arr] | index($before)) as $idx |
            .[$arr] = (.[$arr][:$idx] + [$mod] + .[$arr][$idx:])
          else
            .[$arr] = ((.[$arr] // []) + [$mod])
          end
        ')
      fi
    else
      # Domain has no installed plugins -> remove from bar so no broken button appears
      if [[ "$pos" == group/* ]]; then
        base_config=$(echo "$base_config" | jq --arg grp "$pos" --arg mod "$mod_name" 'if .[$grp].modules then .[$grp].modules -= [$mod] else . end')
      else
        base_config=$(echo "$base_config" | jq --arg arr "$pos" --arg mod "$mod_name" 'if .[$arr] then .[$arr] -= [$mod] else . end')
      fi
    fi
  done
fi

primary_monitor=""
if [ -f "$primary_monitor_path" ]; then
  echo "Reading monitor config: $primary_monitor_path"
  configured_primary=$(jq -r '.monitors | to_entries[]? | select(.value.primary == true) | .key' "$primary_monitor_path")
  lid_primary=$(jq -r '.monitors | to_entries[]? | select(.value.primaryOnLid == true) | .key' "$primary_monitor_path")
  
  for m in "${monitors[@]}"; do
    if [[ "$m" == "$configured_primary" ]]; then
      primary_monitor="$configured_primary"
      break
    fi
  done
  
  if [ -z "$primary_monitor" ] && [ -n "$lid_primary" ] && [ "$lid_primary" != "null" ]; then
    for m in "${monitors[@]}"; do
      if [[ "$m" == "$lid_primary" ]]; then
        primary_monitor="$lid_primary"
        break
      fi
    done
  fi

  if [ -z "$primary_monitor" ] || [ "$primary_monitor" == "null" ]; then
    primary_monitor=$(jq -r '.name // empty' "$primary_monitor_path")
  fi
fi

if [ -z "$primary_monitor" ] || [ "$primary_monitor" == "null" ]; then
  echo "Using detected primary monitor"
  primary_monitor="$detected_primary"
fi

echo "Primary monitor: $primary_monitor"

for monitor in "${monitors[@]}"; do
  if [[ "$monitor" == "$primary_monitor" ]]; then
    # Add output to the base primary config
    config=$(jq --arg output "$monitor" '. + {output: $output}' <(echo "$base_config"))
  else
    # Merge with secondary config and add output
    config=$(jq -s --arg output "$monitor" '.[0] * .[1] | . + {output: $output}' <(echo "$base_config") <(echo "$secondary_specific_config"))
  fi
  configs=$(echo "$configs" | jq ". + [$config]")
done

configs=$(echo "$configs" | sed "s/\${primary}/$primary_monitor/g")

echo "$configs" > "$generated_config_path"
rm -f /tmp/waybar-overlay-config.jsonc /tmp/waybar-overlay.pid

# Release the lock before spawning waybar to avoid fd inheritance
flock -u 200
exec 200>&-

nohup waybar -c "$generated_config_path" -s "$style_path" >/dev/null 2>&1 &
echo $! > /tmp/waybar-main.pid
disown

if [ -x "$HOME/.config/my-wm/scripts/mwm-waybar-peek" ]; then
  nohup "$HOME/.config/my-wm/scripts/mwm-waybar-peek" >/dev/null 2>&1 &
  disown
fi
