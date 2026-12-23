"""The app window: the canvas in a native window, the small widget windows, the overlay,
the reader and the tray icon.

- Closing the window hides it; Nova keeps running in the tray.
- Tray menu: Show canvas, Mute microphone, Cancel task, Quit.
- Global hotkey (default Ctrl+Alt+N) shows or hides the window.
- The tray icon's ring color follows Nova's status (listening, thinking, working...).

pywebview must own the main thread, so `run()` blocks there; the tray icon and hotkey run
on their own threads.

AppShell is what both systems share. Placing, raising and dragging a window, the tray and
the hotkeys belong to the system: host.window.Shell (windows/nova_windows/window.py on WebView2,
linux/nova_linux/window.py on WebKitGTK) fills in the methods under "what the system does".
"""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any

from .. import host
from ..events import Event
from ..paths import resource_path
from .icon import make_image

log = logging.getLogger("nova.shell")

PREWARM_SECONDS = 8.0   # after startup, build the overlay hidden so the hotkey only shows it
RELEASE_CHECK_SECONDS = 30.0
BLANK = "<!doctype html><html><body style='background:#f5f5f2'></body></html>"   # the canvas, unloaded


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


class AppShell:
    GUI = ""                 # pywebview's backend
    ICON = "nova-app.png"
    NATIVE_DRAG = False      # the window manager drags the widgets, rather than pywebview
    # A hidden window holds a whole copy of the canvas; can this system end its process?
    RELEASES_HIDDEN = False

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
        self.overlay_hotkey: Any = None
        self.tray = None
        self.hotkey: Any = None
        self.visible = not start_hidden
        self._quitting = False
        self._icon_state = ""
        self._lock = threading.Lock()
        self._summoning = threading.Lock()   # one summon at a time: a held key repeats
        self._overlay_shown = False          # what we last asked for
        self._overlay_full = False
        # Hidden windows give their memory back after a while (release_hidden below).
        minutes = float(getattr(app.settings.ui, "release_hidden_minutes", 0) or 0)
        self.release_seconds = minutes * 60 if self.RELEASES_HIDDEN else 0.0
        self._hidden_since: dict[str, float] = {}   # window name -> when it was hidden
        self._canvas_loaded = True   # the canvas page is in the main window
        self._canvas_live = True     # the main window has a web process at all
        self._windows = threading.RLock()            # creating, showing and releasing

    # -- lifecycle ------------------------------------------------------------------
    def run(self) -> None:
        self._before_webview()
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
            background_color="#131312" if host.session.prefers_dark() else "#f5f4f0",
        )
        self.window.events.closing += self._on_closing
        if self.widgets:
            self._start_widgets()
        self._start_tray()
        self._watch_documents()
        self._start_hotkey()
        if self.release_seconds:
            threading.Thread(target=self._release_loop, name="windows-release", daemon=True).start()
        icon = resource_path("assistant", "ui", self.ICON)
        webview.start(gui=self.GUI, icon=str(icon) if icon.exists() else None)
        # webview.start returns once the window is destroyed.
        if self.tray:
            self.tray.stop()
        if self.hotkey:
            self.hotkey.stop()
        if self.overlay_hotkey:
            self.overlay_hotkey.stop()

    # -- what the system does (host.window) -------------------------------------------------
    def _before_webview(self) -> None:
        """Anything needed before pywebview loads its backend."""

    def _end_web_process(self, window) -> None:
        """Give back the memory of a window's page, where the system lets us."""

    def _move(self, name: str, rect: list[int], focus: bool = False, settle: bool = False) -> None:
        """Put a widget there, above everything. `settle`: it may still be opening."""
        raise NotImplementedError

    def _current(self, name: str) -> list[int] | None:
        """Where a widget is right now, or None when nobody can say."""
        return None

    def _grab(self, name: str, edge: str | None) -> bool:
        """The mouse went down on a widget: drag it (or resize it by `edge`) from here."""
        return False

    def _overlay_visible(self) -> bool:
        raise NotImplementedError

    def _overlay_ready(self) -> bool:
        """The overlay's window exists and can be placed."""
        return True

    def _cover(self, monitor: list[int]) -> None:
        """Show the overlay over exactly that monitor, focused."""
        raise NotImplementedError

    def _uncover(self) -> None:
        """Before the overlay hides."""

    def _to_front(self, window, title: str, above: bool = False) -> None:
        """Bring a window forward (and keep it there, with `above`)."""
        raise NotImplementedError

    def _start_tray(self) -> None:
        raise NotImplementedError

    def _start_hotkey(self) -> None:
        raise NotImplementedError

    def _close(self, window) -> None:
        self._end_web_process(window)
        try:
            window.destroy()
        except Exception as exc:
            log.warning("couldn't close a hidden window: %s", exc)

    # -- widgets: the orb, the panel it opens, the mini monitor ---------------------------
    # (title, view). Sizes and places come from widget_layout: small by default, and
    # wherever you last dragged them.
    MINI = {
        "orb": ("Nova - orb", "orb"),
        "panel": ("Nova - panel", "panel"),
        "monitor": ("Nova - monitor", "monitor"),
    }
    EDGES = ("nw", "n", "ne", "w", "e", "sw", "s", "se")   # the page's resize handles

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
                    self._close(window)
                    released.append(name)
            overlay = self.overlay
            if overlay is not None and not self._overlay_shown and self._hidden_too_long("overlay", now):
                self.overlay, self._overlay_full = None, False
                self._hidden_since.pop("overlay", None)
                self._close(overlay)
                released.append("overlay")
            # The canvas window is what keeps webview.start running: its web process is
            # ended, the window stays. show() loads the canvas into it again.
            if (self.window is not None and not self.visible and self._canvas_live
                    and self._hidden_too_long("canvas", now)):
                self._end_web_process(self.window)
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
        """The main screen, in the pixels widgets are placed in."""
        try:
            import webview

            screen = webview.screens[0]
            return int(screen.x), int(screen.y), int(screen.width), int(screen.height)
        except Exception:
            return 0, 0, 1440, 900

    def _rect(self, name: str) -> list[int]:
        orb = self._current("orb") if name == "panel" and self.mini_shown.get("orb") else None
        return self.layout.rect(name, self._screen(), orb=orb)

    def _place(self, name: str, focus: bool = False) -> None:
        """Where it belongs, above everything."""
        self._move(name, self._rect(name), focus=focus, settle=True)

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
        """Mouse-down on a widget's handle."""
        return self._grab(name, None)

    def widget_resize(self, name: str, edge: str) -> bool:
        """Mouse-down on a resize edge or the corner grip."""
        return self._grab(name, edge) if edge in self.EDGES and name != "orb" else False

    def widget_nudge(self, name: str, dx: int, dy: int) -> bool:
        """Arrow keys on a widget's handle: move it without the mouse."""
        from .widget_layout import clamp

        rect = self._current(name) or self._rect(name)
        moved = clamp([rect[0] + int(dx), rect[1] + int(dy), rect[2], rect[3]], self._screen())
        self._move(name, moved)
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
        self._move(name, target)
        return bool(folded)

    def widget_state(self) -> dict:
        return {"monitor": bool(self.mini_shown.get("monitor")), "panel": bool(self.mini_shown.get("panel")),
                "folded": self.layout.collapsed("monitor"), "native_drag": self.NATIVE_DRAG}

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

    @property
    def _overlay_title(self) -> str:
        return f"{self.name} - here"

    def _ensure_overlay(self) -> bool:
        """Is the overlay there to show? Builds its window, hidden, if it isn't.

        Built once and then only shown and hidden: a WebView2 window plus the canvas
        take a few seconds to start, which is the hang the hotkey used to cause."""
        import webview

        with self._windows:   # a summon and a release must not cross
            self._hidden_since.pop("overlay", None)
            if self.overlay is None:
                self.overlay = webview.create_window(
                    self._overlay_title, self._page("overlay"), width=640, height=400,
                    frameless=True, easy_drag=False, on_top=True, hidden=True, background_color="#c5ccc4")
                self.overlay.events.closed += self._on_overlay_closed
        return self._overlay_ready()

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
        if not self._ensure_overlay():
            raise RuntimeError("the overlay window didn't come up")
        self._cover(monitor)

    def hide_overlay(self) -> None:
        if self.overlay is not None:
            try:
                self._uncover()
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
                background_color="#131312" if host.session.prefers_dark() else "#f5f4f0",
            )
            self.reader.events.closed += self._on_reader_closed
            self._to_front(self.reader, f"{self.name} - reader", above=True)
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
        self._to_front(self.window, self.name)
        self.visible = True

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
