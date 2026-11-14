"""The checked route for delivery tags (assistant/persona/tagcheck.py)."""

import json
import tempfile
import unittest
from pathlib import Path

from assistant.persona.tagcheck import Checked, check, is_cue, record, report


class OnlyRealTags(unittest.TestCase):
    def test_documented_and_free_form_cues_pass(self):
        for cue in ("warmly", "very excited", "soft voice", "short pause", "laughing nervously", "clear throat"):
            self.assertTrue(is_cue(cue), cue)

    def test_words_in_brackets_are_not_cues(self):
        for word in ("spotify", "link", "1", "a", "see above"):
            self.assertFalse(is_cue(word), word)

    def test_non_cues_lose_their_brackets_and_footnotes_go(self):
        c = check("See [Spotify] for it [2].", add=False)
        self.assertEqual(c.text, "See Spotify for it .")
        self.assertEqual(c.unbracketed, ["Spotify", "2"])

    def test_model_spellings_become_documented_ones(self):
        c = check("[laughs] Fair point. [sighs] Fine.", add=False)
        self.assertEqual(c.tags, ["laughing", "sigh"])
        self.assertIn("laughs->laughing", c.renamed)

    def test_plan_and_task_markers_are_left_alone(self):
        self.assertEqual(check("[[TASK: play_song]] ok", add=False).text, "[[TASK: play_song]] ok")


class NotTooMany(unittest.TestCase):
    def test_one_emotion_per_sentence(self):
        c = check("[warmly] [excited] Great news. Rest.", add=False)
        self.assertEqual(c.tags, ["warmly"])
        self.assertEqual(c.dropped, ["excited"])

    def test_a_sound_can_sit_beside_an_emotion(self):
        self.assertEqual(check("[warmly] Morning [chuckles] again.", add=False).tags, ["warmly", "chuckling"])

    def test_at_most_three_in_a_reply(self):
        c = check("[warmly] One. [excited] Two. [gently] Three. [thoughtful] Four.", add=False)
        self.assertEqual(len(c.tags), 3)


class NotNone(unittest.TestCase):
    def test_greeting(self):
        self.assertEqual(check("Good morning! Your standup is at ten.").added, ["warmly"])

    def test_bad_news(self):
        c = check("Opened it. I couldn't send the mail, the site timed out.")
        self.assertEqual(c.added, ["gently"])
        self.assertIn("[gently] I couldn't", c.text)

    def test_a_turn_gets_a_pause(self):
        self.assertIn("[short pause] But", check("The build passed. But two tests were skipped.").text)

    def test_plain_and_short_lines_stay_plain(self):
        for line in ("Done.", "Yes?", "Playing Kishore Kumar - Intaha Ho Gai Intezar Ki."):
            self.assertEqual(check(line).text, line)

    def test_a_tagged_reply_gets_nothing_added(self):
        self.assertEqual(check("[emphasis] Friday. Sorry it failed.").added, [])

    def test_deterministic_so_the_voice_cache_hits(self):
        line = "Hey, I couldn't find that file. But I found a similar one."
        self.assertEqual(check(line).text, check(line).text)

    def test_local_voice_gets_nothing_added(self):
        self.assertEqual(check("Good morning! Ready?", add=False).added, [])

    def test_a_closing_tag_moves_before_the_last_sentence(self):
        self.assertEqual(check("Nice. That was close [chuckles]", add=False).text, "Nice. [chuckling] That was close")


class TheRecord(unittest.TestCase):
    def test_report_counts_use_and_performance(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "delivery.jsonl"
            record(path, check("Good morning! Your standup is at ten."), "fish", "streamed")
            record(path, check("[laughs] Fair point, really.", add=False), "local", "fish did not deliver")
            record(path, check("Done."), "fish", "cached")
            rows = [json.loads(l) for l in path.read_text().splitlines()]
            self.assertEqual(len(rows), 3)
            text = report(path)
            self.assertIn("3 spoken lines", text)
            self.assertIn("lost to local voice       1", text)
            self.assertIn("added by the check       1", text)

    def test_empty_report(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("No spoken lines", report(Path(d) / "none.jsonl"))


if __name__ == "__main__":
    unittest.main()
