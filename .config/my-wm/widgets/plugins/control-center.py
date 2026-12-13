"""Control Center side-panel plugin composing datetime, media, and notifications."""

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from widgets.core.components import card_header  # noqa: E402
from widgets.plugins import datetime as datetime_widget  # noqa: E402
from widgets.plugins import media as media_widget  # noqa: E402
from widgets.plugins import notifications as notifications_widget  # noqa: E402

DEFAULT_MODE = "panel"
DEFAULT_ANCHOR = "top-right"


def build_widget(ctx) -> Gtk.Widget:
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    root.set_vexpand(True)

    header = card_header("Control Center", "", on_close=ctx.close)
    root.pack_start(header, False, False, 0)

    scrolled = Gtk.ScrolledWindow()
    scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scrolled.set_vexpand(True)

    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    body.pack_start(datetime_widget.build_widget(ctx), False, False, 0)
    body.pack_start(media_widget.build_widget(ctx, embedded=True), False, False, 0)
    body.pack_start(notifications_widget.build_widget(ctx), True, True, 0)

    scrolled.add(body)
    root.pack_start(scrolled, True, True, 0)
    return root


def on_destroy() -> None:
    for mod in (datetime_widget, media_widget, notifications_widget):
        if hasattr(mod, "on_destroy"):
            try:
                mod.on_destroy()
            except Exception:
                pass
