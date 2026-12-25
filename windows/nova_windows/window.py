"""The app window on Windows (pywebview on WebView2), the part ui/shell.py leaves open:
placing through pywebview and user32, the tray through pystray, hotkeys through
RegisterHotKey (session.GlobalHotkey)."""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes

from assistant.paths import FROZEN, RESOURCE_DIR
from assistant.ui.icon import make_image
from assistant.ui.shell import AppShell
from .screens import physical_pixels
from .session import GlobalHotkey

log = logging.getLogger("nova.shell")

_SWP_NOACTIVATE = 0x0010
_HWND_TOPMOST = wintypes.HWND(-1)   # pointer-sized: a plain -1 goes as 32 bits and SetWindowPos refuses it


def _user32():
    """user32 with the signatures declared, on its own handle so other modules' ctypes
    use is untouched."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetDpiForSystem.restype = wintypes.UINT
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    return user32


_VK_LBUTTON = 0x01
_SM_SWAPBUTTON = 23
_SWP_NOZORDER = 0x0004
DRAG_HZ = 120            # how often a drag follows the mouse
MIN_SIZE = (160, 64)     # a widget can't be resized smaller (system pixels)


def _scale(user32) -> float:
    """System pixels per pywebview pixel: the process is system-DPI aware (screens.py)."""
    try:
        return max(1.0, user32.GetDpiForSystem() / 96)
    except (AttributeError, OSError):
        return 1.0


def dragged(start: list[int], dx: int, dy: int, edge: str | None) -> list[int]:
    """Where a window starting at `start` [x, y, w, h] is after the mouse moved (dx, dy):
    moved whole, or resized by one edge or corner, never below MIN_SIZE."""
    x, y, w, h = start
    if edge is None:
        return [x + dx, y + dy, w, h]
    left, top, right, bottom = x, y, x + w, y + h
    if "w" in edge:
        left = min(x + dx, right - MIN_SIZE[0])
    if "e" in edge:
        right = max(x + w + dx, left + MIN_SIZE[0])
    if "n" in edge:
        top = min(y + dy, bottom - MIN_SIZE[1])
    if "s" in edge:
        bottom = max(y + h + dy, top + MIN_SIZE[1])
    return [left, top, right - left, bottom - top]


class Shell(AppShell):
    GUI = "edgechromium"
    ICON = "nova.ico"
    NATIVE_DRAG = True       # Nova follows the mouse itself: pywebview's drag can't resize
    # Off: in the real app (2026-12-25) showing a released canvas left it blank and Nova then
    # exited natively, while the shared WebView2 browser process freed ~1% (1095 -> 1086 MB).
    # _end_web_process stays for the next try; docs/decisions.md says what was seen.
    RELEASES_HIDDEN = False

    def _before_webview(self) -> None:
        if FROZEN:
            from .unblock import unblock_dotnet

            unblock_dotnet(RESOURCE_DIR)   # before pywebview loads .NET

    # -- giving a hidden window's memory back ----------------------------------------------
    # WebView2 windows share one browser process, so nothing is killed. A hidden view is
    # navigated to a blank page (the canvas's own heap goes), told to keep its memory low,
    # and suspended; the next navigation (show() loads the canvas again) wakes it.
    @staticmethod
    def _on_ui(window, fn) -> None:
        """Run fn on the window's own thread, where WebView2 must be touched."""
        from System import Func, Type

        native = getattr(window, "native", None)
        if native is None:
            return
        done = threading.Event()

        def run():
            try:
                fn(native)
            except Exception as exc:
                log.warning("WebView2 call failed: %s", exc)
            finally:
                done.set()
            return None

        if native.InvokeRequired:
            native.BeginInvoke(Func[Type](run))
            done.wait(3)
        else:
            run()

    @staticmethod
    def _core(native):
        browser = getattr(native, "browser", None)
        view = getattr(browser, "webview", None)
        return getattr(view, "CoreWebView2", None) if view is not None else None

    def _end_web_process(self, window) -> None:
        def blank(native) -> None:
            core = self._core(native)
            if core is None:
                return
            from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel

            core.Navigate("about:blank")
            core.MemoryUsageTargetLevel = CoreWebView2MemoryUsageTargetLevel.Low

        def suspend(native) -> None:
            core = self._core(native)
            if core is None or core.IsSuspended:
                return
            # The heap the page left behind goes only at a collection; and WebView2 suspends
            # only a view that is not visible, which a hidden form's control still claims to be.
            core.CallDevToolsProtocolMethodAsync("HeapProfiler.collectGarbage", "{}")
            native.browser.webview.Visible = False
            core.TrySuspendAsync()

        self._on_ui(window, blank)
        time.sleep(1.0)                  # let about:blank finish loading before suspending
        self._on_ui(window, suspend)

    def _wake(self, window) -> None:
        def normal(native) -> None:
            core = self._core(native)
            if core is None:
                return
            from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel

            core.MemoryUsageTargetLevel = CoreWebView2MemoryUsageTargetLevel.Normal
            native.browser.webview.Visible = True
            if core.IsSuspended:
                core.Resume()

        self._on_ui(window, normal)

    def show(self) -> None:
        if self.window is not None and not self._canvas_live:
            self._wake(self.window)      # released while hidden: back to full speed first
        super().show()

    # -- placing --------------------------------------------------------------------------
    def _hwnd(self, name: str):
        title = self.MINI[name][0]
        return _user32().FindWindowW(None, title) or None

    def _system_rect(self, user32, hwnd) -> list[int]:
        box = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(box))
        return [box.left, box.top, box.right - box.left, box.bottom - box.top]

    def _current(self, name: str) -> list[int] | None:
        """Where the widget is now, in the pixels _move takes (pywebview's)."""
        user32 = _user32()
        hwnd = self._hwnd(name)
        if not hwnd or not user32.IsWindowVisible(hwnd):
            return None
        scale = _scale(user32)
        return [round(v / scale) for v in self._system_rect(user32, hwnd)]

    # -- dragging -------------------------------------------------------------------------
    def _grab(self, name: str, edge: str | None) -> bool:
        """The page saw the mouse go down: follow it until the button comes up, then
        remember where the widget landed. Polling the cursor works whichever process holds
        the mouse (WebView2 draws in a process of its own) and needs no window style."""
        user32 = _user32()
        hwnd = self._hwnd(name)
        if not hwnd:
            return False
        busy = getattr(self, "_dragging", set())
        self._dragging = busy
        if name in busy:
            return True
        busy.add(name)
        button = 0x02 if user32.GetSystemMetrics(_SM_SWAPBUTTON) else _VK_LBUTTON
        start = self._system_rect(user32, hwnd)        # where the press was, before anything moves
        origin = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(origin))

        def follow() -> None:
            try:
                last = start
                flags = _SWP_NOACTIVATE | _SWP_NOZORDER
                while user32.GetAsyncKeyState(button) & 0x8000:
                    now = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(now))
                    rect = dragged(start, now.x - origin.x, now.y - origin.y, edge)
                    if rect != last:
                        user32.SetWindowPos(hwnd, None, *rect, flags)
                        last = rect
                    time.sleep(1 / DRAG_HZ)
                if last != start:
                    scale = _scale(user32)
                    self.layout.moved(name, [round(v / scale) for v in last])
                    if name == "orb" and self.mini_shown.get("panel"):
                        self._place("panel")    # the panel follows the orb
            except Exception as exc:
                log.warning("couldn't drag the %s: %s", name, exc)
            finally:
                busy.discard(name)

        threading.Thread(target=follow, name=f"drag-{name}", daemon=True).start()
        return True

    def _move(self, name: str, rect: list[int], focus: bool = False, settle: bool = False) -> None:
        """Size first, then place, every time. pywebview sets a window's size while it
        still has a frame, and Windows widens anything framed to its minimum (the 60 px
        orb came out 148x75 at 125%, partly off the screen); with the frame gone, the size
        sticks."""
        window = self.mini.get(name)
        if window is None:
            return
        try:
            window.resize(rect[2], rect[3])
            window.move(rect[0], rect[1])
        except Exception as exc:
            log.debug("couldn't place the %s: %s", name, exc)

    # -- see-through widgets ------------------------------------------------------------------
    # pywebview's transparent=True makes the WebView2 view clear, but the form behind it keeps
    # WinForms' grey. With that form's background set to a colour key, every pixel the page
    # leaves clear is see-through and passes clicks to whatever is under it. The key sits one
    # step off the canvas's ink (#24382f), so the orb's anti-aliased rim blends into ink, not
    # into a coloured fringe, and no colour the page really draws is ever keyed out.
    KEY = (37, 57, 48)

    def _create_mini(self, name: str, hidden: bool):
        window = super()._create_mini(name, hidden)
        if window is not None:
            window.events.shown += lambda: self._see_through(window)
        return window

    def _see_through(self, window) -> None:
        def clear(native) -> None:
            from System.Drawing import Color

            key = Color.FromArgb(*self.KEY)
            native.BackColor = key
            native.TransparencyKey = key
            view = getattr(getattr(native, "browser", None), "webview", None)
            if view is not None:
                view.DefaultBackgroundColor = Color.Transparent

        threading.Thread(target=self._on_ui, args=(window, clear), daemon=True).start()

    def _to_front(self, window, title: str, above: bool = False) -> None:
        if above:
            return   # made with on_top, which Windows honours
        # Nudge it to the foreground: Windows won't let background apps steal focus otherwise.
        window.on_top = True
        window.on_top = False

    # -- the overlay ----------------------------------------------------------------------
    def _overlay_visible(self) -> bool:
        if self.overlay is None:
            return False
        hwnd = _user32().FindWindowW(None, self._overlay_title)
        return bool(hwnd and ctypes.windll.user32.IsWindowVisible(hwnd))

    def _overlay_ready(self) -> bool:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if _user32().FindWindowW(None, self._overlay_title):
                return True
            time.sleep(0.05)
        return False

    def _cover(self, monitor: list[int]) -> None:
        """Cover exactly that monitor, in physical pixels.

        pywebview's x/y/width/height are logical pixels it multiplies by the display
        scale, so the monitor rectangle (physical, from GetMonitorInfo) came out twice
        the size on a 200% laptop screen: a 5760x3600 WebView. SetWindowPos takes the
        rectangle as it is. It goes twice because crossing to a monitor with another
        DPI makes WinForms rescale the window once it lands there."""
        x, y, width, height = (int(v) for v in monitor)
        user32 = _user32()
        hwnd = user32.FindWindowW(None, self._overlay_title)
        with physical_pixels():   # the rectangle is in real pixels (screen_context.capture)
            for _ in range(2):
                user32.SetWindowPos(hwnd, _HWND_TOPMOST, x, y, width, height, _SWP_NOACTIVATE)
        self.overlay.show()
        with physical_pixels():
            if not user32.SetWindowPos(hwnd, _HWND_TOPMOST, x, y, width, height, 0):
                log.warning("couldn't place the overlay: error %s", ctypes.get_last_error())
        user32.SetForegroundWindow(hwnd)

    # -- tray and hotkeys -------------------------------------------------------------------
    def _start_tray(self) -> None:
        try:
            import pystray
        except (ImportError, ValueError):   # ValueError: pystray found no usable backend
            self.app.bus.log("pystray not installed: no tray icon.", "warn")
            return

        app = self.app
        menu = pystray.Menu(
            pystray.MenuItem("Show canvas", lambda: self.show(), default=True),
            pystray.MenuItem("Mute microphone", lambda: self._toggle_mute(),
                             checked=lambda item: bool(app.mic and app.mic.muted.is_set()),
                             enabled=lambda item: app.mic is not None),
            pystray.MenuItem(lambda item: f"Cancel {len(app.runner.active)} tasks" if len(app.runner.active) > 1
                             else "Cancel task",
                             lambda: app.cancel_task(), enabled=lambda item: app.runner.running),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(f"Quit {self.name}", lambda: app.quit()),
        )
        self.tray = pystray.Icon("nova", make_image("idle"), f"{self.name}: starting", menu)
        self.tray.run_detached()
        for topic in ("status", "agent"):
            app.bus.subscribe(topic, self._on_bus_event)

    def _start_hotkey(self) -> None:
        combo = self.app.settings.ui.hotkey
        if not combo:
            return
        self.hotkey = GlobalHotkey(combo, self.toggle)
        if self.hotkey.start():
            self.app.bus.log(f"Press {combo} to show or hide the canvas.")
        else:
            self.app.bus.log(f"Couldn't register hotkey {combo} (in use or invalid).", "warn")
        summon = getattr(self.app.settings.ui, "overlay_hotkey", "")
        if summon:
            self.overlay_hotkey = GlobalHotkey(summon, lambda: threading.Thread(target=self.summon, daemon=True).start())
            if self.overlay_hotkey.start():
                threading.Thread(target=self._prewarm_overlay, name="overlay-prewarm", daemon=True).start()
                self.app.bus.log(f"Press {summon} to ask Nova about whatever is on your screen.")
            else:
                self.app.bus.log(f"Couldn't register hotkey {summon} (in use or invalid).", "warn")
