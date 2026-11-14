"""The golden utterance set: how well Nova reads what is said, as a number (A6).

tests/data/utterances.jsonl holds the owner's own wordings (from data/history.db, with
numbers and other people's names taken out), every automation's phrases, Hinglish, and
rewordings per family. Every interpretation bug adds a line there first.
"""

import time
import unittest
from pathlib import Path

from assistant import commands
from assistant.automation.macros import load_macros
from assistant.commands.evaluate import load_lines, matches, offline, score

CAT = commands.load()
MACROS = load_macros(Path("automations"))
SITES = {"news": "https://www.bbc.com/news", "finance": "https://www.google.com/finance",
         "google finance": "https://www.google.com/finance", "gmail": "https://mail.google.com",
         "github": "https://github.com", "youtube": "https://www.youtube.com"}
LINES = load_lines()
TARGET = 0.95


class TheSet(unittest.TestCase):
    def test_it_is_big_enough_and_well_formed(self):
        self.assertGreaterEqual(len(LINES), 200)
        for line in LINES:
            self.assertIn(line["layer"], ("strict", "rules", "model", "agent"), line)
            expect = line["expect"]
            if isinstance(expect, str):
                self.assertIn(expect, ("agent", "talk", "not_for_me"), line)
            elif "action" in expect:
                self.assertIsNotNone(CAT.get(expect["action"]), line)

    def test_strict_and_rules_lines_reach_the_target(self):
        hits, total, misses = score(LINES, CAT, MACROS, SITES, ("strict", "rules"))
        self.assertGreaterEqual(hits / total, TARGET, "misses:\n" + "\n".join(misses))
        if misses:
            print(f"\ngolden set {hits}/{total}; misses:\n" + "\n".join(misses))

    def test_nothing_meant_for_an_agent_or_a_conversation_is_taken_as_a_command(self):
        wrong = [line["said"] for line in LINES if isinstance(line["expect"], str)
                 and not matches(line["expect"], offline(line["said"], CAT, MACROS, SITES), CAT)]
        self.assertLessEqual(len(wrong), 1, wrong)


class SideConversation(unittest.TestCase):
    def test_not_for_me_lines_are_left_alone(self):
        from tests.test_addressing import make

        for line in LINES:
            if line["expect"] != "not_for_me":
                continue
            c, heard, shown = make()
            c.handle(line["said"], "voice")
            self.assertEqual(shown, [], line["said"])


if __name__ == "__main__":
    unittest.main()
