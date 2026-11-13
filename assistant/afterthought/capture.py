"""The probes: what is in front, what was just copied, what text the window shows.

All three are system calls and nothing else (Windows here, GNOME/AT-SPI on Linux): no screenshots, no keystrokes, no
network. Each one fails soft (None), because a probe that throws must never stop the
watcher. The text probe uses UI Automation (the same accessibility tree a screen
reader reads) and is bounded in time and length, since some apps answer slowly.
"""

from __future__ import annotations

import sys
import threading
from typing import Any

from ..awareness.collector import foreground, idle_seconds  # noqa: F401  (re-exported)

_UIA_TEXT_PATTERN = 10014
_UIA_VALUE_PATTERN = 10002
_UIA_DOCUMENT = 50030
_UIA_EDIT = 50004

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
    _user32.GetClipboardData.restype = wintypes.HANDLE
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _CF_UNICODETEXT = 13
    # Password managers mark what they copy with these; clipboard history tools honour them, so do we.
    _EXCLUDE = _user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
    _NO_HISTORY = _user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")

    def clipboard_sequence() -> int:
        return int(_user32.GetClipboardSequenceNumber())

    def clipboard_text(limit: int = 4000) -> str | None:
        if _user32.IsClipboardFormatAvailable(_EXCLUDE) or _user32.IsClipboardFormatAvailable(_NO_HISTORY):
            return None
        if not _user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
            return None
        if not _user32.OpenClipboard(None):
            return None
        try:
            handle = _user32.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return None
            pointer = _kernel32.GlobalLock(handle)
            if not pointer:
                return None
            try:
                return ctypes.wstring_at(pointer)[:limit]
            finally:
                _kernel32.GlobalUnlock(handle)
        finally:
            _user32.CloseClipboard()
elif sys.platform.startswith("linux"):
    # Wayland only gives the clipboard to the focused app, so it comes from Nova's GNOME
    # Shell extension, which also honours the password-manager marks (x-kde-passwordManagerHint).
    from ..linux import shell as _shell

    def clipboard_sequence() -> int:
        return _shell.clipboard_sequence()

    def clipboard_text(limit: int = 4000) -> str | None:
        text = _shell.clipboard("clipboard")
        return text[:limit] if text else None
else:  # pragma: no cover
    def clipboard_sequence() -> int:
        return 0

    def clipboard_text(limit: int = 4000) -> str | None:
        return None


def _focused_text_linux(limit: int) -> str | None:
    """AT-SPI: the focused control's text, then up to the nearest document around it."""
    from ..linux import a11y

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


def _focused_text(limit: int) -> str | None:
    """The text of whatever has focus, or of the document around it."""
    import comtypes.client  # noqa: F401  (loads the generated UIA module)
    from pywinauto.uia_defines import IUIA

    uia = IUIA()
    element = uia.iuia.GetFocusedElement()
    walker = uia.iuia.ControlViewWalker
    for _ in range(6):   # the focused control, then up to the nearest document
        if element is None:
            return None
        try:
            pattern = element.GetCurrentPattern(_UIA_TEXT_PATTERN)
            if pattern:
                text_pattern = pattern.QueryInterface(uia.UIA_dll.IUIAutomationTextPattern)
                text = text_pattern.DocumentRange.GetText(limit)
                if text and text.strip():
                    return text
        except Exception:
            pass
        try:
            pattern = element.GetCurrentPattern(_UIA_VALUE_PATTERN)
            if pattern:
                value = pattern.QueryInterface(uia.UIA_dll.IUIAutomationValuePattern).CurrentValue
                if value and len(value.strip()) > 20:
                    return value[:limit]
        except Exception:
            pass
        try:
            element = walker.GetParentElement(element)
        except Exception:
            return None
    return None


def window_text(limit: int = 4000, timeout: float = 1.5) -> str | None:
    """Bounded: a hung app costs at most `timeout` seconds, never the watcher."""
    result: dict[str, Any] = {}

    def probe() -> None:
        if sys.platform.startswith("linux"):
            try:
                result["text"] = _focused_text_linux(limit)
            except Exception:
                result["text"] = None
            return
        try:
            import comtypes

            comtypes.CoInitialize()
            try:
                result["text"] = _focused_text(limit)
            finally:
                comtypes.CoUninitialize()
        except Exception:
            result["text"] = None

    worker = threading.Thread(target=probe, name="afterthought-text", daemon=True)
    worker.start()
    worker.join(timeout)
    text = result.get("text")
    return " ".join(text.split())[:limit] if text else None


# -- the owner's permissions (assistant/permissions.py), checked on every call ------------------
_clipboard_text, _window_text = clipboard_text, window_text


def clipboard_text(limit: int = 4000) -> str | None:  # noqa: F811
    from .. import permissions

    return _clipboard_text(limit) if permissions.allowed("clipboard") else None


def window_text(limit: int = 4000, timeout: float = 1.5) -> str | None:  # noqa: F811
    from .. import permissions

    return _window_text(limit, timeout) if permissions.allowed("screen_text") else None
