"""2026-12-06: "play something refreshing" searched for those words, the typing missed
Spotify's search box (the space played the old song), and "no, I did not mean that" went
to small talk."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant.automation import mood
from assistant.automation.desktop import search_probes
from assistant.controller import Controller


class Moods(unittest.TestCase):
    def test_a_kind_of_music_is_not_a_title(self):
        self.assertEqual(mood.mood_of("something refreshing", "play something refreshing"), "refreshing")
        self.assertEqual(mood.mood_of("chill", "play some chill music"), "chill")
        self.assertEqual(mood.mood_of("anything", "play anything"), "anything")
        self.assertEqual(mood.mood_of("something by kishore kumar", "play something by kishore kumar"),
                         "by kishore kumar")

    def test_titles_and_artists_stay_as_said(self):
        self.assertEqual(mood.mood_of("happy", "play happy"), "")          # Pharrell's song
        self.assertEqual(mood.mood_of("tum hi ho", "play tum hi ho"), "")
        self.assertEqual(mood.mood_of("kishore kumar", "play kishore kumar"), "")

    def test_the_model_picks_one_song_or_the_mood_is_searched(self):
        asked = []
        song = mood.pick("refreshing", ["Teri Galiyon Mein", "Practice Something New", "400ml at ₹20. Extra Pepsi"],
                         lambda system, user: asked.append(user) or "Ilahi – Arijit Singh")
        self.assertEqual(song, "Ilahi – Arijit Singh")
        self.assertIn("Teri Galiyon Mein", asked[0])
        self.assertNotIn("Practice Something New", asked[0])     # what the mistake played is no taste
        self.assertNotIn("Pepsi", asked[0])
        self.assertEqual(mood.pick("refreshing", [], lambda s, u: None), "refreshing songs")
        self.assertEqual(mood.pick("chill", [], lambda s, u: "Sorry, I can't pick songs."), "chill songs")
        self.assertEqual(mood.pick("anything", [], None), "top hits")

    def test_a_picked_song_counts_as_showing_by_its_title(self):
        self.assertEqual(search_probes("Ilahi – Arijit Singh")[:2], ["Ilahi – Arijit Singh", "Ilahi"])
        self.assertEqual(search_probes("ilahi arijit singh"), ["ilahi arijit singh", "ilahi arijit", "ilahi"])
        self.assertEqual(search_probes("kishore kumar"), ["kishore kumar", "kishore"])
        self.assertEqual(search_probes("tum hi ho"), ["tum hi ho", "tum hi"])      # never "tum" alone


class Player:
    player = "spotify"
    name = "Spotify"


class ControllerMood(unittest.TestCase):
    def controller(self):
        c = Controller.__new__(Controller)
        c.bus = SimpleNamespace(log=lambda *a, **k: None, publish=lambda *a, **k: None)
        c.history = SimpleNamespace(recent_plays=lambda: ["Teri Galiyon Mein"])
        c._ask_groq = lambda system, user: "Ilahi – Arijit Singh"
        started, said, sent = [], [], []
        c.automations = SimpleNamespace(start=lambda macro, params, text: started.append(params) or True)
        c.say = said.append
        c.dispatch = lambda prompt, **kw: sent.append((prompt, kw))
        return c, started, said, sent

    def test_only_a_player_automation_gets_a_song_picked(self):
        c, *_ = self.controller()
        self.assertEqual(c._music_for_mood(Player(), {"query": "something refreshing"}, "play something refreshing"),
                         {"query": "Ilahi – Arijit Singh"})
        self.assertEqual(c._music_for_mood(Player(), {"query": "tum hi ho"}, "play tum hi ho"), {"query": "tum hi ho"})
        other = SimpleNamespace(player="", name="Open")
        self.assertEqual(c._music_for_mood(other, {"query": "something refreshing"}, "x"),
                         {"query": "something refreshing"})

    def test_no_i_did_not_mean_that_replays_as_a_mood(self):
        c, started, said, _ = self.controller()
        c._last_started = (Player(), {"query": "happy"}, "play happy", time.time())
        self.assertTrue(c._rejects_last_automation("no by happy i did not meant that", "no by happy i did not meant that"))
        self.assertEqual(started[0]["query"], "Ilahi – Arijit Singh")
        self.assertIn("read that as a title", said[0])

    def test_other_automations_go_to_the_agent_with_what_was_done(self):
        c, started, _, sent = self.controller()
        c._last_started = (SimpleNamespace(player="", name="Open notes"), {"x": "y"}, "open my notes", time.time())
        self.assertTrue(c._rejects_last_automation("that's not what i meant", "that's not what i meant"))
        self.assertIn("open my notes", sent[0][0])
        self.assertEqual(started, [])

    def test_only_just_after_and_only_a_rejection(self):
        c, *_ = self.controller()
        c._last_started = (Player(), {"query": "x"}, "play x", time.time() - 300)
        self.assertFalse(c._rejects_last_automation("no i did not mean that", "t"))
        c._last_started = (Player(), {"query": "x"}, "play x", time.time())
        self.assertFalse(c._rejects_last_automation("no thanks", "t"))
        self.assertFalse(c._rejects_last_automation("play something else", "t"))


class RecentPlays(unittest.TestCase):
    def test_names_only_newest_first(self):
        from assistant.history.store import HistoryStore

        store = HistoryStore(Path(tempfile.mkdtemp()) / "h.db")
        sid = store.open_session(time.time())
        for text in ("Playing Bhupinder Singh - Huzur Is Kadar.", "Playing Teri Galiyon Mein on YT Music.",
                     "Opened notes", "Playing soothing 90s songs on Spotify now. (55s)"):
            store.add_event(sid, time.time(), "result", text)
        self.assertEqual(store.recent_plays(), ["soothing 90s songs", "Teri Galiyon Mein", "Bhupinder Singh - Huzur Is Kadar"])


if __name__ == "__main__":
    unittest.main()
