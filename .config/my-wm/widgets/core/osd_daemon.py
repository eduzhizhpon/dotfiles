"""Persistent GTK3 + GtkLayerShell On-Screen Display (OSD) daemon for value changes."""

import json
import os
from pathlib import Path
import signal
import socket
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, Pango  # noqa: E402

from widgets.core.window import get_focused_gdk_monitor, load_css  # noqa: E402

SOCKET_PATH = Path(f"/tmp/mwm-osd-{os.getuid()}.sock")
PID_PATH = Path(f"/tmp/mwm-osd-{os.getuid()}.pid")
DEFAULT_TIMEOUT_MS = 1500


def _set_label_markup_or_text(label: Gtk.Label, text: str) -> None:
    """Render valid Pango markup on a label, falling back to plain text."""
    try:
        Pango.parse_markup(text, -1, "\x00")
        label.set_markup(text)
    except GLib.Error:
        label.set_text(text)


class OsdWindow(Gtk.Window):
    """Non-focusable bottom-center Layer-Shell OSD pill."""

    def __init__(self) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self._hide_timer_id: int | None = None

        self.set_decorated(False)
        self.set_resizable(False)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_app_paintable(True)
        self.get_style_context().add_class("mwm-widget-window")

        screen = self.get_screen()
        visual = screen.get_rgba_visual() if screen else None
        if visual is not None:
            self.set_visual(visual)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_namespace(self, "mwm-osd")
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_exclusive_zone(self, 0)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, 64)

        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        card.get_style_context().add_class("mwm-osd-card")
        card.set_valign(Gtk.Align.CENTER)

        self._icon_lbl = Gtk.Label()
        self._icon_lbl.get_style_context().add_class("mwm-osd-icon")
        self._icon_lbl.set_valign(Gtk.Align.CENTER)
        card.pack_start(self._icon_lbl, False, False, 0)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        content.set_hexpand(True)
        content.set_valign(Gtk.Align.CENTER)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._title_lbl = Gtk.Label()
        self._title_lbl.set_halign(Gtk.Align.START)
        self._title_lbl.set_hexpand(True)
        self._title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._title_lbl.set_max_width_chars(28)
        self._title_lbl.get_style_context().add_class("mwm-osd-title")
        header.pack_start(self._title_lbl, True, True, 0)

        self._value_lbl = Gtk.Label()
        self._value_lbl.set_halign(Gtk.Align.END)
        self._value_lbl.get_style_context().add_class("mwm-osd-value")
        header.pack_end(self._value_lbl, False, False, 0)
        content.pack_start(header, False, False, 0)

        self._body_lbl = Gtk.Label()
        self._body_lbl.set_halign(Gtk.Align.START)
        self._body_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._body_lbl.set_max_width_chars(34)
        self._body_lbl.get_style_context().add_class("mwm-osd-body")
        content.pack_start(self._body_lbl, False, False, 0)

        self._progress = Gtk.ProgressBar()
        self._progress.set_hexpand(True)
        self._progress.get_style_context().add_class("mwm-osd-progress")
        content.pack_start(self._progress, False, False, 0)

        card.pack_start(content, True, True, 0)
        self.add(card)
        card.show_all()

        # Attempt to make the OSD click-through on Wayland.
        try:
            import cairo

            self.input_shape_combine_region(cairo.Region())
        except Exception:
            pass

    def _cancel_timer(self) -> None:
        if self._hide_timer_id is not None:
            GLib.source_remove(self._hide_timer_id)
            self._hide_timer_id = None

    def hide_osd(self) -> bool:
        self._cancel_timer()
        self.hide()
        return False

    def show_notice(self, payload: dict) -> None:
        if payload.get("action") == "close":
            self.hide_osd()
            return

        icon = str(payload.get("icon") or "").strip()
        title = str(payload.get("title") or "").strip()
        body = str(payload.get("body") or "").strip()
        muted = bool(payload.get("muted", False))

        raw_val = payload.get("value")
        value: int | None = None
        if raw_val is not None:
            try:
                value = max(0, min(100, int(round(float(raw_val)))))
            except (TypeError, ValueError):
                value = None

        try:
            timeout_ms = max(300, int(payload.get("timeout", DEFAULT_TIMEOUT_MS)))
        except (TypeError, ValueError):
            timeout_ms = DEFAULT_TIMEOUT_MS

        if icon:
            self._icon_lbl.set_text(icon)
            self._icon_lbl.show()
        else:
            self._icon_lbl.hide()

        _set_label_markup_or_text(self._title_lbl, title or "Notice")

        if body:
            _set_label_markup_or_text(self._body_lbl, body)
            self._body_lbl.show()
        else:
            self._body_lbl.hide()

        prog_ctx = self._progress.get_style_context()
        if value is not None:
            self._value_lbl.set_text(f"{value}%")
            self._value_lbl.show()
            self._progress.set_fraction(value / 100.0)
            if muted:
                prog_ctx.add_class("mwm-osd-muted")
            else:
                prog_ctx.remove_class("mwm-osd-muted")
            self._progress.show()
        else:
            self._value_lbl.hide()
            self._progress.hide()

        target_monitor = get_focused_gdk_monitor()
        if target_monitor is not None:
            GtkLayerShell.set_monitor(self, target_monitor)

        self.show()
        self.present()

        self._cancel_timer()
        self._hide_timer_id = GLib.timeout_add(timeout_ms, self.hide_osd)


def run_daemon() -> int:
    load_css()
    win = OsdWindow()

    if SOCKET_PATH.exists():
        SOCKET_PATH.unlink(missing_ok=True)
    PID_PATH.write_text(str(os.getpid()))

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(SOCKET_PATH))
    srv.listen(16)
    srv.setblocking(False)

    def on_accept(sock: socket.socket, _cond) -> bool:
        try:
            conn, _ = sock.accept()
        except OSError:
            return True
        try:
            chunks: list[bytes] = []
            conn.settimeout(0.2)
            while True:
                data = conn.recv(4096)
                if not data:
                    break
                chunks.append(data)
            raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
            if raw:
                payload = json.loads(raw)
                if isinstance(payload, dict):
                    win.show_notice(payload)
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
        return True

    GLib.io_add_watch(srv, GLib.IO_IN, on_accept)

    def shutdown(*_args) -> None:
        try:
            srv.close()
        except OSError:
            pass
        SOCKET_PATH.unlink(missing_ok=True)
        PID_PATH.unlink(missing_ok=True)
        Gtk.main_quit()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    try:
        Gtk.main()
    finally:
        shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(run_daemon())
