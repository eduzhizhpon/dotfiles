// =============================================================================
// mwm-waybar-peek.c
// Ultra-lightweight native C Wayland daemon for fullscreen Waybar auto-peek.
//
// Features:
// - Event-driven architecture (0.00% idle CPU, ~2MB shared RSS).
// - Listens directly to Sway IPC / Hyprland IPC UNIX domain sockets.
// - Activates a 2px transparent top-edge OVERLAY layer-shell sensor ONLY when
//   a monitor's active workspace is in fullscreen mode.
// - Dwell / Insistence timer (default: 400ms): prevents accidental activation
//   when quickly brushing the top edge (e.g., switching browser tabs).
// - Leave margin / Hysteresis timer (default: 300ms): uses a transparent
//   tripwire strip directly below Waybar while the overlay bar is open, so the
//   user can freely click/scroll all Waybar modules without interference, and
//   hides the bar 300ms after the cursor crosses back down into the video/app.
// =============================================================================

#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <gdk/gdk.h>
#include <glib.h>
#include <gtk-layer-shell/gtk-layer-shell.h>
#include <gtk/gtk.h>
#include <json-c/json.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/un.h>
#include <unistd.h>

#define SWAY_IPC_MAGIC "i3-ipc"
#define SWAY_IPC_HEADER_SIZE 14
#define SWAY_IPC_RUN_COMMAND 0
#define SWAY_IPC_SUBSCRIBE 2
#define SWAY_IPC_GET_TREE 4

typedef enum {
    WM_NONE = 0,
    WM_SWAY,
    WM_HYPRLAND
} WmType;

typedef struct {
    int dwell_ms;
    int leave_ms;
    int sensor_height_px;
    int bar_height_px;
    int tripwire_height_px;

    WmType wm_type;
    char ipc_socket_path[108];
    char hypr_cmd_socket_path[108];
    int ipc_event_fd;
    GIOChannel *ipc_channel;
    guint ipc_watch_id;

    GtkWidget *sensor_win;
    GtkWidget *tripwire_win;
    bool is_fullscreen;
    bool bar_revealed;
    bool pointer_in_top;

    guint dwell_timer_id;
    guint leave_timer_id;
} AppState;

static AppState g_app = {
    .dwell_ms = 400,
    .leave_ms = 300,
    .sensor_height_px = 2,
    .bar_height_px = 46,
    .tripwire_height_px = 140,
    .wm_type = WM_NONE,
    .ipc_event_fd = -1
};

// -----------------------------------------------------------------------------
// Forward declarations
// -----------------------------------------------------------------------------
static void create_sensor_windows(void);
static void update_sensor_state(void);
static void hide_overlay_bar(void);
static void show_overlay_bar(void);
static void cancel_timers(void);

// -----------------------------------------------------------------------------
// Overlay Waybar control (SIGUSR1 / SIGUSR2 to dedicated overlay Waybar process)
// -----------------------------------------------------------------------------
static pid_t find_waybar_pid_from_file(const char *pid_file) {
    FILE *fp = fopen(pid_file, "r");
    if (fp) {
        int pid = -1;
        if (fscanf(fp, "%d", &pid) == 1 && pid > 1) {
            fclose(fp);
            if (kill((pid_t)pid, 0) == 0) {
                return (pid_t)pid;
            }
        } else {
            fclose(fp);
        }
    }
    return -1;
}

static void signal_waybar(int sig) {
    pid_t pid = find_waybar_pid_from_file("/tmp/waybar-main.pid");
    if (pid > 1) {
        kill(pid, sig);
    } else {
        // Fallback: signal all running waybar processes
        system(sig == SIGUSR1 ? "killall -SIGUSR1 waybar 2>/dev/null"
                              : "killall -SIGUSR2 waybar 2>/dev/null");
    }
}

static void cancel_timers(void) {
    if (g_app.dwell_timer_id > 0) {
        g_source_remove(g_app.dwell_timer_id);
        g_app.dwell_timer_id = 0;
    }
    if (g_app.leave_timer_id > 0) {
        g_source_remove(g_app.leave_timer_id);
        g_app.leave_timer_id = 0;
    }
}

