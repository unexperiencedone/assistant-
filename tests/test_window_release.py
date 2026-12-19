"""Hidden windows give their memory back (ui/shell.py, release_hidden).

Each pywebview window on Linux is a WebKit process holding a whole copy of the canvas,
about 200 MB, visible or not. These use stand-in windows: no GTK, no WebKit.
"""

import sys
import unittest
from types import SimpleNamespace

from assistant.ui import shell
from assistant.ui.shell import AppShell


class FakeWindow:
    def __init__(self):
        self.destroyed = False
        self.hidden_calls = 0
        self.shown = 0
        self.loaded = []
        self.hidden = True

    def destroy(self):
        self.destroyed = True

    def hide(self):
        self.hidden_calls += 1

    def show(self):
        self.shown += 1

    def restore(self):
        pass

    def load_html(self, html):
        self.loaded.append(("html", html))

    def load_url(self, url):
        self.loaded.append(("url", url))


class FakeLayout:
    def __init__(self):
        self.remembered = {}

    def remember(self, name, **fields):
        self.remembered.setdefault(name, {}).update(fields)


def make_shell(minutes=10.0, linux=True):
    app = SimpleNamespace(settings=SimpleNamespace(
        ui=SimpleNamespace(release_hidden_minutes=minutes), assistant=SimpleNamespace(name="Nova")),
        on_window_shown=lambda: None)
    original = shell.IS_LINUX
    shell.IS_LINUX = linux
    try:
        ui = AppShell(app, "http://127.0.0.1:8765/?token=x", start_hidden=True, widgets=True)
    finally:
        shell.IS_LINUX = original
    ui.layout = FakeLayout()
    ui._place = lambda *a, **k: None
    built = []

    def create(name, hidden):
        window = FakeWindow()
        ui.mini[name] = window
        built.append(name)
        return window

    ui._create_mini = create
    ui.built = built
    return ui


class ReleaseHidden(unittest.TestCase):
    def test_a_canvas_started_hidden_is_released_at_the_first_check(self):
        ui = make_shell()
        ui._canvas_loaded = False
        ui._hidden_since["canvas"] = 0.0 - ui.release_seconds
        ui.window = FakeWindow()
        ui.visible = False
        self.assertEqual(ui.release_hidden(now=1.0), ["canvas"])

    def setUp(self):
        self.linux = shell.IS_LINUX
        shell.IS_LINUX = False   # show() raises the window through GNOME on Linux; not here

    def tearDown(self):
        shell.IS_LINUX = self.linux

    def test_off_by_setting_and_off_the_linux_desktop(self):
        self.assertEqual(make_shell(minutes=0).release_seconds, 0)
        self.assertEqual(make_shell(linux=False).release_seconds, 0)
        self.assertEqual(make_shell(minutes=10).release_seconds, 600)

    def test_a_hidden_panel_is_built_on_first_show(self):
        ui = make_shell()
        self.assertTrue(ui.window_action("panel", "show"))
        self.assertEqual(ui.built, ["panel"])
        self.assertTrue(ui.mini_shown["panel"])
        self.assertEqual(ui.mini["panel"].shown, 1)

    def test_hiding_something_never_built_builds_nothing(self):
        ui = make_shell()
        self.assertTrue(ui.window_action("monitor", "hide"))
        self.assertEqual(ui.built, [])
        self.assertEqual(ui.layout.remembered["monitor"], {"shown": False})

    def test_released_only_after_the_wait_and_rebuilt_when_shown(self):
        ui = make_shell()
        ui.window_action("panel", "show")
        ui.window_action("panel", "hide")
        # A whole number: on the live clock (t + 600) - t is often 599.9999, and this failed at random.
        hidden_at = ui._hidden_since["panel"] = 1000.0
        self.assertEqual(ui.release_hidden(now=hidden_at + 599), [])
        first = ui.mini["panel"]
        self.assertEqual(ui.release_hidden(now=hidden_at + 600), ["panel"])
        self.assertTrue(first.destroyed)
        self.assertNotIn("panel", ui.mini)
        ui.window_action("panel", "toggle")
        self.assertEqual(ui.built, ["panel", "panel"])
        self.assertTrue(ui.mini_shown["panel"])

    def test_a_shown_window_is_never_released(self):
        ui = make_shell()
        ui.window_action("monitor", "show")
        ui._hidden_since["monitor"] = 0.0   # even with a stale timestamp
        self.assertEqual(ui.release_hidden(now=10_000), [])
        self.assertFalse(ui.mini["monitor"].destroyed)

    def test_the_orb_is_never_released(self):
        ui = make_shell()
        ui.mini["orb"] = FakeWindow()
        ui.mini_shown["orb"] = False
        ui._hidden_since["orb"] = 0.0
        ui.release_hidden(now=10_000)
        self.assertFalse(ui.mini["orb"].destroyed)

    def test_the_overlay_is_released_when_hidden_long_enough(self):
        ui = make_shell()
        overlay = ui.overlay = FakeWindow()
        ui._overlay_shown = False
        ui.hide_overlay()
        self.assertEqual(ui.release_hidden(now=ui._hidden_since["overlay"] + 601), ["overlay"])
        self.assertTrue(overlay.destroyed)
        self.assertIsNone(ui.overlay)

    def test_the_canvas_is_emptied_not_closed_and_reloads_on_show(self):
        ui = make_shell()
        ui.window = FakeWindow()
        ui._canvas_loaded = True
        ui.visible = True
        ui.hide()
        self.assertEqual(ui.release_hidden(now=ui._hidden_since["canvas"] + 601), ["canvas"])
        self.assertFalse(ui.window.destroyed)   # it keeps webview.start running
        self.assertFalse(ui._canvas_live)
        self.assertEqual(ui.window.loaded, [])
        ui.show()
        self.assertEqual(ui.window.loaded[-1], ("url", "http://127.0.0.1:8765/?token=x"))
        self.assertTrue(ui._canvas_loaded)
        self.assertEqual(ui.release_hidden(now=10**9), [])   # shown again: stays


if __name__ == "__main__":
    unittest.main()
