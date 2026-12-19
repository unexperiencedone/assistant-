"""The research pipeline: fixed steps, and checks no model can talk its way past.

The fake brain below answers each step from a script, so what is tested is the code's
side of every step: what it keeps, what it drops, what it flags and what it writes.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from assistant.research import grounding
from assistant.research.pipeline import Claim, ResearchPipeline, StepFailed, claims_of, parse_json

PAGE_A = ("AMD's EPYC Venice processors support 16 memory channels per socket and up to 256 cores. "
          "The compute dies are made on TSMC N2P. ") * 10
PAGE_B = ("Zen 6 adds a larger branch predictor and a wider decoder than Zen 5, according to the "
          "architecture briefing. ") * 10

REPORT = """# Zen 6

*Date: 2026-11-11 | Sources: 2*

> **Executive summary:** Venice reaches 256 cores [1].

## Findings

### Finding 1: Memory

Venice supports 12 memory channels per socket [1]. Zen 6 has a wider decoder than Zen 5 [2].

As Figure 1 below shows, the cores sit on N2P dies.

```mermaid
flowchart LR
  A[N2P die] --> B[Venice]
```

*Figure 1: Venice — compute dies on N2P feed one package.*

Table 1 below compares them.

| Part | Cores |
|---|---|
| Venice | 256 [1] |

*Figure 2: Core counts — Venice is the largest part.*

## Sources

1. something the model made up
"""


class FakeBrain:
    def __init__(self, script: dict) -> None:
        self.script = script
        self.calls: list[tuple[str, bool]] = []

    def ask(self, step, system, user, think=False):
        self.calls.append((step, think))
        answer = self.script[step]
        return answer(user) if callable(answer) else answer

    def ask_json(self, step, system, user, think=False):
        reply = self.ask(step, system, user, think)
        return reply if isinstance(reply, dict) else json.loads(reply)


def pipeline(script: dict, saved: list | None = None, **kw) -> ResearchPipeline:
    pages = {"https://a.example/venice": ("Venice", PAGE_A), "https://b.example/zen6": ("Zen 6", PAGE_B)}

    def save(markdown, title, **_k):
        if saved is not None:
            saved.append(markdown)
        return Path("/tmp/r.md"), Path("/tmp/r.html"), []

    return ResearchPipeline(
        FakeBrain(script),
        search=lambda q, count=6: [{"url": u, "title": t} for u, (t, _) in pages.items()],
        read=lambda url, limit=0: pages[url],
        save=save, **kw)


def notes_for(user: str) -> dict:
    if "Source [1]" in user:
        return {"facts": [
            {"claim": "Venice has 16 memory channels per socket", "quote": "support 16 memory channels per socket and up to 256 cores", "question": 1},
            {"claim": "Venice has 24 channels", "quote": "Venice processors support 24 memory channels", "question": 1}]}
    return {"facts": [{"claim": "Zen 6 has a wider decoder", "quote": "a larger branch predictor and a wider decoder than Zen 5", "question": 2}]}


def verdicts_for(user: str) -> dict:
    ids = [int(line.split(".", 1)[0]) for line in user.split("Claims from the report:\n", 1)[1].splitlines()
           if line[:1].isdigit()]
    return {"verdicts": [{"id": i, "verdict": "supported", "fix": "", "why": "stated"} for i in ids]}


SCRIPT = {
    "plan": {"title": "Zen 6", "questions": ["How much memory bandwidth?", "What changed in the core?"],
             "queries": ["zen 6 venice memory channels"], "files": [], "urls": []},
    "notes": notes_for,
    "draft": REPORT,
    "standard": REPORT,
    "check": verdicts_for,
    "correct": {"fixes": [{"id": 1, "sentence": "Venice supports 16 memory channels per socket [1]."}]},
}


class Grounding(unittest.TestCase):
    def test_a_real_quote_is_found_across_typography(self) -> None:
        self.assertTrue(grounding.quote_in("Zen 6 adds a larger branch predictor", "Zen 6 adds a  larger branch predictor"))
        self.assertTrue(grounding.quote_in("“support 16 memory channels” ... up to 256 cores", PAGE_A))

    def test_pdf_layout_does_not_fail_a_real_quote(self) -> None:
        pdf = "• Problem Statement Title — Drishtikon: Agentic\n      Vision-Language Assistant for Remote-Sensing Imagery"
        self.assertTrue(grounding.quote_in("Problem Statement Title Drishtikon: Agentic Vision-Language Assistant", pdf))
        self.assertFalse(grounding.quote_in("Problem Statement Title Drishtikon: Agentic Vision Assistant", pdf))

    def test_an_invented_quote_is_not(self) -> None:
        self.assertFalse(grounding.quote_in("support 24 memory channels per socket", PAGE_A))
        self.assertFalse(grounding.quote_in("Venice", PAGE_A))          # too short to prove anything

    def test_numbers_skip_labels_and_citations(self) -> None:
        self.assertEqual(grounding.numbers("As Figure 2 shows, Venice has 16 channels [3]."), ["16"])
        self.assertEqual(grounding.numbers("12,000 users and 4.50 % growth"), ["12000", "4.5"])
        self.assertEqual(grounding.missing_numbers("cut by 5\u201315\u202f%", ["It falls 5-15% a season."]), [])

    def test_the_wrong_channel_count_is_caught(self) -> None:
        """The AMD report's error, caught by code."""
        self.assertEqual(grounding.missing_numbers("Venice supports 12 memory channels [1].", [PAGE_A]), ["12"])
        self.assertEqual(grounding.missing_numbers("Venice supports 16 memory channels [1].", [PAGE_A]), [])


