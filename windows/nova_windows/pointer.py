"""Pointing at things on the real screen, on Windows: which window is looked at, where its
controls are (UI Automation), the ring (a click-through window of Nova's own), and pressing.
assistant/pointing.py decides which control the words mean.

Everything here is in real screen pixels. UI Automation and the ring's window both speak
them on a per-monitor-aware thread (screens.physical_pixels), and the window box handed to
pointing.py is in the same pixels, so the Chrome extension's page boxes, scaled by that box,
land in them too.

The ring is one layered window over the whole virtual screen: transparent by a colour key,
click-through (WS_EX_TRANSPARENT), topmost and never activated, so a click on the ringed
button goes straight to the app under it.
"""

from __future__ import annotations

import ctypes
import logging
import os
import threading
from ctypes import wintypes
from typing import Any

from assistant import permissions
from assistant.pointing import RISKY, PressError, Scene, Target
from contextlib import contextmanager

from .screens import physical_pixels

log = logging.getLogger("nova.windows.pointer")

# UI Automation control types worth pointing at, by their names (desktop.py's table).
INTERACTIVE = {"Button", "CheckBox", "ComboBox", "Edit", "Hyperlink", "ListItem", "MenuItem", "RadioButton",
               "SplitButton", "TabItem", "TreeItem", "Slider", "Spinner", "DataItem", "Menu"}
_NAME, _TYPE, _BOX, _OFFSCREEN, _HELP = 30005, 30003, 30001, 30022, 30013   # UIA property ids
_DESCENDANTS = 4
_DWMWA_EXTENDED_FRAME_BOUNDS = 9


@contextmanager
def _com():
    """COM on this thread, unless it is on already: pywinauto starts it in its own mode on
    import, and asking for another mode then fails (RPC_E_CHANGED_MODE) though COM works."""
    import comtypes

    try:
        comtypes.CoInitialize()
        started = True
    except OSError:
        started = False
    try:
        yield
    finally:
        if started:
            comtypes.CoUninitialize()


# -- the window looked at ----------------------------------------------------------------------
def _user32():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsIconic.argtypes = [wintypes.HWND]
    return user32


def _bounds(hwnd: int) -> list[int]:
    """The window as drawn, in real pixels: DWM's frame, without the invisible resize border
    GetWindowRect includes (8 px each side on Windows 10 and 11)."""
    box = wintypes.RECT()
    with physical_pixels():
        ok = ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(wintypes.HWND(hwnd), _DWMWA_EXTENDED_FRAME_BOUNDS,
                                                          ctypes.byref(box), ctypes.sizeof(box)) == 0
        if not ok:
            ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(box))
    return [box.left, box.top, box.right - box.left, box.bottom - box.top]


def _row(hwnd: int) -> dict[str, Any]:
    from .desktop import _describe, _user32 as desktop_user32

    row = _describe(desktop_user32(), hwnd)
    x, y, w, h = _bounds(hwnd)
    row.update({"x": x, "y": y, "width": w, "height": h, "wm_class": row.get("app_id", "")})
    return row


def front_window() -> dict[str, Any] | None:
    """The app the owner is looking at: the window in front, or, when that's Nova itself
    (a typed question), the topmost taskbar window that isn't Nova's."""
    from .desktop import _top_windows, _user32 as desktop_user32

    me = os.getpid()
    user32 = _user32()
    front = user32.GetForegroundWindow()
    if front:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(front, ctypes.byref(pid))
        if pid.value != me and not _is_ours(pid.value):
            return _row(int(front))
    for hwnd in _top_windows(desktop_user32()):        # top of the stack first
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value != me and not _is_ours(pid.value) and not user32.IsIconic(hwnd):
            return _row(hwnd)
    return None


def _is_ours(pid: int) -> bool:
    """Nova's WebView2 windows belong to its own child processes."""
    try:
        import psutil

        return any(p.pid == pid for p in psutil.Process(os.getpid()).children(recursive=True))
    except Exception:
        return False


def program(window: dict[str, Any]) -> str:
    return str(window.get("app_id", "")).lower()


