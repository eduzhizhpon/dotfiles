"""Date & Time widget plugin for mwm-widget."""

from datetime import datetime
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from widgets.core.components import make_label  # noqa: E402

DEFAULT_MODE = "overlay"
DEFAULT_ANCHOR = "top-right"

_STATE = {"timer_id": None}


def build_widget(_ctx) -> Gtk.Widget:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    box.get_style_context().add_class("mwm-section")

    time_lbl = make_label("", "mwm-clock-time", halign=Gtk.Align.START)
    date_lbl = make_label("", "mwm-clock-date", halign=Gtk.Align.START)
    box.pack_start(time_lbl, False, False, 0)
    box.pack_start(date_lbl, False, False, 0)

    def update() -> bool:
        now = datetime.now()
        time_lbl.set_text(now.strftime("%H:%M:%S"))
        date_lbl.set_text(now.strftime("%A, %B %d, %Y"))
        return True

    update()
    _STATE["timer_id"] = GLib.timeout_add_seconds(1, update)
    return box


def on_destroy() -> None:
    timer_id = _STATE.get("timer_id")
    if timer_id is not None:
        GLib.source_remove(timer_id)
        _STATE["timer_id"] = None
