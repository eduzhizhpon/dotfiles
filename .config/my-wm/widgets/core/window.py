"""Reusable GTK3 + GtkLayerShell popover & side-panel window for mwm-widget plugins."""

import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell  # noqa: E402

from widgets.core.actions import launch_detached_app, spawn_detached_action  # noqa: E402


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

    def run_detached(
        self,
        cmd: list[str],
        *,
        close_widget: bool = True,
        waybar_signal: int | None = None,
        title: str = "",
        icon: str = "",
        success_msg: str = "",
        error_msg: str = "",
        tag: str = "",
        timeout_ms: int = 2400,
    ) -> None:
        """Run a command in a detached session that survives widget dismissal."""
        spawn_detached_action(
            cmd,
            waybar_signal=waybar_signal,
            title=title,
            icon=icon,
            success_msg=success_msg,
            error_msg=error_msg,
            tag=tag,
            timeout_ms=timeout_ms,
        )
        if close_widget:
            self.close()

    def run_privileged(
        self,
        cmd: list[str],
        *,
        close_widget: bool = True,
        waybar_signal: int | None = None,
        title: str = "",
        icon: str = "",
        success_msg: str = "",
        error_msg: str = "",
        tag: str = "",
        timeout_ms: int = 2400,
    ) -> None:
        """Run a command via pkexec inside a detached session so Polkit prompts persist."""
        full_cmd = list(cmd) if (cmd and os.path.basename(cmd[0]) == "pkexec") else ["pkexec", *cmd]
        self.run_detached(
            full_cmd,
            close_widget=close_widget,
            waybar_signal=waybar_signal,
            title=title,
            icon=icon,
            success_msg=success_msg,
            error_msg=error_msg,
            tag=tag,
            timeout_ms=timeout_ms,
        )

    def launch_app(self, cmd: list[str], *, close_widget: bool = True) -> None:
        """Launch an external GUI or terminal application and optionally close the widget."""
        launch_detached_app(cmd)
        if close_widget:
            self.close()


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


def _get_hyprland_cursor_pos() -> tuple[int, int] | None:
    """Query Hyprland IPC for global cursor coordinates."""
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return None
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


def _sway_cursor_rebase() -> None:
    """Trigger a 0px Sway cursor move over SWAYSOCK to force wl_pointer.enter delivery."""
    sock_path = os.environ.get("SWAYSOCK")
    if not sock_path:
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.1)
            sock.connect(sock_path)
            payload = b"seat - cursor move 0 0"
            sock.sendall(struct.pack("=6sII", b"i3-ipc", len(payload), 0) + payload)
            sock.recv(1024)
    except OSError:
        pass


def _probe_wayland_cursor(timeout_ms: int = 150) -> tuple[Gdk.Monitor, int, int] | None:
    """Resolve the active monitor and monitor-local pointer coordinates via a 1-frame transparent probe."""
    display = Gdk.Display.get_default()
    if display is None or display.get_n_monitors() == 0:
        return None

    result: dict[str, object] = {}
    probe_windows: list[Gtk.Window] = []
    state = {"done": False, "nudged": False, "retry_id": None, "timeout_id": None}

    def finish() -> bool:
        if state["done"]:
            return False
        state["done"] = True
        for key in ("retry_id", "timeout_id"):
            tid = state[key]
            if tid is not None:
                GLib.source_remove(tid)
                state[key] = None
        for win in probe_windows:
            win.destroy()
        probe_windows.clear()
        if Gtk.main_level() > 0:
            Gtk.main_quit()
        return False

    def trigger_rebase() -> bool:
        if not state["done"]:
            _sway_cursor_rebase()
        return False

    for i in range(display.get_n_monitors()):
        mon = display.get_monitor(i)
        if mon is None:
            continue
        win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        win.set_decorated(False)
        win.set_app_paintable(True)
        screen = win.get_screen()
        visual = screen.get_rgba_visual() if screen else None
        if visual is not None:
            win.set_visual(visual)
        win.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.POINTER_MOTION_MASK)

        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_namespace(win, "mwm-widget-cursor-probe")
        GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_exclusive_zone(win, -1)
        GtkLayerShell.set_monitor(win, mon)
        for edge in (
            GtkLayerShell.Edge.TOP,
            GtkLayerShell.Edge.BOTTOM,
            GtkLayerShell.Edge.LEFT,
            GtkLayerShell.Edge.RIGHT,
        ):
            GtkLayerShell.set_anchor(win, edge, True)

        def on_draw(_widget, cr) -> bool:
            cr.set_source_rgba(0, 0, 0, 0.0)
            cr.set_operator(1)  # CAIRO_OPERATOR_SOURCE
            cr.paint()
            if not state["nudged"]:
                state["nudged"] = True
                GLib.idle_add(trigger_rebase)
            return True

        def on_pointer(_widget, event, target_mon=mon) -> bool:
            if not result:
                result["monitor"] = target_mon
                result["x"] = int(event.x)
                result["y"] = int(event.y)
                GLib.idle_add(finish)
            return False

        win.connect("draw", on_draw)
        win.connect("enter-notify-event", on_pointer)
        win.connect("motion-notify-event", on_pointer)
        win.show_all()
        probe_windows.append(win)

    if not probe_windows:
        return None

    def retry_rebase() -> bool:
        state["retry_id"] = None
        if not state["done"] and not result:
            _sway_cursor_rebase()
        return False

    state["retry_id"] = GLib.timeout_add(30, retry_rebase)
    state["timeout_id"] = GLib.timeout_add(timeout_ms, finish)
    Gtk.main()

    if "monitor" in result:
        return result["monitor"], int(result["x"]), int(result["y"])
    return None