# -- its controls --------------------------------------------------------------------------------
def app_scene(window: dict[str, Any], limit: int = 2500) -> Scene:
    if not permissions.allowed("app_control"):
        return Scene(window, why="reading other apps' controls is switched off (nova permissions)")
    try:
        from pywinauto.uia_defines import IUIA
    except ImportError:
        return Scene(window, why="UI Automation isn't available (pywinauto is missing)")
    targets: list[Target] = []
    with _com(), physical_pixels():
        try:
            uia = IUIA()
            types = {v: k for k, v in uia.known_control_types.items()}
            request = uia.iuia.CreateCacheRequest()
            for prop in (_NAME, _TYPE, _BOX, _OFFSCREEN, _HELP):
                request.AddProperty(prop)
            root = uia.iuia.ElementFromHandle(wintypes.HWND(int(window["id"])))
            found = root.FindAllBuildCache(_DESCENDANTS, uia.true_condition, request)
        except Exception as exc:
            return Scene(window, why=f"{window.get('title') or 'that app'} doesn't publish its controls ({exc})")
        left, top = window.get("x", 0), window.get("y", 0)
        right, bottom = left + window.get("width", 0), top + window.get("height", 0)
        for i in range(min(found.Length, limit)):
            try:
                raw = found.GetElement(i)
                role = types.get(raw.CachedControlType, "")
                if role not in INTERACTIVE or raw.CachedIsOffscreen:
                    continue
                name = (raw.CachedName or "").strip() or (raw.CachedHelpText or "").strip()
                box = raw.CachedBoundingRectangle
                rect = [box.left, box.top, box.right - box.left, box.bottom - box.top]
            except Exception:
                continue
            if not name or rect[2] <= 0 or rect[3] <= 0:
                continue
            if rect[0] >= right or rect[1] >= bottom or rect[0] + rect[2] <= left or rect[1] + rect[3] <= top:
                continue   # scrolled out of the window
            targets.append(Target(name, role.lower(), rect, "app", raw=raw, risky=bool(RISKY.search(name))))
    if not targets:
        return Scene(window, why=f"{window.get('title') or 'that app'} shows no named controls")
    return Scene(window, targets, "app")


def press(target: Target) -> str:
    """The control's own action (invoke, toggle, select, expand), never a guessed click."""
    from pywinauto.controls.uiawrapper import UIAWrapper
    from pywinauto.uia_element_info import UIAElementInfo

    with _com():
        for one in (target, *target.twins):
            try:
                control = UIAWrapper(UIAElementInfo(one.raw))
            except Exception:
                continue
            for pattern in ("invoke", "toggle", "select", "expand"):
                method = getattr(control, pattern, None)
                if method is None:
                    continue
                try:
                    method()
                    return f"Pressed {target.name}"
                except Exception:
                    continue
    raise PressError(f"“{target.name}” offers no way to press it")


# -- the ring ------------------------------------------------------------------------------------
_KEY = 0x00010203                 # the colour that is see-through (COLORREF 0x00bbggrr)
_RING = 0x008CABE6                # the spot clay #e6ab8c
_EDGE = 0x002F3824                # deep green ink #24382f, so the ring shows on light and dark
_WM_APP_SHOW, _WM_APP_HIDE, _WM_TIMER, _WM_PAINT, _WM_DESTROY = 0x8001, 0x8002, 0x0113, 0x000F, 0x0002
_HIDE_TIMER = 1