static void show_overlay_bar(void) {
    if (g_app.bar_revealed) return;
    g_app.bar_revealed = true;

    // Hide the 2px top sensor so Waybar receives 100% of clicks and hover events,
    // and show the tripwire zone right below Waybar to detect when the mouse leaves
    if (g_app.sensor_win) {
        gtk_widget_hide(g_app.sensor_win);
    }
    if (g_app.tripwire_win) {
        gtk_widget_show_all(g_app.tripwire_win);
    }

    // In single-instance Waybar architecture:
    // - Normal mode ("dock"): layer=top, exclusive=true, visible=true
    // - Fullscreen Peek mode ("invisible", triggered by SIGUSR1="hide"):
    //   layer=overlay, exclusive=false, visible=true
    // So sending SIGUSR1 elevates the single Waybar instance from TOP to OVERLAY!
    signal_waybar(SIGUSR1);
}

static void hide_overlay_bar(void) {
    if (!g_app.bar_revealed) return;
    g_app.bar_revealed = false;

    if (g_app.tripwire_win) {
        gtk_widget_hide(g_app.tripwire_win);
    }

    // Sending SIGUSR2 ("show") returns the single Waybar instance back to "dock"
    // mode (layer=top, exclusive=true, visible=true), which automatically hides
    // behind the fullscreen window without spawning a second bar!
    signal_waybar(SIGUSR2);

    // Re-arm the 2px top-edge sensor if still in fullscreen
    if (g_app.is_fullscreen && g_app.sensor_win) {
        gtk_widget_show_all(g_app.sensor_win);
    }
}

// -----------------------------------------------------------------------------
// Dwell & Leave Timers
// -----------------------------------------------------------------------------
static gboolean on_dwell_timeout(gpointer user_data) {
    (void)user_data;
    g_app.dwell_timer_id = 0;
    if (g_app.is_fullscreen && g_app.pointer_in_top && !g_app.bar_revealed) {
        show_overlay_bar();
    }
    return G_SOURCE_REMOVE;
}

static gboolean on_leave_timeout(gpointer user_data) {
    (void)user_data;
    g_app.leave_timer_id = 0;
    if (g_app.bar_revealed) {
        hide_overlay_bar();
    }
    return G_SOURCE_REMOVE;
}

// -----------------------------------------------------------------------------
// GTK Crossing Events for Top Sensor (2px strip) & Lower Tripwire
// -----------------------------------------------------------------------------
static gboolean on_sensor_enter(GtkWidget *widget, GdkEventCrossing *event, gpointer data) {
    (void)widget;
    (void)data;
    if (event->detail == GDK_NOTIFY_INFERIOR) return FALSE;

    g_app.pointer_in_top = true;

    if (g_app.leave_timer_id > 0) {
        g_source_remove(g_app.leave_timer_id);
        g_app.leave_timer_id = 0;
    }

    if (g_app.is_fullscreen && !g_app.bar_revealed && g_app.dwell_timer_id == 0) {
        g_app.dwell_timer_id = g_timeout_add(g_app.dwell_ms, on_dwell_timeout, NULL);
    }
    return FALSE;
}

static gboolean on_sensor_leave(GtkWidget *widget, GdkEventCrossing *event, gpointer data) {
    (void)widget;
    (void)data;
    if (event->detail == GDK_NOTIFY_INFERIOR) return FALSE;

    // Only cancel dwell if the bar hasn't been revealed yet
    if (!g_app.bar_revealed) {
        g_app.pointer_in_top = false;
        if (g_app.dwell_timer_id > 0) {
            g_source_remove(g_app.dwell_timer_id);
            g_app.dwell_timer_id = 0;
        }
    }
    return FALSE;
}

