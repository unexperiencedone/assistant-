"""The fixes from the 2026-12-05 log: opening what Nova just made, following up on an
instant answer, "yes" to an offer, "AI news", quoted pipes, showing vs pressing."""

from __future__ import annotations

import tempfile
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant import intents, understanding
from assistant.agents import items, tools
from assistant.ambient.news import _topic_pattern
from assistant.controller import Controller
from assistant.driver.policy import Policy, reads_only, split_outside_quotes


class MadeAndOpened(unittest.TestCase):
    def setUp(self) -> None:
        items.clear()
        self.home = Path(tempfile.mkdtemp())
        (self.home / "Downloads" / "STRIVER-DSA-NOTES").mkdir(parents=True)
        (self.home / "DATA" / "plans").mkdir(parents=True)
        (self.home / "DATA" / "plans" / "dsa_roadmap.md").write_text("# plan")
        patcher = mock.patch.object(Path, "home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_clone_names_its_folder(self):
        found = items.from_command("cd ~/Downloads && git clone https://github.com/x/STRIVER-DSA-NOTES.git", "/h")
        self.assertEqual(found, [("made", str(Path("~/Downloads/STRIVER-DSA-NOTES").expanduser()))])

    def test_redirects_mkdir_and_open(self):
        found = items.from_command("mkdir out && echo hi > out/a.txt 2>/dev/null; xdg-open out", "/w")
        self.assertEqual(found, [("made", "/w/out"), ("made", "/w/out/a.txt"), ("opened", "/w/out")])

    def test_on_disk_finds_an_unindexed_folder_by_loose_name(self):
        self.assertEqual(items.on_disk("striver dsa notes", "folder"), self.home / "Downloads" / "STRIVER-DSA-NOTES")
        self.assertEqual(items.on_disk("dsa_roadmap"), self.home / "DATA" / "plans" / "dsa_roadmap.md")
        self.assertIsNone(items.on_disk("STRIVER-DSA-NOTES", "file"))

    def test_open_item_opens_from_disk_when_the_index_misses(self):
        miss = SimpleNamespace(ok=False, hit=None, alternatives=[], message="No confident match for 'x'.")
        ctx = SimpleNamespace(local_system=SimpleNamespace(open=lambda q, kind=None: miss))
        with mock.patch("assistant.system.service.launch") as launch:
            said = tools.open_item(ctx, "STRIVER-DSA-NOTES")
        launch.assert_called_once_with(str(self.home / "Downloads" / "STRIVER-DSA-NOTES"))
        self.assertIn("Opened STRIVER-DSA-NOTES", said)
        self.assertIn("STRIVER-DSA-NOTES", items.spoken_list())

    def test_what_was_made_reaches_the_prompt_newest_first(self):
        items.note("made", "/a/old.md")
        items.note("made", "/a/dsa_roadmap.md", "report 'DSA roadmap'")
        listed = items.spoken_list()
        self.assertLess(listed.index("dsa_roadmap.md"), listed.index("old.md"))
        self.assertIn("open_item", listed)


class AnswersTheBrainNeverSaw(unittest.TestCase):
    def controller(self) -> Controller:
        c = Controller.__new__(Controller)
        c._unseen = deque(maxlen=8)
        return c

    def test_an_instant_answer_is_handed_to_the_next_turn(self):
        c = self.controller()
        c._unseen.extend([("You", "news of india"), ("Nova", "Top 3 right now. NDTV: ..."),
                          ("You", "no open it on chrome")])
        said = c._unseen_since_last_turn("no open it on chrome")
        self.assertIn("Top 3 right now", said)
        self.assertNotIn("open it on chrome", said)
        self.assertEqual(c._unseen_since_last_turn("again"), "")   # once only

    def test_nothing_when_only_the_owner_spoke(self):
        c = self.controller()
        c._unseen.extend([("You", "open the notes")])
        self.assertEqual(c._unseen_since_last_turn("open the notes"), "")


class Understanding(unittest.TestCase):
    def test_yes_to_an_offer_is_a_request(self):
        recent = [("Nova", "I couldn't finish that check. Want me to open the roadmap?")]
        self.assertEqual(understanding.judge("yes", recent, True).kind, understanding.ACT)
        self.assertEqual(understanding.judge("yes", [("Nova", "That's a great song.")], True).kind,
                         understanding.TALK)

    def test_several_lead_in_words_before_a_request(self):
        self.assertEqual(understanding.by_rules("okay now check the requests", True).kind, understanding.ACT)
        self.assertEqual(understanding.by_rules("no open it on chrome", False).kind, understanding.ACT)


class NewsTopics(unittest.TestCase):
    def test_short_topics_are_whole_words(self):
        ai = _topic_pattern("AI")
        self.assertIsNone(ai.search("sonia gandhi said the rally is against"))
        self.assertTrue(ai.search("new ai model ships"))
        self.assertTrue(ai.search("openai and anthropic"))
        self.assertTrue(_topic_pattern("india").search("india wins the series"))


class QuotedPipes(unittest.TestCase):
    def test_a_pipe_inside_quotes_is_not_a_pipeline(self):
        command = r'find ~/DATA -name "*.md" | xargs grep -l -i "dsa\|data structures" 2>/dev/null | head -20'
        self.assertEqual(len(split_outside_quotes(command)), 3)
        self.assertEqual(Policy([], auto=True).check(command, "/home").kind, "run")
        self.assertTrue(reads_only(command))

    def test_a_real_separator_still_splits(self):
        self.assertEqual(split_outside_quotes("grep -E 'a|b' x; rm y"), ["grep -E 'a|b' x", "rm y"])


class ShowIsNotPress(unittest.TestCase):
    def test_show_ring_highlight_point(self):
        for said in ("show me maximize", "ring the maximize button", "highlight close", "no show me close"):
            self.assertEqual(intents.match_intent(said).name, "point_at", said)

    def test_ring_a_person_is_still_a_call(self):
        self.assertEqual(intents.match_intent("ring mom").name, "phone_call_name")


class TodayCard(unittest.TestCase):
    def test_the_card_is_for_a_person(self):
        from assistant.today.service import TodayService

        today = TodayService.__new__(TodayService)
        today.context = lambda: ("[Now: Saturday 5 December 2026, 19:06 (local time), Kanpur | weather (MSN Weather): "
                                 "22°C mostly clear | schedule: nothing set for today or tomorrow]")
        card = today.card()
        self.assertNotIn("[", card)
        self.assertNotIn("local time", card)
        self.assertIn("Nothing scheduled today or tomorrow", card)


if __name__ == "__main__":
    unittest.main()


class NewsInChrome(unittest.TestCase):
    def test_open_news_is_not_a_file_search(self):
        cases = {"open news in chrome": "", "open ai news in chrome": "ai", "open ai news": "ai",
                 "open news about the election in chrome": "the election"}
        for said, topic in cases.items():
            found = intents.match_intent(said)
            self.assertEqual(found.name, "open_news", said)
            self.assertEqual(next((v for v in found.args.values() if v), ""), topic, said)
        self.assertEqual(intents.match_intent("open newsletter.pdf").name, "open_item")

    def controller(self, sites=None) -> tuple[Controller, list, list]:
        c = Controller.__new__(Controller)
        opened, said = [], []
        c._frame_runner = SimpleNamespace(_open_url=lambda url: opened.append(url) or True)
        c._catalogue = lambda: None
        c.command_sites = lambda: sites or {}
        c.say = said.append
        return c, opened, said

    def test_a_topic_is_a_news_search_and_no_topic_the_usual_site(self):
        c, opened, said = self.controller({"news": "https://www.bbc.com/news"})
        c._intent_open_news("open ai news in chrome", topic="ai")
        c._intent_open_news("open news in chrome")
        self.assertIn("news.google.com/search?q=ai", opened[0])
        self.assertEqual(opened[1], "https://www.bbc.com/news")
        self.assertEqual(said[0], "Opening ai news in Chrome.")


class AnswerToABrainsQuestion(unittest.TestCase):
    def controller(self) -> tuple[Controller, list]:
        c = Controller.__new__(Controller)
        sent = []
        c.settings = SimpleNamespace(assistant=SimpleNamespace(wake_word="nova", wake_aliases=()))
        c.bus = SimpleNamespace(log=lambda *a, **k: None)
        c.dispatch = lambda prompt, **kw: sent.append((prompt, kw))
        c._frame_by_rules = lambda said: SimpleNamespace(action="media.pause") if "pause" in said else None
        c.say = lambda text: sent.append(("say", text))
        return c, sent

    def test_the_reply_goes_back_with_the_request(self):
        import time

        c, sent = self.controller()
        self.assertTrue(c._answer_to_agent("AI news", "open the news in chrome",
                                           "Which news site or topic do you want?", time.time()))
        prompt, kw = sent[0]
        self.assertIn("open the news in chrome", prompt)
        self.assertIn("My answer: AI news", prompt)
        self.assertEqual(kw["command"], "open the news in chrome")

    def test_controls_stale_and_long_replies_are_not_answers(self):
        import time

        c, sent = self.controller()
        self.assertFalse(c._answer_to_agent("pause the music", "r", "Which one?", time.time()))
        self.assertFalse(c._answer_to_agent("AI news", "r", "Which one?", time.time() - 600))
        self.assertFalse(c._answer_to_agent("one two three four five six seven eight nine", "r", "Q?", time.time()))
        self.assertEqual(sent, [])
        self.assertTrue(c._answer_to_agent("never mind", "r", "Which one?", time.time()))
        self.assertEqual(sent[0][0], "say")
