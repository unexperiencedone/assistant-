"""Client for Nova's GNOME Shell extension (linux/gnome-shell/nova-shell@kaiketsu.tech).

The extension runs inside the compositor, so it can answer what Wayland refuses an
ordinary app: the window in front, the clipboard, keystrokes into another app, where a
window goes, a still of a monitor. Every call here returns None/False/[] when the
extension isn't there (not installed, not enabled yet, GNOME not running), and the
caller falls back to AT-SPI or goes without. A missing extension is checked at most
every RETRY seconds, so a probe that runs twice a second doesn't hammer the bus.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

from . import bus

NAME = "org.kaiketsu.NovaShell"
PATH = "/org/kaiketsu/NovaShell"
IFACE = "org.kaiketsu.NovaShell"
UUID = "nova-shell@kaiketsu.tech"
RETRY = 15.0

_state = {"down_until": 0.0}
_lock = threading.Lock()


def _call(method: str, signature: str | None = None, args: tuple | None = None, timeout_ms: int = 2000) -> tuple | None:
    with _lock:
        if time.monotonic() < _state["down_until"]:
            return None
    try:
        return bus.call(NAME, PATH, IFACE, method, signature, args, timeout_ms)
    except bus.BusError:
        with _lock:
            _state["down_until"] = time.monotonic() + RETRY
        return None


def _json(method: str, default: Any, signature: str | None = None, args: tuple | None = None) -> Any:
    reply = _call(method, signature, args)
    if not reply:
        return default
    try:
        return json.loads(reply[0])
    except (ValueError, TypeError):
        return default


def available() -> bool:
    """True if the extension answers. Clears the back-off: an explicit check is fresh."""
    with _lock:
        _state["down_until"] = 0.0
    return _call("Version", timeout_ms=1000) is not None


def version() -> str:
    reply = _call("Version", timeout_ms=1000)
    return str(reply[0]) if reply else ""


# -- windows ------------------------------------------------------------------------------
def windows() -> list[dict[str, Any]]:
    """Every normal window: id, title, wm_class, app_id, pid, x/y/width/height, monitor,
    minimized, focused, above."""
    found = _json("Windows", [])
    return found if isinstance(found, list) else []


def focused() -> dict[str, Any] | None:
    found = _json("Focused", {})
    return found if isinstance(found, dict) and found else None


def monitors() -> list[dict[str, Any]]:
    """index, x, y, width, height (logical pixels), scale, primary."""
    found = _json("Monitors", [])
    return found if isinstance(found, list) else []


def _ok(method: str, signature: str, args: tuple, timeout_ms: int = 2000) -> bool:
    reply = _call(method, signature, args, timeout_ms)
    return bool(reply and reply[0])


def activate(window_id: int) -> bool:
    return _ok("Activate", "t", (int(window_id),))


def minimize(window_id: int) -> bool:
    return _ok("Minimize", "t", (int(window_id),))


def maximize(window_id: int) -> bool:
    return _ok("Maximize", "t", (int(window_id),))


def close(window_id: int) -> bool:
    return _ok("Close", "t", (int(window_id),))


def move_to_monitor(window_id: int, monitor: int) -> bool:
    return _ok("MoveToMonitor", "ti", (int(window_id), int(monitor)))


def place(title: str, rect: list[int] | tuple[int, ...] | None = None, above: bool = False,
          focus: bool = False) -> bool:
    """Move/resize one of Nova's own windows by its exact title, keep it above, focus it.
    A Wayland client cannot position itself; the compositor can."""
    x, y, width, height = (int(v) for v in (rect or (0, 0, 0, 0)))
    return _ok("PlaceByTitle", "siiiibb", (title, x, y, width, height, bool(above), bool(focus)))


# -- clipboard ----------------------------------------------------------------------------
def clipboard_sequence() -> int:
    reply = _call("ClipboardSequence")
    return int(reply[0]) if reply else 0


def primary_origin() -> dict[str, Any] | None:
    """Which window made the current PRIMARY selection: {pid, title, wm_class, age_ms},
    {} when nothing is known yet, None when the extension is older than version 3.

    Asked only of a version 3 extension: an unknown method is a bus error, and a bus
    error backs the whole bridge off (focus, pointing, the clipboard) for RETRY seconds.
    GNOME loads a changed extension only at the next login, so the old one keeps running
    until then."""
    try:
        if int(version() or 0) < 3:
            return None
    except ValueError:
        return None
    found = _json("PrimaryOrigin", None)
    return found if isinstance(found, dict) else None


def clipboard(which: str = "clipboard") -> str | None:
    """The clipboard's text ('primary' for the current selection). None if it was marked
    secret by a password manager, or the extension isn't there."""
    found = _json("GetClipboard", {}, "s", (which,))
    if not isinstance(found, dict) or found.get("secret") or "text" not in found:
        return None
    return str(found["text"])


