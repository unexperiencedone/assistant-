"""Roadmap B2: `nova macro doctor`, and what the Linux audit added (one player at a time,
playing in the background, apps started with accessibility on, rows read by their labels)."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant.automation import doctor, outcome
from assistant.automation.macros import Macro, MacroRunner, load_macros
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
        live = {m.path.stem: m for m in load_macros(Path("automations"))}
        runner = mock.Mock()
        self.assertTrue(doctor.live(live["prompt_claude_app"], runner).startswith("skipped"))
        self.assertTrue(doctor.live(live["phone_goodnight"], runner).startswith("skipped"))
        runner.run.assert_not_called()
        self.assertFalse(doctor._sends(live["play_song"]))      # a search box is not a message


class OnePlayerAtATime(unittest.TestCase):
    def test_only_other_players_that_are_playing_are_paused(self):
        from assistant.linux import media

        statuses = {"org.mpris.MediaPlayer2.spotify": "Playing", "org.mpris.MediaPlayer2.chromium.instance1": "Playing",
                    "org.mpris.MediaPlayer2.vlc": "Paused"}
        calls = []
        with mock.patch.object(media, "players", return_value=list(statuses)), \
             mock.patch.object(media, "status", side_effect=lambda n: statuses[n]), \
             mock.patch.object(media.bus, "call", side_effect=lambda name, *a, **k: calls.append(name)), \
             mock.patch("assistant.permissions.allowed", return_value=True):
            paused = media.pause_others("chromium")
        self.assertEqual(paused, ["org.mpris.MediaPlayer2.spotify"])
        self.assertEqual(calls, ["org.mpris.MediaPlayer2.spotify"])

    def test_every_song_automation_makes_room_first(self):
        runner = MacroRunner(EventBus(), open_app=lambda n: True, say=lambda t: None)
        with mock.patch("assistant.automation.macros.sys.platform", "linux"), \
             mock.patch("assistant.linux.media.pause_others") as pause:
            runner._run(Macro("YT Music", "", ["x"], [{"do": "say", "text": "hi"}], Path("/tmp/play_on_yt_music.toml")), {})
            runner._run(Macro("Mine", "", ["x"], [{"do": "say", "text": "hi"}], Path("/tmp/mine.toml"), player="spotify"), {})
            runner._run(Macro("Other", "", ["x"], [{"do": "say", "text": "hi"}], Path("/tmp/other.toml")), {})
        self.assertEqual([c.args[0] for c in pause.call_args_list], ["chromium", "spotify"])


class InTheBackground(unittest.TestCase):
    def test_the_window_in_front_is_put_back(self):
        runner = MacroRunner(EventBus(), open_app=lambda n: True, say=lambda t: None)
        shell = SimpleNamespace(focused=mock.Mock(side_effect=[{"id": 7}, {"id": 9}]), activate=mock.Mock(return_value=True))
        with mock.patch("assistant.automation.macros.sys.platform", "linux"), \
             mock.patch.dict("sys.modules", {"assistant.linux.shell": shell}), \
             mock.patch("assistant.linux.shell", shell, create=True):
            runner._run(Macro("Bg", "", ["x"], [{"do": "say", "text": "hi"}], Path("/tmp/bg.toml"), background=True), {})
        shell.activate.assert_called_once_with(7)

    def test_a_new_song_is_proved_by_the_player(self):
        states = iter([{"status": "Paused", "title": "Lecture"}, {"status": "Playing", "title": "Kesariya"}])
        with mock.patch("assistant.automation.outcome.sys.platform", "linux"), \
             mock.patch("assistant.automation.outcome.media_state", side_effect=lambda: next(states)):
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


class Node:
    def __init__(self, name="", children=(), count=None):
        self.name, self.children, self.cleared = name, list(children), False
        self._count = count

    def get_child_count(self):
        return len(self.children) if self._count is None or self.cleared else self._count

    def get_child_at_index(self, i):
        return self.children[i]

    def get_name(self):
        return self.name

    def clear_cache(self):
        self.cleared = True


class ReadingAndFinding(unittest.TestCase):
    def test_a_row_reads_as_its_labels(self):
        from assistant.linux import desktop

        row = Node(children=[Node(children=[Node("5+3"), Node("="), Node("8")])])
        with mock.patch("assistant.linux.a11y.text_of", return_value=""):
            self.assertEqual(desktop._labels_under(row), "5+3 = 8")

    def test_an_app_that_showed_no_windows_is_asked_again(self):
        from assistant.linux import a11y

        app = Node("gnome-calculator", children=[Node("Calculator")], count=0)    # stale: says none
        with mock.patch.object(a11y, "applications", return_value=[app]):
            self.assertEqual([frame.name for _a, frame in a11y.frames()], ["Calculator"])
        self.assertTrue(app.cleared)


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
