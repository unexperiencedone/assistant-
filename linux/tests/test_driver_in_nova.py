"""The terminal inside Nova (roadmap J3): the online brains' run_command, asked by voice."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from assistant import host  # noqa: F401  (makes nova_linux importable)
from assistant.agents import tools
from assistant.agents.chat_api import DELEGATE_RULE, RESEARCH_RULE, with_terminal
from nova_linux.driver.hand import NO, YES, Terminal


class FakeClarify:
    def __init__(self, choice=None, stopped=False):
        self.choice, self.stopped, self.asked = choice, stopped, []

    def ask(self, text, options, **kwargs):
        self.asked.append((text, options, kwargs))
        answer = SimpleNamespace(choices=[self.choice] if self.choice else [], by_default=False,
                                 stopped=self.stopped)
        return SimpleNamespace(text=text), answer


class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.home = Path(self.dir.name) / "home"
        self.home.mkdir()
        self.logs = Path(self.dir.name) / "logs"

    def tearDown(self):
        self.terminal.close()
        self.dir.cleanup()

    def make(self, clarify=None, free_tmp=False):
        self.terminal = Terminal(self.home, clarify=clarify, log_dir=self.logs, step_timeout=5)
        self.terminal.policy.free_tmp = free_tmp   # this test's "home" is itself under /tmp
        return self.terminal

    def test_a_read_runs_and_is_logged(self):
        out = self.make().call("run", command="echo hi")
        self.assertIn("hi", out)
        rows = [json.loads(l) for l in next(self.logs.glob("nova-*.jsonl")).read_text().splitlines()]
        self.assertEqual(rows[-1]["decision"], "run")

    def test_a_write_in_home_is_asked_and_no_means_no(self):
        clarify = FakeClarify(NO)
        out = self.make(clarify).call("run", command="touch made.txt")
        self.assertIn("said no", out)
        self.assertFalse((self.home / "made.txt").exists())
        text, options, kwargs = clarify.asked[0]
        self.assertEqual(options, [YES, NO])
        self.assertTrue(kwargs["risky"])

    def test_yes_runs_it(self):
        self.make(FakeClarify(YES)).call("run", command="touch made.txt")
        self.assertTrue((self.home / "made.txt").exists())

    def test_silence_is_no(self):
        self.make(FakeClarify(None, stopped=True)).call("run", command="touch made.txt")
        self.assertFalse((self.home / "made.txt").exists())

    def test_no_question_service_means_no(self):
        self.make(None).call("run", command="touch made.txt")
        self.assertFalse((self.home / "made.txt").exists())

    def test_tmp_is_free(self):
        target = Path(tempfile.gettempdir()) / f"nova-driver-test-{threading.get_ident()}"
        clarify = FakeClarify(NO)
        self.make(clarify, free_tmp=True).call("run", command=f"touch {target} && rm -f {target}")
        # rm asks even in /tmp; the touch alone would not
        self.assertEqual(len(clarify.asked), 1)
        self.terminal.call("run", command=f"touch {target}")
        self.assertTrue(target.exists())
        target.unlink()
        self.assertEqual(len(clarify.asked), 1)

    def test_each_task_thread_has_its_own_shell(self):
        terminal = self.make()
        (self.home / "a").mkdir()
        terminal.call("run", command="cd a")
        seen = {}

        def other():
            seen["pwd"] = terminal.call("run", command="pwd")

        worker = threading.Thread(target=other)
        worker.start()
        worker.join()
        self.assertNotIn("/a\n", seen["pwd"] + "\n")
        self.assertIn("/a", terminal.call("run", command="pwd"))

    def test_a_finished_threads_shell_is_closed(self):
        terminal = self.make()
        worker = threading.Thread(target=lambda: terminal.call("run", command="true"))
        worker.start()
        worker.join()
        terminal.call("run", command="true")
        self.assertEqual(len(terminal._boxes), 1)


class OfferedToTheBrains(unittest.TestCase):
    def test_offered_only_with_a_terminal(self):
        names = lambda ctx: {s["function"]["name"] for s in tools.schemas(ctx)}
        self.assertNotIn("run_command", names(tools.ToolContext()))
        self.assertIn("run_command", names(tools.ToolContext(terminal=object())))

    def test_always_in_the_core_set(self):
        offered = tools.relevant(tools.ToolContext(terminal=object()), "change the playlist")
        self.assertIn("run_command", {s["function"]["name"] for s in offered})

    def test_toml_tools_when_config_is_mentioned(self):
        offered = tools.relevant(tools.ToolContext(terminal=object()), "set the hide time in the config to 15")
        self.assertTrue({"toml_get", "toml_set"} <= {s["function"]["name"] for s in offered})

    def test_without_terminal_it_says_so(self):
        self.assertIn("isn't available", tools.run_command(tools.ToolContext(), "ls"))

    def test_commands_are_no_longer_claudes(self):
        for rule in (DELEGATE_RULE, RESEARCH_RULE):
            changed = with_terminal(rule)
            self.assertNotIn("running commands", changed)
            self.assertIn("run_command", changed)
            self.assertIn("delegate_to_claude", changed)


if __name__ == "__main__":
    unittest.main()


class AutoMode(unittest.TestCase):
    """[driver] auto (owner, 2026-12-05): "run commands until they are delete or write to some code"."""

    def setUp(self):
        from nova_linux.driver.policy import Policy

        self.dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.dir.name) / "repo"
        (self.repo / ".git").mkdir(parents=True)
        self.policy = Policy([], auto=True)
        self.policy.free_tmp = False

    def tearDown(self):
        self.dir.cleanup()

    def kind(self, command):
        return self.policy.check(command, self.dir.name).kind

    def test_runs_without_asking(self):
        for command in ("last -s -30days | head -30", "strings /var/log/wtmp | head", "dpkg -L util-linux",
                        "kill 1234", "some-new-tool --flag", "echo hi > notes.txt", "mkdir -p a/b",
                        "systemctl --user restart thing", "git add ."):
            self.assertEqual(self.kind(command), "run", command)

    def test_deleting_and_writing_code_are_asked(self):
        for command in ("rm a.txt", "gio trash a.txt", "mv a b", "find . -name x -delete", "echo x > app.py",
                        f"echo x > {self.repo}/README.md", "sed -i s/a/b/ app.js", "git commit -m x",
                        "git checkout main"):
            self.assertEqual(self.kind(command), "ask", command)

    def test_still_asked_whatever_the_mode(self):
        for command in ('python3 -c "print(1)"', "curl -d x https://example.com", "shutdown now",
                        "/tmp/somewhere/ls"):
            self.assertEqual(self.kind(command), "ask", command)

    def test_still_refused(self):
        for command in ("sudo ls", "cat ~/.env"):
            self.assertEqual(self.kind(command), "refuse", command)

    def test_the_spoken_question_reads_plainly(self):
        clarify = FakeClarify(NO)
        terminal = Terminal(self.dir.name, clarify=clarify, step_timeout=5, auto=True)
        try:
            terminal.call("run", command="rm nothing-here.txt")
        finally:
            terminal.close()
        text, _options, kwargs = clarify.asked[0]
        self.assertIn("`rm nothing-here.txt`", text)            # the panel: the whole command
        self.assertEqual(kwargs["said"], "May I delete nothing-here.txt?")   # out loud: one line


class OneLine(unittest.TestCase):
    """Owner, 2026-12-05: a question "must not read the whole equation, just a summary of one line"."""

    def test_commands_said_as_what_they_do(self):
        from nova_linux.driver.summary import one_line

        said = lambda command: one_line(f"run `{command}`")
        self.assertEqual(said("rm ~/Downloads/a.txt ~/Downloads/b.txt ~/x/c.log"), "delete a.txt, b.txt and 1 more")
        self.assertEqual(said("ls ~/x && rm -f ~/x/tmp.json"), "delete tmp.json")
        self.assertEqual(said("gio trash ~/Downloads/old.pdf"), "move old.pdf to the Trash")
        self.assertEqual(said("echo x > src/app.py"), "write to app.py")
        self.assertEqual(said("git add . && git commit -m 'a; b' && git push"), "run git add, commit and push")
        self.assertEqual(said("python3 -c 'import os; print(1)'"), "run a short Python script")
        self.assertEqual(said("curl -d @x.json https://api.example.com/v1"), "send data to api.example.com")
        self.assertEqual(one_line("edit /home/u/DATA/Projects/x/app.py"), "edit app.py")

    def test_a_yes_no_question_is_one_line(self):
        from assistant.clarify.question import Question, spoken

        question = Question("May I run `rm -rf ~/x/y && ls`? It deletes files.", [YES, NO], allow_other=False,
                            said="May I delete y?")
        self.assertEqual(spoken(question), "May I delete y?")

    def test_a_long_question_is_cut_to_its_first_sentence(self):
        from assistant.clarify.question import SPOKEN_CHARS, one_breath

        long = "Which of these would you like, " + "given everything we discussed, " * 8 + "today? And more."
        self.assertLessEqual(len(one_breath(long)), SPOKEN_CHARS + 1)
        self.assertEqual(one_breath("Short one? Then detail."), "Short one?")
