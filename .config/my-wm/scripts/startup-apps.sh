#!/usr/bin/env bash

# GTK 4 dark theme
gsettings set org.gnome.desktop.interface color-scheme prefer-dark

# Root password modal
if [ -f /usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1 ]; then
    killall polkit-gnome-authentication-agent-1 2>/dev/null || true
    /usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1 &
fi

# Composer
if [ "${XDG_SESSION_TYPE:-}" = "x11" ]; then
    killall picom 2>/dev/null || true
    picom --config ~/.config/picom/picom.conf &
fi


# Notification - dunst
if [ "$(command -v dunst)" ]; then
    killall dunst 2>/dev/null || true
    if [ -f ~/.config/my-wm/theme/generated/dunstrc ]; then
        dunst -config ~/.config/my-wm/theme/generated/dunstrc >/dev/null 2>&1 &
    else
        dunst >/dev/null 2>&1 &
    fi
fi

if [ "$(command -v wl-paste)" ]; then
    killall wl-paste 2>/dev/null || true
    wl-paste --watch cliphist store >/dev/null 2>&1 &
fi

# RClone to sync OneDrive
# if [ "$(command -v rclone)" ]; then
	# rclone --vfs-cache-mode writes mount OneDrive:sql-scripts ~/Documents/sql-scripts >/dev/null 2>&1 &
# fi

# Megasync
if [ "$(command -v megasync)" ]; then
	killall megasync 2>/dev/null || true
	megasync >/dev/null 2>&1 &
fi

# Power & Battery Performance Daemon (auto-switches AC/Battery profiles)
if [ -x ~/.config/my-wm/scripts/mwm-power ]; then
    ~/.config/my-wm/scripts/mwm-power daemon >/dev/null 2>&1 &
fi

# Monitor Hotplug Daemon (auto-reloads Waybar and output layouts on HDMI/DP connect/disconnect)
if [ -x ~/.config/my-wm/scripts/mwm-monitor-daemon ]; then
    ~/.config/my-wm/scripts/mwm-monitor-daemon >/dev/null 2>&1 &
fi

# Night Light / Blue Light Filter (applies saved schedule or temperature)
if [ -x ~/.config/my-wm/scripts/mwm-nightlight ]; then
    ~/.config/my-wm/scripts/mwm-nightlight init >/dev/null 2>&1 &
fi

# Fullscreen Top-Edge Waybar Auto-Peek Daemon (native C binary, 400ms dwell / 300ms leave)
if [ -x ~/.config/my-wm/scripts/mwm-waybar-peek ]; then
    ~/.config/my-wm/scripts/mwm-waybar-peek >/dev/null 2>&1 &
fi


