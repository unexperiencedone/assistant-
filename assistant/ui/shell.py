"""Native app shell: the canvas in a native window (WebView2 on Windows, WebKitGTK on
Linux) plus a tray icon.

- Closing the window hides it; Nova keeps running in the tray.
- Tray menu: Show canvas, Mute microphone, Cancel task, Quit.
- Global hotkey (default Ctrl+Alt+N) shows or hides the window.
- The tray icon's ring color follows Nova's status (listening, thinking, working...).

pywebview must own the main thread on Windows, so `run()` blocks there; the
tray icon and hotkey run on their own threads.

Linux (GNOME, Wayland) differs in three places, each for the same reason: a Wayland app
may not place, raise or keep its own window on top, nor grab a key system-wide.
- The tray is assistant/linux/tray.py (StatusNotifierItem), not pystray.
- The hotkeys are GNOME custom shortcuts that POST to /api/toggle and /api/summon.
- Nova's GNOME Shell extension places the overlay over a monitor and raises windows.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from ctypes import wintypes
from typing import TYPE_CHECKING

from ..events import Event
from ..paths import resource_path
from .icon import make_image
from .win32 import GlobalHotkey, system_prefers_dark

log = logging.getLogger("nova.shell")
IS_LINUX = sys.platform.startswith("linux")

PREWARM_SECONDS = 8.0   # after startup, build the overlay hidden so the hotkey only shows it
RELEASE_CHECK_SECONDS = 30.0
BLANK = "<!doctype html><html><body style='background:#f5f5f2'></body></html>"   # the canvas, unloaded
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

if TYPE_CHECKING:
    from ..app import VoiceAssistant


def _reveal(window) -> None:
    """window.show() that works for a window created hidden.

    pywebview's GTK backend shows the window and then hides it again while the window's
    `hidden` flag is still set (it checks gtk.main_level(), which is 0 under pywebview's own
    loop), so the task panel, the overlay and a canvas started in the tray never appeared.
    Clearing the flag first makes show() mean show."""
    try:
        window.hidden = False
    except Exception:
        pass
    window.show()


def _end_web_process(window) -> None:
    """End the WebKit process behind a window: the ~200 MB it holds.

    pywebview's destroy() closes the GTK window but leaves its WebKitWebProcess running
    (measured: still there after destroy), so closing alone frees nothing. A view whose
    process was ended starts a fresh one on its next load_url / load_html."""
    if not IS_LINUX:
        return
    from gi.repository import GLib, Gtk

    done = threading.Event()

    def run() -> bool:
        try:
            todo = [window.native]
            while todo:
                widget = todo.pop()
                if type(widget).__name__ == "WebView":
                    widget.terminate_web_process()
                elif isinstance(widget, Gtk.Container):
                    todo.extend(widget.get_children())
        except Exception as exc:
            log.warning("couldn't end a window's web process: %s", exc)
        finally:
            done.set()
        return False

    GLib.idle_add(run)
    done.wait(3)


def _close(window) -> None:
    _end_web_process(window)
    try:
        window.destroy()
    except Exception as exc:
        log.warning("couldn't close a hidden window: %s", exc)


def _release_into_page(native, stamp: int) -> None:
    """GNOME keeps the mouse button's release while it moves or resizes the window, so
    WebKit still thinks the button is down afterwards and swallows the next press (the
    corner grip ignored the first try after every drag). Tell it the button went up."""
    from gi.repository import Gdk, Gtk

    view, todo = None, [native]
    while todo and view is None:
        widget = todo.pop()
        if type(widget).__name__ == "WebView":
            view = widget
        elif isinstance(widget, Gtk.Container):
            todo.extend(widget.get_children())
    if view is None or view.get_window() is None:
        return
    event = Gdk.Event.new(Gdk.EventType.BUTTON_RELEASE)
    event.button.button = 1
    event.button.window = view.get_window()
    event.button.send_event = 1
    event.button.time = stamp
    event.set_device(Gdk.Display.get_default().get_default_seat().get_pointer())
    view.event(event)


class AppShell:
    def __init__(self, app: "VoiceAssistant", url: str, start_hidden: bool, widgets: bool = False) -> None:
        self.app = app
        # Widgets mode: no dashboard at start. A floating orb, the small panel it opens,
        # and a mini monitor of what Nova is doing (see _start_widgets).
        self.widgets = widgets
        self.mini: dict[str, object] = {}        # name -> pywebview window
        self.mini_shown: dict[str, bool] = {}
        self.layout = None                      # widget_layout.Layout, in widgets mode
        self.url = url
        self.start_hidden = start_hidden
        self.name = app.settings.assistant.name
        self.window = None
        self.reader = None   # the always-on-top reader, created on demand
        self.overlay = None  # Nova over another app, created on first summon
        self.overlay_hotkey: GlobalHotkey | None = None
        self.tray = None
        self.hotkey: GlobalHotkey | None = None
        self.visible = not start_hidden
        self._quitting = False
        self._icon_state = ""
        self._lock = threading.Lock()
        self._summoning = threading.Lock()   # one summon at a time: a held key repeats
        self._overlay_shown = False          # Linux: no window handle to ask, so remember
        self._overlay_full = False
        # Hidden windows give their memory back after a while (release_hidden below).
        minutes = float(getattr(app.settings.ui, "release_hidden_minutes", 0) or 0)
        self.release_seconds = minutes * 60 if IS_LINUX else 0.0
        self._hidden_since: dict[str, float] = {}   # window name -> when it was hidden
        self._canvas_loaded = True   # the canvas page is in the main window
        self._canvas_live = True     # the main window has a web process at all
        self._windows = threading.RLock()            # creating, showing and releasing

    # -- lifecycle ------------------------------------------------------------------
    def run(self) -> None:
        import webview

        # Started hidden (tray, widgets): an empty page until it is first shown, instead of
        # a whole copy of the canvas that may never be looked at; even that page's process
        # (~160 MB) is ended at the first release check.
        self._canvas_loaded = not (self.start_hidden and self.release_seconds)
        if not self._canvas_loaded:
            self._hidden_since["canvas"] = time.monotonic() - self.release_seconds
        self.window = webview.create_window(
            self.name,
            self.url if self._canvas_loaded else None,
            html=None if self._canvas_loaded else BLANK,
            width=1400,
            height=880,
            min_size=(760, 520),
            hidden=self.start_hidden,
            background_color="#131312" if system_prefers_dark() else "#f5f4f0",
        )
        self.window.events.closing += self._on_closing
        if self.widgets:
            self._start_widgets()
        self._start_tray()
        self._watch_documents()
        self._start_hotkey()
        if self.release_seconds:
            threading.Thread(target=self._release_loop, name="windows-release", daemon=True).start()
        if IS_LINUX:
            icon = resource_path("assistant", "ui", "nova-app.png")
            webview.start(gui="gtk", icon=str(icon) if icon.exists() else None)
        else:
            icon = resource_path("assistant", "ui", "nova.ico")
            webview.start(gui="edgechromium", icon=str(icon) if icon.exists() else None)
        # webview.start returns once the window is destroyed.
        if self.tray:
            self.tray.stop()
        if self.hotkey:
            self.hotkey.stop()
        if self.overlay_hotkey:
            self.overlay_hotkey.stop()

    # -- widgets: the orb, the panel it opens, the mini monitor ---------------------------
    # (title, view). Sizes and places come from widget_layout: small by default, and
    # wherever you last dragged them.
    MINI = {
        "orb": ("Nova - orb", "orb"),
        "panel": ("Nova - panel", "panel"),
        "monitor": ("Nova - monitor", "monitor"),
    }
    # Gdk.WindowEdge, by the names the page uses for its resize handles.
    EDGES = {"nw": 0, "n": 1, "ne": 2, "w": 3, "e": 4, "sw": 5, "s": 6, "se": 7}

    def _start_widgets(self) -> None:
        """Create the three small windows. All frameless, transparent and above other
        windows; only the orb and (unless you hid it) the monitor are shown at start.

        Moving them: a Wayland window may not move itself, and pywebview's own drag
        (window.move() on every mouse move) silently does nothing there. The page instead
        asks for GTK's begin_move_drag / begin_resize_drag on mouse-down (widget_drag,
        widget_resize below), which hands the drag to GNOME like a title bar does. Where
        each one settles is remembered in data/widgets.json."""
        from .widget_layout import Layout

        ui = self.app.settings.ui
        self.layout = Layout(self.app.settings.base_dir / "data" / "widgets.json")
        start = {"orb": bool(getattr(ui, "orb", True)), "panel": False,
                 "monitor": self.layout.shown("monitor", bool(getattr(ui, "monitor", True)))}
        for name in self.MINI:
            self.mini_shown[name] = start[name]
            # A hidden one is built the first time it is shown (window_action), unless
            # releasing is off: then all three are built now, as before.
            if start[name] or not self.release_seconds:
                self._create_mini(name, hidden=not start[name])
        server = getattr(self.app, "server", None)
        if server is not None:
            server.windows = self.window_action
        self.app.controller.windows = self.window_action   # "hide the monitor", by voice
        threading.Thread(target=self._place_widgets, name="widgets-place", daemon=True).start()

    def _create_mini(self, name: str, hidden: bool):
        import webview

        from .widget_layout import COLLAPSED_HEIGHT, MINIMUM

        title, view = self.MINI[name]
        width, height = self.layout.size(name)
        if name == "monitor" and self.layout.collapsed(name):
            height = COLLAPSED_HEIGHT
        try:
            window = webview.create_window(
                title, self._page(view), width=width, height=height, frameless=True, transparent=True,
                on_top=True, resizable=name != "orb", min_size=MINIMUM[name], hidden=hidden,
                focus=name == "panel", easy_drag=False, background_color="#000000")
            window.expose(self.widget_drag, self.widget_resize, self.widget_nudge, self.widget_fold,
                          self.widget_state)
            self.mini[name] = window
            return window
        except Exception as exc:
            log.warning("couldn't create the %s window: %s", name, exc)
            return None

    # -- giving hidden windows' memory back ----------------------------------------------
    def _hidden_too_long(self, name: str, now: float) -> bool:
        since = self._hidden_since.get(name)
        return since is not None and now - since >= self.release_seconds

    def release_hidden(self, now: float | None = None) -> list[str]:
        """Close what has been hidden for release_hidden_minutes; each WebKit window holds
        a whole copy of the canvas (~200 MB) whether or not anyone can see it. The orb is
        always on screen and stays. Returns the names released."""
        now = time.monotonic() if now is None else now
        released = []
        with self._windows:
            for name in ("panel", "monitor"):
                window = self.mini.get(name)
                if window is not None and not self.mini_shown.get(name) and self._hidden_too_long(name, now):
                    self.mini.pop(name, None)
                    self._hidden_since.pop(name, None)
                    _close(window)
                    released.append(name)
            overlay = self.overlay
            if overlay is not None and not self._overlay_shown and self._hidden_too_long("overlay", now):
                self.overlay, self._overlay_full = None, False
                self._hidden_since.pop("overlay", None)
                _close(overlay)
                released.append("overlay")
            # The canvas window is what keeps webview.start running: its web process is
            # ended, the window stays. show() loads the canvas into it again.
            if (self.window is not None and not self.visible and self._canvas_live
                    and self._hidden_too_long("canvas", now)):
                _end_web_process(self.window)
                self._canvas_loaded = self._canvas_live = False
                self._hidden_since.pop("canvas", None)
                released.append("canvas")
        if released:
            log.info("released hidden windows: %s", ", ".join(released))
        return released

    def _release_loop(self) -> None:
        while not self._quitting:
            time.sleep(RELEASE_CHECK_SECONDS)
            try:
                self.release_hidden()
            except Exception as exc:
                log.warning("couldn't release hidden windows: %s", exc)

    def _screen(self) -> tuple[int, int, int, int]:
        if IS_LINUX:
            from ..linux.screens import monitors

            found = monitors()
            if found:
                return found[0]
        try:
            import webview

            screen = webview.screens[0]
            return int(screen.x), int(screen.y), int(screen.width), int(screen.height)
        except Exception:
            return 0, 0, 1440, 900

    def _current(self, name: str) -> list[int] | None:
        """Where GNOME has the window right now (only the compositor knows, on Wayland)."""
        if not IS_LINUX:
            return None
        from ..linux import shell as gnome

        title = self.MINI[name][0]
        for win in gnome.windows():
            if win.get("title") == title:
                return [int(win["x"]), int(win["y"]), int(win["width"]), int(win["height"])]
        return None

    def _rect(self, name: str) -> list[int]:
        orb = self._current("orb") if name == "panel" and self.mini_shown.get("orb") else None
        return self.layout.rect(name, self._screen(), orb=orb)

    def _place(self, name: str, focus: bool = False, rect: list[int] | None = None) -> None:
        """Where it belongs, above everything. Wayland: only the compositor may do this, so
        the shell extension does; elsewhere pywebview moves it."""
        title = self.MINI[name][0]
        rect = rect or self._rect(name)
        if IS_LINUX:
            from ..linux import shell as gnome

            for _ in range(20):   # a window maps a moment after show()
                if gnome.place(title, rect, above=True, focus=focus):
                    # GTK finishes mapping it a moment later and may re-centre it then
                    # (the panel opened in the middle of the screen): place it once more.
                    time.sleep(0.35)
                    gnome.place(title, rect, above=True, focus=focus)
                    return
                time.sleep(0.1)
            return
        window = self.mini.get(name)
        try:
            window.move(rect[0], rect[1])
        except Exception:
            pass

    def _place_widgets(self) -> None:
        time.sleep(1.5)
        for name, shown in self.mini_shown.items():
            if shown:
                self._place(name)

    def window_action(self, name: str, action: str = "toggle") -> bool:
        """Show, hide or toggle one of the small windows ("canvas" is the full one)."""
        if name == "canvas":
            {"show": self.show, "hide": self.hide}.get(action, self.toggle)()
            return True
        if name not in self.MINI:
            return False
        show = not self.mini_shown.get(name, False) if action == "toggle" else action == "show"
        with self._windows:
            window = self.mini.get(name)
            if window is None:
                if not show:
                    self.mini_shown[name] = False   # not built, so already hidden
                    if name == "monitor":
                        self.layout.remember("monitor", shown=False)
                    return True
                window = self._create_mini(name, hidden=True)   # first show, or released
                if window is None:
                    return False
            try:
                if show:
                    _reveal(window)
                    self.mini_shown[name] = True
                    self._hidden_since.pop(name, None)
                    threading.Thread(target=self._place, args=(name, name == "panel"), daemon=True).start()
                else:
                    window.hide()
                    self.mini_shown[name] = False
                    self._hidden_since[name] = time.monotonic()
            except Exception as exc:
                log.warning("couldn't %s the %s window: %s", "show" if show else "hide", name, exc)
                return False
        if name == "monitor":
            self.layout.remember("monitor", shown=show)   # hidden stays hidden after a restart
        return True

    # -- called from the widget pages (window.pywebview.api.*) ---------------------------
    def widget_drag(self, name: str) -> bool:
        """Mouse-down on a widget's handle: GNOME moves the window from here."""
        return self._grab(name, None)

    def widget_resize(self, name: str, edge: str) -> bool:
        """Mouse-down on a resize edge or the corner grip."""
        return self._grab(name, edge) if edge in self.EDGES and name != "orb" else False

    def _grab(self, name: str, edge: str | None) -> bool:
        window = self.mini.get(name)
        if window is None or not IS_LINUX:
            return False
        from gi.repository import Gdk, GLib, Gtk

        def begin() -> bool:
            native = window.native
            stamp = Gtk.get_current_event_time()
            try:
                if edge is None:
                    native.begin_move_drag(1, 0, 0, stamp)
                else:
                    native.begin_resize_drag(Gdk.WindowEdge(self.EDGES[edge]), 1, 0, 0, stamp)
                _release_into_page(native, stamp)
            except Exception as exc:
                log.warning("couldn't start dragging the %s: %s", name, exc)
            return False

        GLib.idle_add(begin)
        self._settle(name)
        return True

    def _settle(self, name: str) -> None:
        """Remember where a drag or resize ends. GNOME holds the mouse during it (the page
        never sees the button go up), so watch the window until it stops changing."""
        busy = getattr(self, "_settling", set())
        self._settling = busy
        if name in busy:
            return
        busy.add(name)

        def watch() -> None:
            try:
                time.sleep(0.4)
                last, still, deadline = None, 0, time.time() + 60
                while time.time() < deadline:
                    rect = self._current(name)
                    if rect is None:
                        return
                    still = still + 1 if rect == last else 0
                    last = rect
                    if still >= 3:
                        break
                    time.sleep(0.25)
                if last is not None:
                    self.layout.moved(name, last)
                    if name == "orb" and self.mini_shown.get("panel"):
                        self._place("panel")    # the panel follows the orb
            finally:
                busy.discard(name)

        threading.Thread(target=watch, name=f"settle-{name}", daemon=True).start()

    def widget_nudge(self, name: str, dx: int, dy: int) -> bool:
        """Arrow keys on a widget's handle: move it without the mouse."""
        from .widget_layout import clamp

        rect = self._current(name) or self._rect(name)
        moved = clamp([rect[0] + int(dx), rect[1] + int(dy), rect[2], rect[3]], self._screen())
        if IS_LINUX:
            from ..linux import shell as gnome

            gnome.place(self.MINI[name][0], moved, above=True, focus=False)
        self.layout.moved(name, moved)
        if name == "orb" and self.mini_shown.get("panel"):
            threading.Thread(target=self._place, args=("panel",), daemon=True).start()
        return True

    def widget_fold(self, name: str, folded: bool) -> bool:
        """Fold the monitor to its header strip (or open it again), in place."""
        from .widget_layout import COLLAPSED_HEIGHT

        if name != "monitor":
            return False
        rect = self._current(name)
        if rect is not None and not self.layout.collapsed(name):
            self.layout.moved(name, rect)     # keep the open size to come back to
        self.layout.remember(name, collapsed=bool(folded))
        width, height = self.layout.size(name)
        height = COLLAPSED_HEIGHT if folded else height
        rect = rect or self._rect(name)
        target = [rect[0], rect[1], width, height]
        if IS_LINUX:
            from ..linux import shell as gnome

            gnome.place(self.MINI[name][0], target, above=True, focus=False)
        else:
            try:
                self.mini[name].resize(width, height)
            except Exception:
                pass
        return bool(folded)

    def widget_state(self) -> dict:
        return {"monitor": bool(self.mini_shown.get("monitor")), "panel": bool(self.mini_shown.get("panel")),
                "folded": self.layout.collapsed("monitor"), "native_drag": IS_LINUX}

    # -- Nova over another app ------------------------------------------------------------
    def summon(self) -> None:
        """Read the screen first (the app in front is still the owner's), then show Nova
        over it: a still of that monitor with the selection locked, and a question box."""
        if not self._summoning.acquire(blocking=False):
            return
        try:
            if self._overlay_visible():   # the same keys again put it away
                self.app.close_overlay()
                return
            from ..paths import APP_DIR
            from ..screen_context import capture

            settings = self.app.settings.afterthought
            context = capture(APP_DIR / "data" / "overlay" / "frame.jpg",
                              set(getattr(settings, "deny_apps", []) or []), list(getattr(settings, "deny_titles", []) or []))
            self.app.open_overlay(context)
            self._show_overlay(context.get("monitor") or [0, 0, 1440, 900])
        except Exception as exc:
            log.warning("couldn't show the overlay: %s", exc)
        finally:
            self._summoning.release()

    def _page(self, view: str) -> str:
        """The canvas URL for one view. The hash goes after the query: "/#view" appended
        to "...?token=abc" made the token "abc/", refused unless the main window had
        already left its cookie."""
        return f"{self.url.split('#')[0]}#{view}"

    def _overlay_visible(self) -> bool:
        if self.overlay is None:
            return False
        if IS_LINUX:
            return self._overlay_shown
        hwnd = _user32().FindWindowW(None, self._overlay_title)
        return bool(hwnd and ctypes.windll.user32.IsWindowVisible(hwnd))

    @property
    def _overlay_title(self) -> str:
        return f"{self.name} - here"

    def _ensure_overlay(self) -> int:
        """The overlay's window handle, building the window hidden if it isn't there.

        Built once and then only shown and hidden: a WebView2 window plus the canvas
        take a few seconds to start, which is the hang the hotkey used to cause."""
        import webview

        with self._windows:   # a summon and a release must not cross
            self._hidden_since.pop("overlay", None)
            if self.overlay is None:
                self.overlay = webview.create_window(
                    self._overlay_title, self._page("overlay"), width=640, height=400,
                    frameless=True, easy_drag=False, on_top=True, hidden=True, background_color="#0d0d0d")
                self.overlay.events.closed += self._on_overlay_closed
        if IS_LINUX:
            return 1   # no handle on Wayland: the shell extension finds it by title
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            hwnd = _user32().FindWindowW(None, self._overlay_title)
            if hwnd:
                return hwnd
            time.sleep(0.05)
        return 0

    def _prewarm_overlay(self) -> None:
        time.sleep(PREWARM_SECONDS)
        if self._quitting:
            return   # a window built after stop() would keep the process alive
        if self.release_seconds:
            return   # built on the first summon instead: a hidden overlay holds ~200 MB all day
        try:
            self._ensure_overlay()
        except Exception as exc:
            log.warning("couldn't prepare the overlay: %s", exc)

    def _show_overlay(self, monitor: list[int]) -> None:
        """Cover exactly that monitor, in physical pixels.

        pywebview's x/y/width/height are logical pixels it multiplies by the display
        scale, so the monitor rectangle (physical, from GetMonitorInfo) came out twice
        the size on a 200% laptop screen: a 5760x3600 WebView. SetWindowPos takes the
        rectangle as it is. It goes twice because crossing to a monitor with another
        DPI makes WinForms rescale the window once it lands there."""
        hwnd = self._ensure_overlay()
        if not hwnd:
            raise RuntimeError("the overlay window didn't come up")
        if IS_LINUX:
            self._show_overlay_linux(monitor)
            return
        from ..screen_context import physical_pixels

        x, y, width, height = (int(v) for v in monitor)
        user32 = _user32()
        with physical_pixels():   # the rectangle is in real pixels (screen_context.capture)
            for _ in range(2):
                user32.SetWindowPos(hwnd, _HWND_TOPMOST, x, y, width, height, _SWP_NOACTIVATE)
        self.overlay.show()
        with physical_pixels():
            if not user32.SetWindowPos(hwnd, _HWND_TOPMOST, x, y, width, height, 0):
                log.warning("couldn't place the overlay: error %s", ctypes.get_last_error())
        user32.SetForegroundWindow(hwnd)

    def _show_overlay_linux(self, monitor: list[int]) -> None:
        """Cover that monitor and stay above everything. A Wayland window cannot place
        itself, so the shell extension does it, once the window is mapped. Without the
        extension it goes fullscreen, which GNOME puts on the monitor it opened on."""
        from ..linux import shell as gnome

        _reveal(self.overlay)
        self._overlay_shown = True
        # Onto the right monitor first, then fullscreen there: a normal window is kept below
        # GNOME's top bar, which shifted the still it draws by the bar's height.
        for _ in range(20):   # the window maps a moment after show()
            if gnome.place(self._overlay_title, monitor, above=True, focus=True):
                break
            time.sleep(0.05)
        try:
            if not self._overlay_full:
                self.overlay.toggle_fullscreen()
                self._overlay_full = True
        except Exception as exc:
            log.warning("couldn't make the overlay fullscreen: %s", exc)
        # GTK's own raise is refused on Wayland (GNOME then shows "Nova - here is ready");
        # activating it once more after it settles takes focus, which also withdraws that notice.
        time.sleep(0.4)
        gnome.place(self._overlay_title, None, above=True, focus=True)

    def hide_overlay(self) -> None:
        if self.overlay is not None:
            try:
                if IS_LINUX and self._overlay_full:
                    self.overlay.toggle_fullscreen()
                    self._overlay_full = False
                self.overlay.hide()
                self._hidden_since["overlay"] = time.monotonic()
            except Exception:
                self.overlay = None
        self._overlay_shown = False

    def _on_overlay_closed(self) -> None:
        self.overlay = None
        self._overlay_shown = False

    # -- the reader ---------------------------------------------------------------------
    def _watch_documents(self) -> None:
        """Open the always-on-top reader when a long answer arrives.

        The window is deliberately a *second* window rather than a view inside the main
        one. The canvas is a live activity graph, which is the right thing while work
        happens and the wrong thing to read a report in; and a reader has to sit over
        whatever you were working in, which a maximised canvas cannot do.

        Resizable with no remembered size, on purpose: how much of the screen a report
        deserves depends on the report, and guessing it back wrongly each time is worse
        than opening at a sensible default.
        """
        settings = getattr(self.app.settings, "reader", None)
        if settings is None or not getattr(settings, "enabled", True):
            return

        def on_document(event) -> None:
            if event.topic == "reader":
                action = event.data.get("action")
                if action == "hide":
                    self.close_reader()
                else:
                    self.show_reader()
                return
            if event.data.get("auto_open", True):
                self.show_reader()

        self.app.bus.subscribe("document", on_document)
        self.app.bus.subscribe("reader", on_document)

    def show_reader(self) -> None:
        """Bring up the reader, or focus it if it is already there."""
        import webview

        settings = self.app.settings.reader
        if self.reader is not None:
            try:
                _reveal(self.reader)
                return
            except Exception:
                self.reader = None      # it was closed under us; make a new one
        try:
            self.reader = webview.create_window(
                f"{self.name} - reader",
                self._page("reader"),
                width=settings.width,
                height=settings.height,
                min_size=(360, 320),
                on_top=True,
                resizable=True,
                background_color="#131312" if system_prefers_dark() else "#f5f4f0",
            )
            self.reader.events.closed += self._on_reader_closed
            if IS_LINUX:   # on_top is ignored on Wayland; GNOME keeps it above instead
                threading.Thread(target=self._raise, args=(f"{self.name} - reader", True), daemon=True).start()
        except Exception as exc:
            log.warning("couldn't open the reader window: %s", exc)
            self.reader = None

    def close_reader(self) -> None:
        if self.reader is None:
            return
        try:
            self.reader.destroy()
        except Exception:
            pass
        self.reader = None

    def _on_reader_closed(self) -> None:
        self.reader = None

    def stop(self) -> None:
        self._quitting = True
        self.close_reader()
        # The overlay is built hidden ahead of time and never closed by hand. webview.start
        # only returns once *every* window is gone, so a live hidden overlay kept Nova
        # running with no window after "shut down", holding the single-instance lock.
        for window in list(self.mini.values()):
            try:
                window.destroy()
            except Exception:
                pass
        self.mini.clear()
        overlay, self.overlay = self.overlay, None
        if overlay is not None:
            try:
                overlay.destroy()
            except Exception:
                pass
        if self.window:
            try:
                self.window.destroy()
            except Exception:
                pass

    # -- window ------------------------------------------------------------------------
    def show(self) -> None:
        if not self.window:
            return
        if not self.visible:
            # Opened from the tray: Nova may say hello again if it has been a while.
            threading.Thread(target=self.app.on_window_shown, name="shown", daemon=True).start()
        with self._windows:
            if not self._canvas_loaded:   # started hidden, or released after a long while hidden
                self.window.load_url(self.url)
                self._canvas_loaded = self._canvas_live = True
            self._hidden_since.pop("canvas", None)
        _reveal(self.window)
        self.window.restore()
        if IS_LINUX:
            # GNOME doesn't let an app raise itself either (it shows "Nova is ready"
            # instead); the shell extension activates it.
            threading.Thread(target=self._raise, args=(self.name, False), daemon=True).start()
        else:
            # Nudge it to the foreground: Windows won't let background apps steal focus otherwise.
            self.window.on_top = True
            self.window.on_top = False
        self.visible = True

    def _raise(self, title: str, above: bool) -> None:
        from ..linux import shell as gnome

        for _ in range(20):
            if gnome.place(title, None, above=above, focus=True):
                return
            time.sleep(0.1)

    def hide(self) -> None:
        if self.window:
            self.window.hide()
            self.visible = False
            self._hidden_since["canvas"] = time.monotonic()

    def toggle(self) -> None:
        self.hide() if self.visible else self.show()

    def _on_closing(self) -> bool:
        if self._quitting:
            return True
        threading.Thread(target=self.hide, daemon=True).start()
        if not getattr(self, "_told_about_tray", False) and self.tray:
            self._told_about_tray = True
            try:
                self.tray.notify(f"{self.name} is still running in the tray.", self.name)
            except Exception:
                pass
        return False  # cancel the close: keep running in the tray

    # -- tray ----------------------------------------------------------------------------
    def _start_tray(self) -> None:
        if IS_LINUX:
            self._start_linux_tray()
            return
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

    def _start_linux_tray(self) -> None:
        from ..linux.tray import SEPARATOR, MenuItem, Tray

        app = self.app
        widgets = [
            MenuItem("Open the task panel", lambda: self.window_action("panel", "show")),
            MenuItem(lambda item: "Hide the monitor" if self.mini_shown.get("monitor") else "Show the monitor",
                     lambda: self.window_action("monitor")),
        ] if self.mini else []
        items = [
            MenuItem("Show canvas", lambda: self.show(), default=True),
            *widgets,
            MenuItem("Mute microphone", lambda: self._toggle_mute(),
                     checked=lambda item: bool(app.mic and app.mic.muted.is_set()),
                     enabled=lambda item: app.mic is not None),
            MenuItem(lambda item: f"Cancel {len(app.runner.active)} tasks" if len(app.runner.active) > 1
                     else "Cancel task", lambda: app.cancel_task(), enabled=lambda item: app.runner.running),
            SEPARATOR,
            MenuItem(f"Quit {self.name}", lambda: app.quit()),
        ]
        self.tray = Tray("nova", make_image("idle"), f"{self.name}: starting", items)
        self.tray.run_detached()
        if not self.tray.visible:
            app.bus.log("No tray area to show Nova's icon in (GNOME's AppIndicator extension is off).", "warn")
        for topic in ("status", "agent"):
            app.bus.subscribe(topic, self._on_bus_event)

    def _toggle_mute(self) -> None:
        self.app.toggle_mute()
        self._refresh_icon()

    def _on_bus_event(self, _event: Event) -> None:
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        if not self.tray:
            return
        app = self.app
        muted = bool(app.mic and app.mic.muted.is_set())
        state = "working" if app.runner.running else app.state.value("status", "idle")
        key = f"{state}:{muted}"
        with self._lock:
            if key == self._icon_state:
                return
            self._icon_state = key
        label = "muted" if muted else ("working on a task" if app.runner.running else state)
        self.tray.icon = make_image(state, muted=muted)
        self.tray.title = f"{self.name}: {label}"

    # -- hotkey ---------------------------------------------------------------------------
    def _start_hotkey(self) -> None:
        if IS_LINUX:
            self._start_linux_hotkeys()
            return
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

    def _start_linux_hotkeys(self) -> None:
        """GNOME custom shortcuts that POST to this server (assistant/linux/hotkeys.py)."""
        from ..linux import hotkeys
        from ..paths import APP_DIR

        server = getattr(self.app, "server", None)
        if server is None:
            return
        server.hotkeys["toggle"] = self.toggle
        server.hotkeys["summon"] = lambda: threading.Thread(target=self.summon, daemon=True).start()
        ui = self.app.settings.ui
        token_file = APP_DIR / getattr(ui, "token_file", "data/nova_token")
        try:
            for note in hotkeys.install(self.app.settings, int(ui.web_port), token_file):
                self.app.bus.log(f"Shortcut {note}.")
        except Exception as exc:
            self.app.bus.log(f"Couldn't set Nova's GNOME shortcuts: {exc}", "warn")
            return
        if getattr(ui, "overlay_hotkey", ""):
            threading.Thread(target=self._prewarm_overlay, name="overlay-prewarm", daemon=True).start()
