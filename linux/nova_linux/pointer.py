"""Pointing at things on the real screen: which window is looked at, where its controls are
(AT-SPI), the ring (drawn by Nova's GNOME Shell extension), and pressing. assistant/pointing.py
decides which control the words mean."""

from __future__ import annotations

import os
from typing import Any

from assistant import permissions
from assistant.pointing import RISKY, PressError, Scene, Target
from . import a11y, keys, shell
from .desktop import Window, _press

INTERACTIVE_ROLES = {
    "push button", "toggle button", "button", "menu item", "check menu item", "radio menu item",
    "link", "check box", "radio button", "page tab", "combo box", "list item", "tree item",
    "entry", "text", "password text", "spin button", "slider", "switch", "toggle", "menu",
}


def front_window() -> dict[str, Any] | None:
    """The app the owner is looking at: the focused window, or, when that's Nova itself
    (a typed question), the topmost window that isn't Nova's."""
    me = os.getpid()
    focused = shell.focused()
    if focused and focused.get("pid") != me:
        return focused
    rows = [r for r in shell.windows() if r.get("pid") != me and not r.get("minimized")]
    return rows[-1] if rows else None   # stacking order, bottom to top


def program(window: dict[str, Any]) -> str:
    return a11y.process_name(int(window.get("pid") or 0))


def ring(marks: list[dict[str, Any]], seconds: float) -> bool:
    return shell.point(marks, seconds)


def unring() -> bool:
    return shell.unpoint()


def app_geometry(window: dict[str, Any], frame_window: list[int] | None, frame_screen: list[int] | None,
                 largest: list[int] | None) -> tuple[float, float, float]:
    """(origin x, origin y, scale) that turn an app's window-relative control boxes into
    screen pixels. Measured on GNOME 50, Wayland:

    - GTK 4 / libadwaita apps report every box relative to their own window and nothing on
      screen (SCREEN boxes are all at 0,0): origin = where the shell says the window is.
    - X11 apps under XWayland (Spotify, Electron without Wayland) know where they are:
      the frame's SCREEN box is the client area. Some report their controls in device
      pixels (twice the logical size at 200%), visible as a control box wider than the
      window: the scale brings them back.
    """
    wx, wy = float(window.get("x", 0)), float(window.get("y", 0))
    ww = float(window.get("width", 0) or 0)
    origin_x, origin_y = wx, wy
    if frame_screen and (frame_screen[0] or frame_screen[1]):
        origin_x, origin_y = float(frame_screen[0]), float(frame_screen[1])
    elif frame_window and frame_window[2] and ww and frame_window[2] > ww + 1:
        # A client-side-decorated surface larger than its frame: the shadow is the margin.
        origin_x -= (frame_window[2] - ww) / 2
        origin_y -= (frame_window[2] - ww) / 2
    scale = 1.0
    frame_w = float((frame_window or [0, 0, ww])[2] or ww)
    if largest and frame_w and largest[2] > frame_w * 1.3:
        scale = frame_w / float(largest[2])
    return origin_x, origin_y, scale


def app_scene(window: dict[str, Any], limit: int = 2500) -> Scene:
    if not permissions.allowed("app_control"):
        return Scene(window, why="reading other apps' controls is switched off (nova permissions)")
    Atspi = a11y.atspi()
    if Atspi is None:
        return Scene(window, why="the accessibility service isn't available")
    win = Window(window.get("title", ""), int(window.get("pid") or 0), wm_class=window.get("wm_class", ""),
                 app_id=window.get("app_id", ""), shell_id=window.get("id"))
    frame = win.accessible
    if frame is None:
        return Scene(window, why=f"{window.get('title') or 'that app'} doesn't publish its controls; "
                                 "if it's a Chromium or Electron app, restart it once")

    def box(node: Any, kind: Any) -> list[int] | None:
        with a11y.LOCK:
            try:
                comp = node.get_component_iface()
                if comp is None:
                    return None
                b = comp.get_extents(kind)
                return [b.x, b.y, b.width, b.height] if b.width > 0 and b.height > 0 else None
            except Exception:
                return None

    rows: list[tuple[Any, str, str, list[int]]] = []
    largest: list[int] | None = None
    for node in a11y.walk(frame, limit=limit, showing_only=True):
        role = a11y.role(node)
        if role in ("document web", "document frame", "panel", "filler", "scroll pane") and largest is None:
            largest = box(node, Atspi.CoordType.WINDOW)
        if role not in INTERACTIVE_ROLES:
            continue
        name = a11y.name(node)
        if not name:
            with a11y.LOCK:
                try:
                    name = (node.get_description() or "").strip()
                except Exception:
                    name = ""
        if not name:
            continue
        rect = box(node, Atspi.CoordType.WINDOW)
        if rect:
            rows.append((node, name, role, rect))
    ox, oy, scale = app_geometry(window, box(frame, Atspi.CoordType.WINDOW), box(frame, Atspi.CoordType.SCREEN),
                                 largest)
    right, bottom = window.get("x", 0) + window.get("width", 0), window.get("y", 0) + window.get("height", 0)
    targets = []
    for node, name, role, (x, y, w, h) in rows:
        rect = [round(ox + x * scale), round(oy + y * scale), max(1, round(w * scale)), max(1, round(h * scale))]
        if rect[0] >= right or rect[1] >= bottom or rect[0] + rect[2] <= window.get("x", 0) \
                or rect[1] + rect[3] <= window.get("y", 0):
            continue   # scrolled out of the window
        targets.append(Target(name, role, rect, "app", raw=node, risky=bool(RISKY.search(name))))
    return Scene(window, targets, "app")


def press(target: Target) -> str:
    """The control's own action, else a keyboard user's way."""
    class _Control:
        def __init__(self, raw: Any, name: str) -> None:
            self.raw, self.name = raw, name

    tries = [target, *target.twins]
    for one in tries:
        if _press(_Control(one.raw, one.name)):
            return f"Pressed {target.name}"
    for one in tries:   # a keyboard user's way: focus it, press Enter
        with a11y.LOCK:
            try:
                component = one.raw.get_component_iface()
                if component is not None and component.grab_focus() and shell.keys(keys.tap(keys.NAMED["ENTER"])):
                    return f"Pressed {target.name}"
            except Exception:
                pass
    raise PressError(f"“{target.name}” offers no way to press it")
