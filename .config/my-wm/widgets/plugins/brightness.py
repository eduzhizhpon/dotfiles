"""Interactive Brightness & Night Light widget plugin for mwm-widget."""

import os
from pathlib import Path
import shutil
import subprocess

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from widgets.core.components import (  # noqa: E402
    action_button,
    card_header,
    make_label,
    slider_row,
    status_badge,
)

DEFAULT_ANCHOR = "cursor"

NIGHTLIGHT_SCRIPT = Path.home() / ".config/my-wm/scripts/mwm-nightlight"

_STATE = {
    "timer_id": None,
    "brightness_debounce": None,
    "kbd_debounce": None,
    "nl_debounce": None,
    "syncing": False,
}


def _run_cmd(cmd: list[str], timeout: float = 1.5) -> tuple[int, str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return res.returncode, res.stdout.strip()
    except (subprocess.SubprocessError, FileNotFoundError, OSError):
        return 1, ""


def _get_screen_brightness() -> int | None:
    if not shutil.which("brightnessctl"):
        return None
    rc, out = _run_cmd(["brightnessctl", "-m"])
    if rc != 0 or not out:
        return None
    lines = out.splitlines()
    target = next((line for line in lines if "backlight" in line), lines[0])
    parts = target.split(",")
    if len(parts) >= 4:
        try:
            return int(parts[3].rstrip("%"))
        except ValueError:
            pass
    return None


def _get_kbd_device_and_brightness() -> tuple[str | None, int | None]:
    if not shutil.which("brightnessctl"):
        return None, None
    for dev in ("*::kbd_backlight", "smc::kbd_backlight"):
        rc, out = _run_cmd(["brightnessctl", "-m", "-d", dev])
        if rc == 0 and out:
            parts = out.splitlines()[0].split(",")
            if len(parts) >= 4:
                try:
                    return dev, int(parts[3].rstrip("%"))
                except ValueError:
                    pass
    return None, None


def _get_nightlight_env() -> dict:
    env = {
        "NL_MODE": "auto",
        "NL_TEMP": "3800",
        "NL_DAY": "6500",
        "NL_STEP": "500",
        "NL_PRESET_SOFT": "4500",
        "NL_PRESET_STD": "3800",
        "NL_PRESET_INTENSE": "3200",
        "NL_START": "19:00",
        "NL_END": "06:30",
        "status_line": "",
    }
    if not os.access(NIGHTLIGHT_SCRIPT, os.X_OK):
        return env

    rc, out = _run_cmd([str(NIGHTLIGHT_SCRIPT), "menu-env"])
    if rc == 0 and out:
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")

    _, status = _run_cmd([str(NIGHTLIGHT_SCRIPT), "status-line"])
    env["status_line"] = status
    return env


def build_widget(ctx, embedded: bool = False) -> Gtk.Widget:
    """Build the interactive Brightness & Night Light widget."""
    on_destroy()

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root.set_size_request(330, -1)

    if not embedded:
        root.pack_start(
            card_header("Brightness & Night Light", on_close=ctx.close),
            False,
            False,
            0,
        )

    # 1. Screen Brightness Section
    bright_val = _get_screen_brightness()
    bright_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    bright_section.get_style_context().add_class("mwm-section")

    b_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    b_title = make_label("Screen Brightness", "mwm-header-title")
    b_title.set_hexpand(True)
    b_pct_lbl = status_badge(f"{bright_val if bright_val is not None else 0}%")
    b_header.pack_start(b_title, True, True, 0)
    b_header.pack_end(b_pct_lbl, False, False, 0)
    bright_section.pack_start(b_header, False, False, 0)

    def _apply_brightness(pct: int) -> None:
        subprocess.run(["brightnessctl", "-q", "set", f"{pct}%"], check=False)

    def _on_brightness_changed(val: float) -> None:
        if _STATE["syncing"]:
            return
        pct = max(1, min(100, int(round(val))))
        b_pct_lbl.set_text(f"{pct}%")
        if _STATE["brightness_debounce"] is not None:
            GLib.source_remove(_STATE["brightness_debounce"])

        def _commit() -> bool:
            _STATE["brightness_debounce"] = None
            _apply_brightness(pct)
            return False

        _STATE["brightness_debounce"] = GLib.timeout_add(45, _commit)

    b_row, b_scale = slider_row(
        "󰃠",
        float(bright_val if bright_val is not None else 50),
        1.0,
        100.0,
        1.0,
        on_change=_on_brightness_changed,
    )
    b_scale.set_sensitive(bright_val is not None)
    bright_section.pack_start(b_row, False, False, 0)

    preset_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    for pct in (25, 50, 75, 100):
        btn = action_button(
            f"{pct}%",
            on_click=lambda p=pct: (
                b_scale.set_value(float(p)),
                _apply_brightness(p),
            ),
        )
        btn.get_style_context().add_class("mwm-btn-sm")
        btn.set_sensitive(bright_val is not None)
        preset_row.pack_start(btn, True, True, 0)
    bright_section.pack_start(preset_row, False, False, 0)
    root.pack_start(bright_section, False, False, 0)

    # 2. Optional Keyboard Backlight Section
    kbd_dev, kbd_val = _get_kbd_device_and_brightness()
    kbd_scale = None
    kbd_pct_lbl = None
    if kbd_dev is not None and kbd_val is not None:
        kbd_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        kbd_section.get_style_context().add_class("mwm-section")

        k_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        k_title = make_label("Keyboard Backlight", "mwm-header-title")
        k_title.set_hexpand(True)
        kbd_pct_lbl = status_badge(f"{kbd_val}%")
        k_header.pack_start(k_title, True, True, 0)
        k_header.pack_end(kbd_pct_lbl, False, False, 0)
        kbd_section.pack_start(k_header, False, False, 0)

        def _on_kbd_changed(val: float) -> None:
            if _STATE["syncing"]:
                return
            pct = max(0, min(100, int(round(val))))
            kbd_pct_lbl.set_text(f"{pct}%")
            if _STATE["kbd_debounce"] is not None:
                GLib.source_remove(_STATE["kbd_debounce"])

            def _commit_kbd() -> bool:
                _STATE["kbd_debounce"] = None
                subprocess.run(["brightnessctl", "-q", "-d", kbd_dev, "set", f"{pct}%"], check=False)
                return False

            _STATE["kbd_debounce"] = GLib.timeout_add(45, _commit_kbd)

        k_row, kbd_scale = slider_row(
            "󰌌",
            float(kbd_val),
            0.0,
            100.0,
            5.0,
            on_change=_on_kbd_changed,
        )
        kbd_section.pack_start(k_row, False, False, 0)
        root.pack_start(kbd_section, False, False, 0)

    # 3. Night Light Section
    nl_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    if os.access(NIGHTLIGHT_SCRIPT, os.X_OK):
        nl_box.get_style_context().add_class("mwm-section")
        root.pack_start(nl_box, False, False, 0)

    def _run_nl(*args: str) -> None:
        subprocess.run([str(NIGHTLIGHT_SCRIPT), *args], check=False)
        _refresh_nl_section()

    def _refresh_nl_section() -> None:
        if not os.access(NIGHTLIGHT_SCRIPT, os.X_OK):
            return
        for child in nl_box.get_children():
            nl_box.remove(child)

        env = _get_nightlight_env()
        mode = env["NL_MODE"]
        temp = int(env["NL_TEMP"])
        day_temp = int(env["NL_DAY"])
        soft_temp = int(env["NL_PRESET_SOFT"])
        std_temp = int(env["NL_PRESET_STD"])
        intense_temp = int(env["NL_PRESET_INTENSE"])

        nl_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        nl_title = make_label("󰖔  Night Light", "mwm-header-title")
        nl_title.set_hexpand(True)
        badge_str = env["status_line"] or f"{mode.title()} ({temp}K)"
        nl_header.pack_start(nl_title, True, True, 0)
        nl_header.pack_end(status_badge(badge_str), False, False, 0)
        nl_box.pack_start(nl_header, False, False, 0)

        # Mode buttons
        mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_auto = action_button(
            f"Auto ({env['NL_START']}–{env['NL_END']})",
            on_click=lambda: _run_nl("auto"),
            primary=(mode == "auto"),
        )
        b_off = action_button(
            f"Off ({day_temp}K)",
            on_click=lambda: _run_nl("off"),
            primary=(mode == "off"),
        )
        b_auto.get_style_context().add_class("mwm-btn-sm")
        b_off.get_style_context().add_class("mwm-btn-sm")
        mode_row.pack_start(b_auto, True, True, 0)
        mode_row.pack_start(b_off, True, True, 0)
        nl_box.pack_start(mode_row, False, False, 0)

        # Temperature slider
        def _on_nl_slider(val: float) -> None:
            if _STATE["syncing"]:
                return
            t = int(round(val / 100.0) * 100)
            if _STATE["nl_debounce"] is not None:
                GLib.source_remove(_STATE["nl_debounce"])

            def _commit_nl() -> bool:
                _STATE["nl_debounce"] = None
                _run_nl("user", str(t))
                return False

            _STATE["nl_debounce"] = GLib.timeout_add(160, _commit_nl)

        _STATE["syncing"] = True
        t_row, _ = slider_row(
            "󰔄",
            float(temp),
            float(intense_temp),
            float(day_temp),
            100.0,
            on_change=_on_nl_slider,
        )
        _STATE["syncing"] = False
        nl_box.pack_start(t_row, False, False, 0)

        # Presets & Reset
        preset_nl_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, key, t_val in (
            (f"Soft {soft_temp}K", "soft", soft_temp),
            (f"Std {std_temp}K", "standard", std_temp),
            (f"Intense {intense_temp}K", "intense", intense_temp),
        ):
            btn = action_button(
                label,
                on_click=lambda k=key: _run_nl("on", k),
                primary=(mode == "on" and temp == t_val),
            )
            btn.get_style_context().add_class("mwm-btn-sm")
            preset_nl_row.pack_start(btn, True, True, 0)

        b_reset = action_button("Reset", on_click=lambda: _run_nl("reset"), tooltip="Load defaults")
        b_reset.get_style_context().add_class("mwm-btn-sm")
        preset_nl_row.pack_start(b_reset, False, False, 0)
        nl_box.pack_start(preset_nl_row, False, False, 0)

        nl_box.show_all()

    _refresh_nl_section()

    def _poll_hardware() -> bool:
        _STATE["syncing"] = True
        cur_b = _get_screen_brightness()
        if cur_b is not None and _STATE["brightness_debounce"] is None:
            b_scale.set_value(float(cur_b))
            b_pct_lbl.set_text(f"{cur_b}%")
        if kbd_scale is not None and kbd_pct_lbl is not None and _STATE["kbd_debounce"] is None:
            _, cur_k = _get_kbd_device_and_brightness()
            if cur_k is not None:
                kbd_scale.set_value(float(cur_k))
                kbd_pct_lbl.set_text(f"{cur_k}%")
        _STATE["syncing"] = False
        return True

    _STATE["timer_id"] = GLib.timeout_add_seconds(3, _poll_hardware)
    return root


def on_destroy() -> None:
    """Clean up active timers and debounces."""
    for key in ("timer_id", "brightness_debounce", "kbd_debounce", "nl_debounce"):
        if _STATE[key] is not None:
            GLib.source_remove(_STATE[key])
            _STATE[key] = None
