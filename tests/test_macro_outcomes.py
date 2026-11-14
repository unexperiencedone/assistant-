"""Every automation proves it finished (roadmap B1): verified, unverified, or failed."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant.automation import outcome, review
from assistant.automation.macros import Macro, MacroRunner, load_macros
from assistant.controller import handover_prompt
from assistant.events import EventBus

OPEN = {"do": "open", "app": "spotify"}
CHECK = {"do": "wait_window", "title": "exe:spotify", "timeout": 0}
SAY = {"do": "say", "text": "Spotify is open."}


def runner():
    said, done = [], []
    bus = EventBus()
    bus.subscribe("macro_done", lambda e: done.append(e.data))
    r = MacroRunner(bus, open_app=lambda name: True, say=said.append)
    return r, said, done


def macro(steps, name="Open Spotify", **kw):
    return Macro(name, "", ["open spotify"], steps, Path(f"/tmp/{name.replace(' ', '_').lower()}.toml"), **kw)


class Verified(unittest.TestCase):
    def test_a_check_that_passes_after_the_action_is_verified(self):
        r, said, done = runner()
        with mock.patch("assistant.automation.desktop.find_window", return_value=mock.Mock()):
            ok, summary = r._run(macro([OPEN, CHECK, SAY]), {})
        self.assertTrue(ok)
        self.assertEqual(r.last_outcome.state, outcome.VERIFIED)
        self.assertEqual(said, ["Spotify is open."])
        self.assertEqual(done[-1]["state"], "verified")

    def test_without_the_check_it_is_unverified_and_says_so(self):
        r, said, done = runner()
        r._run(macro([OPEN, SAY]), {})
        self.assertEqual(r.last_outcome.state, outcome.UNVERIFIED)
        self.assertEqual(len(said), 1)
        self.assertEqual(said[0], "I opened spotify, but I couldn't check that it worked.")
        self.assertNotIn("Spotify is open", said[0])
        self.assertIn("nothing checked the result", done[-1]["text"])

    def test_an_automation_that_changes_nothing_needs_no_check(self):
        r, said, _done = runner()
        r._run(macro([{"do": "say", "text": "Hello."}], name="Hello"), {})
        self.assertEqual(r.last_outcome.state, outcome.VERIFIED)
        self.assertEqual(said, ["Hello."])

    def test_a_media_key_with_expect_checks_itself(self):
        r, _said, _done = runner()
        states = iter([{"status": "Paused", "title": "A"}, {"status": "Playing", "title": "A"}])
        with mock.patch("assistant.automation.desktop.press_vk"), \
             mock.patch("assistant.automation.macros.media_state", side_effect=lambda: {"status": "Paused", "title": "A"}), \
             mock.patch("assistant.automation.outcome.media_state", side_effect=lambda: next(states)), \
             mock.patch("assistant.automation.outcome.sys.platform", "linux"):
            r._run(macro([{"do": "media", "key": "play_pause", "expect": "playing"}], name="Resume"), {})
        self.assertEqual(r.last_outcome.state, outcome.VERIFIED)

    def test_a_media_key_that_changes_nothing_fails(self):
        r, said, done = runner()
        with mock.patch("assistant.automation.desktop.press_vk"), \
             mock.patch("assistant.automation.macros.media_state", return_value={"status": "Paused"}), \
             mock.patch("assistant.automation.outcome.media_state", return_value={"status": "Paused"}), \
             mock.patch("assistant.automation.outcome.sys.platform", "linux"):
            ok, _summary = r._run(macro([{"do": "media", "key": "play_pause", "expect": "playing", "timeout": 0.3}],
                                        name="Resume"), {})
        self.assertFalse(ok)
        self.assertIn("did not become playing", done[-1]["error"])


class FailedAndRescued(unittest.TestCase):
    def test_a_failed_step_with_a_fallback_ends_verified_through_it(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "first.toml").write_text('name = "First"\nphrases = ["go"]\nfallback = "second"\n'
                                                  '[[steps]]\ndo = "open"\napp = "missing"\n')
            Path(folder, "second.toml").write_text('name = "Second"\nphrases = ["go two"]\n'
                                                   '[[steps]]\ndo = "open"\napp = "spotify"\n'
                                                   '[[steps]]\ndo = "wait_window"\ntitle = "exe:spotify"\ntimeout = 0\n')
            first = next(m for m in load_macros(Path(folder)) if m.name == "First")
            said, done = [], []
            bus = EventBus()
            bus.subscribe("macro_done", lambda e: done.append(e.data))
            r = MacroRunner(bus, open_app=lambda name: name == "spotify", say=said.append)
            with mock.patch("assistant.automation.desktop.find_window", return_value=mock.Mock()):
                ok, _summary = r._run(first, {})
        self.assertTrue(ok)
        self.assertEqual((r.last_outcome.name, r.last_outcome.state), ("Second", outcome.VERIFIED))

    def test_the_agent_is_told_what_happened_and_what_done_looks_like(self):
        r, _said, done = runner()
        steps = [OPEN, {"do": "click", "window": "exe:spotify", "name": "Play"}, CHECK]
        with mock.patch("assistant.automation.desktop.click", side_effect=RuntimeError("no control named Play")):
            r._run(macro(steps, done="Spotify's title shows a track name"), {"query": "tum hi ho"})
        data = done[-1]
        prompt = handover_prompt("play tum hi ho", "Open Spotify", data)
        self.assertIn("1. Open spotify", prompt)
        self.assertIn("query = tum hi ho", prompt)
        self.assertIn("no control named Play", prompt)
        self.assertIn("Finished means: Spotify's title shows a track name.", prompt)


class TheReview(unittest.TestCase):
    def test_a_proposal_that_never_looks_is_refused(self):
        text = 'name = "x"\nphrases = ["open the thing"]\n[[steps]]\ndo = "open"\ntarget = "x"\n'
        self.assertTrue(any("checks the result" in p for p in review.problems(text)))
        self.assertFalse(any("checks the result" in p for p in review.problems(
            text + '[[steps]]\ndo = "wait_window"\ntitle = "x"\n')))

    def test_an_optional_check_does_not_count(self):
        steps = [OPEN, {**CHECK, "optional": True}]
        self.assertFalse(outcome.proves_itself(steps))


if __name__ == "__main__":
    unittest.main()
