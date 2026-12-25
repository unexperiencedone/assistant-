"""A terminal run that worked becomes a proposed automation (roadmap J3, AGENTS.md section 12).

When an online brain does a request through `run_command` and the request repeats (or the
owner says "remember that"), the commands it actually ran are already known: the Terminal
recorded each one with its verdict and exit status. So the proposal is written from that
record, not by asking a model to remember what it did:

- only commands that ran without asking and exited 0 are kept; a run that needed the
  owner's yes cannot become something that runs unattended, so it is not proposed;
- probes (`which`, `--help`, a bare `cd`) are dropped; reads before the last action were
  the brain finding its way and are dropped too; reads after it are the check, and their
  output is what the automation says;
- the part of the request that varies (a folder name, a number, a song) is found by
  matching the request's words against the commands, and becomes a `{what}` slot.

The result goes to automations/pending/ like every other proposal and passes the same
review (automation/review.py); nothing here makes it live. At run time a `command` step
goes through the driver's policy again (`run_step`), and a slot's value reaches PowerShell
only as an environment variable, so what was said can never become a second command.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .policy import ASK, REFUSE, Policy, reads_only
from .session import clean_env, prelude, shell

MAX_STEPS = 6
SLOT = "what"
_PROBE = re.compile(r"^\s*(?:get-command|gcm|where(?:\.exe)?|get-help|help|man|cd|set-location|sl|pwd|get-location)\b"
                    r"|\s--help\b|\s-\?\s*$|\s-h\s*$", re.I)
_STOP = {"a", "an", "the", "my", "me", "to", "of", "in", "on", "at", "it", "is", "and", "or", "for", "please",
         "can", "you", "what", "whats", "what's", "how", "much", "many", "i", "am", "are", "do", "does", "with",
         "this", "that", "some", "nova", "hey", "set", "make", "turn", "up", "down", "called", "named"}
# Where a slot's value may sit in a command: a whole word or path piece, never part of one
# ("volume" must not become a slot because the command says get-volume).
_BEFORE = set(" \t'\"/\\=:(")
_AFTER = set(" \t'\"/\\%;|&)")


@dataclass
class Proposal:
    name: str
    text: str                    # the TOML file
    commands: list[str]          # the commands kept, slots in place
    phrase: str
    value: str = ""              # what the slot stood for in the run it came from


def words_of(utterance: str) -> list[str]:
    """The request as the automation matcher sees it: lower case, punctuation gone."""
    words = re.sub(r"[^\w\s'-]", " ", (utterance or "").lower()).split()
    return words[1:] if words[:1] == ["nova"] else words


def propose(task_type: str, utterance: str, steps: Iterable[Any], answer: str = "", brain: str = "",
            home: str | Path | None = None) -> tuple[Proposal | None, str]:
    """The proposal for this run, or None and why not, in words for the log."""
    steps = list(steps)
    if any(s.tool in ("edit_file", "toml_set") and s.decision in ("run", "asked-yes") for s in steps):
        return None, "it changed a file with an edit tool, which an automation step can't repeat yet"
    runs = [s for s in steps if s.tool == "run"]
    asked = next((s for s in runs if s.decision == "asked-yes" and s.exit_code == 0), None)
    if asked is not None:
        return None, f"`{asked.arguments.get('command', '')}` needed your yes, and an automation runs without asking"
    kept: list[Any] = []
    for step in runs:
        command = str(step.arguments.get("command", "")).strip()
        if step.decision != "run" or step.exit_code != 0 or not command or _PROBE.search(command):
            continue
        if kept and kept[-1].arguments.get("command", "").strip() == command:
            continue
        kept.append(step)
    if not kept:
        return None, "no command in that run worked"
    acts = [i for i, s in enumerate(kept) if not reads_only(s.arguments["command"])]
    if acts:
        # Reads before the last action were the brain finding its way; reads after it are the check.
        kept = [s for i, s in enumerate(kept) if i in acts or i > acts[-1]]
        if not reads_only(kept[-1].arguments["command"]):
            return None, "nothing checked the result after the last command, so it could never be verified"
    if len(kept) > MAX_STEPS:
        return None, f"it took {len(kept)} commands; an automation that long should be written by hand"

    commands = [s.arguments["command"].strip() for s in kept]
    words = words_of(utterance)
    commands, phrase, value = _slot(words, commands)
    home = str(Path(home or Path.home()).expanduser())
    name = task_type.replace("_", " ").strip().capitalize() or "Terminal task"
    text = _toml(name, utterance, phrase, kept, commands, answer, brain, home)
    return Proposal(task_type, text, commands, phrase, value), ""


def task_shape(steps: Iterable[Any]) -> str:
    """A name for the kind of request, made from the commands that did it, for when the
    brain gave no [[TASK]] tag (the free models mostly don't): the same commands with
    other values ("set-volume 40%", "set-volume 60%") are the same kind of request."""
    proposal, _ = propose("terminal", "", steps)
    if proposal is None:
        return ""
    first = next((c for c in proposal.commands if not reads_only(c)), proposal.commands[0])
    words = [os.path.basename(w) for w in re.split(r"[\s|;&<>]+", first)
             if w and w[0] not in "-@$'\"~./" and not re.search(r"\d", w)][:3]
    slug = re.sub(r"[^a-z0-9]+", "_", "_".join(words).lower()).strip("_")[:40]
    return f"terminal_{slug}" if slug else ""


# -- the slot ------------------------------------------------------------------------------
def _slot(words: list[str], commands: list[str]) -> tuple[list[str], str, str]:
    """Find the longest run of the request's words that the commands use as a value, and
    put `{what}` in both. The phrase keeps a word of its own before the slot and at least
    two words besides it, so it cannot match nearly anything (automation/review.py)."""
    literal = " ".join(words)
    for size in range(len(words) - 1, 0, -1):
        for start in range(1, len(words) - size + 1):
            span = words[start:start + size]
            if len(words) - size < 2 or not any(w not in _STOP for w in span):
                continue
            value = " ".join(span)
            if len(value) < 3 and not value.isdigit():
                continue
            changed = [_put_slot(c, value) for c in commands]
            if any(new != old for new, old in zip(changed, commands)):
                phrase = " ".join(words[:start] + ["{" + SLOT + "}"] + words[start + size:])
                return changed, phrase, value
    return commands, literal, ""


def _put_slot(command: str, value: str) -> str:
    """Every whole-word occurrence of `value` in `command`, written so the value stays one
    quoted shell word whatever it turns out to be. Case must match: a spoken value
    arrives lower case, so "Downloads" in a path is not a slot for "downloads"."""
    out, i = command, len(command)
    while True:
        i = out.rfind(value, 0, i)
        if i < 0:
            return out
        before = out[i - 1] if i else " "
        after = out[i + len(value)] if i + len(value) < len(out) else " "
        quote = _quote_at(out, i)
        # A lone plain word outside quotes is as often the command's own vocabulary
        # (`netsh wlan show`) as a value; only numbers, several words, a path piece or quoted
        # text are taken as values. A literal phrase still works for what was said. Inside
        # single quotes PowerShell expands nothing, so a value there stays literal.
        looks_like_data = bool(quote) or before in "/\\=:" or " " in value or re.fullmatch(r"\d+(?:\.\d+)?", value)
        if before in _BEFORE and after in _AFTER and looks_like_data and quote != "'":
            slot = "{" + SLOT + "}"
            piece = slot if quote == '"' else f'"{slot}"'
            out = out[:i] + piece + out[i + len(value):]
        i -= 1
        if i < 0:
            return out


def _quote_at(command: str, index: int) -> str:
    """Which quote is open at `index`: '"', "'" or ""."""
    quote, escaped = "", False
    for ch in command[:index]:
        if escaped:
            escaped = False
        elif ch == "`" and quote != "'":       # PowerShell's escape character
            escaped = True
        elif quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
    return quote


# -- the file ------------------------------------------------------------------------------
def _s(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)      # a JSON string is a TOML basic string


def _comment(text: str, width: int = 300) -> str:
    return " ".join(str(text or "").split())[:width]


def _described(utterance: str) -> str:
    text = re.sub(r"^\s*(?:hey\s+)?nova\b[\s,]*", "", _comment(utterance, 120), flags=re.I)
    return (text.rstrip(".?! ") or "A terminal task").capitalize() + "."


def _toml(name: str, utterance: str, phrase: str, kept: list[Any], commands: list[str], answer: str,
          brain: str, home: str) -> str:
    reads = [i for i, c in enumerate(commands) if reads_only(c)]
    acts = [i for i, c in enumerate(commands) if i not in reads]
    lines = [
        "# PROPOSAL, not live (automations/pending/ never fires; say \"keep that automation\").",
        f"# Written by Nova from a terminal run on {time.strftime('%Y-%m-%d')}"
        f"{f' ({brain})' if brain else ''}, not by a model from memory.",
        f'# Asked: "{_comment(utterance, 160)}"',
        "# Verified live: each command below ran once in that run, exited 0 and needed no yes.",
    ]
    if answer:
        lines.append(f'# The answer then: "{_comment(answer, 200)}"')
    lines += [
        "",
        f"name = {_s(name)}",
        f"description = {_s(_described(utterance))}",
        f"phrases = [{_s(phrase)}]",
        f"done = {_s('These commands ran and exited 0: ' + '; '.join(commands)[:300])}",
    ]
    for index, (step, command) in enumerate(zip(kept, commands)):
        lines += ["", "[[steps]]", 'do = "command"', f"command = {_s(command)}"]
        if step.cwd and str(Path(step.cwd)) != home:
            lines.append(f"cwd = {_s(step.cwd)}")
        if index in reads and (not acts or index > acts[-1]):
            lines.append(f'save_as = "out{index + 1}"')
    said = [f"{{out{i + 1}}}" for i in reads if not acts or i > acts[-1]][-3:]
    if said:
        lines += ["", "[[steps]]", 'do = "say"', f"text = {_s(('Done. ' if acts else '') + '. '.join(said))}"]
    return "\n".join(lines) + "\n"


# -- running a `command` step --------------------------------------------------------------
class StepRefused(RuntimeError):
    pass


_POLICY: Policy | None = None


def _policy() -> Policy:
    global _POLICY
    if _POLICY is None:
        roots: list[Path] = []
        auto = False
        try:
            from assistant.config import load_settings

            conf = load_settings().driver
            roots, auto = [Path(os.path.expanduser(p)) for p in conf.write_roots], conf.auto
        except Exception:
            pass
        _POLICY = Policy(roots, auto=auto)
    return _POLICY


def spoken(output: str, limit: int = 200) -> str:
    """A command's output the way an automation says it: the first lines, one sentence."""
    lines = [" ".join(line.split()) for line in (output or "").splitlines() if line.strip()]
    return "; ".join(lines[:4])[:limit]


def run_step(command: str, values: dict[str, str], cwd: str | None = None, timeout: float = 30.0,
             policy: Policy | None = None) -> str:
    """Run one `command` step of an automation. Slots reach PowerShell only as environment
    variables; the policy is asked again with the values filled in; anything it would ask
    about or refuse stops the step, because nobody is there to say yes."""
    names = sorted({m for m in re.findall(r"\{(\w+)\}", command) if m in values})
    script = re.sub(r"\{(\w+)\}", lambda m: f"$env:NOVA_SLOT_{m.group(1)}" if m.group(1) in values else m.group(0),
                    command)
    # What the policy judges: the values filled in as plain words and path pieces, so a
    # value that leads somewhere ("..\..") is still judged by where it writes, while quote
    # marks and semicolons in it (which PowerShell never sees as syntax) don't look like code.
    shown = re.sub(r"\{(\w+)\}", lambda m: re.sub(r"[^\w\s./\\~-]", "", values[m.group(1)])
                   if m.group(1) in values else m.group(0), command)
    where = str(Path(os.path.expanduser(cwd or "~")))
    verdict = (policy or _policy()).check(shown, where)
    if verdict.kind == REFUSE:
        raise StepRefused(f"refused: {verdict.reason}")
    if verdict.kind == ASK:
        raise StepRefused(f"`{shown[:80]}` needs your yes ({verdict.reason}), so it can't run from an automation")
    env = clean_env() | {f"NOVA_SLOT_{name}": values[name] for name in names}
    try:
        line = (prelude() + script + "\nif ($LASTEXITCODE) { exit $LASTEXITCODE } "
                "elseif (-not $? -or $Error.Count) { exit 1 }\n")
        done = subprocess.run([*shell()[:-2], "-Command", line], cwd=where, env=env, text=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=timeout, creationflags=0x08000000)
    except subprocess.TimeoutExpired:
        raise StepRefused(f"`{shown[:80]}` took longer than {timeout:.0f}s") from None
    if done.returncode != 0:
        last = spoken(done.stdout.strip().splitlines()[-1] if done.stdout.strip() else "", 120)
        raise StepRefused(f"`{shown[:80]}` exited {done.returncode}{': ' + last if last else ''}")
    return done.stdout
