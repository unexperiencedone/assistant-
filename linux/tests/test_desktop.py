"""The Linux half on its own: MPRIS, AT-SPI, typing, control boxes and Word files."""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant import host  # noqa: F401  (makes nova_linux importable)
from assistant.automation.macros import Macro, MacroRunner
from assistant.automation.office import _prepare
from assistant.events import EventBus
from nova_linux import office
from nova_linux.pointer import app_geometry

TEXT = "# Plan\nBefore\n| Day | Subject |\n|---|:--:|\n| 1 | **DBMS** |\n| 2 | Networks |\nAfter\n\n---\n\n#### Notes\n- one"


class OnePlayerAtATime(unittest.TestCase):
    def test_only_other_players_that_are_playing_are_paused(self):
        from nova_linux import media

        statuses = {"org.mpris.MediaPlayer2.spotify": "Playing", "org.mpris.MediaPlayer2.chromium.instance1": "Playing",
                    "org.mpris.MediaPlayer2.vlc": "Paused"}
        calls = []
        with mock.patch.object(media, "players", return_value=list(statuses)), \
             mock.patch.object(media, "status", side_effect=lambda n: statuses[n]), \
             mock.patch.object(media.bus, "call", side_effect=lambda name, *a, **k: calls.append(name)), \
             mock.patch("assistant.permissions.allowed", return_value=True):
            paused = media.pause_others("chromium")
        self.assertEqual(paused, ["org.mpris.MediaPlayer2.spotify"])
        self.assertEqual(calls, ["org.mpris.MediaPlayer2.spotify"])


class InTheBackground(unittest.TestCase):
    def test_the_window_in_front_is_put_back(self):
        runner = MacroRunner(EventBus(), open_app=lambda n: True, say=lambda t: None)
        shell = SimpleNamespace(focused=mock.Mock(side_effect=[{"id": 7}, {"id": 9}]), activate=mock.Mock(return_value=True))
        with mock.patch("nova_linux.desktop.shell", shell):
            runner._run(Macro("Bg", "", ["x"], [{"do": "say", "text": "hi"}], Path("/tmp/bg.toml"), background=True), {})
        shell.activate.assert_called_once_with(7)


class Node:
    def __init__(self, name="", children=(), count=None):
        self.name, self.children, self.cleared = name, list(children), False
        self._count = count

    def get_child_count(self):
        return len(self.children) if self._count is None or self.cleared else self._count

    def get_child_at_index(self, i):
        return self.children[i]

    def get_name(self):
        return self.name

    def clear_cache(self):
        self.cleared = True


class ReadingAndFinding(unittest.TestCase):
    def test_a_row_reads_as_its_labels(self):
        from nova_linux import desktop

        row = Node(children=[Node(children=[Node("5+3"), Node("="), Node("8")])])
        with mock.patch("nova_linux.a11y.text_of", return_value=""):
            self.assertEqual(desktop._labels_under(row), "5+3 = 8")

    def test_an_app_that_showed_no_windows_is_asked_again(self):
        from nova_linux import a11y

        app = Node("gnome-calculator", children=[Node("Calculator")], count=0)    # stale: says none
        with mock.patch.object(a11y, "applications", return_value=[app]):
            self.assertEqual([frame.name for _a, frame in a11y.frames()], ["Calculator"])
        self.assertTrue(app.cleared)


class TypingIntoAField(unittest.TestCase):
    def run_focus(self, focus_after_grab: bool, focus_after_press: bool, focusable: bool = True):
        from nova_linux import desktop

        state = {"focused": False, "pressed": False}
        typed = []

        class Component:
            def grab_focus(self):
                state["focused"] = focus_after_grab
                return True

        raw = SimpleNamespace(get_component_iface=lambda: Component())

        def has_state(_raw, name):
            return state["focused"] if name == "FOCUSED" else focusable

        def press(_control):
            state["pressed"] = True
            state["focused"] = focus_after_press
            return True

        control = SimpleNamespace(raw=raw, name="What do you want to play?")
        with mock.patch.object(desktop, "find_control", return_value=control), \
             mock.patch.object(desktop, "_set_text", return_value=False), \
             mock.patch.object(desktop, "focus"), mock.patch.object(desktop, "_press", press), \
             mock.patch.object(desktop.a11y, "has_state", has_state), \
             mock.patch.object(desktop, "_permit"), mock.patch.object(desktop.time, "sleep"), \
             mock.patch.object(desktop.shell, "keys", lambda events: typed.append(events) or True):
            desktop.type_text("exe:spotify", "ilahi", into="What do you want to play?")
        return state, typed

    def test_activate_puts_the_cursor_in_when_grab_focus_lies(self):
        state, typed = self.run_focus(False, True)
        self.assertTrue(state["pressed"])
        self.assertEqual(len(typed), 2)          # select-all, then the text

    def test_no_focus_types_nothing(self):
        from nova_linux import desktop

        with self.assertRaises(desktop.AutomationError):
            self.run_focus(False, False)

    def test_an_app_that_reports_no_focus_is_typed_into_as_before_without_select_all(self):
        _state, typed = self.run_focus(False, False, focusable=False)
        self.assertEqual(len(typed), 1)


class WhereControlsAre(unittest.TestCase):
    def test_gtk4_boxes_are_relative_to_the_window(self) -> None:
        window = {"x": 540, "y": 158, "width": 360, "height": 616}
        self.assertEqual(app_geometry(window, [0, 0, 360, 616], [0, 0, 360, 616], None), (540, 158, 1.0))

    def test_xwayland_apps_know_where_they_are_and_may_use_device_pixels(self) -> None:
        window = {"x": 435, "y": 135, "width": 876, "height": 695}
        ox, oy, scale = app_geometry(window, [0, 0, 876, 659], [435, 171, 876, 659], [0, 0, 1752, 1318])
        self.assertEqual((ox, oy), (435, 171))
        self.assertAlmostEqual(scale, 0.5)


class WordDocuments(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("docx"), "needs python-docx")
    def test_written_as_a_real_table(self):
        import docx

        out = office.write(*_prepare(TEXT, "", Path(tempfile.mkdtemp()) / "a.docx"), visible=False)
        table = docx.Document(str(out)).tables[0]
        self.assertEqual([[c.text for c in row.cells] for row in table.rows], [["Day", "Subject"], ["1", "DBMS"], ["2", "Networks"]])
        self.assertTrue(table.rows[0].cells[0].paragraphs[0].runs[0].bold)


if __name__ == "__main__":
    unittest.main()
