#!/usr/bin/env bash
# ==============================================================================
# Toolbar Plugin: network / 10-lan
# Responsibility: Primary Wi-Fi / Ethernet status, concise tooltip (primary
#                 interface + IP), and Rofi menu for all interfaces & nmtui.
# ==============================================================================

_lan_is_wifi() {
    local iface="$1"
    [ -d "/sys/class/net/$iface/wireless" ] || [ -d "/sys/class/net/$iface/phy80211" ] || [[ "$iface" =~ ^(wl|wlan|wifi) ]]
}

_lan_get_primary() {
    local default_route
    default_route=$(ip -4 route show default 2>/dev/null | head -n 1 || true)
    local primary_iface
    primary_iface=$(echo "$default_route" | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}')
    if [ -z "$primary_iface" ]; then
        primary_iface=$(ip -4 -o addr show scope global 2>/dev/null | awk '{print $2}' | grep -Ev '^(lo|docker|br-|veth|vmnet|virbr|tailscale)' | head -n 1 || true)
    fi
    echo "$primary_iface"
}

_lan_get_ip() {
    local iface="$1"
    [ -z "$iface" ] && return 0
    ip -4 -o addr show dev "$iface" scope global 2>/dev/null | awk '{sub(/\/.*/, "", $4); print $4; exit}'
}

_lan_get_wifi_info() {
    local iface="$1"
    local ssid=""
    local sig=""
    if command -v nmcli &>/dev/null; then
        local nm_line
        nm_line=$(nmcli -t -f ACTIVE,SSID,SIGNAL,DEVICE dev wifi 2>/dev/null | grep "^yes:.*:$iface$" | head -n 1 || true)
        [ -z "$nm_line" ] && nm_line=$(nmcli -t -f ACTIVE,SSID,SIGNAL dev wifi 2>/dev/null | grep "^yes:" | head -n 1 || true)
        if [ -n "$nm_line" ]; then
            ssid=$(echo "$nm_line" | cut -d: -f2)
            sig=$(echo "$nm_line" | cut -d: -f3)
        fi
    fi
    if [ -z "$sig" ] && [ -r /proc/net/wireless ]; then
        sig=$(awk -v dev="${iface}:" '$1 == dev {gsub(/\./, "", $3); print int($3 * 100 / 70)}' /proc/net/wireless 2>/dev/null || true)
    fi
    if [ -z "$ssid" ] && command -v iwgetid &>/dev/null; then
        ssid=$(iwgetid -r "$iface" 2>/dev/null || true)
    fi
    echo "${ssid}|${sig}"
}

plugin_is_available() {
    command -v ip &>/dev/null
}

# Format: "text|class|badge"
plugin_bar() {
    local iface
    iface=$(_lan_get_primary)
    if [ -z "$iface" ]; then
        echo "󱛅|disconnected|"
        return 0
    fi

    if _lan_is_wifi "$iface"; then
        local wifi_info
        wifi_info=$(_lan_get_wifi_info "$iface")
        local sig="${wifi_info##*|}"
        if [ -n "$sig" ]; then
            echo "󰖩 ${sig}%|wifi|"
        else
            echo "󰖩|wifi|"
        fi
    else
        echo "󰈀|ethernet|"
    fi
}

# Concise tooltip: only the primary connection and its IP
plugin_tooltip() {
    local iface
    iface=$(_lan_get_primary)
    if [ -z "$iface" ]; then
        echo "󱛅 Red: Desconectado"
        return 0
    fi

    local ip
    ip=$(_lan_get_ip "$iface")
    ip="${ip:-Sin IP}"

    if _lan_is_wifi "$iface"; then
        local wifi_info
        wifi_info=$(_lan_get_wifi_info "$iface")
        local ssid="${wifi_info%%|*}"
        local sig="${wifi_info##*|}"
        local label="${ssid:-$iface}"
        [ -n "$sig" ] && label="${label} (${sig}%)"
        echo "󰖩 Red: ${label} • ${ip}"
    else
        echo "󰈀 Red: ${iface} • ${ip}"
    fi
}

plugin_menu_items() {
    local primary_iface
    primary_iface=$(_lan_get_primary)

    # List active interfaces with IPs in Rofi menu for quick copying
    while IFS= read -r line; do
        [ -z "$line" ] && continue
        local iface
        iface=$(echo "$line" | awk '{print $2}')
        local cidr
        cidr=$(echo "$line" | awk '{print $4}')
        local ip="${cidr%%/*}"

        # Skip loopback, ephemeral veth, and tailscale (handled by tailscale plugin)
        [[ "$iface" == "lo" || "$iface" =~ ^veth || "$iface" =~ ^tailscale ]] && continue

        local icon="󰛳"
        local tag=""
        if _lan_is_wifi "$iface"; then
            icon="󰖩"
        elif [[ "$iface" =~ ^(en|eth) ]]; then
            icon="󰈀"
        elif [[ "$iface" =~ ^(docker|br-) ]]; then
            icon="󰡨"
        fi
        [ "$iface" = "$primary_iface" ] && tag=" [Principal]"

        echo "${icon}  ${iface}: ${ip}${tag} (Copiar IP)"
    done < <(ip -4 -o addr show scope global 2>/dev/null)

    if command -v nmtui &>/dev/null; then
        echo "󰒓  Abrir gestor de conexiones (nmtui)"
    fi
}

plugin_menu_handle() {
    local chosen="$1"

    case "$chosen" in
        "󰒓  Abrir gestor de conexiones (nmtui)")
            if command -v kitty &>/dev/null; then
                kitty --class floating_nmtui -e nmtui &
            elif command -v foot &>/dev/null; then
                foot -a floating_nmtui nmtui &
            fi
            return 0
            ;;
        *"(Copiar IP)")
            # Only handle non-Tailscale IP lines here
            if [[ "$chosen" == *"Tailscale"* ]]; then
                return 1
            fi
            local selected_ip
            selected_ip=$(echo "$chosen" | grep -oE '([0-9]{1,3}\.){3}[0-9]{1,3}' | head -n 1 || true)
            local selected_iface
            selected_iface=$(echo "$chosen" | awk '{print $2}' | tr -d ':' || true)
            if [ -n "$selected_ip" ]; then
                copy_to_clipboard "$selected_ip"
                notify_toolbar "Red" "IP de <b>${selected_iface}</b> copiada: ${selected_ip}"
                return 0
            fi
            ;;
    esac
    return 1
}