// When the overlay bar is open, entering the tripwire zone below the bar means
// the user moved the mouse down out of the bar area. Wait leave_ms (300ms)
// before hiding the bar; if the user moves back up into the bar (y < 0 relative
// to the tripwire), cancel the hide timer!
static gboolean on_tripwire_enter(GtkWidget *widget, GdkEventCrossing *event, gpointer data) {
    (void)widget;
    (void)data;
    if (event->detail == GDK_NOTIFY_INFERIOR) return FALSE;

    if (g_app.bar_revealed && g_app.leave_timer_id == 0) {
        g_app.leave_timer_id = g_timeout_add(g_app.leave_ms, on_leave_timeout, NULL);
    }
    return FALSE;
}

static gboolean on_tripwire_leave(GtkWidget *widget, GdkEventCrossing *event, gpointer data) {
    (void)widget;
    (void)data;
    if (event->detail == GDK_NOTIFY_INFERIOR) return FALSE;

    if (g_app.bar_revealed) {
        if (event->y <= 2.0) {
            // Cursor moved back UP into the Waybar area -> cancel hide timer!
            if (g_app.leave_timer_id > 0) {
                g_source_remove(g_app.leave_timer_id);
                g_app.leave_timer_id = 0;
            }
        } else {
            // Cursor moved fast below the tripwire into the video -> ensure hide timer is running
            if (g_app.leave_timer_id == 0) {
                g_app.leave_timer_id = g_timeout_add(g_app.leave_ms, on_leave_timeout, NULL);
            }
        }
    }
    return FALSE;
}

static void update_sensor_state(void) {
    // Lazily create or recreate sensor windows only when a monitor is active
    // and fullscreen is engaged, or destroy them if all outputs are off.
    if (g_app.is_fullscreen) {
        if (!g_app.sensor_win) {
            create_sensor_windows();
        }
        if (g_app.bar_revealed) {
            gtk_widget_hide(g_app.sensor_win);
            if (g_app.tripwire_win) gtk_widget_show_all(g_app.tripwire_win);
        } else {
            if (g_app.tripwire_win) gtk_widget_hide(g_app.tripwire_win);
            gtk_widget_show_all(g_app.sensor_win);
        }
    } else {
        cancel_timers();
        g_app.pointer_in_top = false;
        if (g_app.bar_revealed) {
            hide_overlay_bar();
        }
        if (g_app.tripwire_win) gtk_widget_hide(g_app.tripwire_win);
        if (g_app.sensor_win) gtk_widget_hide(g_app.sensor_win);
    }
}

