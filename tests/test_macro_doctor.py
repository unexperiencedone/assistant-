"""Roadmap B2: `nova macro doctor`, and what the Linux audit added (one player at a time,
playing in the background, apps started with accessibility on, rows read by their labels)."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant import host
from assistant.automation import doctor, outcome
from assistant.automation.macros import Macro, MacroRunner, load_all, load_macros
from assistant.events import EventBus


def write(folder, name, body):
    Path(folder, f"{name}.toml").write_text(body)


CHECKED = '[[steps]]\ndo = "wait_window"\ntitle = "x"\n'


class Static(unittest.TestCase):
    def test_what_linux_cannot_run_is_named(self):
        with tempfile.TemporaryDirectory() as folder:
            write(folder, "a", 'name = "A"\nphrases = ["open the shop thing"]\nfallback = "gone"\n'
                               '[[steps]]\ndo = "open"\ntarget = "spotify:search:{x}"\n'
                               '[[steps]]\ndo = "open"\ntarget = "shell:AppsFolder\\\\Claude"\n'
                               '[[steps]]\ndo = "open"\nprogram = "no-such-program-here"\n' + CHECKED)
            # Linux's rules for links and paths, on whichever system the tests run.
            with mock.patch.object(host, "apps", host.module("apps", "linux"), create=True):
                report = doctor.examine(load_macros(Path(folder)))[0]
        found = " | ".join(report.static)
        self.assertIn("ignores spotify:search", found)
        self.assertIn("Windows path", found)
        self.assertIn("not installed", found)
        self.assertIn("gone.toml doesn't exist", found)

    def test_phrase_shape_is_advice_and_a_missing_check_is_a_problem(self):
        with tempfile.TemporaryDirectory() as folder:
            write(folder, "b", 'name = "B"\nphrases = ["goodnight"]\n[[steps]]\ndo = "open"\ntarget = "x"\n')
            report = doctor.examine(load_macros(Path(folder)))[0]
        self.assertTrue(any("placeholders" in a for a in report.advice))
        self.assertTrue(any("checks the result" in p for p in report.static))
        self.assertFalse(report.clean)

    def test_a_pending_proposal_may_fall_back_to_a_live_file(self):
        with tempfile.TemporaryDirectory() as folder:
            write(folder, "live", 'name = "Live"\nphrases = ["live one now"]\n' + CHECKED)
            Path(folder, "pending").mkdir()
            write(Path(folder, "pending"), "p", 'name = "P"\nphrases = ["pending one now"]\nfallback = "live"\n' + CHECKED)
            report = doctor.examine(load_macros(Path(folder, "pending")))[0]
        self.assertFalse(any("fallback" in p for p in report.static))


class Live(unittest.TestCase):
    def test_prompts_and_the_phone_are_never_run(self):
        live = {m.path.stem: m for m in load_all(Path("automations"))}
        runner = mock.Mock()
        self.assertTrue(doctor.live(live["prompt_claude_app"], runner).startswith("skipped"))
        self.assertTrue(doctor.live(live["phone_goodnight"], runner).startswith("skipped"))
        runner.run.assert_not_called()
        self.assertFalse(doctor._sends(live["play_song"]))      # a search box is not a message


class OnePlayerAtATime(unittest.TestCase):
    def test_every_song_automation_makes_room_first(self):
        runner = MacroRunner(EventBus(), open_app=lambda n: True, say=lambda t: None)
        with mock.patch.object(host.media, "pause_others") as pause:
            runner._run(Macro("YT Music", "", ["x"], [{"do": "say", "text": "hi"}], Path("/tmp/play_on_yt_music.toml")), {})
            runner._run(Macro("Mine", "", ["x"], [{"do": "say", "text": "hi"}], Path("/tmp/mine.toml"), player="spotify"), {})
            runner._run(Macro("Other", "", ["x"], [{"do": "say", "text": "hi"}], Path("/tmp/other.toml")), {})
        self.assertEqual([c.args[0] for c in pause.call_args_list], ["chromium", "spotify"])


class InTheBackground(unittest.TestCase):
    def test_a_new_song_is_proved_by_the_player(self):
        states = iter([{"status": "Paused", "title": "Lecture"}, {"status": "Playing", "title": "Kesariya"}])
        with mock.patch("assistant.automation.outcome.media_state", side_effect=lambda: next(states)):
            self.assertEqual(outcome.media_settled("started", {"status": "Paused", "title": "Lecture"}, 2), "Kesariya")
        self.assertTrue(outcome.is_check({"do": "expect_media"}))


class AppsGetAccessibilityBack(unittest.TestCase):
    def test_novas_own_settings_are_not_passed_on(self):
        from assistant.paths import child_env

        with mock.patch.dict(os.environ, {"GTK_A11Y": "none", "NO_AT_BRIDGE": "1",
                                          "NOVA_SELF_ONLY_ENV": "NO_AT_BRIDGE,GTK_A11Y", "HOME": "/home/x"}):
            env = child_env()
        self.assertNotIn("GTK_A11Y", env)
        self.assertNotIn("NO_AT_BRIDGE", env)
        self.assertNotIn("NOVA_SELF_ONLY_ENV", env)
        self.assertEqual(env["HOME"], "/home/x")

    def test_settings_the_owner_set_himself_are_kept(self):
        from assistant.paths import child_env

        with mock.patch.dict(os.environ, {"GTK_A11Y": "none", "NOVA_SELF_ONLY_ENV": ""}):
            self.assertEqual(child_env().get("GTK_A11Y"), "none")


if __name__ == "__main__":
    unittest.main()


class KeepingAFix(unittest.TestCase):
    """A fix to a live automation is judged on what it changes, not on phrases already in service."""

    def test_a_phrase_the_live_file_already_has_does_not_block_keeping(self):
        from assistant.automation import staging

        live = 'name = "M"\nphrases = ["minimize {app}"]\n[[steps]]\ndo = "minimize"\nwindow = "{app}"\n'
        fix = live + '[[steps]]\ndo = "expect_window"\nwindow = "{app}"\nstate = "minimized"\n'
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "pending").mkdir()
            Path(folder, "minimize_window.toml").write_text(live)
            Path(folder, "pending", "minimize_window.toml").write_text("# PROPOSAL, not live (x). Adds a check.\n" + fix)
            proposal = staging.waiting(Path(folder))[0]
            self.assertTrue(proposal.clean, proposal.problems)
            self.assertTrue(proposal.inherited)
            self.assertTrue(proposal.replaces)
            self.assertEqual(proposal.summary, "Adds a check.")
            ok, said = staging.approve(Path(folder), "minimize_window")
            self.assertTrue(ok, said)
            self.assertTrue(Path(folder, "minimize_window.toml").read_text().startswith("# Kept by the owner on"))

    def test_a_new_file_with_the_same_phrase_is_still_refused(self):
        from assistant.automation import staging

        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "pending").mkdir()
            Path(folder, "pending", "hide_it.toml").write_text(
                'name = "H"\nphrases = ["hide {app}"]\n[[steps]]\ndo = "minimize"\nwindow = "{app}"\n'
                '[[steps]]\ndo = "expect_window"\nwindow = "{app}"\nstate = "minimized"\n')
            self.assertFalse(staging.waiting(Path(folder))[0].clean)
