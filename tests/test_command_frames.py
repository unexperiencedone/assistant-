"""Commands by meaning: the catalogue, the rules, the model's answers checked, the runner."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant import commands
from assistant.automation.macros import load_all
from assistant.commands.catalogue import CatalogueError, parse_catalogue
from assistant.commands.migrate import merge
from assistant.commands.model import validate

CAT = commands.load()
SITES = {"news": "https://www.bbc.com/news", "finance": "https://www.google.com/finance"}


def frame(said):
    return commands.parse(said, CAT, SITES)


class TheCatalogue(unittest.TestCase):
    def test_every_example_parses_to_its_own_action(self):
        for action in CAT.actions.values():
            for example in action.examples:
                f = frame(example)
                self.assertIsNotNone(f, example)
                self.assertEqual(f.action, action.name, example)

    def test_every_executor_it_names_exists(self):
        from assistant.commands.run import FrameRunner, VOICE_LOCALS
        from assistant.controller import Controller

        stems = {m.path.stem for m in load_all(Path("automations"))}
        for action in CAT.actions.values():
            for target in [action.run, *(t for table in action.run_by.values() for t in table.values())]:
                kind, _, name = target.partition(":")
                if kind == "automation":
                    self.assertIn(name, stems, action.name)
                elif kind == "intent":
                    self.assertTrue(hasattr(Controller, f"_intent_{name}"), action.name)
                elif kind == "local":
                    self.assertTrue(name in VOICE_LOCALS or hasattr(FrameRunner, f"_local_{name}"), action.name)

    def test_a_form_with_an_undeclared_slot_is_refused(self):
        with self.assertRaises(CatalogueError):
            parse_catalogue({"x": {"y": {"forms": ["do {thing}"], "run": "agent"}}})
        with self.assertRaises(CatalogueError):
            parse_catalogue({"x": {"y": {"run": "telepathy:z"}}})


# Ten ways each family is said, as the owner says it: (sentence, action, the slots that must be there).
REWORDINGS = {
    "media": [("put arijit on spotify", "media.play", {"query": "arijit", "service": "spotify"}),
              ("spotify play arijit singh", "media.play", {"query": "arijit singh"}),
              ("arijit singh laga do", "media.play", {"query": "arijit singh"}),
              ("i want to listen to coldplay", "media.play", {"query": "coldplay"}),
              ("play kesariya on yt music", "media.play", {"service": "yt music"}),
              ("play", "media.resume", {}), ("gaana band karo", "media.pause", {}),
              ("make it louder", "media.volume", {"direction": "up"}),
              ("turn shuffle off", "media.shuffle", {"state": "off"}),
              ("put this song on repeat", "media.repeat", {"mode": "one"})],
    "apps": [("fire up spotify", "apps.open", {"target": "spotify"}), ("launch the calculator", "apps.open", {}),
             ("spotify kholo", "apps.open", {"target": "spotify"}), ("start up vs code", "apps.open", {}),
             ("run the terminal", "apps.open", {}), ("minimise chrome", "apps.minimise", {"app": "chrome"}),
             ("minimize spotify", "apps.minimise", {}), ("hide firefox", "apps.minimise", {}),
             ("bring up the task panel", "nova.show_window", {"which": "task panel"}),
             ("put away the orb", "nova.hide_window", {"which": "orb"})],
    "web": [("go to github.com", "web.open", {"site": "github.com"}), ("open the news", "web.open", {"site": "news"}),
            ("pull up finance", "web.open", {"site": "finance"}), ("visit the bbc website", "web.open", {"site": "bbc"}),
            ("take me to wikipedia.org", "web.open", {}), ("google best biryani in delhi", "web.search", {"engine": "web"}),
            ("search wikipedia for black holes", "web.search", {"engine": "wikipedia"}),
            ("look up rust lifetimes on youtube", "web.search", {"engine": "youtube"}),
            ("wikipedia alan turing", "web.search", {"engine": "wikipedia"}), ("summarise this page", "web.read_page", {})],
    "files": [("locate my resume", "files.find", {}), ("look for the invoice pdf", "files.find", {}),
              ("resume kahan hai", "files.find", {"target": "resume"}), ("where's the tax folder", "files.find", {}),
              ("find the lease agreement", "files.find", {}),
              ("check downloads for duplicates", "files.duplicates", {"where": "downloads"}),
              ("find duplicate files in documents", "files.duplicates", {}), ("find duplicates", "files.duplicates", {}),
              ("show it in files", "files.reveal", {}), ("open its folder", "files.reveal", {})],
    "system": [("check my laptop", "system.health", {}), ("battery level", "system.health", {}),
               ("why is everything slow", "system.health", {}), ("is my laptop overheating", "system.health", {}),
               ("any notifications", "system.notifications", {}), ("anything new", "system.notifications", {}),
               ("open bluetooth settings", "system.settings", {"page": "bluetooth"}),
               ("wifi settings", "system.settings", {"page": "wifi"}),
               ("go to display settings", "system.settings", {"page": "display"}),
               ("open the wallpaper settings", "system.settings", {"page": "background"})],
    "phone": [("torch on", "phone.torch", {"state": "on"}), ("switch off the torch", "phone.torch", {"state": "off"}),
              ("i can't find my phone", "phone.find", {}), ("mera phone kahan hai", "phone.find", {}),
              ("is my phone charged", "phone.battery", {}), ("give a call to mom", "phone.call", {"name": "mom"}),
              ("rahul ko call karo", "phone.call", {"name": "rahul"}),
              ("send a text to mom saying running late", "phone.text", {"name": "mom", "body": "running late"}),
              ("tell rahul that i'm on my way", "phone.text", {"name": "rahul"}),
              ("push buy milk to my phone", "phone.notify", {"body": "buy milk"})],
    "time": [("kitne baje hai", "time.now", {}), ("tell me the time", "time.now", {}), ("aaj kya date hai", "time.date", {}),
             ("what day is it", "time.date", {}), ("am i free tomorrow", "time.schedule", {"day": "tomorrow"}),
             ("kal ka schedule", "time.schedule", {"day": "tomorrow"}), ("any meetings today", "time.schedule", {"day": "today"}),
             ("what's my day like", "time.schedule", {"day": "today"}),
             ("remind me to call the bank at 5", "time.remind", {}),
             ("set a reminder for the standup tomorrow at 10", "time.remind", {})],
    "memory": [("keep this in mind", "memory.remember", {}), ("note this down", "memory.remember", {}),
               ("yaad rakhna", "memory.remember", {}), ("remember this as the venue shortlist", "memory.remember", {}),
               ("do you remember the venue", "memory.recall", {"query": "the venue"}),
               ("what did we decide about the logo", "memory.recall", {}), ("recall the wifi password hint", "memory.recall", {}),
               ("stop suggesting things", "memory.pause", {}), ("no more suggestions", "memory.pause", {}),
               ("mute suggestions", "memory.pause", {})],
    "mail": [("any important emails", "mail.check", {}), ("scan my inbox", "mail.check", {}), ("sort my mail", "mail.check", {}),
             ("check gmail", "mail.check", {}), ("do i have new emails", "mail.check", {}),
             ("mail check karo", "mail.check", {}), ("triage my inbox", "mail.check", {}),
             ("any mail from rahul", "mail.read_from", {"person": "rahul"}),
             ("did priya reply", "mail.read_from", {"person": "priya"}),
             ("read the latest mail from hdfc", "mail.read_from", {"person": "hdfc"})],
    "info": [("will it rain tomorrow", "info.weather", {"when": "tomorrow"}), ("mausam kaisa hai", "info.weather", {}),
             ("weather in pune", "info.weather", {"place": "pune"}), ("what's in the news", "info.news", {}),
             ("aaj ki news", "info.news", {}), ("finance news", "info.news", {"topic": "finance"}),
             ("any news on the election", "info.news", {"topic": "election"}), ("khabar sunao", "info.news", {}),
             ("how's the sensex", "info.markets", {}), ("market update", "info.markets", {})],
    "nova": [("be quiet", "nova.stop", {}), ("bas", "nova.stop", {}), ("stop working on it", "nova.cancel", {}),
             ("drop the task", "nova.cancel", {}), ("kitna hua", "nova.status", {}), ("is it done", "nova.status", {}),
             ("switch to groq", "nova.switch_brain", {"backend": "groq"}),
             ("use claude code", "nova.switch_brain", {"backend": "claude"}), ("start over", "nova.new_session", {}),
             ("goodbye", "nova.quit", {})],
    "work": [("research the best budget laptops", "work.research", {}), ("dig into vector databases", "work.research", {}),
             ("write a report on solar panels", "work.research", {}), ("draft a cover letter for the internship", "work.write", {}),
             ("write me a poem about rain", "work.write", {}), ("debug the login page", "work.code", {}),
             ("refactor the mail module", "work.code", {}), ("plan my trip to goa", "work.plan", {}),
             ("share nova on linkedin", "work.post", {"project": "nova"}),
             ("write a linkedin post about drishtikon", "work.post", {"project": "drishtikon"})],
}


class TenWaysPerFamily(unittest.TestCase):
    def test_each_rewording_reaches_its_action(self):
        for family, lines in REWORDINGS.items():
            self.assertGreaterEqual(len(lines), 10, family)
            for said, action, slots in lines:
                f = frame(said)
                self.assertIsNotNone(f, said)
                self.assertEqual(f.action, action, said)
                for key, value in slots.items():
                    self.assertEqual(f.slots.get(key), value, f"{said}: {key}")


class WhatMustNotBecomeACommand(unittest.TestCase):
    def test_conversation_and_complaints(self):
        for said in ("no i want you to understand that you havent tell me proper news", "close all the tabs related to news",
                     "listen to me", "more", "lower", "rahul", "mom", "repeat it", "start", "continue", "salt and pepper",
                     "on", "off", "tell me that again"):
            f = frame(said)
            self.assertIsNone(f, f"{said} -> {f and f.action}")


class TheModelIsAPointerNotASource(unittest.TestCase):
    def test_an_unknown_action_is_rejected(self):
        reading = validate({"kind": "act", "action": "media.teleport", "slots": {}, "confidence": 0.9}, "beam me up", CAT)
        self.assertEqual(reading.kind, "act")
        self.assertIsNone(reading.frame)

    def test_an_invented_slot_or_unsaid_words_are_rejected(self):
        self.assertIsNone(validate({"kind": "act", "action": "media.play", "slots": {"mood": "calm"}, "confidence": 0.9},
                                   "play something calm", CAT).frame)
        self.assertIsNone(validate({"kind": "act", "action": "media.play", "slots": {"query": "tum hi ho"}, "confidence": 0.9},
                                   "play the brain freeze song", CAT).frame)

    def test_a_good_reading_becomes_a_frame(self):
        reading = validate({"kind": "act", "action": "media.play", "slots": {"query": "brain freeze", "service": "YouTube"},
                            "confidence": 0.8}, "can you get brain freeze going on youtube", CAT)
        self.assertEqual((reading.frame.action, reading.frame.slots["service"]), ("media.play", "youtube"))

    def test_a_bare_name_never_becomes_a_call(self):
        reading = validate({"kind": "act", "action": "phone.call", "slots": {"name": "rahul"}, "confidence": 0.95},
                           "rahul", CAT)
        self.assertIsNone(reading.frame)

    def test_talk_is_talk(self):
        self.assertEqual(validate({"kind": "talk", "confidence": 0.8}, "that's wild", CAT).kind, "talk")


class OneJobOneName(unittest.TestCase):
    def test_the_three_gmail_task_types_are_one(self):
        names = {CAT.canonical_task(t) for t in ("check_gmail_important", "scan_gmail_important", "gmail_triage")}
        self.assertEqual(names, {"mail_check"})
        from assistant.automation.promotion import PromotionStore

        with tempfile.TemporaryDirectory() as folder:
            store = PromotionStore(Path(folder) / "t.json", auto_after=3)
            for said in ("play_song", "play_music", "play_random_youtube"):
                decision = store.record(said, "play something", 0, 1)
            self.assertEqual(decision, "auto")        # three names, one job: the third repeat
            self.assertEqual(store.record("brand_new_thing", "x", 0, 1), "none")

    def test_merging_adds_the_counts_up(self):
        data = {"check_gmail_important": {"count": 3, "total_cost_usd": 1.0, "total_turns": 4, "last_seen": 5},
                "scan_gmail_important": {"count": 3, "total_cost_usd": 0.5, "total_turns": 2, "last_seen": 9,
                                         "last_utterance": "scan my inbox"},
                "gmail_triage": {"count": 1, "promoted": True, "last_seen": 1},
                "unrelated": {"count": 1}}
        merged = merge(data, CAT)
        self.assertEqual(merged["mail_check"]["count"], 7)
        self.assertTrue(merged["mail_check"]["promoted"])
        self.assertEqual(merged["mail_check"]["last_utterance"], "scan my inbox")
        self.assertIn("unrelated", merged)

    def test_migration_keeps_a_backup_and_is_idempotent(self):
        from assistant.commands.migrate import migrate

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "task_frequency.json"
            path.write_text(json.dumps({"play_song": {"count": 2}, "play_music": {"count": 1}}))
            self.assertEqual(migrate(path, CAT), (2, 1))
            self.assertEqual(migrate(path, CAT), (1, 1))
            self.assertTrue((Path(folder) / "task_frequency.before-frames.json").exists())


def controller():
    from assistant.agent_runner import AgentRunner
    from assistant.controller import Controller
    from assistant.events import EventBus
    from assistant.planning import Plan

    bus, plan = EventBus(), Plan()
    routes, said = [], []
    bus.subscribe("route", lambda e: routes.append(e.data))
    speaker = SimpleNamespace(say=lambda *a, **k: None, is_busy=False, last_active_at=0.0)
    runner = AgentRunner(bus, plan, speaker, on_finished=lambda *a: None, max_parallel=2)
    runner.start = lambda *a, **k: "t1"
    agent = SimpleNamespace(name="groq", label="Groq", is_available=lambda: True, spawn=lambda: agent,
                            carry=lambda r: None, talk="")
    registry = SimpleNamespace(current=agent, current_name="groq", backends={"groq": agent})
    settings = SimpleNamespace(
        assistant=SimpleNamespace(filler_after_seconds=30, wake_word="nova", follow_up="questions", follow_up_seconds=8),
        commands=SimpleNamespace(enabled=True, path="commands.toml", model=False, sites=SITES), base_dir=Path("."))
    macro = SimpleNamespace(name="Spotify", path=Path("automations/play_song.toml"), _clean=lambda v: v, phrases=["play {query}"])
    automations = mock.Mock(); automations.match.return_value = None; automations.macros = [macro]
    automations.corpus.return_value = []
    automations.start.return_value = True
    c = Controller(settings, bus, speaker, registry, plan, runner, request_quit=lambda: None,
                   show_canvas=lambda: True, automations=automations)
    c.say = lambda text, *a, **k: said.append(text)
    return c, routes, said, automations


class TheRunner(unittest.TestCase):
    def test_a_new_wording_runs_the_existing_automation_with_its_values(self):
        c, routes, _said, automations = controller()
        c.handle("arijit singh laga do", "keyboard")
        macro, params, _text = automations.start.call_args[0]
        self.assertEqual(macro.path.stem, "play_song")
        self.assertEqual(params["query"], "arijit singh")
        self.assertEqual(routes[-1]["route"], "frame")

    def test_a_call_goes_through_the_handler_that_asks_first(self):
        c, _routes, _said, _a = controller()
        c._intent_phone_call_name = mock.Mock()
        c.handle("give a call to mom", "keyboard")
        c._intent_phone_call_name.assert_called_once_with("give a call to mom", name="mom")

    def test_agent_work_is_dispatched_with_what_was_understood(self):
        c, _routes, _said, _a = controller()
        c.dispatch = mock.Mock()
        c.handle("dig into vector databases", "keyboard")
        c.dispatch.assert_called_once()
        self.assertEqual(c.dispatch.call_args.kwargs["label"], "Research vector databases")


if __name__ == "__main__":
    unittest.main()
