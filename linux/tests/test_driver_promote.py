"""J3, second half: a terminal run that worked becomes a proposed automation, and the live
view shows the command running and how it ended."""

import tempfile
import threading
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace

from assistant import host  # noqa: F401  (makes nova_linux importable)
from assistant.automation import outcome, review
from assistant.automation.macros import MacroRunner, load_macros
from assistant.controller import Controller
from nova_linux.driver import promote
from nova_linux.driver.hand import NO, YES, Terminal
from nova_linux.driver.policy import Policy, reads_only
from nova_linux.driver.tools import Step
from assistant.events import EventBus
from assistant.intents import match_intent
from assistant.watcher import Watcher


def ran(command, code=0, decision="run", cwd=""):
    return Step("run", {"command": command}, "", decision, "", code, cwd)


class ReadsOnly(unittest.TestCase):
    def test_reads(self):
        for command in ("wpctl get-volume @DEFAULT_AUDIO_SINK@", "df -h ~ | tail -1", "ls 2>/dev/null | head",
                        "nmcli -t -f NAME,DEVICE connection show --active", "nova sysindex find spotify",
                        "gsettings get org.gnome.desktop.interface color-scheme", "playerctl metadata title"):
            self.assertTrue(reads_only(command), command)

    def test_acts(self):
        for command in ("wpctl set-volume @DEFAULT_AUDIO_SINK@ 40%", "mkdir -p x", "ls > out.txt",
                        "nmcli connection up home", "nova sysindex open spotify", "gsettings set a b c",
                        "playerctl next", "sed -i s/a/b/ f", "kill 12", "some-unknown-tool"):
            self.assertFalse(reads_only(command), command)


class Propose(unittest.TestCase):
    def test_a_read_becomes_a_said_answer(self):
        proposal, why = promote.propose("check_volume", "Nova, what's my volume?",
                                        [ran("which wpctl"), ran("wpctl get-volume @DEFAULT_AUDIO_SINK@")])
        self.assertEqual(why, "")
        data = tomllib.loads(proposal.text)
        self.assertEqual(data["phrases"], ["what's my volume"])
        self.assertEqual([s["do"] for s in data["steps"]], ["command", "say"])
        self.assertEqual(data["steps"][0]["save_as"], "out1")
        self.assertTrue(proposal.text.startswith("# PROPOSAL, not live"))
        self.assertEqual(review.verdict(proposal.text, match_intent), "")

    def test_the_varying_number_becomes_a_slot(self):
        proposal, _ = promote.propose("set_volume", "set the volume to 40 percent", [
            ran("wpctl status | head"),                              # finding its way: dropped
            ran("wpctl set-volume @DEFAULT_AUDIO_SINK@ 40%"),
            ran("wpctl get-volume @DEFAULT_AUDIO_SINK@")])
        data = tomllib.loads(proposal.text)
        self.assertEqual(data["phrases"], ["set the volume to {what} percent"])
        self.assertEqual(data["steps"][0]["command"], 'wpctl set-volume @DEFAULT_AUDIO_SINK@ "{what}"%')
        self.assertEqual(len(data["steps"]), 3)
        self.assertEqual(review.verdict(proposal.text, match_intent), "")

    def test_failed_and_repeated_commands_are_dropped(self):
        proposal, _ = promote.propose("wifi", "which wifi am i on", [
            ran("nmcli dev wifi list --bogus", code=2), ran("nmcli -t -f NAME connection show --active"),
            ran("nmcli -t -f NAME connection show --active")])
        self.assertEqual(proposal.commands, ["nmcli -t -f NAME connection show --active"])

    def test_a_yes_cannot_become_unattended(self):
        proposal, why = promote.propose("trash", "trash the old notes", [ran("gio trash ~/old", decision="asked-yes")])
        self.assertIsNone(proposal)
        self.assertIn("yes", why)

    def test_an_action_nobody_checked_is_not_proposed(self):
        proposal, why = promote.propose("next", "skip this song please", [ran("playerctl next")])
        self.assertIsNone(proposal)
        self.assertIn("checked", why)

    def test_an_edit_tool_run_is_not_proposed(self):
        steps = [Step("toml_set", {"path": "c.toml", "key": "a", "value": "1"}, "", "run")]
        self.assertIsNone(promote.propose("cfg", "set a to 1", steps)[0])

    def test_part_of_a_word_is_never_a_slot(self):
        proposal, _ = promote.propose("vol", "tell me the volume now", [ran("wpctl get-volume @DEFAULT_AUDIO_SINK@")])
        self.assertNotIn("{what}", proposal.text)

    def test_a_lone_word_of_the_commands_own_vocabulary_is_not_a_slot(self):
        # Live, 2026-12-05: "wifi" became a slot in `nmcli dev wifi`, so "which bluetooth am
        # I connected to" would have run `nmcli dev bluetooth`.
        proposal, _ = promote.propose("wifi", "which wifi am i connected to",
                                      [ran("nmcli -t -f active,ssid dev wifi | grep '^yes' | cut -d: -f2")])
        self.assertEqual(proposal.phrase, "which wifi am i connected to")

    def test_the_kind_of_request_is_named_from_its_commands(self):
        steps = lambda n: [ran(f"wpctl set-volume @DEFAULT_AUDIO_SINK@ {n}%"), ran("wpctl get-volume @DEFAULT_AUDIO_SINK@")]
        self.assertEqual(promote.task_shape(steps(40)), "terminal_wpctl_set_volume")
        self.assertEqual(promote.task_shape(steps(40)), promote.task_shape(steps(65)))
        self.assertEqual(promote.task_shape([ran("playerctl next")]), "")   # could never be one

    def test_case_must_match(self):
        # Speech arrives lower case: ~/Downloads must not be filled with "downloads".
        proposal, _ = promote.propose("dl", "what's in my downloads folder", [ran("ls ~/Downloads | head -5")])
        self.assertNotIn("{what}", proposal.commands[0])

    def test_slots_inside_quotes_stay_one_word(self):
        self.assertEqual(promote._put_slot("echo 'play shape of you'", "shape of you"), "echo 'play '\"{what}\"''")
        self.assertEqual(promote._put_slot('run "play shape of you"', "shape of you"), 'run "play {what}"')
        self.assertEqual(promote._put_slot("mkdir /tmp/abc", "abc"), 'mkdir /tmp/"{what}"')


