"""Interactive Network & Connectivity widget plugin for mwm-widget."""

import getpass
import json
import os
import re
import shutil
import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from widgets.core.components import (  # noqa: E402
    action_button,
    card_header,
    divider,
    make_label,
    status_badge,
)

DEFAULT_ANCHOR = "cursor"

_STATE = {
    "timer_id": None,
    "busy": False,
}


def _run_cmd(cmd: list[str], timeout: float = 2.0) -> tuple[int, str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return res.returncode, res.stdout.strip()
    except (subprocess.SubprocessError, FileNotFoundError, OSError):
        return 1, ""


def _copy_to_clipboard(text: str) -> None:
    if shutil.which("wl-copy"):
        subprocess.run(["wl-copy"], input=text, text=True, check=False)
    elif shutil.which("xclip"):
        subprocess.run(["xclip", "-selection", "clipboard"], input=text, text=True, check=False)


def _refresh_waybar(sig: int = 8) -> None:
    subprocess.run(["pkill", f"-RTMIN+{sig}", "waybar"], check=False)


def _is_wifi(iface: str) -> bool:
    if os.path.isdir(f"/sys/class/net/{iface}/wireless") or os.path.isdir(f"/sys/class/net/{iface}/phy80211"):
        return True
    return bool(re.match(r"^(wl|wlan|wifi)", iface))


def _get_primary_iface() -> str:
    rc, out = _run_cmd(["ip", "-4", "route", "show", "default"])
    if rc == 0 and out:
        parts = out.splitlines()[0].split()
        if "dev" in parts:
            idx = parts.index("dev")
            if idx + 1 < len(parts):
                return parts[idx + 1]
    rc, out = _run_cmd(["ip", "-4", "-o", "addr", "show", "scope", "global"])
    if rc == 0 and out:
        for line in out.splitlines():
            cols = line.split()
            if len(cols) >= 2:
                iface = cols[1]
                if not re.match(r"^(lo|docker|br-|veth|vmnet|virbr|tailscale)", iface):
                    return iface
    return ""


def _get_wifi_info(iface: str) -> tuple[str, str]:
    ssid, sig = "", ""
    if shutil.which("nmcli"):
        rc, out = _run_cmd(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,DEVICE", "dev", "wifi"])
        if rc == 0 and out:
            for line in out.splitlines():
                if line.startswith("yes:") and line.endswith(f":{iface}"):
                    parts = line.split(":")
                    if len(parts) >= 3:
                        ssid, sig = parts[1], parts[2]
                        break
            if not ssid:
                for line in out.splitlines():
                    if line.startswith("yes:"):
                        parts = line.split(":")
                        if len(parts) >= 3:
                            ssid, sig = parts[1], parts[2]
                            break
    if not sig and os.access("/proc/net/wireless", os.R_OK):
        try:
            with open("/proc/net/wireless", encoding="utf-8") as fh:
                for line in fh:
                    if line.strip().startswith(f"{iface}:"):
                        cols = line.split()
                        if len(cols) >= 3:
                            raw = float(cols[2].rstrip("."))
                            sig = str(int(raw * 100 / 70))
                        break
        except (OSError, ValueError):
            pass
    if not ssid and shutil.which("iwgetid"):
        _, ssid = _run_cmd(["iwgetid", "-r", iface])
    return ssid, sig


def _get_interfaces() -> list[dict]:
    primary = _get_primary_iface()
    rc, out = _run_cmd(["ip", "-4", "-o", "addr", "show", "scope", "global"])
    if rc != 0 or not out:
        return []

    ifaces = []
    for line in out.splitlines():
        cols = line.split()
        if len(cols) < 4:
            continue
        iface = cols[1]
        ip = cols[3].split("/")[0]
        if iface == "lo" or iface.startswith("veth") or iface.startswith("tailscale"):
            continue

        icon = "󰛳"
        detail = iface
        if _is_wifi(iface):
            icon = "󰖩"
            ssid, sig = _get_wifi_info(iface)
            if ssid and sig:
                detail = f"{ssid} ({sig}%)"
            elif ssid:
                detail = ssid
        elif re.match(r"^(en|eth)", iface):
            icon = "󰈀"
        elif re.match(r"^(docker|br-)", iface):
            icon = "󰡨"

        ifaces.append(
            {
                "iface": iface,
                "ip": ip,
                "icon": icon,
                "detail": detail,
                "primary": iface == primary,
            }
        )
    return ifaces


def _is_tailscale_operator() -> bool:
    rc, out = _run_cmd(["tailscale", "debug", "prefs"], timeout=1.5)
    if rc != 0 or not out:
        return False
    try:
        data = json.loads(out)
        return data.get("OperatorUser") == getpass.getuser()
    except ValueError:
        return False


def _get_tailscale_state() -> dict | None:
    if not shutil.which("tailscale"):
        return None

    rc, _ = _run_cmd(["systemctl", "is-active", "--quiet", "tailscaled"])
    if rc != 0:
        return {"state": "daemon_stopped", "ip": "", "host": "", "is_operator": False}

    _, status_raw = _run_cmd(["tailscale", "status", "--json"], timeout=2.0)
    backend_state = "Stopped"
    host = ""
    if status_raw:
        try:
            data = json.loads(status_raw)
            backend_state = data.get("BackendState") or "Stopped"
            host = (data.get("Self") or {}).get("HostName") or ""
        except ValueError:
            pass

    ip = ""
    if backend_state == "Running":
        _, ip_out = _run_cmd(["tailscale", "ip", "-4"])
        if ip_out:
            ip = ip_out.splitlines()[0].strip()

    return {
        "state": backend_state,
        "ip": ip,
        "host": host,
        "is_operator": _is_tailscale_operator(),
    }


def _launch_nmtui(ctx) -> None:
    if shutil.which("kitty"):
        ctx.launch_app(["kitty", "--class", "floating_nmtui", "-e", "nmtui"])
    elif shutil.which("foot"):
        ctx.launch_app(["foot", "-a", "floating_nmtui", "nmtui"])
    else:
        ctx.close()


def build_widget(ctx, embedded: bool = False) -> Gtk.Widget:
    """Build the interactive Network & Connectivity widget."""
    on_destroy()
    _STATE["busy"] = False

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root.set_size_request(330, -1)

    if not embedded:
        root.pack_start(
            card_header("Network & Connectivity", on_close=ctx.close),
            False,
            False,
            0,
        )

    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root.pack_start(body, False, False, 0)

    def _clear_box(box: Gtk.Box) -> None:
        for child in box.get_children():
            box.remove(child)

    def _run_async(cmd: list[str]) -> None:
        if _STATE["busy"]:
            return
        _STATE["busy"] = True
        refresh()

        def _worker() -> None:
            subprocess.run(cmd, check=False)
            _refresh_waybar(8)

            def _done() -> bool:
                _STATE["busy"] = False
                refresh()
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _make_copy_btn(ip: str) -> Gtk.Button:
        btn = action_button("󰆏  Copy", tooltip=f"Copy {ip}")
        btn.get_style_context().add_class("mwm-btn-sm")

        def _on_copy() -> None:
            _copy_to_clipboard(ip)
            btn.set_label("✓ Copied")
            GLib.timeout_add(1400, lambda: (btn.set_label("󰆏  Copy"), False)[1])

        btn.connect("clicked", lambda *_: _on_copy())
        return btn

    def refresh() -> bool:
        _clear_box(body)

        # 1. Active Interfaces Section
        iface_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        iface_section.get_style_context().add_class("mwm-section")

        sec_title = make_label("Interfaces", "mwm-header-subtitle")
        iface_section.pack_start(sec_title, False, False, 0)

        ifaces = _get_interfaces()
        if not ifaces:
            iface_section.pack_start(
                make_label("No active network interfaces", "mwm-subtitle"),
                False,
                False,
                0,
            )
        else:
            for item in ifaces:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                row.get_style_context().add_class("mwm-row")

                info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                info_box.set_hexpand(True)

                top_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                lbl = make_label(
                    f"{item['icon']}  {item['detail']}",
                    "mwm-title-lg" if item["primary"] else "",
                    ellipsize=True,
                    max_width_chars=24,
                )
                top_line.pack_start(lbl, False, False, 0)
                if item["primary"]:
                    top_line.pack_start(status_badge("Primary"), False, False, 0)

                ip_lbl = make_label(f"{item['iface']} • {item['ip']}", "mwm-subtitle")
                info_box.pack_start(top_line, False, False, 0)
                info_box.pack_start(ip_lbl, False, False, 0)

                row.pack_start(info_box, True, True, 0)
                row.pack_end(_make_copy_btn(item["ip"]), False, False, 0)
                iface_section.pack_start(row, False, False, 0)

        body.pack_start(iface_section, False, False, 0)

        # 2. Tailscale Section (only when installed)
        ts = _get_tailscale_state()
        if ts is not None:
            ts_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            ts_section.get_style_context().add_class("mwm-section")

            ts_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            ts_title = make_label("󰖂  Tailscale", "mwm-header-title")
            ts_title.set_hexpand(True)
            ts_header.pack_start(ts_title, True, True, 0)

            state = ts["state"]
            badge_text = {
                "Running": "Connected",
                "NeedsLogin": "Login Required",
                "daemon_stopped": "Service Stopped",
            }.get(state, "Disconnected")
            ts_header.pack_end(status_badge(badge_text), False, False, 0)
            ts_section.pack_start(ts_header, False, False, 0)

            if state == "Running" and ts["ip"]:
                ip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                host_str = f"{ts['host']} • " if ts["host"] else ""
                ip_lbl = make_label(f"{host_str}{ts['ip']}", "mwm-subtitle")
                ip_lbl.set_hexpand(True)
                ip_row.pack_start(ip_lbl, True, True, 0)
                ip_row.pack_end(_make_copy_btn(ts["ip"]), False, False, 0)
                ts_section.pack_start(ip_row, False, False, 0)

            def _run_ts_privileged(cmd: list[str], success_msg: str, error_msg: str) -> None:
                ctx.run_privileged(
                    cmd,
                    waybar_signal=8,
                    title="Tailscale",
                    icon="󰖂",
                    success_msg=success_msg,
                    error_msg=error_msg,
                    tag="tailscale",
                )

            is_operator = bool(ts.get("is_operator"))
            btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            if state == "daemon_stopped":
                b_start = action_button(
                    "Start Service",
                    on_click=lambda: _run_ts_privileged(
                        ["systemctl", "start", "tailscaled"],
                        "Service started",
                        "Failed to start tailscaled",
                    ),
                    primary=True,
                )
                b_enable = action_button(
                    "Enable & Start",
                    on_click=lambda: _run_ts_privileged(
                        ["systemctl", "enable", "--now", "tailscaled"],
                        "Service enabled and started",
                        "Failed to enable tailscaled",
                    ),
                )
                b_start.set_sensitive(not _STATE["busy"])
                b_enable.set_sensitive(not _STATE["busy"])
                btn_row.pack_start(b_start, True, True, 0)
                btn_row.pack_start(b_enable, True, True, 0)
            elif state == "Running":
                b_down = action_button(
                    "Disconnect",
                    on_click=(
                        (lambda: _run_async(["tailscale", "down"]))
                        if is_operator
                        else (
                            lambda: _run_ts_privileged(
                                ["tailscale", "down"],
                                "Disconnected",
                                "Failed to disconnect Tailscale",
                            )
                        )
                    ),
                )
                b_stop = action_button(
                    "Stop Service",
                    on_click=lambda: _run_ts_privileged(
                        ["systemctl", "stop", "tailscaled"],
                        "Service stopped",
                        "Failed to stop tailscaled",
                    ),
                )
                b_down.set_sensitive(not _STATE["busy"])
                b_stop.set_sensitive(not _STATE["busy"])
                btn_row.pack_start(b_down, True, True, 0)
                btn_row.pack_start(b_stop, True, True, 0)
            else:
                b_up = action_button(
                    "Connect",
                    on_click=(
                        (lambda: _run_async(["tailscale", "up"]))
                        if is_operator
                        else (
                            lambda: _run_ts_privileged(
                                ["tailscale", "up"],
                                "Connected",
                                "Failed to connect Tailscale",
                            )
                        )
                    ),
                    primary=True,
                )
                b_stop = action_button(
                    "Stop Service",
                    on_click=lambda: _run_ts_privileged(
                        ["systemctl", "stop", "tailscaled"],
                        "Service stopped",
                        "Failed to stop tailscaled",
                    ),
                )
                b_up.set_sensitive(not _STATE["busy"])
                b_stop.set_sensitive(not _STATE["busy"])
                btn_row.pack_start(b_up, True, True, 0)
                btn_row.pack_start(b_stop, True, True, 0)

            ts_section.pack_start(btn_row, False, False, 0)
            body.pack_start(ts_section, False, False, 0)

        # 3. Connection Manager Footer
        if shutil.which("nmtui"):
            if not embedded:
                body.pack_start(divider(), False, False, 0)
            nmtui_btn = action_button(
                "󰒓  Open Connection Manager (nmtui)",
                on_click=lambda: _launch_nmtui(ctx),
            )
            body.pack_start(nmtui_btn, False, False, 0)

        body.show_all()
        return True

    refresh()
    _STATE["timer_id"] = GLib.timeout_add_seconds(4, refresh)
    return root


def on_destroy() -> None:
    """Clean up background refresh timer."""
    if _STATE["timer_id"] is not None:
        GLib.source_remove(_STATE["timer_id"])
        _STATE["timer_id"] = None
