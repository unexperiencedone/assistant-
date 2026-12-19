"""Roadmap L3: AfterThought offers a connection, not the window in front of you."""

from __future__ import annotations

import time
import unittest
from types import SimpleNamespace

from assistant.afterthought import service as at
from assistant.afterthought.service import AfterThoughtService


def memory(**fields):
    base = {"id": 1, "kind": "window", "app": "Chrome", "context": "Git branching guide", "title": "Git branching guide",
            "text": "After that, any local clone can follow the new branch with a fetch, then a checkout.",
            "start": 0.0, "end": 0.0, "shown": 0, "accepted": 0, "sources": []}
    base.update(fields)
    return base


class Rules(unittest.TestCase):
    svc = AfterThoughtService.__new__(AfterThoughtService)

    def check(self, m, similarity=0.6, here=("Terminal", "zsh")):
        return self.svc._not_worth_it(m, similarity, (here[0], at.normal_title(here[1])), recent=time.time() - 1800)

    def test_a_real_connection_passes(self):
        self.assertEqual(self.check(memory()), "")

    def test_same_window_with_another_spinner_glyph_at_any_age(self):
        m = memory(app="Terminal", context="✳ Ponytail for repo structure")
        self.assertEqual(self.check(m, here=("Terminal", "⠂ Ponytail for repo structure — claude")), "same window")

    def test_a_copy_is_not_a_connection(self):
        self.assertEqual(self.check(memory(), similarity=0.97), "a copy")

    def test_title_only_and_menus_have_no_content(self):
        self.assertEqual(self.check(memory(text="Git branching guide")), "no content")
        self.assertEqual(self.check(memory(text="Profile Repositories Stars Gists Organizations Settings")), "no content")
        self.assertEqual(self.check(memory(text="To enable screen reader optimized mode, use Shift+Alt+F1 ")),
                         "no content")

    def test_novas_own_words_are_not_offered(self):
        self.assertEqual(self.check(memory(kind="nova")), "our own words")
        self.assertEqual(self.check(memory(text="Nova: Done, switched the theme to dark\nYou: thanks")), "our own words")

    def test_offered_three_times_never_used(self):
        self.assertEqual(self.check(memory(shown=3)), "ignored before")
        self.assertEqual(self.check(memory(shown=3, accepted=1)), "")

    def test_thin_snippets(self):
        self.assertTrue(at.thin("https://github.com/someone/something"))
        self.assertTrue(at.thin("Nova: Spotify is open, just pick a playlist"))
        self.assertFalse(at.thin("The honest weak spots are randomised phone MAC addresses"))


class Speaking(unittest.TestCase):
    def service(self, spoken_rows):
        svc = AfterThoughtService.__new__(AfterThoughtService)
        svc.settings = SimpleNamespace(voice_per_day=3, voice_unanswered_stop=3)
        svc.store = SimpleNamespace(spoken_since=lambda since: spoken_rows)
        return svc

    def test_three_a_day_at_most(self):
        self.assertTrue(self.service([{"outcome": "accepted"}] * 2).may_speak(time.time()))
        self.assertFalse(self.service([{"outcome": "accepted"}] * 3).may_speak(time.time()))

    def test_stops_after_three_unanswered_in_a_row(self):
        svc = self.service([{"outcome": None}, {"outcome": "shown"}, {"outcome": "shown"}])
        svc.settings.voice_per_day = 10
        self.assertFalse(svc.may_speak(time.time()))
        svc.store = SimpleNamespace(spoken_since=lambda since: [{"outcome": None}, {"outcome": None},
                                                                  {"outcome": "dismissed"}])
        self.assertTrue(svc.may_speak(time.time()))

    def test_the_offer_is_one_short_line_without_the_title(self):
        line = at._spoken_snippet("✳ The honest weak spots are randomised phone MAC addresses, re-registering "
                                  "a device and the cost of a second gateway")
        self.assertFalse(line.startswith("✳"))
        self.assertLessEqual(len(line.rstrip("…").split()), at.SPOKEN_WORDS)
        self.assertNotIn("{source}", " ".join(at._ASKS))


if __name__ == "__main__":
    unittest.main()
