"""Interactive Power & Battery widget plugin for mwm-widget."""

import glob
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from widgets.core.components import (  # noqa: E402
    action_button,
    card_header,
    make_label,
    status_badge,
)

DEFAULT_ANCHOR = "cursor"

CONFIG_FILE = Path.home() / ".config/my-wm/configs/power.json"
POWER_SCRIPT = Path.home() / ".config/my-wm/scripts/mwm-power"
INSTALLED_HELPER = Path("/usr/local/bin/mwm-power-apply")

PROFILES = (
    ("performance", "󰓅", "Performance", "Perf"),
    ("balanced", "󰾅", "Balanced", "Balanced"),
    ("power-saver", "󰾆", "Power Saver", "Saver"),
)

_STATE = {
    "timer_id": None,
    "busy": False,
}


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _load_power_config() -> dict:
    default = {
        "ac_profile": "performance",
        "bat_profile": "balanced",
        "mode": "auto",
        "override_profile": "performance",
    }
    if not CONFIG_FILE.is_file():
        return default
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        default.update({k: v for k, v in data.items() if v is not None})
    except (OSError, ValueError):
        pass
    return default


def _save_power_config(cfg: dict) -> None:
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    tmp.replace(CONFIG_FILE)


def _get_power_source() -> str:
    for ps in sorted(glob.glob("/sys/class/power_supply/*")):
        ps_path = Path(ps)
        ps_type = _read_text(ps_path / "type")
        if ps_type in ("Mains", "USB") and _read_text(ps_path / "online") == "1":
            return "ac"
    for bat in sorted(glob.glob("/sys/class/power_supply/BAT*")):
        if _read_text(Path(bat) / "status") in ("Charging", "Full"):
            return "ac"
    return "bat"


def _get_battery_info() -> dict:
    for bat in sorted(glob.glob("/sys/class/power_supply/BAT*")):
        bat_path = Path(bat)
        cap = _read_text(bat_path / "capacity")
        status = _read_text(bat_path / "status")
        power_uw = _read_text(bat_path / "power_now")
        watts = ""
        if power_uw.isdigit() and int(power_uw) > 0:
            watts = f"{int(power_uw) / 1_000_000:.1f}W"
        return {"present": True, "capacity": cap or "?", "status": status or "Unknown", "watts": watts}
    return {"present": False, "capacity": "", "status": "", "watts": ""}


