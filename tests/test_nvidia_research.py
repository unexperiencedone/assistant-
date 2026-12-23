"""The NVIDIA brain: research in place, a report that meets the standard, no dead ends.

Built from two live runs on 2026-11-10. In the first, Nemotron read ten pages and spent
all sixteen steps without writing the report. In the second it wrote the report, fixed it
once against the standard, and then had no step left to say so -- and a finished report
went to Claude to start over. These pin the fixes for both, plus the plumbing around them.
"""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from assistant import host
from assistant.agents.chat_api import ChatApiError, GroqAgent, NvidiaAgent
from assistant.agents.tools import ToolContext
from assistant.automation import report
from assistant.config import GroqAgentSettings, NvidiaAgentSettings

GOOD = """# Topic

*Date: 2026-11-10 | Sources: 2*

> **Executive summary:** It works.

## Findings

As Figure 1 below shows, the flow is short.

```mermaid
flowchart LR
  A --> B
```

*Figure 1: The flow — two steps are all it takes.*

Table 1 below compares them.

| a | b |
|---|---|
| 1 | 2 |

*Figure 2: The comparison — b is bigger.*
"""


def setUpModule() -> None:
    if not os.environ.get("NVIDIA_API_KEY"):   # set-but-empty counts as unset
        os.environ["NVIDIA_API_KEY"] = "stub-key-for-tests"
    if not os.environ.get("GROQ_API_KEY"):   # set-but-empty counts as unset
        os.environ["GROQ_API_KEY"] = "stub-key-for-tests"


def nvidia(delegate=None, steps: int = 6) -> NvidiaAgent:
    made = NvidiaAgent(NvidiaAgentSettings(max_tool_calls=steps), workspace=None,
                       continue_session=False, assistant_name="Nova")
    made.context = ToolContext(delegate=delegate)
    return made


def call(name: str, arguments: str = "{}", n: str = "1") -> dict:
    return {"role": "assistant", "content": "", "tool_calls": [{"id": n, "function": {"name": name, "arguments": arguments}}]}


class Standard(unittest.TestCase):
    def test_a_good_report_passes(self) -> None:
        self.assertEqual(report.check(GOOD), [])

    def test_a_bare_caption_is_named(self) -> None:
        notes = report.check(GOOD.replace("*Figure 1: The flow — two steps are all it takes.*", "*Figure 1: The flow*"))
        self.assertTrue(any("takeaway" in note for note in notes))

    def test_an_orphan_diagram_is_named(self) -> None:
        notes = report.check(GOOD.replace("As Figure 1 below shows, the flow is short.", "The flow is short."))
        self.assertTrue(any("introduced" in note for note in notes))

    def test_a_wall_of_text_is_named(self) -> None:
        notes = report.check("# T\n\n" + ("word " * 600) + "\n")
        self.assertTrue(any("without a diagram" in note for note in notes))

    def test_tables_and_diagrams_render(self) -> None:
        page = report.to_html(GOOD, "Topic")
        self.assertIn('<pre class="mermaid">', page)
        self.assertIn("<table>", page)
        self.assertIn("suppressErrors", page)
        self.assertIn("mermaid@11.4.1", page)   # pinned, never a floating version


