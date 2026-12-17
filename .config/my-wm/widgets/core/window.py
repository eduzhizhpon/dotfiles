"""Reusable GTK3 + GtkLayerShell popover & side-panel window for mwm-widget plugins."""

import json
from pathlib import Path
import subprocess
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell  # noqa: E402


ANCHOR_MAP = {
    "top-right": (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.RIGHT),
    "top-left": (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.LEFT),
    "top-center": (GtkLayerShell.Edge.TOP,),
    "bottom-right": (GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.RIGHT),
    "bottom-left": (GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT),
    "bottom-center": (GtkLayerShell.Edge.BOTTOM,),
}


class WidgetContext:
    """Execution context passed to widget plugins."""

    def __init__(self, plugin_name: str, anchor: str, mode: str, close_cb):
        self.plugin_name = plugin_name
        self.anchor = anchor
        self.mode = mode
        self._close_cb = close_cb

    def close(self) -> None:
        """Close the host window."""
        self._close_cb()


def load_css() -> None:
    """Load shared widget CSS (which imports generated theme fonts)."""
    css_path = Path(__file__).resolve().parent / "style.css"
    if not css_path.exists():
        return
    provider = Gtk.CssProvider()
    provider.load_from_path(str(css_path))
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


def _get_cursor_pos() -> tuple[int, int] | None:
    """Query compositor IPC for global cursor coordinates (supported on Hyprland)."""
    try:
        res = subprocess.run(
            ["hyprctl", "cursorpos", "-j"],
            capture_output=True,
            text=True,
            timeout=0.4,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            if "x" in data and "y" in data:
                return int(data["x"]), int(data["y"])
    except (subprocess.SubprocessError, ValueError, OSError):
        pass
    return None


def _get_focused_output_rect() -> tuple[int, int, int, int] | None:
    """Query Sway or Hyprland IPC for the currently focused output geometry."""
    for cmd, parser in (
        (["swaymsg", "-t", "get_outputs"], "sway"),
        (["hyprctl", "monitors", "-j"], "hyprland"),
    ):
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=0.6, check=False)
            if res.returncode != 0 or not res.stdout.strip():
                continue
            outputs = json.loads(res.stdout)
            for out in outputs:
                if not out.get("focused"):
                    continue
                if parser == "sway":
                    rect = out.get("rect") or {}
                    return (
                        int(rect.get("x", 0)),
                        int(rect.get("y", 0)),
                        int(rect.get("width", 0)),
                        int(rect.get("height", 0)),
                    )
                return (
                    int(out.get("x", 0)),
                    int(out.get("y", 0)),
                    int(out.get("width", 0)),
                    int(out.get("height", 0)),
                )
        except (subprocess.SubprocessError, ValueError, OSError):
            continue
    return None


def get_focused_gdk_monitor() -> Gdk.Monitor | None:
    """Resolve the Gdk.Monitor matching the currently focused compositor output."""
    display = Gdk.Display.get_default()
    if display is None:
        return None

    focused_rect = _get_focused_output_rect()
    if focused_rect is not None:
        fx, fy, fw, fh = focused_rect
        for i in range(display.get_n_monitors()):
            mon = display.get_monitor(i)
            if mon is None:
                continue
            geom = mon.get_geometry()
            if geom.x == fx and geom.y == fy:
                return mon
            if geom.width == fw and geom.height == fh and abs(geom.x - fx) < 4:
                return mon

    return display.get_primary_monitor() or (display.get_monitor(0) if display.get_n_monitors() > 0 else None)


def compute_panel_width(monitor: Gdk.Monitor | None) -> int:
    """Compute a responsive panel width based on monitor resolution and orientation."""
    if monitor is None:
        return 360
    geom = monitor.get_geometry()
    w, h = geom.width, geom.height
    if w <= 0 or h <= 0:
        return 360
    if w > h:
        # Landscape monitor: ~23% of width, clamped between 330 and 420px
        return max(330, min(420, int(w * 0.23)))
    # Portrait / vertical monitor: up to 80% of width, clamped between 300 and 380px
    return max(300, min(380, int(w * 0.80)))


