"""An overlay session is one conversation about one screen (2026-12-05).

Over Files the owner asked "how do I close the files", then "no, I want to know how do I
close the file manager", then "point me to the button, don't close it, just draw where to
click". Nova never rang the Close button: the app's own name sank the match, the
mid-sentence "how do I" was missed, the follow-up went to the talk route with no screen
and no history, and a stale terminal selection was quoted as if it were in Files.
"""

import os
import unittest
from types import SimpleNamespace
from unittest import mock

from assistant import pointing
from assistant.intents import match_intent
from assistant import host  # noqa: F401  (makes this system's package importable)
from nova_linux import screens, shell

FILES = {"title": "31 GB Volume", "pid": 1111, "wm_class": "org.gnome.Nautilus", "app_id": "org.gnome.Nautilus"}
TERMINAL = {"title": "zsh", "pid": 2222, "wm_class": "org.gnome.Ptyxis"}


def target(name):
    return pointing.Target(name, "push button", [10, 10, 20, 20], "app")


FILES_SCENE = pointing.Scene(FILES, [target(n) for n in
                                     ("Back", "Forward", "Search Current Folder", "View Options", "Minimize",
                                      "Maximize", "Close", "Starred Files", "Open Trash")], "app")


def chosen(utterance, window=FILES, found=FILES_SCENE):
    query = pointing.without_app(pointing.wanted(utterance) or utterance, window)
    picked = pointing.choose(query, found, None)
    return picked.name if picked else None


class AppWordsAndLeads(unittest.TestCase):
    def test_the_apps_own_name_does_not_sink_the_match(self):
        self.assertEqual(chosen("how do i close the files"), "Close")
        self.assertEqual(chosen("how do I close the file manager"), "Close")

    def test_a_lead_in_mid_sentence(self):
        self.assertEqual(chosen("no not that i want to know how do i close the file manager"), "Close")

    def test_how_to_show_is_not_what_to_show(self):
        self.assertEqual(chosen("point me to the button dont close it just draw where to click"), "Close")

    def test_the_name_is_kept_when_it_is_all_there_is(self):
        self.assertEqual(pointing.without_app("files", FILES), "files")

    def test_other_apps_words_are_left_alone(self):
        self.assertEqual(pointing.without_app("open the terminal", FILES), "open the terminal")
        self.assertEqual(pointing.without_app("close the terminal", TERMINAL), "close")


class Phrasings(unittest.TestCase):
    def test_new_ways_of_asking_reach_pointing(self):
        for said in ("point me to the close button", "just point me at the share button",
                     "show me the close button", "just draw where to click",
                     "draw where to click to close it", "no not that i want to know how do i close the file manager"):
            found = match_intent(said)
            self.assertIsNotNone(found, said)
            self.assertEqual(found.name, "point_at", said)

    def test_point_out_and_how_do_i_still_work(self):
        self.assertEqual(match_intent("point out the mute button").name, "point_at")
        self.assertEqual(match_intent("how do i present my screen").name, "point_at")


class PrimaryBelongs(unittest.TestCase):
    def test_an_old_extension_keeps_the_old_behaviour(self):
        self.assertTrue(screens.primary_belongs(FILES, None))

    def test_made_in_this_window_recently(self):
        self.assertTrue(screens.primary_belongs(FILES, {"pid": 1111, "age_ms": 5_000}))

    def test_made_in_another_app(self):
        self.assertFalse(screens.primary_belongs(FILES, {"pid": 2222, "age_ms": 5_000}))

    def test_too_old(self):
        self.assertFalse(screens.primary_belongs(FILES, {"pid": 1111, "age_ms": screens.PRIMARY_FRESH_MS + 1}))

    def test_nothing_known_or_no_window(self):
        self.assertFalse(screens.primary_belongs(FILES, {}))
        self.assertFalse(screens.primary_belongs(None, {"pid": 1111, "age_ms": 1}))

    def test_a_stale_terminal_selection_is_not_quoted_over_files(self):
        with mock.patch.object(screens.a11y, "focused_element", return_value=None), \
             mock.patch.object(screens, "front_window", return_value=FILES), \
             mock.patch.object(screens.shell, "primary_origin", return_value={"pid": 2222, "age_ms": 60_000}), \
             mock.patch.object(screens.shell, "clipboard", return_value="pmap -X 6722 ..."):
            self.assertIsNone(screens.selection())

    def test_a_selection_made_in_files_is_quoted(self):
        with mock.patch.object(screens.a11y, "focused_element", return_value=None), \
             mock.patch.object(screens, "front_window", return_value=FILES), \
             mock.patch.object(screens.shell, "primary_origin", return_value={"pid": 1111, "age_ms": 3_000}), \
             mock.patch.object(screens.shell, "clipboard", return_value="Screenshot 1.png"):
            self.assertEqual(screens.selection()["selection"], "Screenshot 1.png")


