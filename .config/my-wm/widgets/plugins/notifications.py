"""Notifications widget plugin backed by dunstctl for mwm-widget."""

import html
from html.parser import HTMLParser
import json
import subprocess
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from widgets.core.components import action_button, make_label, status_badge  # noqa: E402

DEFAULT_MODE = "overlay"
DEFAULT_ANCHOR = "top-right"

_STATE = {"timer_id": None}

OSD_STACK_TAGS = frozenset({
    "volume",
    "microphone",
    "brightness",
    "kbd_brightness",
    "nightlight",
    "power-profile",
    "keyboard-layout",
    "osd",
})

OSD_CATEGORIES = frozenset({"osd", "device.volume", "device.brightness"})

OSD_SUMMARY_PREFIXES = (
    "Volume:",
    "Microphone:",
    "Brightness:",
    "Keyboard Brightness:",
    "Keyboard Layout",
)


def _run_dunstctl(*args: str) -> str:
    try:
        res = subprocess.run(
            ["dunstctl", *args],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
        return res.stdout.strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return ""


def _get_history() -> list[dict]:
    raw = _run_dunstctl("history")
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        data = parsed.get("data", [])
        if data and isinstance(data[0], list):
            return data[0]
    except ValueError:
        pass
    return []


def _extract(field: dict | str, default: str = "") -> str:
    if isinstance(field, dict):
        val = field.get("data", default)
        return str(val) if val is not None else default
    return str(field) if field is not None else default


class _HTMLTextExtractor(HTMLParser):
    """Strip HTML tags cleanly while preserving spacing and img alt text."""

    _BREAK_TAGS = frozenset({"br", "p", "div", "li", "tr"})
    _SKIP_TAGS = frozenset({"script", "style"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag in self._BREAK_TAGS:
            self._parts.append(" ")
        elif tag == "img":
            for k, v in attrs:
                if k.lower() == "alt" and v:
                    self._parts.append(f" {v} ")
                    break

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif not self._skip_depth and tag in self._BREAK_TAGS:
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._parts.append(data)

    def handle_entityref(self, name: str) -> None:
        if not self._skip_depth:
            self._parts.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if not self._skip_depth:
            self._parts.append(f"&#{name};")

    def get_text(self) -> str:
        return "".join(self._parts)


def _strip_html(text: str) -> str:
    """Convert HTML-formatted notification text into clean single-line plain text."""
    if not text:
        return ""
    if "<" in text or "&" in text:
        parser = _HTMLTextExtractor()
        try:
            parser.feed(text)
            parser.close()
            text = parser.get_text()
        except Exception:
            pass
        text = html.unescape(text)
    return " ".join(text.split())


def _is_osd_notification(item: dict) -> bool:
    """Return True if a Dunst history entry is a transient value-change / OSD notice."""
    stack_tag = _extract(item.get("stack_tag")).strip().lower()
    if stack_tag in OSD_STACK_TAGS:
        return True

    category = _extract(item.get("category")).strip().lower()
    if category in OSD_CATEGORIES:
        return True

    urgency = _extract(item.get("urgency")).strip().upper()
    summary = _extract(item.get("summary")).strip()
    if urgency == "LOW" and summary.startswith(OSD_SUMMARY_PREFIXES):
        return True

    return False


def build_widget(_ctx) -> Gtk.Widget:
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root.get_style_context().add_class("mwm-section")
    root.set_vexpand(True)

    top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    title_lbl = make_label("Notifications", "mwm-header-title", halign=Gtk.Align.START)
    count_badge = status_badge("0")

    dnd_btn = action_button("DND", on_click=lambda: toggle_dnd())
    dnd_btn.get_style_context().add_class("mwm-btn-sm")

    clear_btn = action_button("Clear", on_click=lambda: clear_all())
    clear_btn.get_style_context().add_class("mwm-btn-sm")

    top_bar.pack_start(title_lbl, False, False, 0)
    top_bar.pack_start(count_badge, False, False, 0)
    spacer = Gtk.Box()
    spacer.set_hexpand(True)
    top_bar.pack_start(spacer, True, True, 0)
    top_bar.pack_end(clear_btn, False, False, 0)
    top_bar.pack_end(dnd_btn, False, False, 0)
    root.pack_start(top_bar, False, False, 0)

    list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    root.pack_start(list_box, True, True, 0)

    last_snapshot = {"key": None}

    def toggle_dnd() -> None:
        _run_dunstctl("set-paused", "toggle")
        refresh(force=True)

    def clear_all() -> None:
        _run_dunstctl("history-clear")
        _run_dunstctl("close-all")
        refresh(force=True)

    def dismiss_one(notif_id: str) -> None:
        if notif_id:
            _run_dunstctl("history-rm", notif_id)
            refresh(force=True)

    def refresh(force: bool = False) -> bool:
        paused = _run_dunstctl("is-paused") == "true"
        history = [item for item in _get_history() if not _is_osd_notification(item)]

        dnd_btn.set_label("󰂛 DND" if paused else " DND")
        dnd_ctx = dnd_btn.get_style_context()
        if paused:
            dnd_ctx.remove_class("mwm-btn")
            dnd_ctx.add_class("mwm-btn-primary")
        else:
            dnd_ctx.remove_class("mwm-btn-primary")
            dnd_ctx.add_class("mwm-btn")

        count_badge.set_text(str(len(history)))
        clear_btn.set_sensitive(len(history) > 0)

        snap_key = (paused, tuple(_extract(n.get("id")) for n in history))
        if not force and snap_key == last_snapshot["key"]:
            return True
        last_snapshot["key"] = snap_key

        for child in list_box.get_children():
            list_box.remove(child)

        if not history:
            empty = make_label(
                "Notifications paused (DND)" if paused else "No notifications",
                "mwm-empty",
                halign=Gtk.Align.CENTER,
            )
            list_box.pack_start(empty, False, False, 0)
            list_box.show_all()
            return True

        for item in history[:25]:
            nid = _extract(item.get("id"))
            appname = _extract(item.get("appname"), "App")
            summary = _strip_html(_extract(item.get("summary"), "Notification")) or "Notification"
            body = _strip_html(_extract(item.get("body"), ""))
            urgency = _extract(item.get("urgency"), "NORMAL").upper()

            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            card.get_style_context().add_class("mwm-notif-item")
            if urgency == "CRITICAL":
                card.get_style_context().add_class("mwm-notif-critical")

            row_head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            app_lbl = make_label(appname, "mwm-notif-app", ellipsize=True, max_width_chars=24)
            app_lbl.set_hexpand(True)
            row_head.pack_start(app_lbl, True, True, 0)

            rm_btn = Gtk.Button(label="✕")
            rm_btn.set_relief(Gtk.ReliefStyle.NONE)
            rm_btn.get_style_context().add_class("mwm-btn-close")
            rm_btn.connect("clicked", lambda _b, i=nid: dismiss_one(i))
            row_head.pack_end(rm_btn, False, False, 0)
            card.pack_start(row_head, False, False, 0)

            sum_lbl = make_label(summary, "mwm-notif-summary", ellipsize=True, max_width_chars=34)
            card.pack_start(sum_lbl, False, False, 0)

            if body:
                body_lbl = make_label(body, "mwm-notif-body", ellipsize=True, max_width_chars=38)
                card.pack_start(body_lbl, False, False, 0)

            list_box.pack_start(card, False, False, 0)

        list_box.show_all()
        return True

    refresh(force=True)
    _STATE["timer_id"] = GLib.timeout_add_seconds(2, lambda: refresh(force=False))
    return root


def on_destroy() -> None:
    timer_id = _STATE.get("timer_id")
    if timer_id is not None:
        GLib.source_remove(timer_id)
        _STATE["timer_id"] = None
