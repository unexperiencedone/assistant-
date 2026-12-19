"""Questions a job needs answered: asked once, answered by voice, click, key or nobody.

Only the reading of a reply and the service's rules are tested here; the panel is
React and the voice is the controller's say(), both stubbed.
"""

from __future__ import annotations

import threading
import time
import unittest

from assistant.clarify import ClarifyService, Option, Question, interpret, spoken
from assistant.events import EventBus

DB = ["Postgres: the one we already run", "SQLite: one file, no server", "SQLite in memory: for tests only"]


def question(**kw) -> Question:
    return Question("Which database?", DB, **kw)


class Reading(unittest.TestCase):
    def check(self, said: str, expect: str | None, kind: str = "answer", **kw) -> None:
        got, answer = interpret(question(**kw), said)
        self.assertEqual(got, kind, said)
        if expect is not None:
            self.assertEqual(answer.choices[0] if answer.choices else answer.other, expect, said)

    def test_numbers_ordinals_and_letters(self) -> None:
        self.check("two", "SQLite")
        self.check("the second one", "SQLite")
        self.check("number 3", "SQLite in memory")
        self.check("option b", "SQLite")
        self.check("the last one", "SQLite in memory")

    def test_sound_alikes_are_not_options(self) -> None:
        """'go for the second' must not pick option four (no option four) or one ('a')."""
        self.check("go for the second", "SQLite")

    def test_a_label_said_outright_longest_first(self) -> None:
        self.check("let's use postgres", "Postgres")
        self.check("sqlite in memory please", "SQLite in memory")

    def test_the_recommendation(self) -> None:
        self.check("whatever you think", "Postgres")
        self.check("you decide", "Postgres")

    def test_repeat_and_cancel(self) -> None:
        for said in ("say the options again", "repeat that", "what were the options", "sorry, didn't catch that"):
            self.assertEqual(interpret(question(), said)[0], "repeat", said)
        self.assertEqual(interpret(question(), "never mind")[0], "cancel")

    def test_own_words_are_other_unless_not_allowed(self) -> None:
        self.check("use mongo instead", "use mongo instead")
        self.assertEqual(interpret(question(allow_other=False), "use mongo instead")[0], "unclear")

    def test_yes_and_no_against_yes_no_options(self) -> None:
        q = Question("Delete the build folder?", ["Yes: delete it", "No: keep it"])
        self.assertEqual(interpret(q, "yeah")[1].choices, ["Yes"])
        self.assertEqual(interpret(q, "nope")[1].choices, ["No"])

    def test_multi(self) -> None:
        self.assertEqual(interpret(question(multi=True), "one and three")[1].choices, ["Postgres", "SQLite in memory"])

    def test_spoken_is_only_the_question(self) -> None:
        line = spoken(question())
        self.assertTrue(line.endswith("?"))      # keeps the mic open for the reply
        for option in question().options:
            self.assertNotIn(option.label, line)
        self.assertEqual(spoken(Question("Delete the build folder, yes or no?", ["Yes", "No"])),
                         "Delete the build folder?")
        self.assertEqual(spoken(Question("Which port: 8000 or 9000?", ["8000", "9000"])), "Which port?")
        self.assertEqual(question().options[1], Option("SQLite", "one file, no server"))