class _PaintStruct(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("fErase", wintypes.BOOL), ("rcPaint", wintypes.RECT),
                ("fRestore", wintypes.BOOL), ("fIncUpdate", wintypes.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


# Only Windows has WINFUNCTYPE; elsewhere the tests still read this file.
_WNDPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WndClass(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", _WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


class _Ring:
    """The window that draws the rings, on a thread of its own with its own message loop."""

    def __init__(self) -> None:
        self.hwnd = 0
        self.origin = (0, 0)
        self.marks: list[dict[str, Any]] = []
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._proc = _WNDPROC(self._wndproc)            # kept alive as long as the window
        threading.Thread(target=self._loop, name="pointer-ring", daemon=True).start()
        self._ready.wait(3)

    def _api(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                           wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, ctypes.c_byte, wintypes.DWORD]
        user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
        user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
        user32.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(_PaintStruct)]
        user32.BeginPaint.restype = wintypes.HDC
        user32.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(_PaintStruct)]
        user32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH]
        user32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT),
                                     wintypes.UINT]
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, wintypes.UINT]
        gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
        gdi32.CreatePen.restype = wintypes.HANDLE
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
        gdi32.SelectObject.restype = wintypes.HANDLE
        gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
        gdi32.GetStockObject.restype = wintypes.HANDLE
        gdi32.Rectangle.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
        gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
        gdi32.CreateFontW.restype = wintypes.HANDLE
        return user32, gdi32

    def _loop(self) -> None:
        with physical_pixels():                          # the window is made, and lives, in real pixels
            user32, gdi32 = self._api()
            self.user32, self.gdi32 = user32, gdi32
            instance = ctypes.windll.kernel32.GetModuleHandleW(None)
            cls = _WndClass(cbSize=ctypes.sizeof(_WndClass), lpfnWndProc=self._proc, hInstance=instance,
                            lpszClassName="NovaPointerRing")
            user32.RegisterClassExW(ctypes.byref(cls))
            x, y = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)         # the virtual screen
            w, h = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
            self.origin = (x, y)
            ex = 0x00080000 | 0x00000020 | 0x00000008 | 0x00000080 | 0x08000000
            # WS_EX_LAYERED | TRANSPARENT | TOPMOST | TOOLWINDOW | NOACTIVATE
            self.hwnd = user32.CreateWindowExW(ex, "NovaPointerRing", "Nova - pointer", 0x80000000,  # WS_POPUP
                                               x, y, w, h, None, None, instance, None)
            if not self.hwnd:
                log.warning("couldn't make the pointer window: error %s", ctypes.get_last_error())
                self._ready.set()
                return
            user32.SetLayeredWindowAttributes(self.hwnd, _KEY, 0, 0x00000001)           # LWA_COLORKEY
            self._ready.set()
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

    def _wndproc(self, hwnd, message, wparam, lparam):
        user32 = self.user32
        try:
            if message == _WM_APP_SHOW:
                x, y = self.user32.GetSystemMetrics(76), self.user32.GetSystemMetrics(77)
                w, h = self.user32.GetSystemMetrics(78), self.user32.GetSystemMetrics(79)
                self.origin = (x, y)                     # a monitor may have been plugged in
                user32.SetWindowPos(hwnd, wintypes.HWND(-1), x, y, w, h, 0x0010 | 0x0040)  # TOPMOST, NOACTIVATE|SHOW
                user32.InvalidateRect(hwnd, None, True)
                user32.KillTimer(hwnd, _HIDE_TIMER)
                if wparam:
                    user32.SetTimer(hwnd, _HIDE_TIMER, int(wparam), None)
                return 0
            if message in (_WM_APP_HIDE, _WM_TIMER):
                user32.KillTimer(hwnd, _HIDE_TIMER)
                user32.ShowWindow(hwnd, 0)
                return 0
            if message == _WM_PAINT:
                self._paint(hwnd)
                return 0
        except Exception as exc:
            log.warning("pointer window: %s", exc)
        return user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def _paint(self, hwnd) -> None:
        user32, gdi32 = self.user32, self.gdi32
        paint = _PaintStruct()
        dc = user32.BeginPaint(hwnd, ctypes.byref(paint))
        try:
            key = gdi32.CreateSolidBrush(_KEY)
            user32.FillRect(dc, ctypes.byref(paint.rcPaint), key)
            gdi32.DeleteObject(key)
            hollow = gdi32.GetStockObject(5)             # NULL_BRUSH: outlines only
            old_brush = gdi32.SelectObject(dc, hollow)
            with self._lock:
                marks = list(self.marks)
            ox, oy = self.origin
            for width, colour, grow in ((8, _EDGE, 1), (4, _RING, 1)):
                pen = gdi32.CreatePen(0, width, colour)
                old = gdi32.SelectObject(dc, pen)
                for m in marks:
                    x, y = int(m["x"]) - ox - grow, int(m["y"]) - oy - grow
                    gdi32.Rectangle(dc, x, y, x + int(m["width"]) + 2 * grow, y + int(m["height"]) + 2 * grow)
                gdi32.SelectObject(dc, old)
                gdi32.DeleteObject(pen)
            gdi32.SelectObject(dc, old_brush)
            label = next((m.get("label") for m in marks if m.get("label")), "")
            if label and marks:
                self._label(dc, marks[0], label)
        finally:
            user32.EndPaint(hwnd, ctypes.byref(paint))

    def _label(self, dc, mark: dict[str, Any], text: str) -> None:
        user32, gdi32 = self.user32, self.gdi32
        ox, oy = self.origin
        font = gdi32.CreateFontW(-22, 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        old = gdi32.SelectObject(dc, font)
        x, y = int(mark["x"]) - ox, int(mark["y"]) - oy + int(mark["height"]) + 10
        box = wintypes.RECT(x, y, x + 12 * len(text) + 28, y + 36)
        back = gdi32.CreateSolidBrush(_EDGE)
        user32.FillRect(dc, ctypes.byref(box), back)
        gdi32.DeleteObject(back)
        gdi32.SetBkMode(dc, 1)                           # TRANSPARENT
        gdi32.SetTextColor(dc, 0x00EEF5F2)               # sage paper #f2f5ee
        inner = wintypes.RECT(box.left + 12, box.top + 5, box.right - 8, box.bottom)
        user32.DrawTextW(dc, text, -1, ctypes.byref(inner), 0x0020 | 0x0100)   # SINGLELINE | NOCLIP
        gdi32.SelectObject(dc, old)
        gdi32.DeleteObject(font)

    def show(self, marks: list[dict[str, Any]], seconds: float) -> bool:
        if not self.hwnd:
            return False
        with self._lock:
            self.marks = list(marks)
        return bool(self.user32.PostMessageW(self.hwnd, _WM_APP_SHOW, max(0, int(seconds * 1000)), 0))

    def hide(self) -> bool:
        return bool(self.hwnd and self.user32.PostMessageW(self.hwnd, _WM_APP_HIDE, 0, 0))


_RINGS: list[_Ring] = []
_START = threading.Lock()


def _ring() -> _Ring:
    with _START:
        if not _RINGS:
            _RINGS.append(_Ring())
        return _RINGS[0]


def ring(marks: list[dict[str, Any]], seconds: float) -> bool:
    return bool(marks) and _ring().show(marks, seconds)


def unring() -> bool:
    return bool(_RINGS) and _RINGS[0].hide()
