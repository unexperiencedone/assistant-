"""The app window on GNOME (pywebview on WebKitGTK), the part ui/shell.py leaves open.

A Wayland app may not place, raise or keep its own window on top, nor grab a key
system-wide, so:
- Nova's GNOME Shell extension (shell.py) places the widgets and the overlay and raises windows.
- GTK's begin_move_drag hands a widget's drag to GNOME, like a title bar does.
- The tray is a StatusNotifierItem (tray.py).
- The hotkeys are GNOME custom shortcuts that POST to /api/toggle and /api/summon (hotkeys.py).
"""

from __future__ import annotations

import logging
import threading
import time

from assistant.ui.icon import make_image
from assistant.ui.shell import AppShell, _reveal
from . import hotkeys
from . import shell as gnome
from .screens import monitors

log = logging.getLogger("nova.shell")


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


class Shell(AppShell):
    GUI = "gtk"
    ICON = "nova-app.png"
    NATIVE_DRAG = True
    RELEASES_HIDDEN = True
    # Gdk.WindowEdge, by the names the page uses for its resize handles.
    GDK_EDGES = {"nw": 0, "n": 1, "ne": 2, "w": 3, "e": 4, "sw": 5, "s": 6, "se": 7}

    def _end_web_process(self, window) -> None:
        """End the WebKit process behind a window: the ~200 MB it holds.

        pywebview's destroy() closes the GTK window but leaves its WebKitWebProcess running
        (measured: still there after destroy), so closing alone frees nothing. A view whose
        process was ended starts a fresh one on its next load_url / load_html."""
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

    def _screen(self) -> tuple[int, int, int, int]:
        found = monitors()
        return found[0] if found else super()._screen()

    # -- placing --------------------------------------------------------------------------
    def _current(self, name: str) -> list[int] | None:
        """Where GNOME has the window right now (only the compositor knows, on Wayland)."""
        title = self.MINI[name][0]
        for win in gnome.windows():
            if win.get("title") == title:
                return [int(win["x"]), int(win["y"]), int(win["width"]), int(win["height"])]
        return None

    def _move(self, name: str, rect: list[int], focus: bool = False, settle: bool = False) -> None:
        title = self.MINI[name][0]
        if not settle:
            gnome.place(title, rect, above=True, focus=focus)
            return
        for _ in range(20):   # a window maps a moment after show()
            if gnome.place(title, rect, above=True, focus=focus):
                # GTK finishes mapping it a moment later and may re-centre it then
                # (the panel opened in the middle of the screen): place it once more.
                time.sleep(0.35)
                gnome.place(title, rect, above=True, focus=focus)
                return
            time.sleep(0.1)

    def _to_front(self, window, title: str, above: bool = False) -> None:
        """GNOME doesn't let an app raise itself (it shows "Nova is ready" instead), and
        ignores on_top; the shell extension does both."""
        threading.Thread(target=self._raise, args=(title, above), daemon=True).start()

    def _raise(self, title: str, above: bool) -> None:
        for _ in range(20):
            if gnome.place(title, None, above=above, focus=True):
                return
            time.sleep(0.1)

    # -- dragging -------------------------------------------------------------------------
    def _grab(self, name: str, edge: str | None) -> bool:
        window = self.mini.get(name)
        if window is None:
            return False
        from gi.repository import Gdk, GLib, Gtk

        def begin() -> bool:
            native = window.native
            stamp = Gtk.get_current_event_time()
            try:
                if edge is None:
                    native.begin_move_drag(1, 0, 0, stamp)
                else:
                    native.begin_resize_drag(Gdk.WindowEdge(self.GDK_EDGES[edge]), 1, 0, 0, stamp)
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

    # -- the overlay ----------------------------------------------------------------------
    def _overlay_visible(self) -> bool:
        return self.overlay is not None and self._overlay_shown   # no window handle to ask

    def _cover(self, monitor: list[int]) -> None:
        """Cover that monitor and stay above everything. A Wayland window cannot place
        itself, so the shell extension does it, once the window is mapped. Without the
        extension it goes fullscreen, which GNOME puts on the monitor it opened on."""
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

    def _uncover(self) -> None:
        if self._overlay_full:
            self.overlay.toggle_fullscreen()
            self._overlay_full = False

    # -- tray and hotkeys -------------------------------------------------------------------
    def _start_tray(self) -> None:
        from .tray import SEPARATOR, MenuItem, Tray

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

    def _start_hotkey(self) -> None:
        """GNOME custom shortcuts that POST to this server (hotkeys.py)."""
        from assistant.paths import APP_DIR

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
