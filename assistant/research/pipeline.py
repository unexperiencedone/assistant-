"""Research as fixed steps: plan, gather, notes, draft, standard, fact check, save.

The free tool loop left every decision to the model -- when to stop searching, what to
trust, what to write -- and on 2026-11-10/11 it searched past the point of having enough,
took a competitor's project for a problem statement, and stated a memory-channel count
no source gave. Here the code owns the order and the evidence; the model reasons inside
each step and returns JSON or Markdown that the code checks before going on:

1. plan     (thinking)  title, questions, queries, the local files and URLs named
2. gather   (code)      search, choose sources by rule, read pages and files
3. notes    (model)     facts per source, each with a verbatim quote; a quote that is not
                        in the source drops its fact (grounding.quote_in)
4. draft    (thinking)  the report from verified facts only, cited [n]
5. standard (code+model) report.check, one revision if it misses the standard
6. check    (code+thinking) every cited sentence: its numbers must be in a cited source
                        (grounding.missing_numbers), then a judge rules on the claim; what
                        fails is corrected in one revision, checked again, and anything
                        still unproven is marked *(unverified)* in the text
7. save                 the report with its Sources (written by code, not the model) and a
                        Fact check appendix; the full trace beside it in data/research

A step that cannot do its job raises StepFailed, which names the step and the reason:
the same rule as the tool loop's stall watch, stop and say why.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from . import grounding

log = logging.getLogger("nova.research")

SOURCE_CHARS = 12_000        # one notes call reads at most this much of a source
MIN_SOURCE_CHARS = 400       # a page shorter than this is a cookie wall, not a source
PER_DOMAIN = 2


class StepFailed(RuntimeError):
    def __init__(self, step: str, reason: str) -> None:
        super().__init__(f"{step}: {reason}")
        self.step, self.reason = step, reason


@dataclass
class Source:
    n: int
    title: str
    where: str           # URL or local path
    kind: str            # "web" | "file"
    text: str = field(repr=False, default="")


@dataclass
class Fact:
    source: int
    claim: str
    quote: str
    question: int = 0


@dataclass
class Claim:
    id: int
    text: str
    cited: list[int]


READY = "The report is ready and open."
FILE_LINE = "Saved as: "


def reply_of(result: str) -> str:
    """The reply in a finished report's tool result, or "" when it didn't finish."""
    return result.split(f"\n{FILE_LINE}", 1)[0] if result.startswith(READY) else ""


@dataclass
class Outcome:
    title: str
    md_path: Path
    html_path: Path
    trace_path: Path | None
    sources: int
    claims: int
    supported: int
    corrected: int
    unverified: int
    summary: str = ""            # the report's own checked sentences (checked_summary)

    def spoken(self) -> str:
        """The whole reply. It is said as it stands, never retold by the model: on 2026-12-19
        a retelling of a checked report added field studies, figures and a table of models
        that were nowhere in it."""
        sources = f"{self.sources} source{'s' if self.sources != 1 else ''}"
        checked = f"I checked {self.claims} claims against {sources}" + (
            f" and marked the {self.unverified} I couldn't confirm" if self.unverified else ", and all of them held")
        return f"{READY} {self.summary} {checked}.".replace("  ", " ") + f"\n{FILE_LINE}{self.html_path}"


# -- talking to the model ------------------------------------------------------------------
def parse_json(text: str) -> Any:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip(), flags=re.I)
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                continue
    return None


class Brain:
    """One chat model asked one question at a time, tools off, thinking per step."""

    def __init__(self, agent: Any, cancel: threading.Event | None = None) -> None:
        self.agent = agent
        self.cancel = cancel or threading.Event()

    def ask(self, step: str, system: str, user: str, think: bool = False) -> str:
        from ..agents.chat_api import Cancelled, ChatApiError

        if self.cancel.is_set():
            raise StepFailed(step, "cancelled")
        self.agent._research = think          # NvidiaAgent._extra_body reads it
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for attempt in (1, 2):
            try:
                message = self.agent._chat(messages, self.cancel, with_tools=False)
                return (message.get("content") or "").strip()
            except Cancelled:
                raise StepFailed(step, "cancelled") from None
            except ChatApiError as exc:
                # A timeout or a 5xx is the network, not the request: once more, then stop.
                # One timed-out call threw away sixteen minutes of work on 2026-11-11.
                transient = getattr(exc, "status", 0) in (0, 500, 502, 503, 504)
                if attempt == 2 or not transient:
                    raise StepFailed(step, str(exc)) from exc
                log.info("research %s: retrying after %s", step, exc)
        raise StepFailed(step, "unreachable")

    def ask_json(self, step: str, system: str, user: str, think: bool = False) -> dict:
        reply = self.ask(step, system, user, think)
        data = parse_json(reply)
        if not isinstance(data, dict):
            reply = self.ask(step, system, user + "\n\nYour last reply was not valid JSON. "
                             "Reply with the JSON object only, nothing before or after it.", think)
            data = parse_json(reply)
        if not isinstance(data, dict):
            raise StepFailed(step, "the model did not return valid JSON twice")
        return data


# -- the claims in a report, found by code -------------------------------------------------
_SENTENCE = re.compile(r"(?<=[.!?])(?<!\bvs\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bU\.S\.)\s+(?=[\[(\"'A-Z0-9])")
_SKIP_SECTIONS = ("sources", "fact check", "references")


def claims_of(markdown: str) -> list[Claim]:
    """Every sentence (or table row) that states something: cited ones, and uncited ones
    with a number in them. Headings, diagrams, captions, the metadata line and the Sources
    list are not claims."""
    out: list[Claim] = []
    fenced = skipping = False
    for index, raw in enumerate(markdown.splitlines()):
        line = raw.strip()
        if line.startswith("```"):
            fenced = not fenced
            continue
        if fenced or not line:
            continue
        if line.startswith("#"):
            skipping = line.lstrip("#").strip().lower().startswith(_SKIP_SECTIONS)
            continue
        if skipping or re.match(r"^\*?_?(figure|table)\s+\d+\s*:", line, re.I):
            continue
        if index < 6 and re.search(r"date|sources?\b", line, re.I) and re.match(r"\W*(?:date\b|\d{4}-)", line, re.I):
            continue                                   # the metadata line
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            pieces = [" | ".join(cells)]
        else:
            body = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+|>\s*)+", "", line)
            body = re.sub(r"^\*\*[^*]{1,40}:\*\*\s*", "", body)
            pieces = []
            for sentence in _SENTENCE.split(body):
                if pieces and re.match(r"^(\[\d+\])+\s*$", sentence):
                    pieces[-1] += " " + sentence       # "... N2P. [1]"
                else:
                    pieces.append(sentence)
        for piece in pieces:
            cited = grounding.citations(piece)
            if cited or grounding.numbers(piece):
                out.append(Claim(len(out) + 1, piece.strip(), cited))
    return out


def mark_unverified(markdown: str, sentences: list[str]) -> str:
    for sentence in sentences:
        if sentence and sentence in markdown:
            markdown = markdown.replace(sentence, sentence.rstrip() + " *(unverified)*", 1)
    return markdown


def checked_summary(markdown: str, limit: int = 420) -> str:
    """The executive summary's sentences that passed the check, without their citations."""
    found = re.search(r"^>?\s*\*\*Executive summary:\*\*\s*(.+?)(?=\n\s*\n|\Z)", markdown, re.I | re.M | re.S)
    if not found:
        return ""
    text = " ".join(re.sub(r"^>\s?", "", line) for line in found.group(1).splitlines())
    # The mark follows its sentence's full stop: pull it inside, so it stays with that sentence.
    text = re.sub(r"([.!?])\s+\*\(unverified\)\*", r" (unverified)\1", text)
    kept: list[str] = []
    for sentence in _SENTENCE.split(text):
        if "(unverified)" in sentence:
            continue
        clean = re.sub(r"\s+([.,;])", r"\1", re.sub(r"\s*\[\d+\]|\*\*", "", sentence)).strip()
        if clean and sum(map(len, kept)) + len(clean) <= limit:
            kept.append(clean)
        elif kept:
            break
    return " ".join(kept)


