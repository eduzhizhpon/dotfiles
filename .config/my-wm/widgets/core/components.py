"""Reusable GTK3 UI primitives for mwm-widget plugins."""

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango  # noqa: E402


def make_label(
    text: str,
    css_class: str = "",
    halign: Gtk.Align = Gtk.Align.START,
    ellipsize: bool = False,
    max_width_chars: int = 34,
) -> Gtk.Label:
    """Create a styled Gtk.Label with optional ellipsization."""
    label = Gtk.Label(label=text)
    label.set_halign(halign)
    if ellipsize:
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_max_width_chars(max_width_chars)
    if css_class:
        for cls in css_class.split():
            label.get_style_context().add_class(cls)
    return label


def card_header(title: str, subtitle: str = "", on_close=None) -> Gtk.Box:
    """Create a standard widget card header with optional subtitle and close button."""
    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    header.get_style_context().add_class("mwm-header")

    text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    text_box.set_hexpand(True)
    text_box.pack_start(make_label(title, "mwm-header-title"), False, False, 0)
    if subtitle:
        text_box.pack_start(make_label(subtitle, "mwm-header-subtitle"), False, False, 0)
    header.pack_start(text_box, True, True, 0)

    if on_close is not None:
        close_btn = Gtk.Button(label="✕")
        close_btn.set_relief(Gtk.ReliefStyle.NONE)
        close_btn.set_valign(Gtk.Align.START)
        close_btn.get_style_context().add_class("mwm-btn-close")
        close_btn.connect("clicked", lambda *_: on_close())
        header.pack_end(close_btn, False, False, 0)

    return header


def icon_button(
    icon: str,
    tooltip: str = "",
    on_click=None,
    primary: bool = False,
    large: bool = False,
) -> Gtk.Button:
    """Create a circular icon button."""
    btn = Gtk.Button(label=icon)
    btn.set_relief(Gtk.ReliefStyle.NONE)
    btn.set_halign(Gtk.Align.CENTER)
    btn.set_valign(Gtk.Align.CENTER)
    size = 44 if large else 36
    btn.set_size_request(size, size)
    ctx = btn.get_style_context()
    ctx.add_class("mwm-btn-icon")
    if primary:
        ctx.add_class("mwm-btn-primary")
    if large:
        ctx.add_class("mwm-btn-lg")
    if tooltip:
        btn.set_tooltip_text(tooltip)
    if on_click is not None:
        btn.connect("clicked", lambda *_: on_click())
    return btn


def action_button(
    label: str,
    on_click=None,
    primary: bool = False,
    tooltip: str = "",
) -> Gtk.Button:
    """Create a pill action button with text/icon label."""
    btn = Gtk.Button(label=label)
    btn.set_relief(Gtk.ReliefStyle.NONE)
    ctx = btn.get_style_context()
    ctx.add_class("mwm-btn-primary" if primary else "mwm-btn")
    if tooltip:
        btn.set_tooltip_text(tooltip)
    if on_click is not None:
        btn.connect("clicked", lambda *_: on_click())
    return btn


def slider_row(
    icon: str,
    value: float,
    min_val: float = 0.0,
    max_val: float = 100.0,
    step: float = 1.0,
    on_change=None,
) -> tuple[Gtk.Box, Gtk.Scale]:
    """Create an icon + horizontal slider row."""
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    row.get_style_context().add_class("mwm-row")

    icon_lbl = make_label(icon, "mwm-subtitle", halign=Gtk.Align.CENTER)
    row.pack_start(icon_lbl, False, False, 0)

    scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, min_val, max_val, step)
    scale.set_draw_value(False)
    scale.set_hexpand(True)
    scale.set_value(value)
    scale.get_style_context().add_class("mwm-slider")
    if on_change is not None:
        scale.connect("value-changed", lambda s: on_change(s.get_value()))
    row.pack_start(scale, True, True, 0)

    return row, scale


def toggle_row(
    label: str,
    active: bool = False,
    on_toggle=None,
) -> tuple[Gtk.Box, Gtk.Switch]:
    """Create a label + Gtk.Switch row."""
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    row.get_style_context().add_class("mwm-row")

    lbl = make_label(label, "", halign=Gtk.Align.START)
    lbl.set_hexpand(True)
    row.pack_start(lbl, True, True, 0)

    switch = Gtk.Switch()
    switch.set_active(active)
    switch.set_valign(Gtk.Align.CENTER)
    if on_toggle is not None:
        switch.connect("state-set", lambda _w, state: on_toggle(state) or False)
    row.pack_end(switch, False, False, 0)

    return row, switch


def status_badge(text: str) -> Gtk.Label:
    """Create a compact pill badge."""
    return make_label(text, "mwm-badge", halign=Gtk.Align.START, ellipsize=True, max_width_chars=24)


def divider() -> Gtk.Box:
    """Create a subtle 1px horizontal divider."""
    sep = Gtk.Box()
    sep.get_style_context().add_class("mwm-divider")
    return sep
