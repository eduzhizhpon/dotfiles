#!/usr/bin/env bash
# ==============================================================================
# Core Module Setup Hook
# ==============================================================================
set -e

# Enable gnome-keyring daemon user service if systemd is available
if command -v systemctl &>/dev/null; then
    systemctl --user daemon-reexec 2>/dev/null || true
    systemctl --user enable gnome-keyring-daemon.service 2>/dev/null || true
fi

# Configure mwm-power helper & power-profiles-daemon if pkexec/sudo is available
if [ -x "$HOME/.config/my-wm/scripts/mwm-power-apply" ] && command -v sudo &>/dev/null; then
    sudo install -m 0755 -o root -g root "$HOME/.config/my-wm/scripts/mwm-power-apply" /usr/local/bin/mwm-power-apply 2>/dev/null || true
    if [ -d /etc/sudoers.d ]; then
        echo "$(id -un) ALL=(root) NOPASSWD: /usr/local/bin/mwm-power-apply" | sudo tee /etc/sudoers.d/90-mwm-power >/dev/null 2>&1 || true
        sudo chmod 0440 /etc/sudoers.d/90-mwm-power 2>/dev/null || true
    fi
    if command -v systemctl &>/dev/null && systemctl list-unit-files power-profiles-daemon.service &>/dev/null; then
        sudo systemctl enable --now power-profiles-daemon.service 2>/dev/null || true
    fi
fi

# Compile native C mwm-waybar-peek daemon
if [ -x "$HOME/.config/my-wm/scripts/mwm-waybar-peek" ]; then
    "$HOME/.config/my-wm/scripts/mwm-waybar-peek" --compile-only || true
fi
