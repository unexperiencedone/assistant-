"""Fill a value the way a person would, and ask at most one question with options (A4)."""

import threading
import time
import unittest
from unittest import mock

from assistant import commands
from assistant.commands.parse import Frame
from assistant.commands.resolve import RecentValues, resolve, site_url
from tests.test_command_frames import SITES, controller

CAT = commands.load()


class Sites(unittest.TestCase):
    def test_the_owners_names_an_address_and_a_name_alone(self):
        self.assertEqual(site_url("news", SITES), SITES["news"])
        self.assertEqual(site_url("github.com", SITES), "https://github.com")
        self.assertEqual(site_url("bbc", SITES, search=lambda q: "https://www.bbc.com/"), "https://www.bbc.com/")
        self.assertIn("duckduckgo.com", site_url("bbc", SITES, search=lambda q: None))

    def test_open_the_news_opens_the_configured_site(self):
        c, routes, said, _a = controller()
        opened = []
        c.frames._open_url = lambda url: opened.append(url) or True
        c.handle("open the news", "keyboard")
        self.assertEqual(opened, [SITES["news"]])
        self.assertEqual(said[-1], "Opening news.")

    def test_open_finance_goes_through_the_sites_table(self):
        c, _routes, _said, _a = controller()
        opened = []
        c.frames._open_url = lambda url: opened.append(url) or True
        c.handle("pull up finance", "keyboard")
        self.assertEqual(opened, [SITES["finance"]])


class Defaults(unittest.TestCase):
    def test_play_alone_resumes(self):
        self.assertEqual(commands.parse("play", CAT).action, "media.resume")

    def test_the_catalogue_default_fills_a_choice(self):
        self.assertEqual(commands.parse("play tum hi ho", CAT).slots["service"], "spotify")

    def test_the_last_value_of_the_same_action_fills_a_missing_one(self):
        recent = RecentValues()
        recent.ran(Frame("media.repeat", {"mode": "one"}))
        resolution = resolve(commands.parse("loop", CAT), CAT, recent)
        self.assertIsNone(resolution.question)
        self.assertEqual(resolution.frame.slots["mode"], "one")

    def test_but_not_after_ten_minutes(self):
        now = [1000.0]
        recent = RecentValues(clock=lambda: now[0])
        recent.ran(Frame("media.repeat", {"mode": "one"}))
        now[0] += 601
        self.assertIsNotNone(resolve(commands.parse("loop", CAT), CAT, recent).question)


class OneQuestion(unittest.TestCase):
    def test_a_missing_required_value_is_one_question_with_options(self):
        resolution = resolve(commands.parse("volume", CAT), CAT, RecentValues())
        q = resolution.question
        self.assertEqual(q.slot, "direction")
        self.assertTrue(2 <= len(q.options) <= 4)
        self.assertNotIn("which one", q.text.lower())

    def test_a_free_value_with_nothing_to_offer_is_not_asked_about(self):
        self.assertIsNone(resolve(commands.parse("search", CAT), CAT, RecentValues()))

    def test_the_answer_runs_the_frame(self):
        c, _routes, said, automations = controller()
        asked = []

        def ask(text, options, **kw):
            asked.append((text, [o.label for o in options]))
            from assistant.clarify.question import Answer

            return None, Answer(["One"])

        c.clarify = mock.Mock(ask=ask, live_question=lambda: None)
        automations.macros.append(mock.Mock(path=mock.Mock(stem="spotify_repeat_one"), _clean=lambda v: v,
                                            phrases=["loop this song"]))
        c.handle("loop", "keyboard")
        deadline = time.time() + 2
        while not automations.start.called and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(len(asked), 1)
        self.assertEqual(automations.start.call_args[0][0].path.stem, "spotify_repeat_one")


if __name__ == "__main__":
    unittest.main()
