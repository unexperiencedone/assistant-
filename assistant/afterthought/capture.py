"""The probes: what is in front, what was just copied, what text the window shows.

All three are system calls and nothing else (host.screens, host.clipboard): no screenshots,
no keystrokes, no network. Each one fails soft (None), because a probe that throws must
never stop the watcher, and each checks the owner's permission first. The text probe reads
the accessibility tree a screen reader reads and is bounded in time and length, since some
apps answer slowly.
"""

from __future__ import annotations

import threading
from typing import Any

from .. import host, permissions
from ..awareness.collector import foreground, idle_seconds  # noqa: F401  (re-exported)


def clipboard_sequence() -> int:
    return host.clipboard.sequence()


def clipboard_text(limit: int = 4000) -> str | None:
    return host.clipboard.read(limit) if permissions.allowed("clipboard") else None


def window_text(limit: int = 4000, timeout: float = 1.5) -> str | None:
    """Bounded: a hung app costs at most `timeout` seconds, never the watcher."""
    if not permissions.allowed("screen_text"):
        return None
    result: dict[str, Any] = {}

    def probe() -> None:
        try:
            with host.screens.probing():
                result["text"] = host.screens.focused_text(limit)
        except Exception:
            result["text"] = None

    worker = threading.Thread(target=probe, name="afterthought-text", daemon=True)
    worker.start()
    worker.join(timeout)
    text = result.get("text")
    return " ".join(text.split())[:limit] if text else None
