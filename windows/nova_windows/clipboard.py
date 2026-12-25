"""The clipboard, through user32."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from functools import lru_cache

CF_UNICODETEXT = 13
# Password managers mark what they copy with these; clipboard history tools honour them, so do we.
MARKS = ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory")


@lru_cache(maxsize=1)
def _api():
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    return user32, kernel32, [user32.RegisterClipboardFormatW(mark) for mark in MARKS]


def sequence() -> int:
    """Changes whenever something is copied."""
    return int(ctypes.windll.user32.GetClipboardSequenceNumber())


def read(limit: int = 4000) -> str | None:
    user32, kernel32, formats = _api()
    if any(user32.IsClipboardFormatAvailable(mark) for mark in formats):
        return None
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    if not user32.OpenClipboard(None):
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            return ctypes.wstring_at(pointer)[:limit]
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


GMEM_MOVEABLE = 0x0002


def write(text: str) -> bool:
    """Put text on the clipboard as CF_UNICODETEXT. Another app can hold the clipboard
    open for a moment (clipboard managers, RDP), so opening is retried briefly."""
    import time

    user32, kernel32, _ = _api()
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    data = ctypes.create_unicode_buffer(text)   # NUL-terminated UTF-16
    size = ctypes.sizeof(data)
    for _ in range(10):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            return False
        ctypes.memmove(pointer, data, size)
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)   # still ours only when the system didn't take it
            return False
        return True
    finally:
        user32.CloseClipboard()