class Claims(unittest.TestCase):
    def test_claims_are_cited_sentences_and_table_rows(self) -> None:
        texts = [c.text for c in claims_of(REPORT)]
        self.assertIn("Venice supports 12 memory channels per socket [1].", texts)
        self.assertIn("Zen 6 has a wider decoder than Zen 5 [2].", texts)
        self.assertIn("Venice | 256 [1]", texts)

    def test_headings_diagrams_captions_metadata_and_sources_are_not(self) -> None:
        texts = " ".join(c.text for c in claims_of(REPORT))
        self.assertEqual(claims_of("# T\n\n2026-12-19 | 6 sources\n"), [])
        for absent in ("Date: 2026", "flowchart", "Figure 1:", "made up", "### Finding"):
            self.assertNotIn(absent, texts)

    def test_parse_json_takes_it_out_of_prose(self) -> None:
        self.assertEqual(parse_json('Sure! ```json\n{"a": 1}\n```'), {"a": 1})


class Run(unittest.TestCase):
    def test_the_whole_pipeline(self) -> None:
        saved: list[str] = []
        with tempfile.TemporaryDirectory() as traces:
            p = pipeline(SCRIPT, saved, trace_dir=Path(traces))
            outcome = p.run("research Zen 6 and compile a report")
            trace = json.loads(next(Path(traces).glob("*.json")).read_text())
        final = saved[0]
        # notes: the invented quote's fact never reached the draft
        self.assertEqual(len(trace["facts"]), 2)
        self.assertEqual(trace["facts_dropped"][0]["quote"], "Venice processors support 24 memory channels")
        # check: code caught "12", the correction pass fixed it, the second check passed
        self.assertEqual(trace["fact_check"]["flagged_first"], 1)
        self.assertEqual(outcome.corrected, 1)
        self.assertEqual(outcome.unverified, 0)
        self.assertIn("16 memory channels", final)
        self.assertNotIn("12 memory channels", final)
        # assemble: Sources written by code, appendix present
        self.assertIn("1. [Venice](https://a.example/venice)", final)
        self.assertIn("*Date: 2026-11-11 | Sources: 2*", final)    # REPORT's own line, kept
        self.assertNotIn("made up", final)
        self.assertIn("## Fact check", final)
        self.assertIn("1 extracted facts were left out", final)
        # thinking where reasoning matters, not for extraction
        thought = {step for step, think in p.brain.calls if think}
        self.assertEqual(thought, {"plan", "draft", "check", "correct"})

    def test_what_stays_wrong_is_marked_in_the_text(self) -> None:
        script = dict(SCRIPT, correct={"fixes": [{"id": 1, "sentence": "Venice supports 12 memory channels per socket [1]."}]})
        saved: list[str] = []
        outcome = pipeline(script, saved).run("research Zen 6")
        self.assertEqual(outcome.unverified, 1)
        self.assertIn("Venice supports 12 memory channels per socket [1]. *(unverified)*", saved[0])
        self.assertIn("still unverified and marked", saved[0])

    def test_a_judge_that_rejects_a_claim_gets_it_corrected(self) -> None:
        def harsh(user: str) -> dict:
            ids = verdicts_for(user)["verdicts"]
            for v in ids:
                if "wider decoder" in user.split("Claims from the report:\n", 1)[1].splitlines()[ids.index(v)]:
                    v.update(verdict="unsupported", why="not stated")
            return {"verdicts": ids}

        p = pipeline(dict(SCRIPT, check=harsh))
        outcome = p.run("research Zen 6")
        self.assertGreaterEqual(p.trace["fact_check"]["flagged_first"], 2)
        self.assertGreaterEqual(outcome.unverified, 1)

    def test_a_broken_revision_is_refused(self) -> None:
        saved: list[str] = []
        uncaptioned = REPORT.replace("*Figure 2: Core counts — Venice is the largest part.*\n", "")
        p = pipeline(dict(SCRIPT, draft=uncaptioned, standard="# Zen 6\n\nshort"), saved)
        p.run("research Zen 6")
        self.assertIn("standard", p.trace["rejected_revisions"])
        self.assertIn("## Findings", saved[0])

    def test_unused_sources_are_not_credited_and_a_missing_date_is_added(self) -> None:
        saved: list[str] = []
        bare = REPORT.replace("*Date: 2026-11-11 | Sources: 2*\n", "").replace(
            "Zen 6 has a wider decoder than Zen 5 [2].", "Zen 6 has a wider decoder than Zen 5 [1].")
        pipeline(dict(SCRIPT, draft=bare, standard=bare), saved).run("research Zen 6")
        sources = saved[0].split("## Sources", 1)[1].split("## Fact check", 1)[0]
        self.assertIn("a.example", sources)
        self.assertNotIn("b.example", sources)
        self.assertRegex(saved[0], r"\*Date: \d{4}-\d{2}-\d{2} \| Sources: 1\*")

    def test_a_failed_correction_keeps_the_report_and_says_why(self) -> None:
        """The live SIH run: a timeout in correction threw away sixteen minutes of work."""
        def down(user):
            raise StepFailed("correct", "Couldn't reach NVIDIA: The read operation timed out.")

        saved: list[str] = []
        outcome = pipeline(dict(SCRIPT, correct=down), saved).run("research Zen 6")
        self.assertEqual(outcome.unverified, 1)
        self.assertIn("*(unverified)*", saved[0])
        self.assertIn("the correction step failed (Couldn't reach NVIDIA", saved[0])

    def test_a_judge_fix_is_applied_by_code_without_a_model_call(self) -> None:
        def fixing(user: str) -> dict:
            result = verdicts_for(user)
            lines = user.split("Claims from the report:\n", 1)[1].splitlines()
            for v, line in zip(result["verdicts"], lines):
                if "wider decoder" in line:
                    v.update(verdict="unsupported", why="overstated",
                             fix="Zen 6 has a wider decoder than Zen 5 per the briefing [2].")
            return result

        saved: list[str] = []
        p = pipeline(dict(SCRIPT, check=fixing), saved)
        p.run("research Zen 6")
        self.assertIn("Zen 6 has a wider decoder than Zen 5 per the briefing [2].", saved[0])

    def test_a_timeout_is_retried_once(self) -> None:
        from assistant.agents.chat_api import ChatApiError
        from assistant.research.pipeline import Brain

        calls = []

        class Agent:
            def _chat(self, messages, cancel=None, with_tools=True):
                calls.append(1)
                if len(calls) == 1:
                    raise ChatApiError("Couldn't reach NVIDIA: The read operation timed out.")
                return {"content": "fine"}

        self.assertEqual(Brain(Agent()).ask("draft", "s", "u"), "fine")
        self.assertEqual(len(calls), 2)

    def test_no_readable_source_stops_at_gather_with_the_reason(self) -> None:
        p = ResearchPipeline(FakeBrain(SCRIPT), search=lambda q, count=6: [{"url": "https://x.example", "title": "x"}],
                             read=lambda url, limit=0: ("x", "too short"), save=lambda *a, **k: None)
        with self.assertRaises(StepFailed) as failed:
            p.run("research it")
        self.assertEqual(failed.exception.step, "gather")
        self.assertIn("too short", failed.exception.reason)

    def test_all_quotes_invented_stops_at_notes(self) -> None:
        script = dict(SCRIPT, notes={"facts": [{"claim": "x", "quote": "words that are in no source at all here"}]})
        with self.assertRaises(StepFailed) as failed:
            pipeline(script).run("research it")
        self.assertEqual(failed.exception.step, "notes")

    def test_a_local_file_named_in_the_request_is_read(self) -> None:
        read: list[str] = []
        p = pipeline(dict(SCRIPT, plan=dict(SCRIPT["plan"], files=["VAYU.pdf"])),
                     find_file=lambda name: "/home/x/VAYU.pdf",
                     read_file=lambda path: read.append(path) or (Path(path), PAGE_B))
        p.run("analyze VAYU.pdf")
        self.assertEqual(read, ["/home/x/VAYU.pdf"])
        self.assertEqual(p.trace["sources"][0]["kind"], "file")


if __name__ == "__main__":
    unittest.main()