def _get_hw_profile() -> str:
    if shutil.which("powerprofilesctl"):
        try:
            res = subprocess.run(
                ["powerprofilesctl", "get"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except (subprocess.SubprocessError, OSError):
            pass
    plat = _read_text(Path("/sys/firmware/acpi/platform_profile"))
    if plat == "low-power":
        return "power-saver"
    if plat in ("performance", "balanced", "power-saver"):
        return plat
    return "balanced"


def _needs_polkit_setup(hw_prof: str) -> bool:
    if not INSTALLED_HELPER.is_file() or not os.access(INSTALLED_HELPER, os.X_OK):
        return True
    try:
        res = subprocess.run(
            ["sudo", "-n", str(INSTALLED_HELPER), hw_prof],
            capture_output=True,
            timeout=1.0,
            check=False,
        )
        return res.returncode != 0
    except (subprocess.SubprocessError, OSError):
        return True


def _profile_label(profile: str) -> str:
    for key, _icon, label, _short in PROFILES:
        if key == profile:
            return label
    return profile.title()


def build_widget(ctx, embedded: bool = False) -> Gtk.Widget:
    """Build the interactive Power & Battery widget."""
    on_destroy()
    _STATE["busy"] = False

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root.set_size_request(330, -1)

    if not embedded:
        root.pack_start(
            card_header("Power & Battery", on_close=ctx.close),
            False,
            False,
            0,
        )

    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root.pack_start(body, False, False, 0)

    def _clear_box(box: Gtk.Box) -> None:
        for child in box.get_children():
            box.remove(child)

    def _run_power_async(args: list[str]) -> None:
        if _STATE["busy"] or not os.access(POWER_SCRIPT, os.X_OK):
            return
        _STATE["busy"] = True
        refresh()

        def _worker() -> None:
            subprocess.run([str(POWER_SCRIPT), *args], check=False)

            def _done() -> bool:
                _STATE["busy"] = False
                refresh()
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _set_source_profile(source: str, new_prof: str) -> None:
        cfg = _load_power_config()
        if source == "bat":
            cfg["bat_profile"] = new_prof
        else:
            cfg["ac_profile"] = new_prof
        cfg["mode"] = "auto"
        _save_power_config(cfg)
        _run_power_async(["apply"])

    def refresh() -> bool:
        _clear_box(body)

        cfg = _load_power_config()
        src = _get_power_source()
        bat = _get_battery_info()
        hw_prof = _get_hw_profile()
        mode = cfg.get("mode", "auto")
        override_prof = cfg.get("override_profile", "performance")
        bat_prof = cfg.get("bat_profile", "balanced")
        ac_prof = cfg.get("ac_profile", "performance")

        # 1. Live Status Section
        status_sec = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        status_sec.get_style_context().add_class("mwm-section")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        src_label = "  AC Power" if src == "ac" else "󰁹  Battery"
        if bat["present"]:
            bat_extra = f"{bat['capacity']}%"
            if bat["watts"]:
                bat_extra += f" • {bat['watts']}"
            src_label = f"{src_label} ({bat_extra})"
        src_lbl = make_label(src_label, "mwm-header-title")
        src_lbl.set_hexpand(True)
        top_row.pack_start(src_lbl, True, True, 0)
        top_row.pack_end(status_badge(_profile_label(hw_prof)), False, False, 0)
        status_sec.pack_start(top_row, False, False, 0)

        mode_desc = (
            f"Mode: Auto (Bat: {_profile_label(bat_prof)} | AC: {_profile_label(ac_prof)})"
            if mode == "auto"
            else f"Mode: Forced ({_profile_label(override_prof)})"
        )
        status_sec.pack_start(make_label(mode_desc, "mwm-subtitle", ellipsize=True, max_width_chars=40), False, False, 0)
        body.pack_start(status_sec, False, False, 0)

        # 2. Active Mode / Force Profile Section
        mode_sec = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        mode_sec.get_style_context().add_class("mwm-section")
        mode_sec.pack_start(make_label("Active Mode", "mwm-header-subtitle"), False, False, 0)

        auto_btn = action_button(
            "󰁪  Auto Mode (Follow Power Source)",
            on_click=lambda: _run_power_async(["auto"]),
            primary=(mode == "auto"),
        )
        auto_btn.set_sensitive(not _STATE["busy"])
        mode_sec.pack_start(auto_btn, False, False, 0)

        force_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for key, icon, _label, short in PROFILES:
            btn = action_button(
                f"{icon}  {short}",
                on_click=lambda p=key: _run_power_async(["set", p]),
                primary=(mode == "override" and override_prof == key),
                tooltip=f"Force {_profile_label(key)} now",
            )
            btn.get_style_context().add_class("mwm-btn-sm")
            btn.set_sensitive(not _STATE["busy"])
            force_row.pack_start(btn, True, True, 0)
        mode_sec.pack_start(force_row, False, False, 0)
        body.pack_start(mode_sec, False, False, 0)

        # 3. Auto-Switch Rules Section
        rules_sec = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        rules_sec.get_style_context().add_class("mwm-section")
        rules_sec.pack_start(make_label("Auto-Switch Profiles", "mwm-header-subtitle"), False, False, 0)

        for source_key, source_title, active_val in (
            ("bat", "󰁹  On Battery", bat_prof),
            ("ac", "  On AC Power", ac_prof),
        ):
            rules_sec.pack_start(make_label(source_title, "mwm-subtitle"), False, False, 0)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            for key, icon, _label, short in PROFILES:
                btn = action_button(
                    f"{icon} {short}",
                    on_click=lambda s=source_key, p=key: _set_source_profile(s, p),
                    primary=(active_val == key),
                )
                btn.get_style_context().add_class("mwm-btn-sm")
                btn.set_sensitive(not _STATE["busy"])
                row.pack_start(btn, True, True, 0)
            rules_sec.pack_start(row, False, False, 0)

        body.pack_start(rules_sec, False, False, 0)

        # 4. Optional Passwordless Helper Setup
        if _needs_polkit_setup(hw_prof):
            perm_btn = action_button(
                "  Enable Passwordless Auto-Switching",
                on_click=lambda: ctx.run_detached([str(POWER_SCRIPT), "setup-polkit"]),
            )
            perm_btn.set_sensitive(not _STATE["busy"])
            body.pack_start(perm_btn, False, False, 0)

        body.show_all()
        return True

    refresh()
    _STATE["timer_id"] = GLib.timeout_add_seconds(5, refresh)
    return root


def on_destroy() -> None:
    """Clean up active refresh timer."""
    if _STATE["timer_id"] is not None:
        GLib.source_remove(_STATE["timer_id"])
        _STATE["timer_id"] = None
