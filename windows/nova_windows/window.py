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
    return user32


class Shell(AppShell):
    GUI = "edgechromium"
    ICON = "nova.ico"

    def _before_webview(self) -> None:
        if FROZEN:
            from .unblock import unblock_dotnet

            unblock_dotnet(RESOURCE_DIR)   # before pywebview loads .NET

    # -- placing --------------------------------------------------------------------------
    def _move(self, name: str, rect: list[int], focus: bool = False, settle: bool = False) -> None:
        window = self.mini.get(name)
        try:
            window.move(rect[0], rect[1])
            if not settle:
                window.resize(rect[2], rect[3])
        except Exception:
            pass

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
