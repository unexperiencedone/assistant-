"""Was that said to Nova? The four questions dropped on 2026-11-10, and the call that must stay ignored."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant import addressing
from assistant.intents import match_intent

DROPPED = ("Are you connected to the internet?",
           "Noa, are you connected to the internet?",
           "Do you understand my voice?",
           "and then who I am talking to if it is not for you.")


def make(trusted=True, log=None):
    from assistant.agent_runner import AgentRunner
    from assistant.controller import Controller
    from assistant.events import EventBus
    from assistant.planning import Plan

    bus, plan = EventBus(), Plan()
    heard, shown = [], []
    bus.subscribe("heard", lambda e: heard.append(e.data))
    bus.subscribe("transcript", lambda e: shown.append(e.data["text"]))
    speaker = SimpleNamespace(say=lambda *a, **k: None, is_busy=False, last_active_at=0.0)
    runner = AgentRunner(bus, plan, speaker, on_finished=lambda *a: None, max_parallel=2)
    runner.start = lambda *a, **k: "t1"
    agent = SimpleNamespace(name="groq", label="Groq", is_available=lambda: True, spawn=lambda: agent,
                            carry=lambda r: None, talk="")
    registry = SimpleNamespace(current=agent, current_name="groq", backends={"groq": agent})
    settings = SimpleNamespace(
        assistant=SimpleNamespace(filler_after_seconds=30, wake_word="nova", follow_up="questions",
                                  follow_up_seconds=8, wake_word_optional=True, wake_aliases=["noah"],
                                  addressing_log=str(log) if log else ""),
        base_dir=Path("."))
    automations = mock.Mock(); automations.match.return_value = None; automations.macros = []; automations.corpus.return_value = []
    voice = SimpleNamespace(enrolled=True, enforce=True, last_score=0.61, last_at=time.time()) if trusted else None
    c = Controller(settings, bus, speaker, registry, plan, runner, request_quit=lambda: None,
                   show_canvas=lambda: True, automations=automations, voice_id=voice)
    c._classifier_key = lambda: ""        # offline: the rules decide, or the lean does
    return c, heard, shown


class TheDroppedQuestions(unittest.TestCase):
    def test_each_is_taken_when_no_other_conversation_is_going(self):
        for said in DROPPED:
            c, heard, shown = make()
            c.handle(said, "voice")
            self.assertTrue(shown, said)
            self.assertFalse(heard, said)

    def test_the_same_questions_are_left_alone_during_a_call(self):
        c, heard, shown = make()
        for chatter in ("yeah i'll be there by six", "the venue fell through", "she said maybe on sunday"):
            c.handle(chatter, "voice")
        self.assertEqual(len(heard), 3)
        for said in ("Are you connected to the internet?", "Do you understand my voice?"):
            c.handle(said, "voice")
        self.assertEqual(shown, [])
        self.assertEqual(heard[-1]["reason"], "not for me")


class AMisheardName(unittest.TestCase):
    def test_noa_from_the_owner_counts(self):
        c, _heard, shown = make()
        c.handle("noa what time is it", "voice")
        self.assertEqual(shown[0], "what time is it")

    def test_noa_from_a_stranger_does_not(self):
        c, heard, shown = make(trusted=False)
        c.handle("noa what time is it", "voice")
        self.assertEqual(shown, [])
        self.assertEqual(heard[-1]["reason"], "no wake word")

    def test_one_letter_off_at_either_end_only(self):
        self.assertEqual(addressing.misheard_name("what time is it novo", "nova"), (True, "what time is it"))
        self.assertFalse(addressing.misheard_name("tell noa the plan changed", "nova")[0])
        self.assertFalse(addressing.misheard_name("nora is coming over", "nova")[0])
        self.assertFalse(addressing.misheard_name("no it is fine", "nova")[0])


class ThatWasForYou(unittest.TestCase):
    def test_the_phrases(self):
        for said in ("that was for you", "I was talking to you", "I'm talking to you", "yes you", "I meant you"):
            self.assertEqual(getattr(match_intent(said), "name", None), "that_was_for_you", said)
        for said in ("yes you can", "I was talking to you about the budget"):
            self.assertNotEqual(getattr(match_intent(said), "name", None), "that_was_for_you", said)

    def test_it_brings_back_the_last_dropped_sentence_once(self):
        c, heard, shown = make()
        c.handle("yeah i'll call you back after dinner", "voice")
        self.assertTrue(heard[-1]["recoverable"])
        c.handle("that was for you", "voice")
        self.assertEqual(shown.count("yeah i'll call you back after dinner"), 1)   # now handled as a request
        asked = []
        c.say = lambda *a, **k: asked.append("asked again")
        c.handle("that was for you", "voice")
        self.assertEqual(asked, ["asked again"])
        self.assertEqual(shown.count("yeah i'll call you back after dinner"), 1)

    def test_only_within_thirty_seconds(self):
        c, _heard, _shown = make()
        c.handle("yeah i'll call you back after dinner", "voice")
        text, _at, entry = c._last_unaddressed
        c._last_unaddressed = (text, time.time() - 31, entry)
        said = []
        c.say = lambda text, *a, **k: said.append(text)
        c.dispatch = lambda text, **k: said.append("dispatched")
        c.handle("that was for you", "voice")
        self.assertNotIn("dispatched", said)


class TheLog(unittest.TestCase):
    def test_every_decision_is_written_and_a_replay_marks_its_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "addressing.jsonl"
            c, _heard, _shown = make(log=path)
            c.handle("yeah i'll call you back after dinner", "voice")
            c.dispatch = lambda text, **k: None
            c.handle("that was for you", "voice")
            rows = addressing.AddressingLog(path).load()
            rejected = [r for r in rows if r["verdict"] == "rejected"]
            self.assertEqual(len(rejected), 1)
            self.assertTrue(rejected[0]["replayed"])
            self.assertEqual(rejected[0]["voice_score"], 0.61)
            for line in path.read_text().splitlines():
                json.loads(line)


class SideConversation(unittest.TestCase):
    def test_three_in_two_minutes(self):
        now = [1000.0]
        side = addressing.SideConversation(clock=lambda: now[0])
        side.rejected(); side.rejected()
        self.assertFalse(side.under_way())
        side.rejected()
        self.assertTrue(side.under_way())
        now[0] += 121
        self.assertFalse(side.under_way())


if __name__ == "__main__":
    unittest.main()
