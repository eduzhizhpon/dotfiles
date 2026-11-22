#!/usr/bin/env bash
# ==============================================================================
# Toolbar Plugin: network / 20-tailscale
# Responsibility: Automatically integrates Tailscale status into the network
#                 tooltip and Rofi menu ONLY when tailscale is installed.
# ==============================================================================

plugin_is_available() {
    command -v tailscale &>/dev/null
}

_ts_get_state() {
    if ! systemctl is-active --quiet tailscaled 2>/dev/null; then
        echo "daemon_stopped||"
        return 0
    fi
    local status_json
    status_json=$(tailscale status --json 2>/dev/null || true)
    local backend_state
    backend_state=$(echo "$status_json" | jq -r '.BackendState // empty' 2>/dev/null || true)
    local ip=""
    local host=""
    if [ "$backend_state" = "Running" ]; then
        ip=$(tailscale ip -4 2>/dev/null | head -n 1 || true)
        host=$(echo "$status_json" | jq -r '.Self.HostName // empty' 2>/dev/null || true)
    fi
    echo "${backend_state:-Stopped}|${ip}|${host}"
}

# Concise single-line tooltip summary for Tailscale
plugin_tooltip() {
    local ts_info
    ts_info=$(_ts_get_state)
    local state="${ts_info%%|*}"
    local rest="${ts_info#*|}"
    local ip="${rest%%|*}"

    case "$state" in
        Running)
            echo "󰖂 Tailscale: Connected${ip:+ • ${ip}}"
            ;;
        NeedsLogin)
            echo "󰖂 Tailscale: Login Required"
            ;;
        daemon_stopped)
            echo "󰖂 Tailscale: Service Stopped"
            ;;
        *)
            echo "󰖂 Tailscale: Disconnected"
            ;;
    esac
}

plugin_menu_items() {
    local ts_info
    ts_info=$(_ts_get_state)
    local state="${ts_info%%|*}"
    local rest="${ts_info#*|}"
    local ip="${rest%%|*}"

    if [ "$state" = "daemon_stopped" ]; then
        echo "󰖂  Tailscale: Start tailscaled Service"
        echo "󰖂  Tailscale: Enable & Start tailscaled"
    elif [ "$state" = "Running" ]; then
        [ -n "$ip" ] && echo "󰖂  Tailscale: ${ip} (Copy IP)"
        echo "󰖂  Tailscale: Disconnect (down)"
        echo "󰖂  Tailscale: Stop tailscaled Service"
    else
        echo "󰖂  Tailscale: Connect (up)"
        echo "󰖂  Tailscale: Stop tailscaled Service"
        echo "󰖂  Tailscale: Disable tailscaled Service"
    fi
}

plugin_menu_handle() {
    local chosen="$1"

    case "$chosen" in
        "󰖂  Tailscale: "*": "*"(Copy IP)"|"󰖂  Tailscale: "*"(Copy IP)")
            local ip
            ip=$(tailscale ip -4 2>/dev/null | head -n 1 || true)
            if [ -n "$ip" ]; then
                copy_to_clipboard "$ip"
                notify_toolbar "Tailscale" "Copied IP to clipboard: ${ip}"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Connect (up)")
            if pkexec tailscale up; then
                notify_toolbar "Tailscale" "Tailscale connected"
            else
                notify_toolbar "Tailscale" "Failed to connect Tailscale"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Disconnect (down)")
            if pkexec tailscale down; then
                notify_toolbar "Tailscale" "Tailscale disconnected"
            else
                notify_toolbar "Tailscale" "Failed to disconnect Tailscale"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Start tailscaled Service")
            if pkexec systemctl start tailscaled; then
                notify_toolbar "Tailscale" "tailscaled service started"
            else
                notify_toolbar "Tailscale" "Failed to start tailscaled"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Enable & Start tailscaled")
            if pkexec systemctl enable --now tailscaled; then
                notify_toolbar "Tailscale" "tailscaled service enabled and started"
            else
                notify_toolbar "Tailscale" "Failed to enable tailscaled"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Stop tailscaled Service")
            if pkexec systemctl stop tailscaled; then
                notify_toolbar "Tailscale" "tailscaled service stopped"
            else
                notify_toolbar "Tailscale" "Failed to stop tailscaled"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Disable tailscaled Service")
            if pkexec systemctl disable --now tailscaled; then
                notify_toolbar "Tailscale" "tailscaled service disabled"
            else
                notify_toolbar "Tailscale" "Failed to disable tailscaled"
            fi
            return 0
            ;;
    esac
    return 1
}