def replace_section(markdown: str, heading: str, body: str) -> str:
    """Swap one '## heading' section for `body` (appended when absent)."""
    pattern = re.compile(rf"^##\s+{re.escape(heading)}\b.*?(?=^##\s|\Z)", re.I | re.M | re.S)
    if pattern.search(markdown):
        return pattern.sub(lambda _m: body.rstrip() + "\n\n", markdown, count=1).rstrip() + "\n"   # a path's \ is text
    return markdown.rstrip() + "\n\n" + body.rstrip() + "\n"


# -- the pipeline ----------------------------------------------------------------------------
class ResearchPipeline:
    def __init__(self, brain: Brain, *, search: Callable | None = None, read: Callable | None = None,
                 read_file: Callable | None = None, find_file: Callable | None = None,
                 save: Callable | None = None, trace_dir: Path | None = None,
                 max_sources: int = 8, judge_batch: int = 10, workers: int = 3,
                 progress: Callable[[str, str], None] | None = None,
                 doing: Callable[[str], None] | None = None) -> None:
        from ..agents import web
        from ..automation import documents, report

        self.brain = brain
        self.search = search or web.search
        self.read = read or web.read
        self.read_file = read_file or documents.text_of
        self.find_file = find_file or (lambda name: None)
        self.save = save or report.write_report
        self.trace_dir = trace_dir
        self.max_sources = max(1, max_sources)
        self.judge_batch = max(1, judge_batch)
        self.workers = max(1, workers)
        self.progress = progress or (lambda step, text: None)
        self.doing = doing or (lambda text: None)      # the step in hand, in words, for the screen
        self.trace: dict[str, Any] = {"steps": []}

    def _mark(self, step: str, started: float, **facts: Any) -> None:
        entry = {"step": step, "seconds": round(time.time() - started, 1), **facts}
        self.trace["steps"].append(entry)
        summary = ", ".join(f"{k}={v}" for k, v in facts.items() if isinstance(v, (int, str)) and len(str(v)) < 60)
        log.info("research %s %.1fs %s", step, entry["seconds"], summary)
        self.progress(step, summary)

    # 1 ---------------------------------------------------------------------------------
    def plan(self, request: str) -> dict:
        started = time.time()
        data = self.brain.ask_json("plan", (
            f"You plan a research report. Today is {time.strftime('%Y-%m-%d')}. Reply with JSON only."), (
            f"Request:\n{request}\n\nReturn this JSON object:\n"
            '{"title": "the report title", '
            '"questions": ["3 to 6 questions the report must answer"], '
            '"queries": ["3 to 8 web search queries that would find the sources; [] if the web is not needed"], '
            '"files": ["local files the request names, by name or path; [] if none"], '
            '"urls": ["web addresses the request names; [] if none"]}\n'
            "Queries should look for primary and authoritative sources (official pages, documentation, papers, "
            "the original announcement), and must not assume an answer."), think=True)
        questions = [str(q).strip() for q in data.get("questions") or [] if str(q).strip()][:6]
        if not questions:
            raise StepFailed("plan", "the plan had no questions to answer")
        plan = {"title": str(data.get("title") or "Research report").strip()[:120],
                "questions": questions,
                "queries": [str(q).strip() for q in data.get("queries") or [] if str(q).strip()][:8],
                "files": [str(f).strip() for f in data.get("files") or [] if str(f).strip()][:6],
                "urls": [str(u).strip() for u in data.get("urls") or [] if str(u).strip().startswith("http")][:6]}
        # What the request itself names is gathered whether or not the plan noticed it.
        plan["urls"] += [u for u in re.findall(r"https?://[^\s)\"'>]+", request) if u not in plan["urls"]]
        plan["files"] += [p for p in re.findall(r"(?:~|/home/)[^\s'\"]+\.\w{2,5}", request) if p not in plan["files"]]
        self.trace["plan"] = plan
        self._mark("plan", started, questions=len(questions), queries=len(plan["queries"]),
                   files=len(plan["files"]))
        return plan

    # 2 ---------------------------------------------------------------------------------
    def gather(self, plan: dict) -> list[Source]:
        started = time.time()
        sources: list[Source] = []
        failures: list[str] = []
        for name in plan["files"]:
            path = name if Path(name).expanduser().exists() else self.find_file(name)
            if not path:
                failures.append(f"{name}: not found")
                continue
            try:
                where, text = self.read_file(path)
                sources.append(Source(len(sources) + 1, Path(where).name, str(where), "file", text))
            except Exception as exc:
                failures.append(f"{name}: {exc}")

        candidates: list[tuple[str, str]] = [(url, url) for url in plan["urls"]]
        ranked: list[list[dict]] = []
        for query in plan["queries"]:
            try:
                ranked.append(self.search(query, count=6) or [])
            except Exception as exc:
                failures.append(f"search '{query}': {exc}")
        # Round robin across the queries, so one query's ten near-copies can't crowd out
        # the others; at most PER_DOMAIN from one site.
        domains: dict[str, int] = {}
        seen = {url for url, _ in candidates}
        for rank in range(max((len(r) for r in ranked), default=0)):
            for rows in ranked:
                if rank >= len(rows):
                    continue
                url = str(rows[rank].get("url") or "")
                domain = urlparse(url).netloc.lower().removeprefix("www.")
                if not url.startswith("http") or url in seen or domains.get(domain, 0) >= PER_DOMAIN:
                    continue
                seen.add(url)
                domains[domain] = domains.get(domain, 0) + 1
                candidates.append((url, str(rows[rank].get("title") or url)))

        room = self.max_sources
        pool = candidates[:room * 2]

        def fetch(item: tuple[str, str]) -> tuple[str, str, str]:
            url, title = item
            try:
                got_title, text = self.read(url, limit=SOURCE_CHARS)
                return url, got_title or title, text or ""
            except Exception as exc:
                return url, title, f"__failed__ {exc}"

        with ThreadPoolExecutor(max_workers=4) as executor:
            fetched = list(executor.map(fetch, pool))
        for url, title, text in fetched:
            if room <= 0:
                break
            if text.startswith("__failed__") or len(text.strip()) < MIN_SOURCE_CHARS:
                failures.append(f"{url}: {'unreadable' if text.startswith('__failed__') else 'too short'}")
                continue
            sources.append(Source(len(sources) + 1, title.strip()[:160], url, "web", text))
            room -= 1
        self.trace["sources"] = [{k: v for k, v in asdict(s).items() if k != "text"} | {"chars": len(s.text)}
                                 for s in sources]
        self.trace["gather_failures"] = failures
        if not sources:
            raise StepFailed("gather", "no source could be read" + (f" ({failures[0]})" if failures else ""))
        self._mark("gather", started, sources=len(sources), failed=len(failures))
        return sources

    # 3 ---------------------------------------------------------------------------------
    def notes(self, plan: dict, sources: list[Source]) -> tuple[list[Fact], int]:
        started = time.time()
        questions = "\n".join(f"{i}. {q}" for i, q in enumerate(plan["questions"], 1))
        jobs = [(source, source.text[i:i + SOURCE_CHARS])
                for source in sources for i in range(0, min(len(source.text), SOURCE_CHARS * 3), SOURCE_CHARS)]

        def extract(job: tuple[Source, str]) -> list[Fact]:
            source, chunk = job
            data = self.brain.ask_json("notes", "You extract facts from one source for a research report. "
                                       "Reply with JSON only.", (
                f"Questions the report answers:\n{questions}\n\nSource [{source.n}] {source.title} ({source.where}):\n"
                f"<<<\n{chunk}\n>>>\n\nReturn {{\"facts\": [...]}} with up to 12 facts relevant to the questions, "
                'each {"claim": "one self-contained factual statement", "quote": "the exact words from the source '
                'that support it, copied character for character, 8 to 40 words", "question": <number>}. '
                "Only what this source states; nothing from your own knowledge. If it says nothing relevant, "
                'return {"facts": []}.'))
            facts = []
            for item in data.get("facts") or []:
                if isinstance(item, dict) and item.get("claim") and item.get("quote"):
                    facts.append(Fact(source.n, str(item["claim"]).strip(), str(item["quote"]).strip(),
                                      int(item.get("question") or 0) if str(item.get("question") or "0").isdigit() else 0))
            return facts

        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            found = [fact for batch in executor.map(extract, jobs) for fact in batch]
        by_n = {s.n: s for s in sources}
        kept = [f for f in found if grounding.quote_in(f.quote, by_n[f.source].text)]
        dropped = len(found) - len(kept)
        self.trace["facts"] = [asdict(f) for f in kept]
        self.trace["facts_dropped"] = [asdict(f) for f in found if f not in kept]
        if not kept:
            raise StepFailed("notes", f"none of the {len(found)} facts from {len(sources)} sources had a quote "
                             "that is really in its source")
        self._mark("notes", started, facts=len(kept), dropped=dropped)
        return kept, dropped

    # 4 ---------------------------------------------------------------------------------
    @staticmethod
    def _facts_text(facts: list[Fact], sources: list[Source], only: set[int] | None = None) -> str:
        lines = []
        for source in sources:
            if only is not None and source.n not in only:
                continue
            mine = [f for f in facts if f.source == source.n]
            if not mine:
                continue
            lines.append(f"[{source.n}] {source.title} ({source.where})")
            lines += [f"  - {f.claim} (quote: \"{f.quote}\")" for f in mine]
        return "\n".join(lines)

    def draft(self, request: str, plan: dict, sources: list[Source], facts: list[Fact]) -> str:
        from ..automation.report import STANDARD

        started = time.time()
        cited = sorted({f.source for f in facts})
        text = self.brain.ask("draft", (
            "You write a research report in Markdown from verified facts. "
            + STANDARD.replace("{today}", time.strftime("%Y-%m-%d"))), (
            f"Request: {request}\n\nTitle: {plan['title']}\n\nQuestions to answer:\n"
            + "\n".join(f"{i}. {q}" for i, q in enumerate(plan["questions"], 1))
            + f"\n\nVerified facts, by source ({len(cited)} sources):\n{self._facts_text(facts, sources)}\n\n"
            "Rules: use only these facts. Cite every factual sentence and table row with its source numbers "
            "like [2] or [1][3]. State no number, name or date that is not in the facts. Where facts disagree, "
            "say so and cite both. Where the facts don't answer a question, say that the sources don't cover it. "
            "Write the Sources section as a numbered list of the sources above, keeping their numbers. "
            "Reply with the Markdown report only."), think=True)
        text = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", text.strip(), flags=re.I)
        if not text.lstrip().startswith("#") or len(text) < 400:
            raise StepFailed("draft", "the draft came back empty or without a title")
        self._mark("draft", started, chars=len(text))
        return text

    # 5 ---------------------------------------------------------------------------------
    def standard(self, markdown: str) -> str:
        from ..automation.report import check

        started = time.time()
        notes = check(markdown)
        if notes:
            revised = self._revise("standard", markdown, "Fix only these problems against the document standard, "
                                   "and change nothing else:\n- " + "\n- ".join(notes))
            markdown = revised or markdown
        self._mark("standard", started, problems=len(notes), left=len(check(markdown)))
        return markdown

    def _revise(self, step: str, markdown: str, instructions: str, think: bool = False) -> str | None:
        """A revision, or None when it came back broken (much shorter, or untitled)."""
        revised = self.brain.ask(step, "You revise a Markdown report. Reply with the whole revised report only.",
                                 f"{instructions}\n\nThe report:\n<<<\n{markdown}\n>>>", think=think)
        revised = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", revised.strip(), flags=re.I)
        if not revised.lstrip().startswith("#") or len(revised) < len(markdown) * 0.6:
            self.trace.setdefault("rejected_revisions", []).append(step)
            return None
        return revised

    # 6 ---------------------------------------------------------------------------------
    def _check_once(self, markdown: str, sources: list[Source], facts: list[Fact],
                    only: set[str] | None = None) -> tuple[list[Claim], list[dict]]:
        """(claims, flags): every claim checked by number, then judged; flags say why.
        `only` limits it to those sentences -- a re-check after corrections need not
        re-judge the claims that already passed."""
        by_n = {s.n: s for s in sources}
        claims = [c for c in claims_of(markdown) if only is None or c.text in only]
        flags: dict[int, dict] = {}
        for claim in claims:
            cited = [n for n in claim.cited if n in by_n]
            if claim.cited and not cited:
                flags[claim.id] = {"claim": claim.text, "problem": f"cites a source that doesn't exist ({claim.cited})"}
                continue
            texts = [by_n[n].text for n in (cited or by_n)]
            missing = grounding.missing_numbers(claim.text, texts)
            if missing:
                flags[claim.id] = {"claim": claim.text,
                                   "problem": f"states {', '.join(missing)}, which no {'cited ' if cited else ''}source contains"}
        to_judge = [c for c in claims if c.id not in flags]

        def judge(batch: list[Claim]) -> dict[int, dict]:
            wanted = {n for c in batch for n in c.cited} or set(by_n)
            listed = "\n".join(f"{c.id}. {c.text}" + ("" if c.cited else "  (no citation: judge against all facts)")
                               for c in batch)
            data = self.brain.ask_json("check", (
                "You are a strict fact checker. A claim is supported only if the facts listed state it; "
                "plausible or well known is not enough. Reply with JSON only."), (
                f"Facts, by source:\n{self._facts_text(facts, sources, wanted)}\n\nClaims from the report:\n{listed}\n\n"
                'Return {"verdicts": [{"id": <claim number>, "verdict": "supported" | "unsupported" | "contradicted", '
                '"fix": "the sentence corrected to match the facts, or empty to delete it", "why": "one short reason"}]} '
                "with one verdict per claim."), think=True)
            return {int(v.get("id")): v for v in data.get("verdicts") or []
                    if isinstance(v, dict) and str(v.get("id", "")).isdigit()}

        batches = [to_judge[i:i + self.judge_batch] for i in range(0, len(to_judge), self.judge_batch)]
        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            judged = list(executor.map(judge, batches))
        for batch, verdicts in zip(batches, judged):
            for claim in batch:
                verdict = verdicts.get(claim.id)
                if verdict is None:
                    flags[claim.id] = {"claim": claim.text, "problem": "the checker gave no verdict"}
                elif str(verdict.get("verdict", "")).lower() != "supported":
                    flags[claim.id] = {"claim": claim.text, "problem": str(verdict.get("why") or verdict.get("verdict")),
                                       "fix": str(verdict.get("fix") or "")}
        return claims, [flags[k] for k in sorted(flags)]

    def _fixes(self, flags: list[dict], sources: list[Source], facts: list[Fact]) -> dict[str, str]:
        """sentence -> its replacement ("" deletes it). The judge's own fixes first; the
        flags it gave none for (a number no source has, no verdict) get one short call."""
        fixes = {f["claim"]: f["fix"] for f in flags if f.get("fix")}
        rest = [f for f in flags if f["claim"] not in fixes]
        if rest:
            wanted = {n for f in rest for n in grounding.citations(f["claim"])} or {s.n for s in sources}
            listed = "\n".join(f"{i}. \"{f['claim']}\" -- {f['problem']}" for i, f in enumerate(rest, 1))
            data = self.brain.ask_json("correct", (
                "You correct sentences in a report so they say only what the facts support. Reply with JSON only."), (
                f"Facts, by source:\n{self._facts_text(facts, sources, wanted)}\n\nSentences that failed the fact "
                f"check:\n{listed}\n\nReturn {{\"fixes\": [{{\"id\": <number>, \"sentence\": \"the corrected sentence, "
                "keeping its [n] citations, or empty to delete it\"}]}. Use only the facts above."), think=True)
            for item in data.get("fixes") or []:
                if isinstance(item, dict) and str(item.get("id", "")).isdigit() and 1 <= int(item["id"]) <= len(rest):
                    fixes[rest[int(item["id"]) - 1]["claim"]] = str(item.get("sentence") or "").strip()
        return fixes

    @staticmethod
    def _apply(markdown: str, fixes: dict[str, str]) -> tuple[str, set[str]]:
        """Swap each failed sentence for its fix in place. A fix that dropped the
        citations gets the original's back; a table row (not one sentence in the text)
        is left for the unverified mark. Returns the new text and the sentences now in it."""
        changed: set[str] = set()
        for old, new in fixes.items():
            if " | " in old or old not in markdown:
                continue
            if new and not grounding.citations(new):
                new = new.rstrip(" .") + " " + "".join(f"[{n}]" for n in grounding.citations(old)) + "."
            markdown = markdown.replace(old, new, 1)
            if new:
                changed.add(new)
        markdown = re.sub(r"(?m)^[ \t]*(?:\d+[.)]|[-*+])[ \t]*\n", "", markdown)   # an item whose sentence was deleted
        markdown = re.sub(r"[ \t]{2,}", " ", markdown)
        return markdown, changed

    def fact_check(self, markdown: str, sources: list[Source], facts: list[Fact]) -> tuple[str, dict]:
        started = time.time()
        claims, flags = self._check_once(markdown, sources, facts)
        first, failure = len(flags), ""
        if flags:
            try:
                markdown, changed = self._apply(markdown, self._fixes(flags, sources, facts))
                rechecked: list[dict] = []
                if changed:
                    _, rechecked = self._check_once(markdown, sources, facts, only=changed)
                # Still flagged: what the re-check failed, plus what could not be swapped.
                still = {f["claim"]: f for f in rechecked + [f for f in flags if f["claim"] in markdown]}
                flags = list(still.values())
            except StepFailed as exc:
                # The draft is checked and worth keeping: its failures are marked, the
                # reason is written into the appendix, and nothing is thrown away.
                failure = f"the correction step failed ({exc.reason}), so flagged claims are marked instead"
        markdown = mark_unverified(markdown, [f["claim"] for f in flags])
        total = len(claims_of(markdown))
        result = {"claims": total, "flagged_first": first, "unverified": flags, "failure": failure,
                  "corrected": max(0, first - len(flags)), "supported": max(0, total - len(flags))}
        self.trace["fact_check"] = result
        self._mark("check", started, claims=total, flagged=first, unverified=len(flags))
        return markdown, result

    # 7 ---------------------------------------------------------------------------------
    def assemble(self, markdown: str, sources: list[Source], checked: dict, dropped: int) -> str:
        # Only the sources the report cites, under their own numbers: a list of everything
        # gathered credited five pages the SIH report never used.
        used = {n for claim in claims_of(markdown) for n in claim.cited}
        sources = [s for s in sources if s.n in used] or sources
        markdown = self._metadata(markdown, len(sources))
        listing = "\n".join(f"{s.n}. [{s.title}]({s.where})" if s.kind == "web" else f"{s.n}. {s.title} (local file: {s.where})"
                            for s in sources)
        markdown = replace_section(markdown, "Sources", f"## Sources\n\n{listing}\n")
        unverified = checked["unverified"]
        appendix = (f"## Fact check\n\n> **Fact check:** {checked['claims']} claims were checked against the sources "
                    f"they cite: {checked['supported']} supported, {checked['corrected']} corrected in revision, "
                    f"{len(unverified)} still unverified"
                    + (" and marked *(unverified)* in the text" if unverified else "")
                    + f". {dropped} extracted facts were left out because their quote wasn't found in the source."
                    + (f" Note: {checked['failure']}." if checked.get("failure") else "") + "\n")
        if unverified:
            appendix += "\n" + "\n".join(f"- \"{f['claim'][:200]}\": {f['problem']}" for f in unverified) + "\n"
        return replace_section(markdown, "Fact check", appendix)

    @staticmethod
    def _metadata(markdown: str, count: int) -> str:
        """The standard's metadata line, by code when the draft left it out."""
        lines = markdown.splitlines()
        if any(re.search(r"\bdate\b|^\W*\d{4}-\d\d-\d\d\b", line, re.I) for line in lines[1:6]):
            return markdown
        title = next((i for i, line in enumerate(lines) if line.startswith("# ")), 0)
        lines[title + 1:title + 1] = ["", f"*Date: {time.strftime('%Y-%m-%d')} | Sources: {count}*"]
        return "\n".join(lines)

    def run(self, request: str) -> Outcome:
        began = time.time()
        self.trace.update(request=request, started=began)
        try:
            self.doing("Planning the questions")
            plan = self.plan(request)
            self.doing(f"Finding sources for {len(plan['questions'])} questions")
            sources = self.gather(plan)
            self.doing(f"Reading {len(sources)} sources for facts")
            facts, dropped = self.notes(plan, sources)
            self.doing(f"Writing from {len(facts)} quoted facts")
            markdown = self.draft(request, plan, sources, facts)
            self.doing("Tidying the layout")
            markdown = self.standard(markdown)
            self.doing(f"Checking {len(claims_of(markdown))} claims against the sources")
            markdown, checked = self.fact_check(markdown, sources, facts)
            self.doing("Saving the report")
            markdown = self.assemble(markdown, sources, checked, dropped)
            started = time.time()
            md_path, html_path, notes = self.save(markdown, plan["title"])
            self.trace["standard_left"] = notes
            self._mark("save", started, path=str(html_path))
            self.doing("")
        except StepFailed as exc:
            self.doing("")
            self.trace["failed"] = {"step": exc.step, "reason": exc.reason}
            self._write_trace(began)
            raise
        trace_path = self._write_trace(began)
        cited = {n for claim in claims_of(markdown) for n in claim.cited}
        return Outcome(plan["title"], md_path, html_path, trace_path, len(cited) or len(sources), checked["claims"],
                       checked["supported"], checked["corrected"], len(checked["unverified"]),
                       checked_summary(markdown))

    def _write_trace(self, began: float) -> Path | None:
        if not self.trace_dir:
            return None
        self.trace["seconds"] = round(time.time() - began, 1)
        slug = re.sub(r"[^a-z0-9]+", "-", str((self.trace.get("plan") or {}).get("title", "research")).lower())[:60]
        path = Path(self.trace_dir) / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug.strip('-') or 'research'}.json"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self.trace, indent=1, default=str), encoding="utf-8")
            return path
        except OSError:
            return None
