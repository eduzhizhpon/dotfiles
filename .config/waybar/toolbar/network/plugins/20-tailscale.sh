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
            echo "󰖂 Tailscale: Conectado${ip:+ • ${ip}}"
            ;;
        NeedsLogin)
            echo "󰖂 Tailscale: Requiere Login"
            ;;
        daemon_stopped)
            echo "󰖂 Tailscale: Servicio detenido"
            ;;
        *)
            echo "󰖂 Tailscale: Desconectado"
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
        echo "󰖂  Tailscale: Iniciar servicio tailscaled"
        echo "󰖂  Tailscale: Habilitar e iniciar tailscaled"
    elif [ "$state" = "Running" ]; then
        [ -n "$ip" ] && echo "󰖂  Tailscale: ${ip} (Copiar IP)"
        echo "󰖂  Tailscale: Desconectar (down)"
        echo "󰖂  Tailscale: Detener servicio tailscaled"
    else
        echo "󰖂  Tailscale: Conectar (up)"
        echo "󰖂  Tailscale: Detener servicio tailscaled"
        echo "󰖂  Tailscale: Deshabilitar servicio tailscaled"
    fi
}

plugin_menu_handle() {
    local chosen="$1"

    case "$chosen" in
        "󰖂  Tailscale: "*": "*"(Copiar IP)"|"󰖂  Tailscale: "*"(Copiar IP)")
            local ip
            ip=$(tailscale ip -4 2>/dev/null | head -n 1 || true)
            if [ -n "$ip" ]; then
                copy_to_clipboard "$ip"
                notify_toolbar "Tailscale" "IP copiada al portapapeles: ${ip}"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Conectar (up)")
            if pkexec tailscale up; then
                notify_toolbar "Tailscale" "Tailscale conectado"
            else
                notify_toolbar "Tailscale" "Fallo al conectar Tailscale"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Desconectar (down)")
            if pkexec tailscale down; then
                notify_toolbar "Tailscale" "Tailscale desconectado"
            else
                notify_toolbar "Tailscale" "Fallo al desconectar Tailscale"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Iniciar servicio tailscaled")
            if pkexec systemctl start tailscaled; then
                notify_toolbar "Tailscale" "Servicio tailscaled iniciado"
            else
                notify_toolbar "Tailscale" "Fallo al iniciar tailscaled"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Habilitar e iniciar tailscaled")
            if pkexec systemctl enable --now tailscaled; then
                notify_toolbar "Tailscale" "Servicio tailscaled habilitado e iniciado"
            else
                notify_toolbar "Tailscale" "Fallo al habilitar tailscaled"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Detener servicio tailscaled")
            if pkexec systemctl stop tailscaled; then
                notify_toolbar "Tailscale" "Servicio tailscaled detenido"
            else
                notify_toolbar "Tailscale" "Fallo al detener tailscaled"
            fi
            return 0
            ;;
        "󰖂  Tailscale: Deshabilitar servicio tailscaled")
            if pkexec systemctl disable --now tailscaled; then
                notify_toolbar "Tailscale" "Servicio tailscaled deshabilitado"
            else
                notify_toolbar "Tailscale" "Fallo al deshabilitar tailscaled"
            fi
            return 0
            ;;
    esac
    return 1
}