class Saving(unittest.TestCase):
    def test_saved_twice_never_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            first = report.write_report(GOOD, "Topic", open_it=False, folder=Path(folder))[0]
            second = report.write_report(GOOD, "Topic", open_it=False, folder=Path(folder))[0]
            self.assertNotEqual(first, second)
            self.assertTrue(first.exists() and second.exists())

    def test_a_revision_replaces_its_own_report(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            first = report.write_report(GOOD, "Topic", open_it=False, folder=Path(folder))[0]
            again = report.write_report(GOOD + "\nmore\n", "Topic", open_it=False, folder=Path(folder),
                                        replace=first)[0]
            self.assertEqual(first, again)
            self.assertIn("more", first.read_text())
            self.assertEqual(len(list(Path(folder).glob("*.md"))), 1)

    def test_the_tool_revises_in_place(self) -> None:
        from assistant.agents import tools

        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(report, "reports_dir", return_value=Path(folder)), \
                mock.patch.object(host.apps, "launch"):
            ctx = ToolContext()
            tools.write_report(ctx, "Topic", GOOD)
            tools.write_report(ctx, "Topic", GOOD + "\nfixed\n")
            self.assertEqual(len(list(Path(folder).glob("*.md"))), 1)


class ResearchTurn(unittest.TestCase):
    def test_research_goes_to_the_checked_pipeline(self) -> None:
        brain = nvidia(delegate=lambda task: "x")
        brain.context.researcher = lambda request: "done"
        prompt = brain._system_prompt("research the new chip and compile a report")
        self.assertIn("call research_report", prompt)
        self.assertIn("research_report", [s["function"]["name"] for s in brain._offered])
        self.assertNotIn("call delegate_to_agy", prompt)

    def test_groq_is_pointed_at_it_too(self) -> None:
        groq = GroqAgent(GroqAgentSettings(), workspace=None, continue_session=False, assistant_name="Nova")
        groq.context = ToolContext(delegate=lambda task: "x", researcher=lambda request: "done")
        self.assertIn("call research_report", groq._system_prompt("research the new chip and compile a report"))

    def test_without_the_pipeline_the_tool_is_not_offered(self) -> None:
        brain = nvidia(delegate=lambda task: "x")
        brain._system_prompt("research the new chip and compile a report")
        self.assertNotIn("research_report", [s["function"]["name"] for s in brain._offered])

    def test_thinking_is_off_and_reasoning_is_not_resent(self) -> None:
        brain = nvidia()
        self.assertEqual(brain._extra_body(), {"chat_template_kwargs": {"enable_thinking": False}})
        self.assertNotIn("reasoning_content", brain._clean({"role": "assistant", "content": "", "reasoning_content": "x"}))

    def test_thinking_follows_the_kind_of_turn(self) -> None:
        """Research turns reason (the report written without it got a fact wrong);
        quick commands don't pay 2.7 s a round for it."""
        brain = nvidia(delegate=lambda task: "x")
        brain._research = True
        self.assertTrue(brain._extra_body()["chat_template_kwargs"]["enable_thinking"])
        brain._research = False
        self.assertFalse(brain._extra_body()["chat_template_kwargs"]["enable_thinking"])
        brain.settings.thinking = "on"
        self.assertTrue(brain._extra_body()["chat_template_kwargs"]["enable_thinking"])


class NoCap(unittest.TestCase):
    """No step limit: the loop runs while it is getting somewhere."""

    def test_a_long_loop_that_keeps_progressing_is_not_cut_off(self) -> None:
        handed: list[str] = []
        queries = iter(range(40))

        def chat(messages, cancel=None, with_tools=True):
            n = next(queries)
            if n < 30:
                return call("web_search", f'{{"query": "angle {n}"}}', str(n))
            return {"role": "assistant", "content": "Done after thirty searches."}

        brain = nvidia(delegate=lambda task: handed.append(task) or "Claude did it.", steps=0)
        brain._chat = chat
        with mock.patch("assistant.agents.tools.web.search",
                        side_effect=lambda q, count=5: [{"title": q, "snippet": q, "url": "u"}]):
            result = brain.run("research it", lambda e: None, threading.Event())
        self.assertTrue(result.ok)
        self.assertEqual(result.summary, "Done after thirty searches.")
        self.assertEqual(handed, [])

    def test_three_rounds_going_nowhere_stop_it_with_the_reason(self) -> None:
        handed: list[str] = []
        rounds: list[int] = []
        brain = nvidia(delegate=lambda task: handed.append(task) or "Claude did it.", steps=0)
        brain._chat = lambda *a, **k: rounds.append(1) or call("web_search", '{"query": "same thing"}')
        with mock.patch("assistant.agents.tools.web.search",
                        return_value=[{"title": "t", "snippet": "s", "url": "u"}]):
            result = brain.run("research it", lambda e: None, threading.Event())
        self.assertFalse(result.ok)
        self.assertIn("3 steps in a row made no progress", result.summary)
        self.assertIn("web_search was called again with the same input and got the same answer", result.summary)
        self.assertEqual(handed, [])               # stated, not handed on
        self.assertEqual(len(rounds), 4)           # one real round, then three idle ones


class LongTurn(unittest.TestCase):
    def test_the_request_survives_a_turn_longer_than_both_budgets(self) -> None:
        """The third live run: 22 rounds outgrew history_messages and history_chars, the
        trim took the request, and the model wrote about its own instructions instead."""
        seen: list[list[dict]] = []
        queries = iter(range(60))

        def chat(messages, cancel=None, with_tools=True):
            seen.append(messages)
            n = next(queries)
            return call("read_page", f'{{"url": "https://e.com/{n}"}}', str(n)) if n < 30 else \
                {"role": "assistant", "content": "done"}

        brain = nvidia(steps=0)
        brain.settings.history_messages = 10
        brain.settings.history_chars = 5000
        brain.history = [{"role": "user", "content": "an older question"}, {"role": "assistant", "content": "old"}]
        brain._chat = chat
        with mock.patch("assistant.agents.tools.web.read", side_effect=lambda url, limit=2500: (url, "x" * 3000)):
            brain.run("research the topic in question", lambda e: None, threading.Event())
        for messages in seen:
            self.assertIn("research the topic in question", [m.get("content") for m in messages])
        self.assertNotIn("an older question", [m.get("content") for m in seen[-1]])


class Watch(unittest.TestCase):
    def setUp(self) -> None:
        from assistant.agents.stall import StallWatch

        self.watch = StallWatch(3)

    def round(self, name: str, arguments: dict, result: str) -> bool:
        self.watch.call(name, arguments, result)
        return self.watch.end_round()

    def test_new_work_is_progress(self) -> None:
        for n in range(10):
            self.assertFalse(self.round("read_page", {"url": f"u{n}"}, f"page {n}"))

    def test_failures_count(self) -> None:
        self.assertFalse(self.round("read_page", {"url": "a"}, "Couldn't read that page."))
        self.assertFalse(self.round("read_page", {"url": "b"}, "Couldn't read that page either."))
        self.assertTrue(self.round("read_page", {"url": "c"}, "Error 403"))
        self.assertIn("read_page failed", self.watch.explain())

    def test_the_same_result_by_another_route_counts(self) -> None:
        self.assertFalse(self.round("web_search", {"query": "a"}, "1. same"))
        self.assertFalse(self.round("web_search", {"query": "b"}, "1. same"))
        self.assertFalse(self.round("web_search", {"query": "c"}, "1. same"))
        self.assertTrue(self.round("web_search", {"query": "d"}, "1. same"))
        self.assertIn("returned the same thing", self.watch.explain())

    def test_one_good_round_resets_the_count(self) -> None:
        self.round("x", {}, "r")
        self.round("x", {}, "r")
        self.round("x", {}, "r")         # two idle rounds
        self.assertFalse(self.round("y", {"q": 1}, "new"))
        self.assertEqual(self.watch.idle, 0)

    def test_the_same_find_on_a_changed_page_is_progress(self) -> None:
        """Gmail: find 'GitHub', open another mail, find 'GitHub' again -- new matches."""
        for n in range(6):
            self.assertFalse(self.round("browse_find", {"query": "GitHub"}, f"matches on page {n}"))
        self.assertEqual(self.watch.idle, 0)

    def test_a_page_that_mentions_an_error_is_still_read(self) -> None:
        self.assertFalse(self.round("read_page", {"url": "a"}, "How to fix error 404 on your site..."))
        self.assertEqual(self.watch.idle, 0)


class Fallback(unittest.TestCase):
    def test_a_down_nvidia_hands_the_turn_to_groq_not_claude(self) -> None:
        handed: list[str] = []
        brain = nvidia(delegate=lambda task: handed.append(task) or "Claude did it.")

        def down(*_a, **_k):
            error = ChatApiError("NVIDIA is rate limiting me right now.")
            error.status = 429
            raise error

        brain._chat = down
        groq = GroqAgent(GroqAgentSettings(), workspace=None, continue_session=False, assistant_name="Nova")
        groq.context = brain.context
        groq._chat = lambda *a, **k: {"role": "assistant", "content": "Groq answered."}
        brain.fallback_agent = groq
        with mock.patch.object(GroqAgent, "spawn", lambda self: self):
            result = brain.run("what's the weather", lambda e: None, threading.Event())
        self.assertEqual(result.summary, "Groq answered.")
        self.assertEqual(handed, [])
        self.assertEqual(result.data.get("backend_finished"), "groq")
        self.assertEqual(brain.history[-1], {"role": "assistant", "content": "Groq answered."})

    def test_the_registry_wires_groq_behind_nvidia(self) -> None:
        from assistant.agents.registry import AgentRegistry
        from assistant.config import Settings

        registry = AgentRegistry(Settings())
        self.assertIs(registry.backends["nvidia"].fallback_agent, registry.backends["groq"])
        self.assertEqual(registry.resolve("nemotron"), "nvidia")


if __name__ == "__main__":
    unittest.main()


class ReadFile(unittest.TestCase):
    """The tool that lets a chat brain do jobs that start from a local document."""

    def setUp(self) -> None:
        from assistant.agents import tools

        self.tools = tools
        self.dir = tempfile.TemporaryDirectory(dir=Path.home())
        self.root = Path(self.dir.name)

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_text_pages_through_a_long_file(self) -> None:
        (self.root / "notes.md").write_text("a" * 1000 + "b" * 1000)
        first = self.tools.read_file(ToolContext(), str(self.root / "notes.md"), limit=1000)
        self.assertIn("start=1000", first)
        second = self.tools.read_file(ToolContext(), str(self.root / "notes.md"), start=1000, limit=1000)
        self.assertIn("b" * 1000, second)
        self.assertNotIn("more characters", second)

    def test_docx_is_read(self) -> None:
        import docx

        document = docx.Document()
        document.add_paragraph("Problem statement SIH26167")
        document.save(str(self.root / "r.docx"))
        self.assertIn("SIH26167", self.tools.read_file(ToolContext(), str(self.root / "r.docx")))

    def test_secrets_are_never_read(self) -> None:
        for name in (".env", ".env.local", "nova_token", "server.pem", "id_rsa"):
            (self.root / name).write_text("SECRET=1")
            self.assertIn("holds secrets", self.tools.read_file(ToolContext(), str(self.root / name)))

    def test_outside_home_is_refused(self) -> None:
        with tempfile.NamedTemporaryFile(dir="/tmp", suffix=".txt") as outside:
            self.assertIn("home folder", self.tools.read_file(ToolContext(), outside.name))

    def test_binary_is_named_not_dumped(self) -> None:
        (self.root / "x.bin").write_bytes(b"\x00\x01\x02" * 100)
        self.assertIn("binary", self.tools.read_file(ToolContext(), str(self.root / "x.bin")))
