"""Who Nova is to GNOME: its name and icon in the dock, Activities and notifications,
and how it starts at login.

    set_app_id()      the Wayland app id, before any window exists, so GNOME matches
                      Nova's windows to nova.desktop rather than calling them "Python"
    ensure_entry()    ~/.local/share/applications/nova.desktop: Nova in Activities
    autostart         a systemd user service: starts with the desktop, waits for it to
                      settle, restarts after a crash (what the Windows logon task did)
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

APP_ID = "nova"
UNIT = "nova.service"


def _launcher(*args: str) -> str:
    from assistant.paths import APP_DIR

    return " ".join(shlex.quote(a) for a in (sys.executable, str(APP_DIR / "main.py"), *args))


def set_app_id() -> bool:
    try:
        import gi

        gi.require_version("GLib", "2.0")
        from gi.repository import GLib

        GLib.set_prgname(APP_ID)
        GLib.set_application_name("Nova")
        return True
    except Exception:
        return False


def desktop_path() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "applications" / "nova.desktop"


def desktop_entry() -> str:
    from assistant.paths import resource_path

    icon = resource_path("assistant", "ui", "nova-app.png")
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Name=Nova",
        "GenericName=Voice assistant",
        "Comment=Nova, your personal butler",
        # The app grid opens what config.toml chose: the widgets when `[ui] mode` says so,
        # otherwise the full window (a click must always show something, so never the tray).
        f"Exec={_launcher('--mode', 'widgets' if login_mode() == 'widgets' else 'window')}",
        f"Icon={icon}",
        "Terminal=false",
        "Categories=Utility;",
        "Keywords=assistant;voice;nova;",
        f"StartupWMClass={APP_ID}",
        "StartupNotify=true",
        "Actions=tray;",
        "",
        "[Desktop Action tray]",
        "Name=Start in the tray",
        f"Exec={_launcher('--tray')}",
        "",
    ])


def ensure_entry() -> bool:
    """Write nova.desktop if it is missing or out of date. Cheap when current."""
    path = desktop_path()
    wanted = desktop_entry()
    try:
        if path.exists() and path.read_text(encoding="utf-8") == wanted:
            return True
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(wanted, encoding="utf-8")
        subprocess.run(["update-desktop-database", str(path.parent)], capture_output=True, timeout=10)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


# -- autostart --------------------------------------------------------------------------
def unit_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "systemd" / "user" / UNIT


def login_mode() -> str:
    """What Nova opens as at login: the widgets when `[ui] mode = "widgets"`, otherwise the
    tray. Never the full window or a browser tab: nothing should take over the screen
    the moment you sign in (Windows autostart started hidden for the same reason)."""
    try:
        from assistant.config import load_settings

        mode = str(load_settings().ui.mode or "").lower()
    except Exception:
        mode = ""
    return "widgets" if mode == "widgets" else "tray"


def unit_text(delay_seconds: int = 20, mode: str = "tray") -> str:
    from assistant.paths import APP_DIR

    return "\n".join([
        "[Unit]",
        f"Description=Nova voice assistant ({'floating button and monitor' if mode == 'widgets' else 'in the tray'})",
        "Documentation=file://" + str(APP_DIR / "linux" / "NOTES.md"),
        # Started by the desktop session, stopped with it: it needs the display and the
        # session bus, which only exist once GNOME is up.
        "PartOf=graphical-session.target",
        "After=graphical-session.target",
        "StartLimitIntervalSec=600",
        "StartLimitBurst=3",
        "",
        "[Service]",
        "Type=simple",
        f"WorkingDirectory={APP_DIR}",
        f"ExecStartPre=/bin/sleep {int(delay_seconds)}",
        f"ExecStart={_launcher('--mode', mode)}",
        "Restart=on-failure",
        "RestartSec=60",
        # Nova logs to its own file in tray mode; keep the journal for crashes.
        "StandardOutput=journal",
        "StandardError=journal",
        "",
        "[Install]",
        "WantedBy=graphical-session.target",
        "",
    ])


def _systemctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=20)


def autostart_install(delay_seconds: int = 20) -> tuple[bool, str]:
    path = unit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = login_mode()
    path.write_text(unit_text(delay_seconds, mode), encoding="utf-8")
    reload = _systemctl("daemon-reload")
    enable = _systemctl("enable", UNIT)
    ok = reload.returncode == 0 and enable.returncode == 0
    detail = (enable.stderr or enable.stdout).strip()
    where = "with its floating button and monitor" if mode == "widgets" else "in the tray"
    return ok, f"Installed {path}. Nova starts {where} {delay_seconds}s after you sign in." + (
        "" if ok else f" ({detail})")


def autostart_remove() -> tuple[bool, str]:
    _systemctl("disable", UNIT)
    path = unit_path()
    if path.exists():
        path.unlink()
    _systemctl("daemon-reload")
    return True, "Autostart removed."


def autostart_status() -> tuple[bool, str]:
    if not unit_path().exists():
        return False, "Autostart is not installed."
    enabled = _systemctl("is-enabled", UNIT).stdout.strip()
    active = _systemctl("is-active", UNIT).stdout.strip()
    return True, f"{UNIT}: {enabled}, {active}\n{unit_path()}\nLogs: journalctl --user -u {UNIT}"
