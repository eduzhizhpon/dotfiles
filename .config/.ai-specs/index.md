# Dotfiles AI Specifications & System Index

> **Target Audience:** Autonomous AI Coding Agents & Pair Programming Assistants
> **Purpose:** System architecture index, design patterns, and operational guide for maintaining and extending the user's desktop environment configuration.

---

## Workspace Context

- **Root Directory:** `/home/user/.config` (Dotfiles repository)
- **Primary Customization Package:** [`~/.config/my-wm`](file:///home/user/.config/my-wm)
- **Current Active Window Manager:** Sway (Wayland)
- **Target Supported Window Managers:** Multi-WM (Sway, Hyprland, i3, BSPWM)

---

## Directory & Subsystem Map

| Path | Responsibility | Documentation Link |
|---|---|---|
| [`my-wm/scripts/install/`](file:///home/user/.config/my-wm/scripts/install/) | Modular Desktop & Dotfiles Installer Engine (`mwm.sh`) | [Installer & Package Architecture](file:///home/user/.config/.ai-specs/docs/installer-architecture.md) |
| [`my-wm/theme/`](file:///home/user/.config/my-wm/theme) | Central Theme Contracts (Single Source of Truth) & Compiled Artifacts | [Theme & Font Architecture](file:///home/user/.config/.ai-specs/docs/theme-architecture.md) |
| [`my-wm/scripts/`](file:///home/user/.config/my-wm/scripts) | Multi-WM Utility Scripts (`mwm-volume`, `mwm-brightness`, `mwm-step-accel`, `mwm-nightlight`, `mwm-power`, `mwm-osd`, `mwm-monitor-daemon`, `mwm-waybar-peek`, `mwm-next-kb-lang`, etc.) & Native C Sources ([`my-wm/src/`](file:///home/user/.config/my-wm/src)) | — |
| [`my-wm/scripts/theme/`](file:///home/user/.config/my-wm/scripts/theme) | Modular Theme Engine & Component Handlers | [Theme Handlers & CLI](file:///home/user/.config/.ai-specs/docs/theme-architecture.md#modular-handlers-scripts) |
| [`my-wm/configs/`](file:///home/user/.config/my-wm/configs) | Per-device monitor and display workspace configurations (`$DEVICE.json`), power profiles (`power.json`), step acceleration parameters (`step-accel.json`), and default night light config (`nightlight.json`; local runtime overrides persist in `${XDG_STATE_HOME:-~/.local/state}/my-wm/nightlight.json`) | — |
| [`sway/`](file:///home/user/.config/sway) | Sway WM configuration and scripts | — |
| [`waybar/`](file:///home/user/.config/waybar) | Dynamic Waybar status bar (`launch.sh` compiles `/tmp/waybar-config.jsonc`; reloaded via `swaymsg exec ~/.config/waybar/launch.sh`) & modular toolbar plugins (`waybar/toolbar/`) | [Dynamic Waybar & Modular Toolbar Architecture](file:///home/user/.config/.ai-specs/docs/toolbar-architecture.md) |
| [`my-wm/widgets/`](file:///home/user/.config/my-wm/widgets) | Reusable GTK3 + GtkLayerShell interactive widget & Control Center engine (`mwm-widget --overlay` / `--panel`, composable plugins under `widgets/plugins/`) | [Interactive Widget & Control Center Architecture](file:///home/user/.config/.ai-specs/docs/toolbar-architecture.md#6-reusable-interactive-widget-engine-mwm-widget) |
| [`dunst/`](file:///home/user/.config/dunst) | Dunst notification daemon configuration | — |
| [`rofi/`](file:///home/user/.config/rofi) | Rofi application launcher and menu themes | — |

---

## Available Documentation

1. **[Theme & Font Parametrization Architecture](file:///home/user/.config/.ai-specs/docs/theme-architecture.md)**
   - Single Source of Truth contracts (`fonts.json`, `colors.json`).
   - Handler plugin architecture (`scripts/theme/<component>/<feature>.sh`).
   - Compilation lifecycle, shared context (`lib.sh`), and reload orchestration (`reload.sh`).
   - Guidelines for extending to Hyprland, new components, and color palettes.

2. **[MWM Modular Installer & Package Architecture](file:///home/user/.config/.ai-specs/docs/installer-architecture.md)**
   - Single-command automated installer (`mwm.sh`).
   - Modular package sets (`core`, `fonts`, `themes`, `sway`, `hyprland`, `i3`, `bspwm`, `shell`, `apps`, `nvidia`).
   - Fast package validation engine & dry-run reporting.
   - Post-install compilation integration.

3. **[Dynamic Waybar, Modular Toolbar & Fullscreen Peek Architecture](file:///home/user/.config/.ai-specs/docs/toolbar-architecture.md)**
   - Dynamic multi-monitor JSON compilation pipeline in `waybar/launch.sh` (`modules.json` + `configs/<wm>/*.json` + `my-wm/configs/$DEVICE.json` -> `/tmp/waybar-config.jsonc`).
   - Single-instance dynamic `TOP` <-> `OVERLAY` layer switching via custom `modes` in `waybar/modules.json`.
   - Compositor IPC execution rule (`swaymsg exec` / `hyprctl dispatch exec`) so background daemons persist in the Wayland session.
   - Native C fullscreen top-edge auto-peek daemon (`my-wm/src/mwm-waybar-peek.c`, 400ms dwell / 300ms leave margin).
   - Two-level plugin system (`waybar/toolbar/<domain>/button.json` & `plugins/*.sh`) with zero-dependency auto-discovery.

---

## Core Rules & Invariants for AI Agents

1. **English-Only Standard:** All code, scripts, UI strings (Rofi menus, Waybar tooltips, Dunst notifications), comments, configuration contracts, and documentation MUST be written strictly in English.
2. **Single Source of Truth:** Never hardcode fonts or colors directly into client configs (`sway/config`, `waybar/style.css`, `rofi/themes/*.rasi`). Always define them in `~/.config/my-wm/theme/` contracts and consume generated artifacts.
3. **Git Cleanliness:** Do not mutate tracked dotfiles in-place with `sed` or similar tools (e.g., `dunst/dunstrc`). Use templates or import directives pointing to `~/.config/my-wm/theme/generated/`.
4. **Multi-WM Compatibility:** All core theme logic must remain WM-agnostic. WM-specific compilation belongs exclusively inside its own handler (e.g., `scripts/theme/sway/` or `scripts/theme/hypr/`).
5. **Decoupled Reloads:** Compilation scripts must only generate files in `theme/generated/`. Process reloads must be delegated to `scripts/theme/reload.sh` or triggered via the orchestrator `apply.sh`.
6. **Git Commit Convention:** Use concise English Conventional Commits (`<type>: <concise imperative summary>`, e.g., `fix: detach privileged widget actions from overlay lifecycle`) and never include `Co-Authored-By:` or AI attribution trailers.
