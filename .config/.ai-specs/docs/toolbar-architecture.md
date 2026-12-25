# Dynamic Waybar Configuration, Modular Toolbar & Fullscreen Peek Architecture

> **Target Audience:** Autonomous AI Agents & Developers  
> **Package Location:** [`~/.config/waybar/`](file:///home/user/.config/waybar/), [`~/.config/waybar/toolbar/`](file:///home/user/.config/waybar/toolbar/) & [`~/.config/my-wm/src/mwm-waybar-peek.c`](file:///home/user/.config/my-wm/src/mwm-waybar-peek.c)  
> **Status:** Active & Production-Ready

---

## 0. Dynamic Configuration Pipeline & Execution Model (`waybar/launch.sh`)

Waybar in this repository **does NOT use a static `~/.config/waybar/config` file**. Instead, [`~/.config/waybar/launch.sh`](file:///home/user/.config/waybar/launch.sh) acts as a dynamic JSON compiler and process supervisor that builds multi-monitor configurations at runtime using `jq`.

### A. How `waybar/launch.sh` Compiles Configuration Dynamically
1. **Device & WM Detection:**
   - Reads `$DEVICE` from `~/.device/.env` (defaulting to `"scarlet"`).
   - Detects the active compositor (`sway` or `hyprland`) via `$XDG_CURRENT_DESKTOP` or `pgrep`.
2. **Hierarchical JSON Merging (`jq`):**
   - Loads shared base module definitions from [`waybar/modules.json`](file:///home/user/.config/waybar/modules.json).
   - Merges WM-specific module definitions from [`waybar/configs/<wm>/modules.json`](file:///home/user/.config/waybar/configs/sway/modules.json).
   - Merges primary layout structure (`modules-left`, `modules-center`, `modules-right`) from [`waybar/configs/<wm>/primary.json`](file:///home/user/.config/waybar/configs/sway/primary.json).
3. **Dynamic Toolbar Plugin Injection:**
   - Iterates over [`waybar/toolbar/*/button.json`](file:///home/user/.config/waybar/toolbar/network/button.json) and queries `mwm-toolbar check <domain>`.
   - Injects available toolbar buttons into the target group/array or removes unavailable ones.
4. **Multi-Monitor Topology & Primary Output Resolution:**
   - Queries active outputs via `swaymsg -t get_outputs` (Sway) or `hyprctl monitors -j` (Hyprland).
   - Resolves the primary monitor from [`my-wm/configs/$DEVICE.json`](file:///home/user/.config/my-wm/configs/scarlet.json) (`primary: true` or `primaryOnLid: true`, falling back to the focused active monitor).
   - Generates a JSON array of per-output bar configurations:
     - **Primary monitor:** Full bar (`primary.json`).
     - **Secondary monitors:** Merged with [`waybar/configs/<wm>/secondary.json`](file:///home/user/.config/waybar/configs/sway/secondary.json) (compact bar without system tray).
   - Writes the compiled configuration array to **`/tmp/waybar-config.jsonc`**, launches **a single Waybar instance**, and saves its PID in **`/tmp/waybar-main.pid`**.
5. **Single-Instance Dynamic Layer Switching (`modes` in `waybar/modules.json`):**
   - To avoid spawning a second Waybar process for fullscreen auto-peek, [`waybar/modules.json`](file:///home/user/.config/waybar/modules.json#L4-L20) defines two custom Waybar modes on the single instance:
     - `"dock"` (default mode, activated on startup and on `SIGUSR2` / `"show"`): `"layer": "top", "exclusive": true, "passthrough": false, "visible": true`.
     - `"invisible"` (activated on `SIGUSR1` / `"hide"`): `"layer": "overlay", "exclusive": false, "passthrough": false, "visible": true`.
   - Sending `SIGUSR1` to Waybar dynamically moves its existing GTK Layer-Shell surface from the `TOP` layer to the `OVERLAY` layer (above fullscreen windows) in place; sending `SIGUSR2` returns it to the `TOP` layer with its normal exclusive zone.

### B. How AI Agents Must Launch or Reload Waybar

> [!IMPORTANT]
> **Never execute `waybar` directly without `-c /tmp/waybar-config.jsonc`, and never launch `waybar/launch.sh` directly as a child of a short-lived subshell if the subshell's cgroup/session terminates background children.**
> Always trigger Waybar reloads by dispatching execution to the active compositor IPC so the compositor parents the processes in the Wayland session:
>
> - **Sway:** `swaymsg exec "$HOME/.config/waybar/launch.sh"`
> - **Hyprland:** `hyprctl dispatch exec "$HOME/.config/waybar/launch.sh"`
> - **Or via the central theme reloader:** `~/.config/my-wm/scripts/theme/reload.sh`

---

## 0.1. Fullscreen Top-Edge Auto-Peek Daemon (`mwm-waybar-peek`)

To allow revealing Waybar when an application is in fullscreen mode (e.g., a YouTube video or fullscreen terminal/browser) by hovering the cursor at the top edge of the screen with an insistence delay:

- **Source Code:** [`~/.config/my-wm/src/mwm-waybar-peek.c`](file:///home/user/.config/my-wm/src/mwm-waybar-peek.c) (Native C, compiled with `gcc -O3` using `gtk+-3.0`, `gtk-layer-shell-0`, and `json-c`).
- **Launcher & Auto-Compiler:** [`~/.config/my-wm/scripts/mwm-waybar-peek`](file:///home/user/.config/my-wm/scripts/mwm-waybar-peek) compiles the binary on-demand into `~/.config/my-wm/bin/mwm-waybar-peek` (git-ignored) if missing or if the `.c` file is newer.
- **How It Works (Single-Instance Architecture):**
  1. Connects directly via UNIX domain sockets to Sway IPC (`SWAYSOCK`) or Hyprland IPC (`.socket2.sock`) with zero polling (`0.00%` idle CPU).
  2. When no window is fullscreen on the active workspace, all sensor surfaces are hidden (`gtk_widget_hide`).
  3. When a window enters fullscreen, a `2px` transparent `OVERLAY` layer-shell strip (`mwm-waybar-peek-sensor`) is shown at the top edge (`exclusive_zone = -1`).
  4. **Dwell / Insistence Timer (`--dwell 400`, 400ms):** Holding the cursor on the top 2px strip for 400ms sends `SIGUSR1` to `/tmp/waybar-main.pid` (which switches the single Waybar instance to `layer: overlay` in place), hides the 2px sensor so all Waybar modules (including `tray`) receive clicks/scrolls normally, and enables a transparent tripwire zone right below Waybar (`top_margin = 46px`).
  5. **Leave Margin / Hysteresis (`--leave 300`, 300ms):** Moving the cursor down out of Waybar into the tripwire zone starts a 300ms timer (cancelled if the cursor returns upward into the bar) and sends `SIGUSR2` to `/tmp/waybar-main.pid` (returning the single Waybar instance to `layer: top` underneath the fullscreen window).

---

## 1. Overview & Architectural Goals

The MWM Toolbar Engine provides a **two-level modular plugin architecture** for Waybar buttons:

1. **Level 1 — Toolbar Domain Buttons (`toolbar/<domain>/button.json`):**
   - Each folder under `~/.config/waybar/toolbar/<domain>/` represents a toolbar icon/button (e.g., `network`, `docker`, `vpn`, `dev`).
   - During Waybar startup ([`waybar/launch.sh`](file:///home/user/.config/waybar/launch.sh)), the launcher queries `mwm-toolbar check <domain>`.
   - **Zero-Dependency Auto-Discovery:** A button is injected into Waybar **only if at least one of its plugins is installed/available** on the host system. If none of its underlying tools are installed, the button is automatically omitted from the bar.

2. **Level 2 — Domain Sub-Plugins (`toolbar/<domain>/plugins/<NN>-<name>.sh`):**
   - Inside a domain (e.g. `toolbar/network/plugins/`), independent drop-in scripts (`10-lan.sh`, `20-tailscale.sh`, `30-wireguard.sh`, etc.) contribute to the button's **icon** and **concise tooltip** (`status` mode).
   - Interactive click menus (`mwm-toolbar menu <domain>`) delegate directly to the corresponding **`mwm-widget`** plugin (`my-wm/widgets/plugins/<domain>.py`) in `--overlay` mode (no Rofi).
   - If a tool (such as `tailscale`) is not installed, `plugin_is_available()` returns non-zero and `mwm-toolbar` completely ignores that plugin without breaking or cluttering the parent button.

```mermaid
flowchart TD
    Launch["waybar/launch.sh"] --> Check["mwm-toolbar check <domain>"]
    Check -- "At least 1 plugin available" --> Inject["Inject button.json into /tmp/waybar-config.jsonc"]
    Check -- "No plugins installed" --> Omit["Omit button from Waybar"]

    subgraph Runtime ["Waybar Runtime (mwm-toolbar)"]
        Status["mwm-toolbar status <domain>"] --> Load["Load active plugins/*.sh"]
        Menu["mwm-toolbar menu <domain>"] --> Load
        Load --> P1["10-lan.sh (ip / nmcli)"]
        Load --> P2["20-tailscale.sh (tailscale)"]
        Load --> P3["30-future.sh (...)"]
    end
```

---

## 2. Directory Structure

```
~/.config/waybar/
├── launch.sh                              # Auto-discovers toolbar/*/button.json
├── scripts/
│   └── mwm-toolbar                        # Core plugin runner (status, menu, check)
└── toolbar/
    └── network/                           # Domain: Network & Connectivity
        ├── button.json                    # Waybar placement & module metadata
        └── plugins/
            ├── 10-lan.sh                  # Primary Wi-Fi / Ethernet + IP
            └── 20-tailscale.sh            # Optional Tailscale status & controls
```

---

## 3. Domain Button Contract (`button.json`)

Each domain folder under `~/.config/waybar/toolbar/<domain>/` defines a `button.json`:

```json
{
  "id": "network",
  "title": "Network & Connectivity",
  "module_name": "custom/network",
  "position": "group/hardware",
  "before": "battery",
  "waybar": {
    "disable-scroll": true,
    "on-scroll-up": "",
    "on-scroll-down": "",
    "format": "{}",
    "return-type": "json",
    "exec": "$HOME/.config/waybar/scripts/mwm-toolbar status network",
    "on-click": "$HOME/.config/waybar/scripts/mwm-toolbar menu network",
    "interval": 5,
    "signal": 8,
    "tooltip": true
  }
}
```

- `position`: Target container in Waybar (`"group/hardware"`, `"modules-left"`, `"modules-center"`, `"modules-right"`).
- `before` *(optional)*: Module name before which this button should be inserted (e.g., `"battery"`).

---

## 4. Plugin Contract (`plugins/<NN>-<name>.sh`)

Every `.sh` file inside `toolbar/<domain>/plugins/` is sourced in lexical order and may define the following hook functions:

1. **`plugin_is_available()`**:
   - Returns `0` if the required CLI/daemon is installed (e.g., `command -v tailscale &>/dev/null`), or `1` to hide the plugin completely.
2. **`plugin_bar()`** *(optional)*:
   - Prints `text|class|badge`. The first plugin returning `text` defines the main button label and CSS class; subsequent plugins can append an optional `badge`.
3. **`plugin_tooltip()`**:
   - Prints a **single concise summary line** for the tooltip (e.g., `󰖩 Network: MyWiFi (85%) • 192.168.1.50` or `󰖂 Tailscale: Connected • 100.64.0.1`).
4. **`plugin_menu_items()`**:
   - Prints lines to display in the unified Rofi dialog when the button is clicked.
5. **`plugin_menu_handle "<chosen_line>"`**:
   - Handles the user's selection in Rofi. Returns `0` if handled (which triggers a Waybar signal refresh), or `1` to pass to the next plugin.

---

## 5. How to Add New Plugins or Toolbar Buttons

### A. Adding a Sub-Plugin to an Existing Button (e.g., WireGuard in `network`)
Create `~/.config/waybar/toolbar/network/plugins/30-wireguard.sh` implementing `plugin_is_available`, `plugin_tooltip`, `plugin_menu_items`, and `plugin_menu_handle`. No changes to Waybar JSON configs are required.

### B. Adding a Brand New Toolbar Button (e.g., `docker` or `bluetooth-custom`)
1. Create `~/.config/waybar/toolbar/<domain>/button.json`.
2. Add one or more scripts in `~/.config/waybar/toolbar/<domain>/plugins/`.
3. Run `~/.config/my-wm/scripts/theme/reload.sh` (or dispatch `waybar/launch.sh` via compositor IPC). The button will automatically appear in Waybar if its dependencies are installed.

---

## 6. Reusable Interactive Widget Engine (`mwm-widget`)

For rich interactive popovers (buttons, sliders, switches, live-updating cards) that go beyond Rofi list menus, `my-wm` provides a **GTK3 + GtkLayerShell** widget engine with zero external daemon dependencies.

- **CLI Entrypoint:** [`~/.config/my-wm/scripts/mwm-widget`](file:///home/user/.config/my-wm/scripts/mwm-widget) (`toggle | open | close | list` with `--overlay` or `--panel` mode flags)
- **Core Engine:**
  - [`my-wm/widgets/core/window.py`](file:///home/user/.config/my-wm/widgets/core/window.py): `LayerWidgetWindow` (`GtkLayerShell.Layer.OVERLAY`, `KeyboardMode.ON_DEMAND`, `Escape` and debounced `focus-out` dismissal). Supports:
    - **`overlay` mode:** Floating card anchored to `cursor` (default for overlay plugins), `top-right`, `top-center`, or `top-left`. In `cursor` mode, it resolves the target monitor and `(local_x, local_y)` pointer coordinates via `hyprctl cursorpos -j` on Hyprland or a 1-frame transparent `GtkLayerShell.Layer.OVERLAY` pointer probe (with direct `$SWAYSOCK` 0px cursor rebase on Sway), automatically detects which screen edge (`top`, `bottom`, `left`, `right`, or `free`) the invoking button sits on, anchors and centers the popover along that axis clamped within monitor bounds, and falls back to `top-right` if pointer coordinates are unavailable.
    - **`panel` mode:** Right-to-left (`SLIDE_LEFT` `Gtk.Revealer`) side panel anchored `TOP | RIGHT | BOTTOM` on the currently focused compositor output (`swaymsg`/`hyprctl` -> `GtkLayerShell.set_monitor`), with responsive width computed from monitor resolution & orientation.
  - [`my-wm/widgets/core/actions.py`](file:///home/user/.config/my-wm/widgets/core/actions.py): Compositor-agnostic detached & privileged action runner (`python3 -m widgets.core.actions --spec <json>`). Exposed directly on `WidgetContext` via `ctx.run_detached(...)`, `ctx.run_privileged(...)`, and `ctx.launch_app(...)` so actions that trigger external interactive windows (e.g. `pkexec` / Polkit prompts or terminal apps) survive overlay `focus-out` dismissal, automatically refresh Waybar signals (`SIGRTMIN+N`), and dispatch `mwm-osd` (or `notify-send`) feedback while gracefully ignoring Polkit dismissal (`rc=126`).
  - [`my-wm/widgets/core/components.py`](file:///home/user/.config/my-wm/widgets/core/components.py): Reusable UI primitives (`card_header`, `icon_button`, `action_button`, `slider_row`, `toggle_row`, `status_badge`, `divider`).
  - [`my-wm/widgets/core/style.css`](file:///home/user/.config/my-wm/widgets/core/style.css): Shared card/panel stylesheet importing [`my-wm/theme/generated/waybar-fonts.css`](file:///home/user/.config/my-wm/theme/generated/waybar-fonts.css).
- **Plugins (`my-wm/widgets/plugins/<name>.py`):**
  - Each plugin exposes `build_widget(ctx) -> Gtk.Widget`, optional `DEFAULT_MODE` (`"overlay"` | `"panel"`), `DEFAULT_ANCHOR`, and `on_destroy()`.
  - [`media.py`](file:///home/user/.config/my-wm/widgets/plugins/media.py): Standalone media popover (`--overlay`) and embeddable media card (`embedded=True`).
  - [`network.py`](file:///home/user/.config/my-wm/widgets/plugins/network.py): Interactive Network & Connectivity popover (`mwm-toolbar menu network`) with interface IP copy buttons, optional Tailscale controls (`pkexec`), and `nmtui` launcher.
  - [`brightness.py`](file:///home/user/.config/my-wm/widgets/plugins/brightness.py): Interactive Brightness & Night Light popover (`mwm-brightness menu`) with live screen/keyboard backlight sliders, quick percentage presets, and `mwm-nightlight` mode/temperature controls.
  - [`power.py`](file:///home/user/.config/my-wm/widgets/plugins/power.py): Interactive Power & Battery popover (`mwm-power menu`) with live battery/AC status, Auto/Force profile toggles, and direct Battery/AC auto-switch profile selectors.
  - [`datetime.py`](file:///home/user/.config/my-wm/widgets/plugins/datetime.py): Live date & time card.
  - [`notifications.py`](file:///home/user/.config/my-wm/widgets/plugins/notifications.py): `dunstctl`-backed notification history (filtering out transient OSD/value-change entries), DND toggle, and clear/dismiss controls.
  - [`control-center.py`](file:///home/user/.config/my-wm/widgets/plugins/control-center.py): Composable side panel (`--panel`) combining `datetime`, `media`, and `notifications`, triggered from `custom/control-center` to the right of `clock` on all Waybar monitors.

---

## 7. Dedicated OSD Module (`mwm-osd`) & Notification Filtering

To prevent transient value-change feedback (volume, microphone mute, screen/keyboard brightness, night light, power profile, keyboard layout) from cluttering Dunst history and the Control Center:

- **Dedicated OSD Daemon & CLI:**
  - [`my-wm/widgets/core/osd_daemon.py`](file:///home/user/.config/my-wm/widgets/core/osd_daemon.py): Persistent GTK3 + GtkLayerShell `OVERLAY` daemon (`KeyboardMode.NONE`, bottom-center on focused monitor) listening on `/tmp/mwm-osd-<uid>.sock` and styled via [`my-wm/widgets/core/style.css`](file:///home/user/.config/my-wm/widgets/core/style.css) (`.mwm-osd-*` classes).
  - [`my-wm/scripts/mwm-osd`](file:///home/user/.config/my-wm/scripts/mwm-osd): Lightweight CLI client (`--icon`, `--title`, `--body`, `--value`, `--muted`, `--timeout`, `--tag`, `--close`, `--daemon`) that auto-spawns the daemon if not running.
  - Consumed by `mwm-volume`, `mwm-brightness`, `mwm-nightlight`, `mwm-power`, and `mwm-next-kb-lang` (with `notify-send` fallback).
- **Defense-in-Depth Filtering:**
  - [`dunst/dunstrc`](file:///home/user/.config/dunst/dunstrc) configures `history_ignore = yes` rules for OSD `stack_tag` values (`volume`, `microphone`, `brightness`, `kbd_brightness`, `nightlight`, `power-profile`, `keyboard-layout`, `osd`).
  - [`notifications.py`](file:///home/user/.config/my-wm/widgets/plugins/notifications.py) filters out OSD entries by `stack_tag`, `category`, and low-urgency OSD summary prefixes before rendering or counting history items.

### How to Add a New Widget & Extend `control-center`

1. **Create the widget plugin** at `~/.config/my-wm/widgets/plugins/<name>.py`:
   - Use shared primitives from `widgets.core.components` (`make_label`, `card_header`, `icon_button`, `action_button`, `slider_row`, `toggle_row`, `status_badge`, `divider`) and `.mwm-section` CSS class for card framing.
   - Implement `build_widget(ctx, embedded: bool = False) -> Gtk.Widget` (or `build_widget(ctx)` if panel-only). When `embedded=True`, omit the standalone `card_header(..., on_close=ctx.close)`.
   - Implement `on_destroy()` to remove any `GLib.timeout_add` / `GLib.timeout_add_seconds` timers.
   - Keep all UI strings in English and consume theme tokens/classes from `my-wm/widgets/core/style.css` (which imports `my-wm/theme/generated/waybar-fonts.css`).
2. **Test standalone** (optional):
   - `~/.config/my-wm/scripts/mwm-widget toggle <name> --overlay`
3. **Add to `control-center`:**
   - Import the plugin in [`control-center.py`](file:///home/user/.config/my-wm/widgets/plugins/control-center.py).
   - Pack `new_widget.build_widget(ctx, embedded=True)` (or `build_widget(ctx)`) into `body` inside `Gtk.ScrolledWindow`.
   - Add the module to the `on_destroy()` cleanup tuple in `control-center.py`.
