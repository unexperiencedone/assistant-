"""Synchronous D-Bus calls through Gio, which every GNOME install already has.

Not dbus-python and not a new dependency: PyGObject (`gi`) ships with Ubuntu, and Gio's
call_sync needs no main loop for a plain method call, which is all most of Nova asks.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

log = logging.getLogger("nova.linux.bus")

_lock = threading.Lock()
_connections: dict[bool, Any] = {}


class BusError(RuntimeError):
    pass


def available() -> bool:
    try:
        connection()
        return True
    except BusError:
        return False


def connection(system: bool = False):
    """The session (or system) bus, opened once per process."""
    with _lock:
        if system in _connections:
            return _connections[system]
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio

            conn = Gio.bus_get_sync(Gio.BusType.SYSTEM if system else Gio.BusType.SESSION, None)
        except Exception as error:   # no gi, no bus (a bare server, a container)
            raise BusError(f"no D-Bus {'system' if system else 'session'} bus: {error}") from error
        _connections[system] = conn
        return conn


def call(dest: str, path: str, iface: str, method: str, signature: str | None = None,
         args: tuple | None = None, timeout_ms: int = 3000, system: bool = False) -> tuple:
    """Call one method and return its unpacked reply tuple. Raises BusError."""
    try:
        from gi.repository import Gio, GLib

        params = GLib.Variant(f"({signature})", tuple(args or ())) if signature else None
        reply = connection(system).call_sync(dest, path, iface, method, params, None,
                                             Gio.DBusCallFlags.NONE, timeout_ms, None)
    except BusError:
        raise
    except Exception as error:
        raise BusError(f"{dest} {method}: {error}") from error
    return tuple(reply.unpack()) if reply is not None else ()


def get_property(dest: str, path: str, iface: str, name: str, timeout_ms: int = 2000) -> Any:
    (value,) = call(dest, path, "org.freedesktop.DBus.Properties", "Get", "ss", (iface, name), timeout_ms)
    return value


def names() -> list[str]:
    """Every name on the session bus right now."""
    try:
        (found,) = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames")
        return list(found)
    except BusError:
        return []


def has_name(name: str) -> bool:
    try:
        (owned,) = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                        "NameHasOwner", "s", (name,), 1000)
        return bool(owned)
    except BusError:
        return False
