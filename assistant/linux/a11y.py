"""AT-SPI: the accessibility tree a screen reader reads, and Linux's UI Automation.

Every GTK, Qt, Chromium and Electron app publishes its controls here: names, roles,
the text in a field, the actions a button offers. Chromium and Electron only do it once
the desktop says accessibility is on (`toolkit-accessibility`, set by `linux setup`),
and they read that when they start, so an app already open needs a restart once.

libatspi is not thread-safe, and Nova probes from several threads (the activity
collector, AfterThought, an automation, the overlay), so every call into it goes
through LOCK.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Iterator

log = logging.getLogger("nova.linux.a11y")

LOCK = threading.RLock()
_atspi: Any = None


def atspi():
    """The Atspi module, initialised once; None if it isn't installed."""
    global _atspi
    if _atspi is None:
        try:
            import gi

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi

            Atspi.init()
            _atspi = Atspi
        except Exception as error:
            log.debug("no AT-SPI: %s", error)
            _atspi = False
    return _atspi or None


def process_name(pid: int) -> str:
    """What Windows called the exe name: the program's file name, lower case.
    /opt/google/chrome/chrome -> "chrome", /usr/share/code/code -> "code"."""
    if not pid:
        return ""
    try:
        return os.path.basename(os.readlink(f"/proc/{pid}/exe")).lower()
    except OSError:
        pass
    try:
        with open(f"/proc/{pid}/comm", encoding="utf-8") as handle:
            return handle.read().strip().lower()
    except OSError:
        return ""


def applications() -> list[Any]:
    Atspi = atspi()
    if Atspi is None:
        return []
    with LOCK:
        try:
            desktop = Atspi.get_desktop(0)
            return [app for app in (desktop.get_child_at_index(i) for i in range(desktop.get_child_count())) if app]
        except Exception:
            return []


def frames() -> Iterator[tuple[Any, Any]]:
    """(application, top-level window) for every window AT-SPI knows about."""
    for app in applications():
        with LOCK:
            try:
                # libatspi caches an application's windows and only updates the list from
                # events a main loop would deliver; nothing here runs one. An app looked at
                # the moment it started (no window yet) kept "no windows" for good: GNOME
                # Calculator, opened by an automation, "has no accessibility tree"
                # (2026-11-14). An empty list is asked again rather than trusted.
                if app.get_child_count() == 0:
                    app.clear_cache()
                children = [app.get_child_at_index(i) for i in range(min(app.get_child_count(), 40))]
            except Exception:
                continue
        for child in children:
            if child is not None:
                yield app, child


def has_state(accessible: Any, state: str) -> bool:
    Atspi = atspi()
    if Atspi is None or accessible is None:
        return False
    with LOCK:
        try:
            return accessible.get_state_set().contains(getattr(Atspi.StateType, state))
        except Exception:
            return False


def name(accessible: Any) -> str:
    with LOCK:
        try:
            return (accessible.get_name() or "").strip()
        except Exception:
            return ""


def role(accessible: Any) -> str:
    with LOCK:
        try:
            return accessible.get_role_name() or ""
        except Exception:
            return ""


def pid_of(accessible: Any) -> int:
    with LOCK:
        try:
            return int(accessible.get_process_id())
        except Exception:
            return 0


def active_frame() -> tuple[Any, Any] | None:
    """The window that has focus, as AT-SPI sees it. A fallback for the extension:
    it misses apps without an accessibility tree, but needs nothing installed."""
    for app, frame in frames():
        if has_state(frame, "ACTIVE"):
            return app, frame
    return None


def focused_element() -> Any:
    """The focused control inside the active window, or the window itself."""
    found = active_frame()
    if not found:
        return None
    _app, frame = found
    for element in walk(frame, limit=3000):
        if has_state(element, "FOCUSED"):
            return element
    return frame


def walk(root: Any, limit: int = 4000, showing_only: bool = False) -> Iterator[Any]:
    """Every descendant of root, depth first, at most `limit` of them."""
    stack = [root]
    seen = 0
    while stack and seen < limit:
        node = stack.pop()
        seen += 1
        if node is not root:
            yield node
        with LOCK:
            try:
                count = node.get_child_count()
                children = [node.get_child_at_index(i) for i in range(min(count, 500))]
            except Exception:
                continue
        for child in reversed(children):
            if child is None:
                continue
            if showing_only and not has_state(child, "SHOWING"):
                continue
            stack.append(child)


def text_of(accessible: Any, limit: int = 4000) -> str:
    """The text a control holds: its Text interface, then its Value, then nothing."""
    with LOCK:
        try:
            text_iface = accessible.get_text_iface()
            if text_iface is not None:
                count = text_iface.get_character_count()
                text = text_iface.get_text(0, min(count, limit)) if count else ""
                if text and text.strip() and text != "￼" * len(text):
                    return text
        except Exception:
            pass
        try:
            value = accessible.get_value_iface()
            if value is not None:
                return str(value.get_current_value())
        except Exception:
            pass
    return ""


def selection_of(accessible: Any) -> tuple[str, list[list[int]]]:
    """(selected text, its on-screen boxes) from the Text interface, if anything is selected."""
    Atspi = atspi()
    if Atspi is None:
        return "", []
    with LOCK:
        try:
            text_iface = accessible.get_text_iface()
            if text_iface is None or not text_iface.get_n_selections():
                return "", []
            sel = text_iface.get_selection(0)
            text = text_iface.get_text(sel.start_offset, sel.end_offset) or ""
            rects = []
            try:
                box = text_iface.get_range_extents(sel.start_offset, sel.end_offset, Atspi.CoordType.SCREEN)
                if box.width > 0 and box.height > 0:
                    rects.append([box.x, box.y, box.width, box.height])
            except Exception:
                pass
            return text, rects
        except Exception:
            return "", []


def extents(accessible: Any) -> list[int] | None:
    Atspi = atspi()
    if Atspi is None:
        return None
    with LOCK:
        try:
            component = accessible.get_component_iface()
            if component is None:
                return None
            box = component.get_extents(Atspi.CoordType.SCREEN)
            if box.width <= 0 or box.height <= 0:
                return None
            return [box.x, box.y, box.width, box.height]
        except Exception:
            return None
