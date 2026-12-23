"""Where the widgets sit and how big they are, remembered between runs.

Widgets mode (assistant/ui/shell.py) has three small windows: the orb, the task panel it
opens, and the mini monitor. You can drag each one anywhere and resize the panel and the
monitor; this module keeps what you chose in `data/widgets.json` so they come back there,
and works out where a window goes when nothing is remembered yet.

Pure geometry and a JSON file, no GUI, so it is tested on its own. Rects are
[x, y, width, height] in desktop pixels; a screen is (x, y, width, height).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

# Small enough to sit over your work all day; drag a corner to make one bigger.
SIZES = {"orb": (60, 60), "panel": (300, 420), "monitor": (300, 156)}
MINIMUM = {"orb": (60, 60), "panel": (260, 240), "monitor": (240, 48)}
COLLAPSED_HEIGHT = 48    # the monitor folded to its header strip
MARGIN = 16              # from the screen edge
TOP_BAR = 36             # kept clear at the top, where a desktop's bar may be
GAP = 8                  # between the orb and the panel it opens


def clamp(rect: list[int], screen: tuple[int, int, int, int]) -> list[int]:
    """Keep a rect wholly on the screen (a monitor unplugged since, a smaller screen)."""
    sx, sy, sw, sh = screen
    x, y, w, h = rect
    w, h = min(w, sw), min(h, sh - TOP_BAR)
    x = max(sx, min(x, sx + sw - w))
    y = max(sy + TOP_BAR, min(y, sy + sh - h))
    return [int(x), int(y), int(w), int(h)]


def on_screen(rect: list[int], screen: tuple[int, int, int, int]) -> bool:
    """Is at least the middle of it on this screen?"""
    sx, sy, sw, sh = screen
    cx, cy = rect[0] + rect[2] / 2, rect[1] + rect[3] / 2
    return sx <= cx < sx + sw and sy <= cy < sy + sh


def default_rect(name: str, screen: tuple[int, int, int, int]) -> list[int]:
    sx, sy, sw, sh = screen
    w, h = SIZES[name]
    if name == "orb":
        return [sx + sw - w - MARGIN, sy + sh - h - 64, w, h]
    # The monitor: top right, under the top bar, out of the way of most windows' content.
    return [sx + sw - w - MARGIN, sy + TOP_BAR + 12, w, h]


def beside_orb(orb: list[int], size: tuple[int, int], screen: tuple[int, int, int, int]) -> list[int]:
    """The panel pops up from the orb, wherever the orb was dragged: above it if there is
    room, else below it, right edges aligned (left edges when the orb is on the left half)."""
    sx, sy, sw, sh = screen
    ox, oy, ow, oh = orb
    w, h = size
    left_half = ox + ow / 2 < sx + sw / 2
    x = ox if left_half else ox + ow - w
    if oy - GAP - h >= sy + TOP_BAR:
        y = oy - GAP - h
    elif oy + oh + GAP + h <= sy + sh:
        y = oy + oh + GAP
    else:   # neither fits: beside it, as tall as the screen allows
        x = ox + ow + GAP if left_half else ox - GAP - w
        y = oy + oh - h
    return clamp([x, y, w, h], screen)


class Layout:
    """data/widgets.json: {"orb": {"x", "y"}, "panel": {"w", "h"[, "x", "y"]},
    "monitor": {"x", "y", "w", "h", "collapsed", "shown"}}."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.data: dict[str, dict] = {}
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self.data = {k: v for k, v in loaded.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass

    def get(self, name: str) -> dict:
        return dict(self.data.get(name, {}))

    def remember(self, name: str, **fields) -> None:
        with self._lock:
            entry = self.data.setdefault(name, {})
            for key, value in fields.items():
                if value is None:
                    entry.pop(key, None)
                else:
                    entry[key] = value
            self._save()

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
            os.replace(temp, self.path)
        except OSError:
            pass

    # -- what each window should be ---------------------------------------------------------
    def size(self, name: str) -> tuple[int, int]:
        saved = self.get(name)
        w, h = SIZES[name]
        mw, mh = MINIMUM[name]
        if name != "orb":
            w = max(mw, int(saved.get("w", w)))
            h = max(mh, int(saved.get("h", h)))
        return w, h

    def collapsed(self, name: str) -> bool:
        return bool(self.get(name).get("collapsed"))

    def shown(self, name: str, default: bool) -> bool:
        value = self.get(name).get("shown")
        return default if value is None else bool(value)

    def rect(self, name: str, screen: tuple[int, int, int, int], orb: list[int] | None = None) -> list[int]:
        """Where `name` goes now. `orb` is the orb's current rect (the panel follows it)."""
        saved = self.get(name)
        w, h = self.size(name)
        if name == "monitor" and self.collapsed(name):
            h = COLLAPSED_HEIGHT
        if name == "panel" and "x" not in saved:
            return beside_orb(orb or self.rect("orb", screen), (w, h), screen)
        if "x" in saved and "y" in saved:
            rect = [int(saved["x"]), int(saved["y"]), w, h]
            if on_screen(rect, screen):
                return clamp(rect, screen)
        base = default_rect(name, screen)
        return clamp([base[0] + base[2] - w if name != "orb" else base[0], base[1], w, h], screen)

    def moved(self, name: str, rect: list[int]) -> None:
        """A drag or resize settled at `rect`."""
        x, y, w, h = (int(v) for v in rect)
        if name == "orb":
            # The panel follows the orb again once the orb itself has moved.
            self.remember("orb", x=x, y=y)
            if "x" in self.get("panel"):
                self.remember("panel", x=None, y=None)
            return
        fields = {"x": x, "y": y, "w": w}
        if not (name == "monitor" and self.collapsed(name)):
            fields["h"] = h    # folded, the height is the strip's, not the one to come back to
        self.remember(name, **fields)