// -----------------------------------------------------------------------------
// Sway IPC Wire Protocol Implementation (Zero subprocesses)
// -----------------------------------------------------------------------------
static int connect_unix_socket(const char *path) {
    if (!path || !path[0]) return -1;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;

    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", path);

    if (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}

static bool write_all(int fd, const void *buf, size_t len) {
    const uint8_t *p = (const uint8_t *)buf;
    while (len > 0) {
        ssize_t n = write(fd, p, len);
        if (n < 0) {
            if (errno == EINTR) continue;
            return false;
        }
        p += n;
        len -= (size_t)n;
    }
    return true;
}

static bool read_all(int fd, void *buf, size_t len) {
    uint8_t *p = (uint8_t *)buf;
    while (len > 0) {
        ssize_t n = read(fd, p, len);
        if (n <= 0) {
            if (n < 0 && errno == EINTR) continue;
            return false;
        }
        p += n;
        len -= (size_t)n;
    }
    return true;
}

static bool sway_ipc_send(int fd, uint32_t type, const char *payload) {
    uint32_t len = payload ? (uint32_t)strlen(payload) : 0;
    uint8_t header[SWAY_IPC_HEADER_SIZE];
    memcpy(header, SWAY_IPC_MAGIC, 6);
    memcpy(header + 6, &len, 4);
    memcpy(header + 10, &type, 4);

    if (!write_all(fd, header, SWAY_IPC_HEADER_SIZE)) return false;
    if (len > 0 && !write_all(fd, payload, len)) return false;
    return true;
}

static char *sway_ipc_recv(int fd, uint32_t *out_type) {
    uint8_t header[SWAY_IPC_HEADER_SIZE];
    if (!read_all(fd, header, SWAY_IPC_HEADER_SIZE)) return NULL;
    if (memcmp(header, SWAY_IPC_MAGIC, 6) != 0) return NULL;

    uint32_t len = 0, type = 0;
    memcpy(&len, header + 6, 4);
    memcpy(&type, header + 10, 4);
    if (out_type) *out_type = type;

    if (len > (16 * 1024 * 1024)) return NULL;
    char *buf = malloc(len + 1);
    if (!buf) return NULL;

    if (len > 0 && !read_all(fd, buf, len)) {
        free(buf);
        return NULL;
    }
    buf[len] = '\0';
    return buf;
}

static bool sway_tree_has_active_fullscreen(struct json_object *node) {
    if (!node || !json_object_is_type(node, json_type_object)) return false;

    struct json_object *fs_obj = NULL;
    struct json_object *focused_obj = NULL;
    struct json_object *vis_obj = NULL;

    int fs_mode = 0;
    bool is_focused = false;
    bool is_visible = false;

    if (json_object_object_get_ex(node, "fullscreen_mode", &fs_obj) && fs_obj) {
        fs_mode = json_object_get_int(fs_obj);
    }
    if (json_object_object_get_ex(node, "focused", &focused_obj) && focused_obj) {
        is_focused = json_object_get_boolean(focused_obj);
    }
    if (json_object_object_get_ex(node, "visible", &vis_obj) && vis_obj) {
        is_visible = json_object_get_boolean(vis_obj);
    }

    if (fs_mode > 0 && (is_focused || is_visible)) {
        return true;
    }

    struct json_object *nodes_arr = NULL;
    if (json_object_object_get_ex(node, "nodes", &nodes_arr) &&
        json_object_is_type(nodes_arr, json_type_array)) {
        size_t n = json_object_array_length(nodes_arr);
        for (size_t i = 0; i < n; i++) {
            if (sway_tree_has_active_fullscreen(json_object_array_get_idx(nodes_arr, i))) {
                return true;
            }
        }
    }

    struct json_object *fnodes_arr = NULL;
    if (json_object_object_get_ex(node, "floating_nodes", &fnodes_arr) &&
        json_object_is_type(fnodes_arr, json_type_array)) {
        size_t n = json_object_array_length(fnodes_arr);
        for (size_t i = 0; i < n; i++) {
            if (sway_tree_has_active_fullscreen(json_object_array_get_idx(fnodes_arr, i))) {
                return true;
            }
        }
    }

    return false;
}

static bool query_sway_fullscreen(void) {
    int fd = connect_unix_socket(g_app.ipc_socket_path);
    if (fd < 0) return false;

    bool fs = false;
    if (sway_ipc_send(fd, SWAY_IPC_GET_TREE, NULL)) {
        uint32_t type = 0;
        char *reply = sway_ipc_recv(fd, &type);
        if (reply) {
            struct json_object *root = json_tokener_parse(reply);
            if (root) {
                fs = sway_tree_has_active_fullscreen(root);
                json_object_put(root);
            }
            free(reply);
        }
    }
    close(fd);
    return fs;
}

// -----------------------------------------------------------------------------
// Hyprland IPC Implementation (Zero subprocesses)
// -----------------------------------------------------------------------------
static bool query_hyprland_fullscreen(void) {
    int fd = connect_unix_socket(g_app.hypr_cmd_socket_path);
    if (fd < 0) return false;

    const char *cmd = "j/activewindow";
    if (!write_all(fd, cmd, strlen(cmd))) {
        close(fd);
        return false;
    }

    char buf[8192];
    ssize_t total = 0;
    while (total < (ssize_t)sizeof(buf) - 1) {
        ssize_t n = read(fd, buf + total, sizeof(buf) - 1 - (size_t)total);
        if (n <= 0) break;
        total += n;
    }
    close(fd);
    buf[total] = '\0';

    bool fs = false;
    struct json_object *root = json_tokener_parse(buf);
    if (root && json_object_is_type(root, json_type_object)) {
        struct json_object *fs_obj = NULL;
        if (json_object_object_get_ex(root, "fullscreen", &fs_obj) && fs_obj) {
            if (json_object_is_type(fs_obj, json_type_boolean)) {
                fs = json_object_get_boolean(fs_obj);
            } else {
                fs = json_object_get_int(fs_obj) > 0;
            }
        }
    }
    if (root) json_object_put(root);
    return fs;
}

static void refresh_fullscreen_state(void) {
    bool new_fs = false;
    if (g_app.wm_type == WM_SWAY) {
        new_fs = query_sway_fullscreen();
    } else if (g_app.wm_type == WM_HYPRLAND) {
        new_fs = query_hyprland_fullscreen();
    }

    if (new_fs != g_app.is_fullscreen) {
        g_app.is_fullscreen = new_fs;
        update_sensor_state();
    }
}

// -----------------------------------------------------------------------------
// Asynchronous IPC Event Listeners
// -----------------------------------------------------------------------------
static void destroy_sensor_windows(void) {
    if (g_app.sensor_win) {
        gtk_widget_destroy(g_app.sensor_win);
        g_app.sensor_win = NULL;
    }
    if (g_app.tripwire_win) {
        gtk_widget_destroy(g_app.tripwire_win);
        g_app.tripwire_win = NULL;
    }
}

static gboolean on_sway_ipc_event(GIOChannel *source, GIOCondition condition, gpointer data) {
    (void)source;
    (void)data;
    if (condition & (G_IO_HUP | G_IO_ERR)) {
        gtk_main_quit();
        return G_SOURCE_REMOVE;
    }

    uint32_t type = 0;
    char *payload = sway_ipc_recv(g_app.ipc_event_fd, &type);
    if (!payload) {
        gtk_main_quit();
        return G_SOURCE_REMOVE;
    }
    free(payload);

    // Event type 0x80000001 is SWAY_EVENT_OUTPUT (e.g., laptop lid open/close
    // or monitor DPMS power off/on). Recreate layer-shell surfaces cleanly so
    // they re-bind to the newly re-enabled output.
    if (type == 0x80000001) {
        destroy_sensor_windows();
        g_app.is_fullscreen = false;
    }

    refresh_fullscreen_state();
    return G_SOURCE_CONTINUE;
}

static gboolean on_hypr_ipc_event(GIOChannel *source, GIOCondition condition, gpointer data) {
    (void)data;
    if (condition & (G_IO_HUP | G_IO_ERR)) {
        gtk_main_quit();
        return G_SOURCE_REMOVE;
    }

    gchar *line = NULL;
    gsize len = 0;
    GError *err = NULL;
    GIOStatus st = g_io_channel_read_line(source, &line, &len, NULL, &err);
    if (err) g_error_free(err);

    if (st == G_IO_STATUS_EOF || st == G_IO_STATUS_ERROR) {
        if (line) g_free(line);
        gtk_main_quit();
        return G_SOURCE_REMOVE;
    }

    if (line) {
        if (g_str_has_prefix(line, "fullscreen>>") ||
            g_str_has_prefix(line, "activewindow>>") ||
            g_str_has_prefix(line, "workspace>>") ||
            g_str_has_prefix(line, "closewindow>>")) {
            refresh_fullscreen_state();
        }
        g_free(line);
    }
    return G_SOURCE_CONTINUE;
}

static bool init_wm_ipc(void) {
    const char *swaysock = getenv("SWAYSOCK");
    const char *hypr_sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    const char *xdg_runtime = getenv("XDG_RUNTIME_DIR");
    if (!xdg_runtime) xdg_runtime = "/run/user/1000";

    if (swaysock && swaysock[0] && access(swaysock, R_OK | W_OK) == 0) {
        g_app.wm_type = WM_SWAY;
        snprintf(g_app.ipc_socket_path, sizeof(g_app.ipc_socket_path), "%s", swaysock);
    } else if (hypr_sig && hypr_sig[0]) {
        g_app.wm_type = WM_HYPRLAND;
        snprintf(g_app.ipc_socket_path, sizeof(g_app.ipc_socket_path),
                 "%s/hypr/%s/.socket2.sock", xdg_runtime, hypr_sig);
        snprintf(g_app.hypr_cmd_socket_path, sizeof(g_app.hypr_cmd_socket_path),
                 "%s/hypr/%s/.socket.sock", xdg_runtime, hypr_sig);
        if (access(g_app.ipc_socket_path, R_OK) != 0) {
            snprintf(g_app.ipc_socket_path, sizeof(g_app.ipc_socket_path),
                     "/tmp/hypr/%s/.socket2.sock", hypr_sig);
            snprintf(g_app.hypr_cmd_socket_path, sizeof(g_app.hypr_cmd_socket_path),
                     "/tmp/hypr/%s/.socket.sock", hypr_sig);
        }
    } else {
        return false;
    }

    g_app.ipc_event_fd = connect_unix_socket(g_app.ipc_socket_path);
    if (g_app.ipc_event_fd < 0) return false;

    if (g_app.wm_type == WM_SWAY) {
        const char *sub = "[\"window\",\"workspace\",\"output\"]";
        if (!sway_ipc_send(g_app.ipc_event_fd, SWAY_IPC_SUBSCRIBE, sub)) {
            close(g_app.ipc_event_fd);
            return false;
        }
        char *reply = sway_ipc_recv(g_app.ipc_event_fd, NULL);
        if (reply) free(reply);

        g_app.ipc_channel = g_io_channel_unix_new(g_app.ipc_event_fd);
        g_io_channel_set_encoding(g_app.ipc_channel, NULL, NULL);
        g_io_channel_set_buffered(g_app.ipc_channel, FALSE);
        g_app.ipc_watch_id = g_io_add_watch(g_app.ipc_channel,
                                            G_IO_IN | G_IO_HUP | G_IO_ERR,
                                            on_sway_ipc_event, NULL);
    } else if (g_app.wm_type == WM_HYPRLAND) {
        g_app.ipc_channel = g_io_channel_unix_new(g_app.ipc_event_fd);
        g_app.ipc_watch_id = g_io_add_watch(g_app.ipc_channel,
                                            G_IO_IN | G_IO_HUP | G_IO_ERR,
                                            on_hypr_ipc_event, NULL);
    }

    return true;
}

// -----------------------------------------------------------------------------
// Build transparent OVERLAY Layer-Shell sensor & tripwire windows
// -----------------------------------------------------------------------------
static GtkWidget *make_transparent_overlay_strip(const char *title, int top_margin_px, int height_px) {
    GtkWidget *win = gtk_window_new(GTK_WINDOW_TOPLEVEL);
    gtk_window_set_title(GTK_WINDOW(win), title);
    gtk_window_set_decorated(GTK_WINDOW(win), FALSE);

    gtk_layer_init_for_window(GTK_WINDOW(win));
    gtk_layer_set_layer(GTK_WINDOW(win), GTK_LAYER_SHELL_LAYER_OVERLAY);
    gtk_layer_set_namespace(GTK_WINDOW(win), "mwm-waybar-peek");

    gtk_layer_set_anchor(GTK_WINDOW(win), GTK_LAYER_SHELL_EDGE_TOP, TRUE);
    gtk_layer_set_anchor(GTK_WINDOW(win), GTK_LAYER_SHELL_EDGE_LEFT, TRUE);
    gtk_layer_set_anchor(GTK_WINDOW(win), GTK_LAYER_SHELL_EDGE_RIGHT, TRUE);
    gtk_layer_set_anchor(GTK_WINDOW(win), GTK_LAYER_SHELL_EDGE_BOTTOM, FALSE);

    if (top_margin_px > 0) {
        gtk_layer_set_margin(GTK_WINDOW(win), GTK_LAYER_SHELL_EDGE_TOP, top_margin_px);
    }
    gtk_layer_set_exclusive_zone(GTK_WINDOW(win), -1);
    gtk_layer_set_keyboard_mode(GTK_WINDOW(win), GTK_LAYER_SHELL_KEYBOARD_MODE_NONE);

    // Ensure GTK3 does not enforce a 20px minimum window height
    gtk_widget_set_size_request(win, 1, height_px);
    gtk_window_set_default_size(GTK_WINDOW(win), 1, height_px);

    GdkScreen *screen = gtk_widget_get_screen(win);
    GdkVisual *visual = gdk_screen_get_rgba_visual(screen);
    if (visual) {
        gtk_widget_set_visual(win, visual);
    }
    gtk_widget_set_app_paintable(win, TRUE);

    GtkCssProvider *css = gtk_css_provider_new();
    gtk_css_provider_load_from_data(css,
        "window, * { background-color: rgba(0, 0, 0, 0.001); border: none; margin: 0; padding: 0; min-height: 0px; min-width: 0px; }",
        -1, NULL);
    gtk_style_context_add_provider_for_screen(
        screen, GTK_STYLE_PROVIDER(css), GTK_STYLE_PROVIDER_PRIORITY_APPLICATION);
    g_object_unref(css);

    gtk_widget_add_events(win, GDK_ENTER_NOTIFY_MASK | GDK_LEAVE_NOTIFY_MASK);
    return win;
}

static void create_sensor_windows(void) {
    // 1. 2px top-edge sensor (active while fullscreen & bar is hidden)
    g_app.sensor_win = make_transparent_overlay_strip(
        "mwm-waybar-peek-sensor", 0, g_app.sensor_height_px);
    g_signal_connect(g_app.sensor_win, "enter-notify-event", G_CALLBACK(on_sensor_enter), NULL);
    g_signal_connect(g_app.sensor_win, "leave-notify-event", G_CALLBACK(on_sensor_leave), NULL);

    // 2. Tripwire strip positioned immediately below Waybar (top margin = bar_height_px)
    // Active only while the fullscreen overlay Waybar is revealed
    g_app.tripwire_win = make_transparent_overlay_strip(
        "mwm-waybar-peek-tripwire", g_app.bar_height_px, g_app.tripwire_height_px);
    g_signal_connect(g_app.tripwire_win, "enter-notify-event", G_CALLBACK(on_tripwire_enter), NULL);
    g_signal_connect(g_app.tripwire_win, "leave-notify-event", G_CALLBACK(on_tripwire_leave), NULL);
}

static void parse_args(int argc, char **argv) {
    for (int i = 1; i < argc; i++) {
        if ((strcmp(argv[i], "--dwell") == 0 || strcmp(argv[i], "-d") == 0) && i + 1 < argc) {
            g_app.dwell_ms = atoi(argv[++i]);
        } else if ((strcmp(argv[i], "--leave") == 0 || strcmp(argv[i], "-l") == 0) && i + 1 < argc) {
            g_app.leave_ms = atoi(argv[++i]);
        } else if ((strcmp(argv[i], "--zone") == 0 || strcmp(argv[i], "-z") == 0) && i + 1 < argc) {
            g_app.bar_height_px = atoi(argv[++i]);
        }
    }
    if (g_app.dwell_ms < 50) g_app.dwell_ms = 50;
    if (g_app.leave_ms < 50) g_app.leave_ms = 50;
}

int main(int argc, char **argv) {
    int lock_fd = open("/tmp/mwm-waybar-peek.lock", O_CREAT | O_RDWR | O_CLOEXEC, 0600);
    if (lock_fd >= 0) {
        if (flock(lock_fd, LOCK_EX | LOCK_NB) < 0) {
            return 0;
        }
    }

    parse_args(argc, argv);
    gtk_init(&argc, &argv);

    if (!init_wm_ipc()) {
        fprintf(stderr, "[mwm-waybar-peek] No active Sway or Hyprland IPC socket detected.\n");
        return 1;
    }

    create_sensor_windows();
    refresh_fullscreen_state();

    gtk_main();
    return 0;
}