def _get_cursor_target() -> tuple[Gdk.Monitor, int, int] | None:
    """Resolve (Gdk.Monitor, local_x, local_y) for the current pointer across Hyprland, Sway, and Wayland."""
    display = Gdk.Display.get_default()
    if display is None:
        return None

    hypr_pos = _get_hyprland_cursor_pos()
    if hypr_pos is not None:
        cx, cy = hypr_pos
        for i in range(display.get_n_monitors()):
            mon = display.get_monitor(i)
            if mon is None:
                continue
            geom = mon.get_geometry()
            if geom.x <= cx < geom.x + geom.width and geom.y <= cy < geom.y + geom.height:
                return mon, cx - geom.x, cy - geom.y
        fallback_mon = get_focused_gdk_monitor()
        if fallback_mon is not None:
            geom = fallback_mon.get_geometry()
            return fallback_mon, cx - geom.x, cy - geom.y

    return _probe_wayland_cursor()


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


CURSOR_EDGE_BAND = 72


def _resolve_cursor_edge(local_x: int, local_y: int, mon_w: int, mon_h: int) -> str:
    """Determine which monitor edge the cursor is near ('top', 'bottom', 'left', 'right') or 'free'."""
    distances = (
        ("top", max(0, local_y)),
        ("bottom", max(0, mon_h - local_y)),
        ("left", max(0, local_x)),
        ("right", max(0, mon_w - local_x)),
    )
    nearest_edge, nearest_dist = min(distances, key=lambda item: item[1])
    if nearest_dist <= CURSOR_EDGE_BAND:
        return nearest_edge
    return "free"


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
        self._cursor_local_pos: tuple[int, int] | None = None
        self._cursor_edge: str | None = None
        self._monitor_geom: Gdk.Rectangle | None = None
        self._last_cursor_size: tuple[int, int] = (0, 0)

        cursor_target = _get_cursor_target() if (mode != "panel" and anchor == "cursor") else None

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

        target_monitor = cursor_target[0] if cursor_target is not None else get_focused_gdk_monitor()
        if target_monitor is not None:
            GtkLayerShell.set_monitor(self, target_monitor)
            self._monitor_geom = target_monitor.get_geometry()

        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, 8)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, 8)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, 10)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, 10)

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
            if cursor_target is not None and self._monitor_geom is not None:
                local_x, local_y = cursor_target[1], cursor_target[2]
                self._cursor_local_pos = (local_x, local_y)
                self._cursor_edge = _resolve_cursor_edge(
                    local_x, local_y, self._monitor_geom.width, self._monitor_geom.height
                )
                edge_anchors = {
                    "top": (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.LEFT),
                    "bottom": (GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT),
                    "right": (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.RIGHT),
                    "left": (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.LEFT),
                    "free": (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.LEFT),
                }
                for edge in edge_anchors[self._cursor_edge]:
                    GtkLayerShell.set_anchor(self, edge, True)
                self._position_for_cursor(320, 220)
                self.connect("size-allocate", self._on_size_allocate_cursor)
            else:
                for edge in ANCHOR_MAP["top-right"]:
                    GtkLayerShell.set_anchor(self, edge, True)
        else:
            edges = ANCHOR_MAP.get(anchor, ANCHOR_MAP["top-right"])
            for edge in edges:
                GtkLayerShell.set_anchor(self, edge, True)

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
        if self._cursor_local_pos is not None and self._monitor_geom is not None:
            widget.show_all()
            _min_w, nat_w = self.get_preferred_width()
            _min_h, nat_h = self.get_preferred_height()
            if nat_w > 1 and nat_h > 1:
                self._position_for_cursor(nat_w, nat_h)

    def request_close(self) -> None:
        """Idempotently close the window and quit the GTK main loop."""
        if self._closing:
            return
        self._closing = True
        self.destroy()

    def _position_for_cursor(self, width: int, height: int) -> None:
        if (
            self._cursor_local_pos is None
            or self._cursor_edge is None
            or self._monitor_geom is None
            or width <= 1
            or height <= 1
        ):
            return
        local_x, local_y = self._cursor_local_pos
        mon_w, mon_h = self._monitor_geom.width, self._monitor_geom.height

        if self._cursor_edge in ("top", "bottom"):
            max_left = max(10, mon_w - width - 10)
            margin_left = max(10, min(max_left, local_x - width // 2))
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, margin_left)
        elif self._cursor_edge in ("left", "right"):
            max_top = max(8, mon_h - height - 8)
            margin_top = max(8, min(max_top, local_y - height // 2))
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, margin_top)
        else:
            max_left = max(10, mon_w - width - 10)
            max_top = max(8, mon_h - height - 8)
            margin_left = max(10, min(max_left, local_x - width // 2))
            margin_top = max(8, min(max_top, local_y - height // 2))
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, margin_left)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, margin_top)

    def _on_size_allocate_cursor(self, _widget, allocation) -> None:
        if self._cursor_local_pos is None or self._monitor_geom is None:
            return
        size = (allocation.width, allocation.height)
        if allocation.width <= 1 or allocation.height <= 1 or size == self._last_cursor_size:
            return
        self._last_cursor_size = size
        self._position_for_cursor(allocation.width, allocation.height)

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