class OldExtensionIsNeverAskedTheNewMethod(unittest.TestCase):
    def test_version_2_gets_no_primary_origin_call(self):
        calls = []

        def fake_call(method, *args, **kwargs):
            calls.append(method)
            return ("2",) if method == "Version" else ("{}",)

        with mock.patch.object(shell, "_call", side_effect=fake_call):
            self.assertIsNone(shell.primary_origin())
        self.assertEqual(calls, ["Version"])   # an unknown method would back the whole bridge off

    def test_version_3_is_asked(self):
        def fake_call(method, *args, **kwargs):
            return ("3",) if method == "Version" else ('{"pid": 1111, "age_ms": 10}',)

        with mock.patch.object(shell, "_call", side_effect=fake_call):
            self.assertEqual(shell.primary_origin(), {"pid": 1111, "age_ms": 10})


class OneThread(unittest.TestCase):
    def make_app(self, overlay_slice):
        from assistant.app import VoiceAssistant

        app = VoiceAssistant.__new__(VoiceAssistant)
        app.overlay_context = {"process": "nautilus", "title": "31 GB Volume"}
        app.controller = SimpleNamespace(overlay_thread=[], screen_context=None)
        app.state = SimpleNamespace(value=lambda key, default=None: overlay_slice if key == "overlay" else default)
        app.bus = SimpleNamespace(publish=lambda *a, **k: None)
        app.submitted = []
        app.submit = lambda text, source, *a, **k: app.submitted.append((text, source))
        return app

    def test_a_follow_up_carries_the_question_and_answer_before_it(self):
        app = self.make_app({"question": "how do i close the files", "answer": "Press Ctrl+W, or the ✕."})
        app.overlay_ask("point me to it")
        question, context = app.controller.screen_context
        self.assertEqual(question, "point me to it")
        self.assertIn("how do i close the files", context)
        self.assertIn("Press Ctrl+W", context)
        self.assertIn("31 GB Volume", context)
        self.assertEqual(app.submitted, [("point me to it", "overlay")])

    def test_the_first_question_has_no_thread(self):
        app = self.make_app({"question": "", "answer": ""})
        app.overlay_ask("how do i close the files")
        self.assertNotIn("Earlier in this same overlay", app.controller.screen_context[1])

    def test_the_thread_is_capped(self):
        from assistant.app import OVERLAY_THREAD

        app = self.make_app({"question": "q", "answer": "a"})
        for i in range(OVERLAY_THREAD + 3):
            app.overlay_ask(f"follow up {i}")
        self.assertEqual(len(app.controller.overlay_thread), OVERLAY_THREAD)

    def test_the_subject_of_it_comes_from_the_thread(self):
        from assistant.controller_pointing import PointingCommands

        commands = PointingCommands()
        commands._pointed = None
        commands.overlay_thread = [("how do i close the files", "Press Ctrl+W.")]
        self.assertEqual(commands._pointing_subject(), "close the files")


class OverlayNeverTalks(unittest.TestCase):
    def test_the_talk_route_is_skipped_for_overlay_questions(self):
        source = open(os.path.join(os.path.dirname(__file__), "..", "..", "assistant", "controller.py")).read()
        self.assertIn('if self._source == "overlay":', source)
        self.assertIn('understanding.Judgement(understanding.ACT, "overlay")', source)


if __name__ == "__main__":
    unittest.main()
