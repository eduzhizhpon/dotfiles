"""Detached and privileged action runner for mwm-widget plugins.

Provides a compositor-agnostic execution layer (Sway, Hyprland, etc.) for actions
that spawn external interactive windows such as ``pkexec`` / Polkit prompts or
terminal apps.

Why a detached runner?
    ``pkexec`` registers its Polkit authorization subject against its parent PID.
    When an overlay widget closes on ``focus-out``, its Python process exits.
    Running ``pkexec`` inside a detached ``python3 -m widgets.core.actions``
    process (``start_new_session=True``) keeps the parent alive until the command
    finishes, then refreshes Waybar and dispatches optional OSD feedback.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

WIDGETS_PARENT = Path(__file__).resolve().parent.parent.parent
OSD_SCRIPT = WIDGETS_PARENT / "scripts" / "mwm-osd"

# pkexec exits with 126 when the user dismisses the authentication dialog.
PKEXEC_DISMISSED_CODE = 126


def _build_env() -> dict[str, str]:
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    parent_str = str(WIDGETS_PARENT)
    if not existing_pp:
        env["PYTHONPATH"] = parent_str
    elif parent_str not in existing_pp.split(":"):
        env["PYTHONPATH"] = f"{parent_str}:{existing_pp}"
    return env


def _refresh_waybar(sig: int | None) -> None:
    if sig is None:
        return
    try:
        subprocess.run(["pkill", f"-RTMIN+{int(sig)}", "waybar"], check=False)
    except OSError:
        pass


def _notify(
    title: str,
    body: str,
    *,
    icon: str = "",
    tag: str = "",
    timeout_ms: int = 2400,
    is_error: bool = False,
) -> None:
    if not title and not body:
        return

    if OSD_SCRIPT.is_file() and os.access(OSD_SCRIPT, os.X_OK):
        cmd = [str(OSD_SCRIPT), "--timeout", str(timeout_ms)]
        if title:
            cmd.extend(["--title", title])
        if body:
            cmd.extend(["--body", body])
        if icon:
            cmd.extend(["--icon", icon])
        if tag:
            cmd.extend(["--tag", tag])
        if is_error:
            cmd.append("--muted")
        try:
            res = subprocess.run(cmd, check=False)
            if res.returncode == 0:
                return
        except OSError:
            pass

    if shutil.which("notify-send"):
        urgency = "normal" if is_error else "low"
        try:
            subprocess.run(
                ["notify-send", "-t", str(timeout_ms), "-u", urgency, title or "Action", body],
                check=False,
            )
        except OSError:
            pass


def spawn_detached_action(
    cmd: list[str],
    *,
    waybar_signal: int | None = None,
    title: str = "",
    icon: str = "",
    success_msg: str = "",
    error_msg: str = "",
    tag: str = "",
    timeout_ms: int = 2400,
) -> None:
    """Spawn a detached runner process that executes ``cmd`` and handles post-hooks."""
    spec = {
        "cmd": list(cmd),
        "waybar_signal": waybar_signal,
        "title": title,
        "icon": icon,
        "success_msg": success_msg,
        "error_msg": error_msg,
        "tag": tag,
        "timeout_ms": timeout_ms,
    }
    subprocess.Popen(
        [sys.executable, "-m", "widgets.core.actions", "--spec", json.dumps(spec)],
        env=_build_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def launch_detached_app(cmd: list[str]) -> None:
    """Fire-and-forget launcher for external GUI/terminal applications."""
    subprocess.Popen(
        list(cmd),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def _execute_spec(spec: dict) -> int:
    cmd = spec.get("cmd") or []
    if not cmd:
        return 1

    try:
        res = subprocess.run(cmd, check=False)
        rc = res.returncode
    except OSError:
        rc = 127

    _refresh_waybar(spec.get("waybar_signal"))

    title = spec.get("title") or ""
    icon = spec.get("icon") or ""
    tag = spec.get("tag") or ""
    timeout_ms = int(spec.get("timeout_ms") or 2400)

    is_pkexec = bool(cmd) and os.path.basename(cmd[0]) == "pkexec"
    if rc == 0:
        msg = spec.get("success_msg") or ""
        if msg:
            _notify(title, msg, icon=icon, tag=tag, timeout_ms=timeout_ms)
    elif not (is_pkexec and rc == PKEXEC_DISMISSED_CODE):
        msg = spec.get("error_msg") or ""
        if msg:
            _notify(title, msg, icon=icon, tag=tag, timeout_ms=timeout_ms, is_error=True)

    return rc


def main() -> int:
    parser = argparse.ArgumentParser(description="mwm-widget detached action runner")
    parser.add_argument("--spec", required=True, help="JSON-encoded action specification")
    args = parser.parse_args()

    try:
        spec = json.loads(args.spec)
    except ValueError:
        return 1

    return _execute_spec(spec)


if __name__ == "__main__":
    raise SystemExit(main())
