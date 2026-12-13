"""Media Player interactive widget plugin for mwm-widget."""

import hashlib
from pathlib import Path
import subprocess
import threading
import time
from urllib.parse import unquote, urlparse
import urllib.request

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib, Gtk  # noqa: E402

from widgets.core.components import (  # noqa: E402
    action_button,
    card_header,
    divider,
    icon_button,
    make_label,
)

DEFAULT_ANCHOR = "top-right"
PRIORITY_PLAYERS = ("chromium", "firefox", "brave", "spotify", "vlc", "mpd")
LAST_PAUSED_FILE = Path("/tmp/mwm-last-paused-media")
ART_SIZE = 56
ART_CACHE_DIR = Path("/tmp/mwm-widget-art")

_STATE = {
    "timer_id": None,
    "selected_player": None,
    "last_player": None,
    "last_title": "",
    "last_art_url": "",
    "grace_until": 0.0,
    "grace_prefix": "",
}


def _run_playerctl(*args: str) -> str:
    try:
        res = subprocess.run(
            ["playerctl", *args],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
        return res.stdout.strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return ""


def _list_players() -> list[str]:
    out = _run_playerctl("-l")
    all_players = [line.strip() for line in out.splitlines() if line.strip()]
    in_grace = time.monotonic() < _STATE.get("grace_until", 0.0)
    pinned = _STATE.get("selected_player") or _STATE.get("last_player")

    active: list[str] = []
    for p in all_players:
        status = _run_playerctl("-p", p, "status")
        if status == "Playing":
            active.append(p)
        elif status == "Paused":
            title = _run_playerctl("-p", p, "metadata", "--format", "{{ title }}")
            if title or (in_grace and p == pinned):
                active.append(p)
        elif in_grace and p == pinned:
            active.append(p)
    return active


def _pick_player() -> str:
    players = _list_players()
    if not players:
        return ""

    selected = _STATE.get("selected_player")
    if selected and selected in players:
        return selected

    for pref in PRIORITY_PLAYERS:
        for p in players:
            if pref in p and _run_playerctl("-p", p, "status") == "Playing":
                return p

    for p in players:
        if _run_playerctl("-p", p, "status") == "Playing":
            return p

    if LAST_PAUSED_FILE.is_file():
        lp = LAST_PAUSED_FILE.read_text().strip()
        if lp in players:
            return lp

    return players[0]


def _format_player_name(player: str) -> str:
    base = player.split(".", 1)[0]
    return base.capitalize() if base else "Player"


def _load_pixbuf(path: str) -> GdkPixbuf.Pixbuf | None:
    try:
        return GdkPixbuf.Pixbuf.new_from_file_at_scale(path, ART_SIZE, ART_SIZE, True)
    except Exception:
        return None


def _resolve_art_async(art_url: str, on_loaded) -> None:
    if not art_url:
        GLib.idle_add(on_loaded, art_url, None)
        return

    parsed = urlparse(art_url)
    if parsed.scheme == "file":
        local_path = unquote(parsed.path)
        pixbuf = _load_pixbuf(local_path)
        GLib.idle_add(on_loaded, art_url, pixbuf)
        return

    if parsed.scheme in ("http", "https"):
        ART_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(art_url.encode("utf-8")).hexdigest()[:24]
        cache_file = ART_CACHE_DIR / f"{digest}.img"

        def _fetch() -> None:
            if not cache_file.exists():
                try:
                    req = urllib.request.Request(
                        art_url, headers={"User-Agent": "mwm-widget/1.0"}
                    )
                    with urllib.request.urlopen(req, timeout=3.0) as resp:
                        cache_file.write_bytes(resp.read())
                except Exception:
                    GLib.idle_add(on_loaded, art_url, None)
                    return
            pixbuf = _load_pixbuf(str(cache_file))
            GLib.idle_add(on_loaded, art_url, pixbuf)

        threading.Thread(target=_fetch, daemon=True).start()
        return

    GLib.idle_add(on_loaded, art_url, None)


def build_widget(ctx, embedded: bool = False) -> Gtk.Widget:
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    if embedded:
        root.get_style_context().add_class("mwm-section")

    def cycle_player() -> None:
        players = _list_players()
        if len(players) <= 1:
            return
        current = _pick_player()
        idx = (players.index(current) + 1) % len(players) if current in players else 0
        _STATE["selected_player"] = players[idx]
        refresh()

    if embedded:
        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        subtitle_lbl = make_label("No active player", "mwm-header-subtitle", ellipsize=True, max_width_chars=24)
        subtitle_lbl.set_hexpand(True)
        top_row.pack_start(subtitle_lbl, True, True, 0)
        switch_btn = action_button("Switch", on_click=cycle_player)
        switch_btn.get_style_context().add_class("mwm-btn-sm")
        switch_btn.set_no_show_all(True)
        top_row.pack_end(switch_btn, False, False, 0)
        root.pack_start(top_row, False, False, 0)
    else:
        header = card_header("Media Controls", "No active player", on_close=ctx.close)
        subtitle_lbl = header.get_children()[0].get_children()[1]
        root.pack_start(header, False, False, 0)

        switch_btn = action_button("Switch Player", on_click=cycle_player)
        switch_btn.set_halign(Gtk.Align.START)
        switch_btn.set_margin_bottom(4)
        switch_btn.set_no_show_all(True)
        root.pack_start(switch_btn, False, False, 0)

    info_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    art_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    art_frame.set_size_request(ART_SIZE, ART_SIZE)
    art_frame.set_valign(Gtk.Align.CENTER)
    art_frame.get_style_context().add_class("mwm-art-frame")

    art_stack = Gtk.Stack()
    art_stack.set_size_request(ART_SIZE, ART_SIZE)
    art_placeholder = make_label("󰎈", "mwm-art-placeholder", halign=Gtk.Align.CENTER)
    art_placeholder.set_valign(Gtk.Align.CENTER)
    art_image = Gtk.Image()
    art_stack.add_named(art_placeholder, "placeholder")
    art_stack.add_named(art_image, "image")
    art_stack.set_visible_child_name("placeholder")
    art_frame.pack_start(art_stack, True, True, 0)
    info_row.pack_start(art_frame, False, False, 0)

    info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
    info_box.set_valign(Gtk.Align.CENTER)
    title_lbl = make_label("Nothing playing", "mwm-title-lg", ellipsize=True, max_width_chars=26)
    artist_lbl = make_label("", "mwm-subtitle", ellipsize=True, max_width_chars=30)
    info_box.pack_start(title_lbl, False, False, 0)
    info_box.pack_start(artist_lbl, False, False, 0)
    info_row.pack_start(info_box, True, True, 0)
    root.pack_start(info_row, False, False, 0)

    root.pack_start(divider(), False, False, 0)

    controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
    controls.set_halign(Gtk.Align.CENTER)
    controls.set_margin_top(4)
    controls.set_margin_bottom(2)

    def apply_art(requested_url: str, pixbuf: GdkPixbuf.Pixbuf | None) -> bool:
        if requested_url != _STATE.get("last_art_url"):
            return False
        if pixbuf is not None:
            art_image.set_from_pixbuf(pixbuf)
            art_stack.set_visible_child_name("image")
        else:
            art_image.clear()
            art_stack.set_visible_child_name("placeholder")
        return False

    def refresh() -> bool:
        player = _pick_player()
        players = _list_players()
        in_grace = time.monotonic() < _STATE.get("grace_until", 0.0)
        grace_prefix = _STATE.get("grace_prefix", "")

        if in_grace:
            same_family = bool(player and player.split(".", 1)[0] == grace_prefix)
            if not player or not same_family:
                return True

        if not player:
            subtitle_lbl.set_text("No active player")
            title_lbl.set_text("Nothing playing")
            artist_lbl.set_text("Start a media app to control playback")
            _STATE["last_art_url"] = ""
            _STATE["last_title"] = ""
            art_image.clear()
            art_stack.set_visible_child_name("placeholder")
            play_btn.set_label("")
            for btn in (prev_btn, play_btn, next_btn):
                btn.set_sensitive(False)
            switch_btn.set_visible(False)
            return True

        _STATE["last_player"] = player

        status = _run_playerctl("-p", player, "status") or "Stopped"
        title = _run_playerctl("-p", player, "metadata", "--format", "{{ title }}")
        artist = _run_playerctl("-p", player, "metadata", "--format", "{{ artist }}")
        album = _run_playerctl("-p", player, "metadata", "--format", "{{ album }}")
        art_url = _run_playerctl("-p", player, "metadata", "mpris:artUrl")

        if in_grace and not title:
            return True

        if in_grace and title and title != _STATE.get("last_title"):
            _STATE["grace_until"] = 0.0

        title = title or "Unknown Title"
        _STATE["last_title"] = title

        if art_url != _STATE.get("last_art_url"):
            _STATE["last_art_url"] = art_url
            _resolve_art_async(art_url, apply_art)

        subtitle_lbl.set_text(f"{_format_player_name(player)} • {status}")
        title_lbl.set_text(title)
        meta_parts = [part for part in (artist, album) if part]
        artist_lbl.set_text(" — ".join(meta_parts) if meta_parts else _format_player_name(player))

        play_btn.set_label("󰏤" if status == "Playing" else "")
        for btn in (prev_btn, play_btn, next_btn):
            btn.set_sensitive(True)

        switch_btn.set_visible(len(players) > 1)
        if len(players) > 1:
            switch_btn.set_label(f"Switch Player ({players.index(player) + 1}/{len(players)})")

        return True

    def send_cmd(cmd: str) -> None:
        player = _pick_player()
        if player:
            _STATE["last_player"] = player
            _STATE["grace_prefix"] = player.split(".", 1)[0]
            _STATE["grace_until"] = time.monotonic() + 5.0
            _run_playerctl("-p", player, cmd)
            GLib.timeout_add(180, lambda: refresh() and False)

    prev_btn = icon_button("󰒮", tooltip="Previous Track", on_click=lambda: send_cmd("previous"))
    play_btn = icon_button(
        "", tooltip="Play / Pause", on_click=lambda: send_cmd("play-pause"), primary=True, large=True
    )
    next_btn = icon_button("󰒭", tooltip="Next Track", on_click=lambda: send_cmd("next"))

    controls.pack_start(prev_btn, False, False, 0)
    controls.pack_start(play_btn, False, False, 0)
    controls.pack_start(next_btn, False, False, 0)
    root.pack_start(controls, False, False, 0)

    refresh()
    _STATE["timer_id"] = GLib.timeout_add(800, refresh)
    return root


def on_destroy() -> None:
    timer_id = _STATE.get("timer_id")
    if timer_id is not None:
        GLib.source_remove(timer_id)
        _STATE["timer_id"] = None
