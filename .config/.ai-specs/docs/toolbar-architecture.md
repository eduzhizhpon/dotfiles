# Modular Waybar Toolbar & Plugin Architecture

> **Target Audience:** Autonomous AI Agents & Developers  
> **Package Location:** [`~/.config/waybar/toolbar/`](file:///home/user/.config/waybar/toolbar/) & [`~/.config/waybar/scripts/mwm-toolbar`](file:///home/user/.config/waybar/scripts/mwm-toolbar)  
> **Status:** Active & Production-Ready

---

## 1. Overview & Architectural Goals

The MWM Toolbar Engine provides a **two-level modular plugin architecture** for Waybar buttons:

1. **Level 1 — Toolbar Domain Buttons (`toolbar/<domain>/button.json`):**
   - Each folder under `~/.config/waybar/toolbar/<domain>/` represents a toolbar icon/button (e.g., `network`, `docker`, `vpn`, `dev`).
   - During Waybar startup ([`waybar/launch.sh`](file:///home/user/.config/waybar/launch.sh)), the launcher queries `mwm-toolbar check <domain>`.
   - **Zero-Dependency Auto-Discovery:** A button is injected into Waybar **only if at least one of its plugins is installed/available** on the host system. If none of its underlying tools are installed, the button is automatically omitted from the bar.

2. **Level 2 — Domain Sub-Plugins (`toolbar/<domain>/plugins/<NN>-<name>.sh`):**
   - Inside a domain (e.g. `toolbar/network/plugins/`), independent drop-in scripts (`10-lan.sh`, `20-tailscale.sh`, `30-wireguard.sh`, etc.) contribute to the button's **icon**, **concise tooltip**, and **interactive Rofi dialog**.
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
3. Run `~/.config/waybar/launch.sh`. The button will automatically appear in Waybar if its dependencies are installed.