class RunStep(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.policy = Policy([self.dir.name])
        self.policy.free_tmp = False

    def tearDown(self):
        self.dir.cleanup()

    def test_a_value_is_never_code(self):
        out = promote.run_step('echo "{what}"', {"what": "a; echo SECOND $(echo THIRD)"}, policy=self.policy)
        self.assertEqual(out.strip(), "a; echo SECOND $(echo THIRD)")

    def test_what_needs_a_yes_stops_the_step(self):
        with self.assertRaises(promote.StepRefused):
            promote.run_step("kill 999999999", {}, policy=self.policy)

    def test_a_value_that_leads_outside_is_judged_by_where_it_writes(self):
        with self.assertRaises(promote.StepRefused):
            promote.run_step(f'mkdir -p {self.dir.name}/"{{what}}"', {"what": "../../escape"}, policy=self.policy)

    def test_a_failing_command_fails_the_step(self):
        with self.assertRaises(promote.StepRefused):
            promote.run_step("false", {}, policy=self.policy)


class Outcome(unittest.TestCase):
    def test_command_kinds(self):
        read = {"do": "command", "command": "wpctl get-volume @DEFAULT_AUDIO_SINK@", "save_as": "v"}
        act = {"do": "command", "command": "wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%"}
        self.assertTrue(outcome.is_check(read))
        self.assertFalse(outcome.is_act(read))
        self.assertTrue(outcome.is_act(act))
        self.assertFalse(outcome.proves_itself([act]))
        self.assertTrue(outcome.proves_itself([act, read]))
        self.assertIn("ran", outcome.honest(act))


class EndToEnd(unittest.TestCase):
    """The proposal made from a run is loaded and run like any automation."""

    def test_proposed_then_run_with_a_new_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            proposal, why = promote.propose("make_folder", "make a folder called alpha-beta here", [
                ran(f"mkdir -p {tmp}/alpha-beta"), ran(f"ls -d {tmp}/alpha-beta")])
            self.assertEqual(why, "")
            folder = Path(tmp) / "automations"
            folder.mkdir()
            (folder / "make_folder.toml").write_text(proposal.text, encoding="utf-8")
            macro, = load_macros(folder)
            values = macro.match("make a folder called gamma-delta here")
            self.assertEqual(values, {"what": "gamma-delta"})
            said = []
            runner = MacroRunner(EventBus(), open_app=lambda name: True, say=said.append)
            try:
                ok, _ = runner._run(macro, values)
            finally:
                runner.close()
            self.assertTrue(ok)
            self.assertTrue((Path(tmp) / "gamma-delta").is_dir())
            self.assertEqual(runner.last_outcome.state, outcome.VERIFIED)
            self.assertIn("gamma-delta", said[-1])


class FakeBus:
    def __init__(self):
        self.events = []

    def publish(self, topic, **data):
        self.events.append((topic, data))


class FakeClarify:
    def ask(self, text, options, **kwargs):
        return SimpleNamespace(text=text), SimpleNamespace(choices=[NO], by_default=False, stopped=False)


class TerminalRecords(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.home = Path(self.dir.name)
        self.terminal = Terminal(self.home, clarify=FakeClarify(), step_timeout=5)
        self.terminal.policy.free_tmp = False
        self.terminal.bus = FakeBus()

    def tearDown(self):
        self.terminal.close()
        self.dir.cleanup()

    def in_task(self, task, *commands):
        def work():
            for command in commands:
                self.terminal.call("run", command=command)
        worker = threading.Thread(target=work, name=f"agent-{task}")
        worker.start()
        worker.join()

    def test_steps_are_kept_by_task(self):
        self.in_task("t1", "echo one")
        self.in_task("t2", "echo two", "false")
        self.assertEqual([s.arguments["command"] for s in self.terminal.steps_for("t1")], ["echo one"])
        self.assertEqual([s.exit_code for s in self.terminal.steps_for("t2")], [0, 1])
        self.assertEqual(self.terminal.steps_for("t2")[0].cwd, str(self.home.resolve()))

    def test_outside_a_task_nothing_is_kept_or_published(self):
        self.terminal.call("run", command="echo hi")
        self.assertEqual(self.terminal.runs, {})
        self.assertEqual(self.terminal.bus.events, [])

    def test_results_and_the_wait_for_a_yes_are_published(self):
        self.in_task("t3", "echo hi", "touch made.txt")
        topics = [(topic, data.get("phase", data.get("decision"))) for topic, data in self.terminal.bus.events]
        self.assertEqual(topics[0], ("terminal", "run"))
        self.assertEqual(topics[1][0], "phase")
        self.assertIn("waiting for your yes", topics[1][1])
        self.assertEqual(topics[2], ("phase", ""))
        self.assertEqual(topics[3], ("terminal", "asked-no"))
        self.assertTrue(all(data["task"] == "t3" for _, data in self.terminal.bus.events))


class LiveView(unittest.TestCase):
    def test_the_command_and_how_it_ended(self):
        bus = EventBus()
        watcher = Watcher(bus)
        bus.publish("agent", kind="start", backend="NVIDIA", text="volume", task="t1")
        bus.publish("agent", kind="tool", backend="NVIDIA", tool="run_command", text="wpctl get-volume", task="t1")
        state = watcher.state()["running"][0]["command"]
        self.assertEqual((state["target"], state["ok"]), ("wpctl get-volume", None))
        bus.publish("terminal", task="t1", tool="run", decision="run", exit_code=1, reason="")
        state = watcher.state()["running"][0]["command"]
        self.assertEqual((state["ok"], state["detail"]), (False, "exit 1"))
        self.assertIn("the command wpctl get-volume", watcher.spoken())
        bus.publish("agent", kind="result", backend="NVIDIA", task="t1")
        self.assertFalse(watcher.last()[0].ok)      # the result doesn't paper over a failed command

    def test_said_no_shows(self):
        bus = EventBus()
        watcher = Watcher(bus)
        bus.publish("agent", kind="start", backend="NVIDIA", text="x", task="t1")
        bus.publish("agent", kind="tool", backend="NVIDIA", tool="run_command", text="touch a", task="t1")
        bus.publish("terminal", task="t1", tool="run", decision="asked-no", exit_code=None, reason="")
        self.assertEqual(watcher.state()["running"][0]["command"]["detail"], "you said no")

    def test_the_canvas_line_is_the_command(self):
        from assistant.agents.tools import describe_call

        self.assertEqual(describe_call("run_command", {"command": "wpctl get-volume @DEFAULT_AUDIO_SINK@"}),
                         "wpctl get-volume @DEFAULT_AUDIO_SINK@")
        self.assertEqual(describe_call("toml_set", {"path": "/x/config.toml", "key": "ui.hide", "value": "15"}),
                         "ui.hide = 15 in config.toml")


class ControllerProposes(unittest.TestCase):
    def stub(self, folder, steps):
        said, logs = [], []
        terminal = SimpleNamespace(steps_for=lambda task: steps if task == "t1" else [],
                                   notes={"t1": {"brain": "NVIDIA", "answer": "Volume is 40 percent."}})
        return SimpleNamespace(terminal=terminal, _staging_folder=lambda: folder, say=said.append,
                               bus=SimpleNamespace(log=lambda text, level="info": logs.append(text))), said, logs

    def test_written_to_pending_from_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            steps = [ran("wpctl set-volume @DEFAULT_AUDIO_SINK@ 40%"), ran("wpctl get-volume @DEFAULT_AUDIO_SINK@")]
            me, said, _ = self.stub(Path(tmp), steps)
            self.assertTrue(Controller._propose_from_terminal(me, "set_volume", "set the volume to 40 percent", "t1"))
            written = (Path(tmp) / "pending" / "set_volume.toml").read_text(encoding="utf-8")
            self.assertIn("(NVIDIA)", written)
            self.assertIn("keep that automation", said[0])

    def test_no_terminal_run_means_the_usual_way(self):
        with tempfile.TemporaryDirectory() as tmp:
            me, said, _ = self.stub(Path(tmp), [])
            self.assertFalse(Controller._propose_from_terminal(me, "x", "do x", "t1"))

    def test_a_run_that_cannot_be_one_says_why_in_the_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            me, said, logs = self.stub(Path(tmp), [ran("playerctl next")])
            self.assertFalse(Controller._propose_from_terminal(me, "next_song", "skip this song please", "t1"))
            self.assertIn("checked", logs[-1])
            self.assertFalse((Path(tmp) / "pending").exists())


if __name__ == "__main__":
    unittest.main()
