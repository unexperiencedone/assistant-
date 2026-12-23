"""Monitors, the window in front's rectangle, the current selection, and a still.

    foreground()      (program, title) of the window in front, Nova's own included
    front_app()       the same, skipping Nova's own windows (the orb)
    focused_text()    the text of whatever has focus, or of the document around it
    probing()         what a thread must hold while it reads another app (nothing here)
    monitors()        each screen as (left, top, width, height), primary first
    foreground_rects  (window box, its monitor's box) for the window in front
    selection()       {"selection", "rects"} or {"focus_rect"}, as screen_context expects
    grab(path, box)   a JPEG of one monitor, through the shell extension

Coordinates are GNOME's logical pixels throughout (a 200% laptop screen of 2880x1800
is 1440x900 here), which is also what the overlay window is placed in, so there is no
DPI juggling to do: the Windows code needed physical_pixels() because Windows mixes both.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

from . import a11y, shell


@contextmanager
def physical_pixels():
    """GNOME speaks logical pixels everywhere: nothing to switch."""
    yield


@contextmanager
def probing():
    """AT-SPI needs nothing per thread; a11y.LOCK guards each call."""
    yield


def foreground() -> tuple[str, str] | None:
    """(program name, window title) for the window in front, or None."""
    front = shell.focused()
    if front:
        process = a11y.process_name(int(front.get("pid") or 0)) or str(front.get("wm_class", "")).lower()
        return process, str(front.get("title", ""))
    found = a11y.active_frame()
    if not found:
        return None
    app, frame = found
    return a11y.process_name(a11y.pid_of(app)) or a11y.name(app).lower(), a11y.name(frame)


def on_focus_change(callback: Callable[[], None]) -> Callable[[], None] | None:
    """Call back the instant focus moves (Nova's shell extension says so). Returns stop(),
    or None without the extension: the activity collector then polls."""
    return shell.subscribe_focus(lambda _window: callback()) if shell.available() else None


def focused_text(limit: int) -> str | None:
    """AT-SPI: the focused control's text, then up to the nearest document around it."""
    element = a11y.focused_element()
    for _ in range(6):
        if element is None:
            return None
        text = a11y.text_of(element, limit)
        if text and len(text.strip()) > 20:
            return text
        with a11y.LOCK:
            try:
                element = element.get_parent()
            except Exception:
                return None
    return None


def monitors() -> list[tuple[int, int, int, int]]:
    rows = shell.monitors()
    if rows:
        rows = sorted(rows, key=lambda m: (not m.get("primary"), m.get("x", 0), m.get("y", 0)))
        return [(int(m["x"]), int(m["y"]), int(m["width"]), int(m["height"])) for m in rows]
    return _gdk_monitors()


def _gdk_monitors() -> list[tuple[int, int, int, int]]:
    """Without the extension: GDK can list the outputs even on Wayland."""
    try:
        import gi

        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk

        display = Gdk.Display.get_default() or Gdk.Display.open(None)
        if display is None:
            return []
        found = []
        for i in range(display.get_n_monitors()):
            monitor = display.get_monitor(i)
            g = monitor.get_geometry()
            found.append((monitor.is_primary(), (g.x, g.y, g.width, g.height)))
        found.sort(key=lambda m: (not m[0], m[1][0], m[1][1]))
        return [box for _primary, box in found]
    except Exception:
        return []


def front_window() -> dict[str, Any] | None:
    """The window the owner is working in: the focused one, unless it is one of Nova's
    own. When a Nova window hides (the panel, the canvas, the overlay after Esc), GNOME
    hands focus to the topmost window left, which is the always-on-top orb, so Ctrl+Alt+H
    over Files read "Nova - orb" (2026-12-05). Then it is the topmost window that is not
    Nova's: the extension lists windows in stacking order, bottom first."""
    own = os.getpid()
    front = shell.focused()
    if front and int(front.get("pid") or 0) != own:
        return front
    for window in reversed(shell.windows()):
        if int(window.get("pid") or 0) != own and not window.get("minimized"):
            return window
    return None


def front_app() -> tuple[str, str] | None:
    """(program name, window title) of front_window()."""
    window = front_window()
    if not window:
        return None
    process = a11y.process_name(int(window.get("pid") or 0)) or str(window.get("wm_class", "")).lower()
    return process, str(window.get("title", ""))


def foreground_rects() -> tuple[list[int] | None, list[int] | None]:
    front = front_window()
    screens = shell.monitors()
    if front:
        window = [int(front.get(k, 0)) for k in ("x", "y", "width", "height")]
        index = int(front.get("monitor", 0))
        screen = next(([int(m[k]) for k in ("x", "y", "width", "height")]
                       for m in screens if int(m.get("index", -1)) == index), None)
        return window, screen
    # No extension: AT-SPI's box for the active window (often unknown on Wayland), and
    # the primary monitor, which is right on a one-screen laptop.
    found = a11y.active_frame()
    window = a11y.extents(found[1]) if found else None
    every = monitors()
    return window, (list(every[0]) if every else None)


PRIMARY_FRESH_MS = 10 * 60 * 1000   # older highlighted text is not "what you're looking at"


def primary_belongs(window: dict[str, Any] | None, origin: dict[str, Any] | None) -> bool:
    """May the PRIMARY selection stand for this window's selection?

    PRIMARY is the last text highlighted anywhere, at any time. It is used only when the
    extension saw it made in this same window (same process) in the last ten minutes. An
    extension too old to say (origin None, until the next login) keeps the old behaviour."""
    if origin is None:
        return True
    if not origin or not window:
        return False
    same = int(origin.get("pid") or 0) == int(window.get("pid") or -1) and int(origin.get("pid") or 0) > 0
    return same and int(origin.get("age_ms") or 0) <= PRIMARY_FRESH_MS


def selection(limit: int = 4000) -> dict[str, Any] | None:
    """What is selected in the app in front: AT-SPI's Text selection first, then the
    PRIMARY selection (what middle-click would paste), which every Linux app maintains,
    but only when it was made in that app (primary_belongs)."""
    found: dict[str, Any] = {}
    element = a11y.focused_element()
    if element is not None:
        box = a11y.extents(element)
        if box:
            found["focus_rect"] = box
        for _ in range(6):
            text, rects = a11y.selection_of(element)
            if text.strip():
                found.update(selection=text[:limit], rects=rects)
                return found
            with a11y.LOCK:
                try:
                    element = element.get_parent()
                except Exception:
                    break
            if element is None:
                break
    if primary_belongs(front_window(), shell.primary_origin()):
        primary = shell.clipboard("primary")
        if primary and primary.strip():
            found["selection"] = primary[:limit]
    return found or None


def grab(path: Path, box: list[int], out: dict[str, str]) -> None:
    """A still of one monitor as JPEG (the overlay draws on it)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        png = path.with_suffix(".png")
        if not shell.screenshot(str(png), box):
            return
        from PIL import Image

        with Image.open(png) as image:
            image.convert("RGB").save(path, "JPEG", quality=85)
        png.unlink(missing_ok=True)
        out["path"] = str(path)
    except Exception:
        pass
