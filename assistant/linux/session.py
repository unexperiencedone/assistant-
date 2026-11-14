"""The desktop session: one Nova at a time, light or dark, is anyone here, tell me.

    acquire_single_instance()  an flock on a file in $XDG_RUNTIME_DIR (Windows: a mutex)
    prefers_dark()             GNOME's color-scheme setting (Windows: AppsUseLightTheme)
    idle_seconds()             Mutter's IdleMonitor (Windows: GetLastInputInfo)
    notify(title, body)        org.freedesktop.Notifications (Windows: the tray balloon)
    folder(kind)               the XDG user folders (Windows: SHGetFolderPath)
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from . import bus

_lock_file = None   # kept open for the life of the process: closing it frees the lock


def runtime_dir() -> Path:
    path = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/nova-{os.getuid()}"
    Path(path).mkdir(parents=True, exist_ok=True)
    return Path(path)


def acquire_single_instance(name: str = "nova") -> bool:
    """True if no other Nova holds the lock. The kernel drops it if Nova dies, so a crash
    can never leave a stale lock behind the way a pid file can."""
    global _lock_file
    import fcntl

    handle = open(runtime_dir() / f"{name}.lock", "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    _lock_file = handle
    return True


def _gsetting(schema: str, key: str) -> str:
    try:
        out = subprocess.run(["gsettings", "get", schema, key], capture_output=True, text=True, timeout=3)
        return out.stdout.strip().strip("'")
    except (OSError, subprocess.TimeoutExpired):
        return ""


def prefers_dark() -> bool:
    return _gsetting("org.gnome.desktop.interface", "color-scheme") == "prefer-dark"


def idle_seconds() -> float:
    """Seconds since the last keyboard or mouse input, from the compositor itself."""
    try:
        (ms,) = bus.call("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
                         "org.gnome.Mutter.IdleMonitor", "GetIdletime", timeout_ms=1000)
        return max(0.0, float(ms) / 1000.0)
    except (bus.BusError, ValueError, TypeError):
        return 0.0


def notify(title: str, body: str = "", icon: str = "", timeout_ms: int = 6000) -> bool:
    try:
        bus.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                 "org.freedesktop.Notifications", "Notify", "susssasa{sv}i",
                 ("Nova", 0, icon, title, body, [], {}, timeout_ms))
        return True
    except bus.BusError:
        return False


def folder(kind: str) -> Path:
    """DESKTOP, DOCUMENTS, DOWNLOAD, MUSIC, PICTURES, VIDEOS: where this user keeps them."""
    try:
        out = subprocess.run(["xdg-user-dir", kind.upper()], capture_output=True, text=True, timeout=3)
        path = out.stdout.strip()
        if path and Path(path).is_dir():
            return Path(path)
    except (OSError, subprocess.TimeoutExpired):
        pass
    fallback = {"DESKTOP": "Desktop", "DOCUMENTS": "Documents", "DOWNLOAD": "Downloads", "MUSIC": "Music",
                "PICTURES": "Pictures", "VIDEOS": "Videos"}.get(kind.upper(), kind.title())
    return Path.home() / fallback


def is_gnome() -> bool:
    return "gnome" in (os.environ.get("XDG_CURRENT_DESKTOP", "") + os.environ.get("DESKTOP_SESSION", "")).lower()


def is_wayland() -> bool:
    return os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))
