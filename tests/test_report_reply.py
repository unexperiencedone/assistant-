"""What Nova says about a finished report is the report's own checked text.

On 2026-12-19 the pipeline wrote a careful report from three sources, and the model then
"summarised" it with field studies in Alaska and Norway, capacities at -25 °C and a table
of six models, none of which were in it.
"""

from __future__ import annotations

import threading
import unittest
from unittest import mock

from assistant.agents.chat_api import ChatApiError  # noqa: F401  (the module must import without a cycle)
from assistant.research.pipeline import READY, Outcome, ResearchPipeline, checked_summary, claims_of, reply_of
from tests.test_nvidia_research import call, nvidia, setUpModule  # noqa: F401
from tests.test_research_pipeline import SCRIPT, FakeBrain, PAGE_A, PAGE_B

TEXT = """# T

> **Executive summary:** Units keep 100% of capacity at 5°F [6]. They use R-32 [6]. *(unverified)* Backup heat
> varies widely (0–90%) [3].

## Findings
"""


class Summary(unittest.TestCase):
    def test_only_checked_sentences_and_no_citation_marks(self):
        self.assertEqual(checked_summary(TEXT), "Units keep 100% of capacity at 5°F. Backup heat varies widely (0–90%).")

    def test_no_summary_is_no_claim(self):
        self.assertEqual(checked_summary("# T\n\nBody.\n"), "")

    def test_the_reply_leaves_the_path_for_the_tools(self):
        outcome = Outcome("T", "a.md", "/x/a.html", None, 3, 39, 37, 5, 2, "It works.")
        self.assertIn("/x/a.html", outcome.spoken())
        reply = reply_of(outcome.spoken())
        self.assertEqual(reply, f"{READY} It works. I checked 39 claims against 3 sources and marked the 2 I couldn't confirm.")
        self.assertEqual(reply_of("Research stopped at the gather step: nothing."), "")


class TheModelDoesNotRetellIt(unittest.TestCase):
    def test_its_own_version_is_replaced(self):
        agent = nvidia()
        agent.context.researcher = lambda request: Outcome("T", "a.md", "/x/a.html", None, 3, 39, 39, 0, 0, "It works.").spoken()
        replies = [call("research_report", '{"request": "heat pumps"}'),
                   {"role": "assistant", "content": "Studies in Alaska and Norway confirm 80% at -25°C."}]
        with mock.patch.object(type(agent), "_chat", side_effect=lambda *a, **k: replies.pop(0)):
            result = agent.run("research heat pumps", lambda event: None, threading.Event())
        self.assertIn("It works.", result.summary)
        self.assertNotIn("Alaska", result.summary)
        self.assertNotIn("Alaska", str(agent.history))


class TheSteps(unittest.TestCase):
    def test_each_step_is_said_in_words(self):
        said: list[str] = []
        pages = {"https://a": ("A", PAGE_A), "https://b": ("B", PAGE_B)}
        ResearchPipeline(FakeBrain(SCRIPT), search=lambda q, count=6: [{"url": u, "title": t} for u, (t, _) in pages.items()],
                         read=lambda url, limit=0: pages[url], save=lambda m, t, **k: ("a.md", "a.html", []),
                         doing=said.append).run("zen 6")
        self.assertIn("Reading 2 sources for facts", said)
        self.assertTrue(any(line.startswith("Checking ") for line in said))
        self.assertEqual(said[-1], "")

    def test_a_deleted_list_item_leaves_no_empty_number(self):
        text, _ = ResearchPipeline._apply("1. One [1].\n2. Two [1].\n3. Three [1].\n", {"Two [1].": ""})
        self.assertEqual(text, "1. One [1].\n3. Three [1].\n")

    def test_an_abbreviation_does_not_end_a_sentence(self):
        self.assertEqual(len(claims_of("The limit is 750 vs. GWP 2088 before [6].")), 1)


if __name__ == "__main__":
    unittest.main()
