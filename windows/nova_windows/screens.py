"""Monitors, the window in front, the current selection, the text around it, and a still.

    foreground()      (program, title) of the window in front
    front_app()       the same, for the overlay
    foreground_rects  (window box, its monitor's box) for the window in front
    monitors()        each screen as (left, top, width, height), primary first
    selection()       {"selection", "rects"} or {"focus_rect"}, as screen_context expects
    focused_text()    the text of whatever has focus, or of the document around it
    grab(path, box)   a JPEG of one monitor
    probing()         what a thread must hold while it reads another app (COM)

Windows mixes logical and physical pixels; physical_pixels() makes one thread speak
physical ones, which is what UI Automation and the screen grab use.
"""

from __future__ import annotations

import ctypes
from contextlib import contextmanager
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_UIA_TEXT_PATTERN = 10014
_UIA_VALUE_PATTERN = 10002
_PER_MONITOR_V2 = ctypes.c_void_p(-4)


@lru_cache(maxsize=1)
def _dpi_user32():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    return user32


@contextmanager
def physical_pixels():
    """Measure and place in real pixels on this thread.

    Nova's window process is only system-DPI aware, so a 100% monitor next to the
    200% laptop is reported at twice its size and position ([5760, 0, 3840, 2160]
    for a 1920x1080 at x=2880). The screen grab and UI Automation use real pixels,
    so the grab of that rectangle was pure black."""
    user32 = _dpi_user32()
    old = user32.SetThreadDpiAwarenessContext(_PER_MONITOR_V2)
    try:
        yield
    finally:
        if old:
            user32.SetThreadDpiAwarenessContext(old)


@contextmanager
def probing():
    """UI Automation needs COM started on the thread that uses it."""
    import comtypes

    comtypes.CoInitialize()
    try:
        yield
    finally:
        comtypes.CoUninitialize()


# -- the window in front -------------------------------------------------------------------
def _process_name(pid: int) -> str:
    handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(260)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return buffer.value.rsplit("\\", 1)[-1]
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def foreground() -> tuple[str, str] | None:
    """(process name, window title) for the window in front, or None."""
    hwnd = ctypes.windll.user32.GetForegroundWindow()
    if not hwnd:
        return None
    length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    ctypes.windll.user32.GetWindowTextW(hwnd, buffer, length + 1)
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return _process_name(pid.value), buffer.value


def front_app() -> tuple[str, str] | None:
    return foreground()


def on_focus_change(callback: Callable[[], None]) -> Callable[[], None] | None:
    """None: nothing pushes focus changes here, so the activity collector polls."""
    return None


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def foreground_rects() -> tuple[list[int] | None, list[int] | None]:
    user32 = _dpi_user32()
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None, None
    rect = wintypes.RECT()
    window = None
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        window = [rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top]
    monitor = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    info = _MonitorInfo()
    info.cbSize = ctypes.sizeof(_MonitorInfo)
    screen = None
    if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        r = info.rcMonitor
        screen = [r.left, r.top, r.right - r.left, r.bottom - r.top]
    return window, screen


def monitors() -> list[tuple[int, int, int, int]]:
    """Each screen as (left, top, width, height), primary first where Windows says so.

    Straight from user32 rather than from a library: this is two calls, and the answer
    has to be the real virtual-desktop coordinates gdigrab expects, negative ones and all.
    """
    rects: list[tuple[int, int, int, int]] = []

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
                              ctypes.POINTER(RECT), ctypes.c_double)

    def collect(_handle, _dc, rect, _data):
        box = rect.contents
        rects.append((box.left, box.top, box.right - box.left, box.bottom - box.top))
        return 1

    try:
        ctypes.windll.user32.EnumDisplayMonitors(0, None, proc(collect), 0)
    except (AttributeError, OSError):
        return []
    # The primary screen is the one whose top-left is the origin; put it first.
    rects.sort(key=lambda r: (r[0] != 0 or r[1] != 0, r[0], r[1]))
    return rects


# -- reading it ----------------------------------------------------------------------------
def _rects_from(array: Any) -> list[list[int]]:
    """UIA bounding rectangles come as a flat [left, top, width, height, ...] array."""
    values = list(array or [])
    out = []
    for i in range(0, len(values) - 3, 4):
        left, top, width, height = (int(v) for v in values[i:i + 4])
        if width > 0 and height > 0:
            out.append([left, top, width, height])
    return out[:40]


def selection(limit: int = 4000) -> dict[str, Any] | None:
    """What is selected in the app in front, and where, through UI Automation's TextPattern."""
    import comtypes.client  # noqa: F401  (loads the generated UIA module)
    from pywinauto.uia_defines import IUIA

    uia = IUIA()
    element = uia.iuia.GetFocusedElement()
    if element is None:
        return None
    found: dict[str, Any] = {}
    try:
        box = element.CurrentBoundingRectangle
        found["focus_rect"] = [box.left, box.top, box.right - box.left, box.bottom - box.top]
    except Exception:
        pass
    walker = uia.iuia.ControlViewWalker
    for _ in range(6):  # the focused control, then up to the document that holds it
        if element is None:
            break
        try:
            pattern = element.GetCurrentPattern(_UIA_TEXT_PATTERN)
            if pattern:
                text_pattern = pattern.QueryInterface(uia.UIA_dll.IUIAutomationTextPattern)
                ranges = text_pattern.GetSelection()
                texts, rects = [], []
                for i in range(ranges.Length if ranges else 0):
                    text_range = ranges.GetElement(i)
                    texts.append(text_range.GetText(limit))
                    rects += _rects_from(text_range.GetBoundingRectangles())
                text = "\n".join(t for t in texts if t)
                if text.strip():
                    found.update(selection=text[:limit], rects=rects)
                    return found
        except Exception:
            pass
        try:
            element = walker.GetParentElement(element)
        except Exception:
            break
    return found or None


def focused_text(limit: int) -> str | None:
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


def grab(path: Path, box: list[int], out: dict[str, str]) -> None:
    """A still of one box as JPEG (the overlay draws on it)."""
    try:
        from PIL import ImageGrab

        path.parent.mkdir(parents=True, exist_ok=True)
        left, top, width, height = box
        image = ImageGrab.grab(bbox=(left, top, left + width, top + height), all_screens=True)
        image.convert("RGB").save(path, "JPEG", quality=85)
        out["path"] = str(path)
    except Exception:
        pass
