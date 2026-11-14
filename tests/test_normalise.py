"""One clean-up for every matcher (assistant/normalise.py)."""

import unittest

from assistant.automation.macros import Macro
from assistant.intents import match_intent
from assistant.normalise import normalise
from pathlib import Path

# (as heard, what every matcher sees)
PAIRS = [
    ("Could you please play lofi for me?", "play lofi"),
    ("Nova, open Spotify.", "open spotify"),
    ("open spotify, Nova", "open spotify"),
    ("hey nova can you pause the music", "pause the music"),
    ("Okay, so, just play Arijit Singh right now!", "play arijit singh"),
    ("I want you to open the downloads folder", "open the downloads folder"),
    ("I need you to check my mail please", "check my mail"),
    ("I'd like you to read the latest news", "read the latest news"),
    ("go ahead and send it", "send it"),
    ("please, please stop", "stop"),
    ("gaana chalao na", "gaana chalao"),
    ("awaaz kam karo yaar", "awaaz kam karo"),
    ("band karo bhai", "band karo"),
    ("what time is it?", "what time is it"),
    ("  what's   the weather  ", "what's the weather"),
    ("Thanks.", "thanks"),
    ("thank you", "thank you"),
    ("please", "please"),
    ("ok", "ok"),
    ("Okay.", "okay"),
    ("open google.com", "open google.com"),
    ("open x-ray notes", "open x-ray notes"),
    ("play “Tum Hi Ho”", "play tum hi ho"),
    ("um, uh, open files", "open files"),
    ("do one thing, clear all the plans", "clear all the plans"),
    ("let's chat", "chat"),
    ("would you please mute", "mute"),
    ("kindly turn the volume up, thanks", "turn the volume up"),
    ("open the reader... now", "open the reader"),
    ("will you remind me at 5 pm right now", "remind me at 5 pm"),
]


class TheTable(unittest.TestCase):
    def test_thirty_ways_it_is_heard(self):
        for heard, expected in PAIRS:
            self.assertEqual(normalise(heard, "nova").text, expected, heard)

    def test_words_taken_off_are_kept(self):
        self.assertIn("right now", normalise("remind me to stretch right now").removed)

    def test_case_and_inner_punctuation_survive_for_the_intents(self):
        self.assertEqual(normalise("text 555 saying Hi Mom, landing at 6 please").cased,
                         "text 555 saying Hi Mom, landing at 6")

    def test_a_sentence_heard_twice_is_kept_once(self):
        heard = "Open YouTube and play something random Nova, Open YouTube and play something random"
        self.assertEqual(normalise(heard, "nova").text, "open youtube and play something random")
        self.assertEqual(normalise("no no no", "nova").text, "no no no")

    def test_it_is_idempotent(self):
        for heard, _ in PAIRS:
            once = normalise(heard, "nova")
            self.assertEqual(normalise(once.cased, "nova").text, once.text, heard)


class EveryLayerSeesTheSame(unittest.TestCase):
    def test_an_intent_matches_with_politeness_around_it(self):
        self.assertEqual(match_intent("could you please tell me the time for me").name, "time")
        self.assertEqual(match_intent("what's playing right now?").name, "now_playing")

    def test_an_automation_matches_with_politeness_around_it(self):
        macro = Macro("play_song", "", ["play {query}"], [], Path("play_song.toml"))
        self.assertEqual(macro.match("Could you please play lofi for me?"), {"query": "lofi"})
        self.assertEqual(macro.match("play tum hi ho, thanks"), {"query": "tum hi ho"})


if __name__ == "__main__":
    unittest.main()
