"""The opencode backend: Nemotron with a coding harness, under Nova's shell policy.

The event lines below are the shapes `opencode run --format json` printed on
2026-11-11, trimmed to the fields the parser reads.
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from assistant.agents.opencode_cli import POLICY, OpencodeCliAgent
from assistant.config import OpencodeAgentSettings

SID = "ses_e38f21513ffewpBVwWMVBfV1qz"
FIXED = [
    {"type": "step_start", "sessionID": SID, "part": {"type": "step-start"}},
    {"type": "tool_use", "sessionID": SID, "part": {"id": "p1", "tool": "read", "state": {"status": "completed", "title": "stats.py"}}},
    {"type": "step_finish", "sessionID": SID, "part": {"reason": "tool-calls", "tokens": {"input": 2407, "output": 110, "reasoning": 11, "cache": {"read": 13152}}}},
    {"type": "text", "sessionID": SID, "part": {"text": "Let me fix it."}},
    {"type": "tool_use", "sessionID": SID, "part": {"id": "p2", "tool": "edit", "state": {"status": "completed", "title": "stats.py"}}},
    {"type": "tool_use", "sessionID": SID, "part": {"id": "p3", "tool": "bash", "state": {"status": "completed", "title": "python3 -m unittest"}}},
    {"type": "text", "sessionID": SID, "part": {"text": "All tests pass."}},
    {"type": "step_finish", "sessionID": SID, "part": {"reason": "stop", "tokens": {"input": 2564, "output": 36, "reasoning": 57, "cache": {"read": 13152}}}},
]


def agent(**overrides) -> OpencodeCliAgent:
    return OpencodeCliAgent(OpencodeAgentSettings(**overrides), Path("/tmp"), True, "Be brief.")


def run(backend: OpencodeCliAgent, lines: list[dict]) -> list:
    return [event for line in lines for event in backend.parse(line)]


class Parsing(unittest.TestCase):
    def test_a_fix_reads_as_tools_then_one_result(self) -> None:
        events = run(agent(), FIXED)
        self.assertEqual([e.tool for e in events if e.kind == "tool"], ["read", "edit", "bash"])
        result = [e for e in events if e.kind == "result"]
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].text, "All tests pass.")     # not the "Let me fix it." before the tools
        self.assertFalse(result[0].data["is_error"])

    def test_tokens_are_counted_for_the_usage_ledger(self) -> None:
        result = [e for e in run(agent(), FIXED) if e.kind == "result"][0]
        self.assertEqual(result.data["usage"], {"prompt_tokens": 2407 + 13152 + 2564 + 13152,
                                                "completion_tokens": 110 + 11 + 36 + 57, "rounds": 2})

    def test_the_session_continues_by_id(self) -> None:
        backend = agent()
        run(backend, FIXED)
        command = backend.build_command("opencode", "now add a docstring")
        self.assertIn("--session", command)
        self.assertEqual(command[command.index("--session") + 1], SID)
        self.assertEqual(command[-1], "now add a docstring")     # instructions only on the first turn

    def test_a_denied_command_is_reported_not_hidden(self) -> None:
        lines = [{"type": "tool_use", "part": {"id": "x", "tool": "bash", "state": {
                     "status": "error", "input": {"command": "rm -rf build"},
                     "error": "The user has specified a rule which prevents you from using this specific tool call."}}},
                 {"type": "text", "part": {"text": "I couldn't clean the build folder."}},
                 {"type": "step_finish", "part": {"reason": "stop", "tokens": {}}}]
        events = run(agent(), lines)
        self.assertIn(("tool", "blocked"), [(e.kind, e.tool) for e in events])
        result = [e for e in events if e.kind == "result"][0]
        self.assertIn("Blocked by Nova's policy: bash: rm -rf build", result.text)

    def test_an_error_event_ends_the_turn_as_a_failure(self) -> None:
        result = [e for e in run(agent(), [{"type": "error", "error": {"message": "rate limited"}}]) if e.kind == "result"]
        self.assertTrue(result[0].data["is_error"])
        self.assertIn("rate limited", result[0].text)


class Setup(unittest.TestCase):
    def test_the_policy_travels_in_the_environment(self) -> None:
        self.assertEqual(agent().process_env()["OPENCODE_CONFIG"], str(POLICY))

    def test_it_works_in_the_given_project_not_novas(self) -> None:
        backend = agent()
        self.assertEqual(backend.process_env()["PWD"], str(Path("/tmp").resolve()))
        command = backend.build_command("opencode", "fix it")
        self.assertEqual(command[command.index("--dir") + 1], str(Path("/tmp").resolve()))

    def test_the_policy_denies_by_default_and_allows_tests(self) -> None:
        bash = json.loads(POLICY.read_text())["permission"]["bash"]
        self.assertEqual(bash["*"], "deny")
        self.assertEqual(bash[".venv/bin/python -m unittest*"], "allow")
        self.assertFalse(any(rule.startswith(("rm", "git push", "git reset", "git checkout", "sudo")) for rule in bash))

    def test_without_the_nvidia_key_it_is_not_available(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch("shutil.which", return_value="/x/opencode"):
            self.assertFalse(agent().is_available())

    def test_the_registry_knows_it(self) -> None:
        from assistant.agents.registry import AgentRegistry
        from assistant.config import Settings

        registry = AgentRegistry(Settings())
        self.assertIn("opencode", registry.backends)
        self.assertEqual(registry.resolve("open code"), "opencode")


if __name__ == "__main__":
    unittest.main()