class LayerWidgetWindow(Gtk.Window):
    """Floating Layer-Shell window supporting overlay popovers and right-to-left side panels."""

    def __init__(self, name: str, anchor: str = "top-right", mode: str = "overlay"):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.widget_name = name
        self.mode = mode
        self._closing = False
        self._had_focus = False
        self._has_focus = False
        self._focus_out_timer = None
        self._ready = False
        self._revealer: Gtk.Revealer | None = None
        self._cursor_target: tuple[int, int] | None = None
        self._monitor_geom: Gdk.Rectangle | None = None
        self._cursor_positioned = False

        self.set_decorated(False)
        self.set_resizable(False)
        self.set_app_paintable(True)
        self.get_style_context().add_class("mwm-widget-window")

        screen = self.get_screen()
        visual = screen.get_rgba_visual() if screen else None
        if visual is not None:
            self.set_visual(visual)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_namespace(self, f"mwm-widget-{name}")
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.ON_DEMAND)

        target_monitor = get_focused_gdk_monitor()
        if target_monitor is not None:
            GtkLayerShell.set_monitor(self, target_monitor)
            self._monitor_geom = target_monitor.get_geometry()

        if mode == "panel":
            for edge in (
                GtkLayerShell.Edge.TOP,
                GtkLayerShell.Edge.RIGHT,
                GtkLayerShell.Edge.BOTTOM,
            ):
                GtkLayerShell.set_anchor(self, edge, True)
            panel_w = compute_panel_width(target_monitor)
            self.set_size_request(panel_w, -1)
        elif anchor == "cursor":
            cursor_pos = _get_cursor_pos()
            if cursor_pos is not None and self._monitor_geom is not None:
                self._cursor_target = cursor_pos
                GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
                GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
                local_x = max(10, cursor_pos[0] - self._monitor_geom.x - 160)
                GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, local_x)
                self.connect("size-allocate", self._on_size_allocate_cursor)
            else:
                for edge in ANCHOR_MAP["top-right"]:
                    GtkLayerShell.set_anchor(self, edge, True)
        else:
            edges = ANCHOR_MAP.get(anchor, ANCHOR_MAP["top-right"])
            for edge in edges:
                GtkLayerShell.set_anchor(self, edge, True)

        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, 8)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, 8)
        if self._cursor_target is None:
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, 10)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, 10)

        self.connect("key-press-event", self._on_key_press)
        self.connect("map-event", self._on_map_event)
        self.connect("focus-in-event", self._on_focus_in)
        self.connect("focus-out-event", self._on_focus_out)
        self.connect("destroy", self._on_destroy)

        self._container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._container.get_style_context().add_class(
            "mwm-panel" if mode == "panel" else "mwm-card"
        )

        if mode == "panel":
            self._revealer = Gtk.Revealer()
            self._revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
            self._revealer.set_transition_duration(180)
            self._revealer.set_reveal_child(False)
            self._revealer.add(self._container)
            self.add(self._revealer)
        else:
            self.add(self._container)

    def set_content(self, widget: Gtk.Widget) -> None:
        """Mount the plugin's root widget inside the styled container."""
        self._container.pack_start(widget, True, True, 0)

    def request_close(self) -> None:
        """Idempotently close the window and quit the GTK main loop."""
        if self._closing:
            return
        self._closing = True
        self.destroy()

    def _on_size_allocate_cursor(self, _widget, allocation) -> None:
        if self._cursor_positioned or self._cursor_target is None or self._monitor_geom is None:
            return
        if allocation.width <= 1:
            return
        self._cursor_positioned = True
        local_x = self._cursor_target[0] - self._monitor_geom.x
        margin_left = max(
            10,
            min(self._monitor_geom.width - allocation.width - 10, local_x - allocation.width // 2),
        )
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, margin_left)

    def _on_key_press(self, _widget, event) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self.request_close()
            return True
        return False

    def _on_map_event(self, _widget, _event) -> bool:
        if self._revealer is not None:
            GLib.idle_add(lambda: self._revealer.set_reveal_child(True) or False)

        def _mark_ready() -> bool:
            self._ready = True
            return False

        GLib.timeout_add(300, _mark_ready)
        return False

    def _cancel_focus_out_timer(self) -> None:
        if self._focus_out_timer is not None:
            GLib.source_remove(self._focus_out_timer)
            self._focus_out_timer = None

    def _on_focus_in(self, _widget, _event) -> bool:
        self._had_focus = True
        self._has_focus = True
        self._cancel_focus_out_timer()
        return False

    def _on_focus_out(self, _widget, _event) -> bool:
        self._has_focus = False
        if not (self._ready and self._had_focus):
            return False

        self._cancel_focus_out_timer()

        def _check_active() -> bool:
            self._focus_out_timer = None
            if not self._closing and not self._has_focus:
                self.request_close()
            return False

        self._focus_out_timer = GLib.timeout_add(120, _check_active)
        return False

    def _on_destroy(self, _widget) -> None:
        self._cancel_focus_out_timer()
        if Gtk.main_level() > 0:
            Gtk.main_quit()
