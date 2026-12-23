"""The clipboard. Wayland only gives it to the focused app, so it comes from Nova's GNOME
Shell extension, which also honours the password-manager marks (x-kde-passwordManagerHint)."""

from __future__ import annotations

from . import shell


def sequence() -> int:
    """Changes whenever something is copied."""
    return shell.clipboard_sequence()


def read(limit: int = 4000) -> str | None:
    text = shell.clipboard("clipboard")
    return text[:limit] if text else None


def write(text: str) -> bool:
    return shell.set_clipboard(text)