def set_clipboard(text: str) -> bool:
    return _ok("SetClipboard", "s", (text,))


# -- input and pixels ----------------------------------------------------------------------
def keys(events: list[tuple[int, bool]]) -> bool:
    """Press and release keyvals in order (see keys.py for building them)."""
    if not events:
        return True
    timeout = 2000 + 20 * len(events)
    return _ok("Keys", "a(ub)", ([(int(k), bool(p)) for k, p in events],), timeout)


def screenshot(path: str, rect: list[int] | tuple[int, ...] | None = None) -> bool:
    """A PNG of one rectangle of the desktop (logical pixels), or all of it."""
    x, y, width, height = (int(v) for v in (rect or (0, 0, 0, 0)))
    return _ok("Screenshot", "siiii", (str(path), x, y, width, height), 8000)


# -- recording -----------------------------------------------------------------------------
def screencast_start(template: str, rect: list[int] | tuple[int, ...] | None = None, fps: int = 25,
                     cursor: bool = True) -> tuple[bool, str, str]:
    """Start GNOME's own recorder on one rectangle (or the whole desktop). `template` is
    the path without an extension; GNOME adds .mp4 (or .webm if it has no H.264 encoder).
    Returns (ok, the real path, why not)."""
    x, y, width, height = (int(v) for v in (rect or (0, 0, 0, 0)))
    found = _json("ScreencastStart", {}, "siiiiib", (template, x, y, width, height, int(fps), bool(cursor)))
    if not isinstance(found, dict) or not found:
        return False, "", "the Nova Shell extension isn't enabled (python main.py linux setup)"
    return bool(found.get("ok")), str(found.get("path", "")), str(found.get("error", ""))


def screencast_stop() -> bool:
    reply = _call("ScreencastStop", timeout_ms=15000)
    return bool(reply and reply[0])


# -- pushed events ---------------------------------------------------------------------------
def subscribe_focus(callback) -> callable:
    """Call callback(window dict) every time focus moves or the focused window retitles.
    Runs its own GLib loop on a private context. Returns stop()."""
    import threading as _threading

    state: dict = {}

    def run() -> None:
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib

            context = GLib.MainContext()
            context.push_thread_default()
            conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)

            def on_signal(_conn, _sender, _path, _iface, _name, params):
                try:
                    callback(json.loads(params.unpack()[0]) or {})
                except Exception:
                    pass

            conn.signal_subscribe(None, IFACE, "FocusChanged", PATH, None, Gio.DBusSignalFlags.NONE, on_signal)
            state["loop"] = GLib.MainLoop(context)
        except Exception:
            return
        state["loop"].run()

    _threading.Thread(target=run, name="shell-focus", daemon=True).start()
    return lambda: state.get("loop") and state["loop"].quit()


# -- pointing at things on screen (assistant/pointing.py) -----------------------------------
def point(targets: list[dict[str, Any]], seconds: float = 8) -> bool:
    """Ring each target ({x, y, width, height, label}, logical pixels) on the real screen,
    in the shell's top layer, for `seconds`. Clicks pass through. Replaces any earlier one."""
    spec = {"targets": [{k: (int(t[k]) if k != "label" else str(t.get("label", "")))
                         for k in ("x", "y", "width", "height", "label") if k in t} for t in targets],
            "seconds": float(seconds)}
    return _ok("Point", "s", (json.dumps(spec),))


def unpoint() -> bool:
    reply = _call("Unpoint")
    return bool(reply and reply[0])