class Service(unittest.TestCase):
    def setUp(self) -> None:
        self.said: list[str] = []
        self.shown = 0
        self.playing = False

        def show():
            self.shown += 1

        self.service = ClarifyService(EventBus(), say=self.said.append, attended=lambda: True,
                                      media_playing=lambda: self.playing, show=show)

    def ask_in_background(self, **kw) -> dict:
        box: dict = {}

        def run():
            box["question"], box["answer"] = self.service.ask("Which database?", DB, **kw)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        box["thread"] = thread
        for _ in range(100):
            if self.service.live_question() is not None:
                break
            time.sleep(0.01)
        return box

    def test_click_answers_and_unblocks_the_job(self) -> None:
        box = self.ask_in_background()
        qid = self.service.current()["id"]
        self.assertEqual(self.shown, 1)
        self.assertTrue(self.said[0].startswith("Which database?"))
        ok, said = self.service.answer(qid, [2])
        box["thread"].join(2)
        self.assertTrue(ok)
        self.assertEqual(box["answer"].choices, ["SQLite"])
        self.assertEqual(box["answer"].for_model(box["question"]), "The user chose: SQLite")
        self.assertIsNone(self.service.current())

    def test_voice_answers_and_repeat_reads_it_again(self) -> None:
        box = self.ask_in_background()
        self.assertEqual(self.service.hear("say the options again"), "")
        self.assertEqual(self.said[-1], "One, Postgres. Two, SQLite. Three, SQLite in memory.")   # asked for by name
        self.assertEqual(self.service.hear("repeat that"), "")
        self.assertEqual(self.said[-1], "Which database?")     # the question alone
        self.assertEqual(self.service.hear("the first one"), "Got it: Postgres.")
        box["thread"].join(2)
        self.assertEqual(box["answer"].how, "voice")

    def test_nothing_live_means_hear_ignores_it(self) -> None:
        self.assertIsNone(self.service.hear("the first one"))

    def test_timeout_takes_the_recommended_option(self) -> None:
        box = self.ask_in_background(timeout=0.2)
        box["thread"].join(3)
        self.assertTrue(box["answer"].by_default)
        self.assertEqual(box["answer"].choices, ["Postgres"])
        self.assertIn("No answer, so I went with Postgres.", self.said)

    def test_a_risky_question_is_never_decided_by_the_clock(self) -> None:
        box = self.ask_in_background(timeout=0.2, risky=True)
        box["thread"].join(3)
        self.assertTrue(box["answer"].stopped)
        self.assertEqual(box["answer"].choices, [])
        self.assertIn("Stop here", box["answer"].for_model(box["question"]))

    def test_media_playing_means_the_panel_only(self) -> None:
        self.playing = True
        box = self.ask_in_background()
        self.assertEqual(self.said, [])
        self.assertEqual(self.shown, 1)
        self.service.answer(self.service.current()["id"], [1])
        box["thread"].join(2)

    def test_questions_queue_and_each_clock_starts_when_it_is_live(self) -> None:
        first = self.ask_in_background()
        second: dict = {}
        thread = threading.Thread(target=lambda: second.update(zip(("question", "answer"), self.service.ask(
            "Which port?", ["8000: the default", "9000: free here"], timeout=30))), daemon=True)
        thread.start()
        time.sleep(0.1)
        self.assertEqual(self.service.waiting(), 1)
        self.service.answer(self.service.current()["id"], [1])
        first["thread"].join(2)
        time.sleep(0.1)
        self.assertEqual(self.service.current()["text"], "Which port?")
        self.service.hear("two")
        thread.join(2)
        self.assertEqual(second["answer"].choices, ["9000"])

    def test_an_answer_to_an_old_question_is_refused(self) -> None:
        self.assertEqual(self.service.answer("nope", [1]), (False, "That question has already been answered."))


class Channels(unittest.TestCase):
    def test_needs_you_lists_it_and_acts_on_it(self) -> None:
        from assistant.inbox import InboxService

        bus = EventBus()
        service = ClarifyService(bus)
        inbox = InboxService(bus)
        inbox.clarify = service
        box: dict = {}
        thread = threading.Thread(target=lambda: box.update(answer=service.ask("Which database?", DB)[1]), daemon=True)
        thread.start()
        time.sleep(0.1)
        item = inbox.items()[0]
        self.assertEqual(item["kind"], "question")
        self.assertEqual([a["label"] for a in item["actions"]], ["Postgres", "SQLite", "SQLite in memory", "Don't ask"])
        ok, _ = inbox.act(item["id"], "opt:3")
        thread.join(2)
        self.assertTrue(ok)
        self.assertEqual(box["answer"].choices, ["SQLite in memory"])

    def test_the_tool_asks_and_reports_in_words(self) -> None:
        from assistant.agents import tools

        service = ClarifyService(EventBus())
        ctx = tools.ToolContext(clarify=service)
        box: dict = {}
        thread = threading.Thread(target=lambda: box.update(r=tools.ask_user(ctx, "Which database?", DB)), daemon=True)
        thread.start()
        time.sleep(0.1)
        service.hear("use mongo")
        thread.join(2)
        self.assertEqual(box["r"], "The user answered in their own words: use mongo")
        self.assertIn("ask_user", [s["function"]["name"] for s in tools.schemas(ctx)])
        self.assertNotIn("ask_user", [s["function"]["name"] for s in tools.schemas(tools.ToolContext())])


if __name__ == "__main__":
    unittest.main()
