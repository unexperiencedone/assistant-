"""A7: the loose matcher's question, a tool call with a stray argument, one greeting per
part of the day, and Whisper's hint."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant.matching import Guess
from tests.test_command_frames import controller


class TheDidYouMeanQuestion(unittest.TestCase):
    def test_it_names_what_the_script_does_not_what_was_heard(self):
        c, _routes, said, automations = controller()
        automations.by_name = lambda name: SimpleNamespace(description="Opens Google Finance in Chrome. Then waits.")
        guess = Guess("automation", "Google Finance", {}, 0.6, "pull up google finance")
        self.assertTrue(c._ask_about(guess, "pull up the google finance thing"))
        self.assertEqual(said[-1], "Did you mean: open Google Finance in Chrome?")
        self.assertNotIn("thing", said[-1])

    def test_it_does_not_ask_with_under_two_words_in_common(self):
        c, _routes, said, automations = controller()
        automations.by_name = lambda name: SimpleNamespace(description="Opens Google Finance in Chrome.")
        guess = Guess("automation", "Google Finance", {}, 0.5, "pull up google finance")
        self.assertFalse(c._ask_about(guess, "call of that open website on chrome"))
        self.assertEqual(said, [])


class AToolCallWithAStrayArgument(unittest.TestCase):
    def test_empty_and_undeclared_keys_are_dropped(self):
        from assistant.agents import tools

        seen = {}
        fake = lambda ctx, **kw: seen.update(kw) or "ok"
        schema = tools._schema("fake", "x", {"query": tools.STRING}, [])
        with mock.patch.dict(tools.TOOLS, {"fake": (fake, schema)}):
            self.assertEqual(tools.call(None, "fake", {"": "x", "query": "q", "bogus": 1}), "ok")
        self.assertEqual(seen, {"query": "q"})


class OneGreetingPerPartOfTheDay(unittest.TestCase):
    def test_a_restart_in_the_same_part_of_the_day_stays_quiet(self):
        from assistant.today.service import TodayService

        with tempfile.TemporaryDirectory() as folder:
            service = TodayService.__new__(TodayService)
            service.state_path = Path(folder) / "today_state.json"
            early = datetime(2026, 11, 11, 1, 9)
            self.assertFalse(service.greeted(early))
            service.greeting_said(early)
            self.assertTrue(service.greeted(datetime(2026, 11, 11, 1, 41)))     # the second hello in the log
            self.assertFalse(service.greeted(datetime(2026, 11, 11, 9, 31)))     # morning is a new part
            self.assertFalse(service.greeted(datetime(2026, 11, 12, 1, 10)))     # and tomorrow a new day


class WhispersHint(unittest.TestCase):
    def test_verbs_apps_and_songs_come_after_the_profile_and_fit(self):
        from assistant import commands
        from assistant.commands import hotwords

        words = hotwords.combine("Nova, Drishtikon", hotwords.extra_words(commands.load(), ["Spotify"], ["tera didarva"]))
        self.assertTrue(words.startswith("Nova, Drishtikon"))
        for expected in ("laga do", "band karo", "Spotify", "tera didarva"):
            self.assertIn(expected, words)
        self.assertLessEqual(len(words), hotwords.MAX_CHARS)

    def test_what_was_played_is_remembered_newest_first(self):
        from assistant.commands import hotwords

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "played.json"
            for song in ("kesariya", "tum hi ho", "Kesariya"):
                hotwords.remember_played(path, song)
            self.assertEqual(hotwords.played(path), ["Kesariya", "tum hi ho"])

    def test_a_song_played_through_a_frame_is_recorded(self):
        c, _routes, _said, _automations = controller()
        with tempfile.TemporaryDirectory() as folder:
            c.settings.commands.path = str(Path("commands.toml").resolve())
            c.settings.base_dir = Path(folder)
            c.handle("arijit singh laga do", "keyboard")
            self.assertEqual(json.loads((Path(folder) / "data" / "played.json").read_text()), ["arijit singh"])


if __name__ == "__main__":
    unittest.main()
