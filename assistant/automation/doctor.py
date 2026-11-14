"""`nova macro doctor`: is each automation fit to run on this machine? (roadmap B2)

The machine moved from Windows to Ubuntu on 2026-11-05 and the 20 automations were
never checked as a set afterwards. Three levels, cheapest first:

- **static**: the review's rules (slots a phrase provides, no step repeated, a check
  after the last action, phrases no intent already answers), plus what Linux needs: the
  program exists, the keys parse, the fallback loads, and no Windows-only target
  (`shell:`, `ms-settings:`, `%LOCALAPPDATA%`) or Spotify search link, which the Linux
  client ignores (tried three ways on 2026-11-06, `automations/pending/play_song.toml`).
- **resolve**: for steps that name a control in an app that is running now, does the
  control exist? An empty tree from a Chromium or Electron app means the app started
  before accessibility was on and needs a restart, not that the control is missing.
- **live** (`--live`): run it once, with the first phrase and an example value, and
  report the outcome (verified, unverified, failed). Anything that sends, calls, texts,
  posts or acts on the phone is skipped, and the report says so.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .macros import STEP_LABELS, Macro, MacroRunner, load_macros
from .outcome import proves_itself

WINDOWS_ONLY = re.compile(r"^(?:shell:|ms-settings:|ms-|%\w+%)|\\\\|\.exe\b|\.cmd\b", re.I)
SPOTIFY_SEARCH = re.compile(r"^spotify:search:", re.I)
CONTROL_STEPS = {"click", "read", "wait_value", "type"}
# What the live run must never do on its own.
NEVER_LIVE = {"phone"}
EXAMPLES = {"query": "lofi beats", "song": "lofi beats", "topic": "technology", "app": "gnome-calculator",
            "folder": "Assistant", "site": "wikipedia.org"}


# The review's phrase rules were written for new proposals. For a file already in
# service they are advice: "goodnight" is one word and still a fine phrase.
ADVICE = ("nearly all placeholders", "is a complaint, not a request", "already answered instantly")


@dataclass
class Report:
    name: str
    stem: str
    static: list[str] = field(default_factory=list)
    resolve: list[str] = field(default_factory=list)
    live: str = ""
    advice: list[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.static


def _targets(step: dict[str, Any]) -> list[str]:
    return [str(step[k]) for k in ("target", "program", "url", "app") if step.get(k)]


def static(macro: Macro) -> list[str]:
    from ..intents import match_intent
    from . import review

    found = review.problems(macro.path.read_text(encoding="utf-8"), match_intent)
    for index, step in enumerate(macro.steps, 1):
        kind = step.get("do", "")
        if kind not in STEP_LABELS:
            found.append(f"step {index}: '{kind}' is not a step the runner knows")
        for value in _targets(step):
            if WINDOWS_ONLY.search(value):
                found.append(f"step {index}: {value!r} is a Windows path or link")
            if SPOTIFY_SEARCH.search(value) and sys.platform.startswith("linux"):
                found.append(f"step {index}: Spotify's Linux client ignores {value.split('{')[0]}... links")
        if kind == "open" and step.get("program"):
            program = os.path.expandvars(str(step["program"]))
            if not (shutil.which(program) or Path(program).exists()):
                found.append(f"step {index}: the program {program!r} is not installed here")
        if kind == "keys" and sys.platform.startswith("linux"):
            from ..linux import keys

            spec = re.sub(r"\{(\w+)\}", lambda m: m.group(0) if m.group(1).isupper() else "x", str(step.get("keys", "")))
            try:
                keys.parse(spec)
            except Exception as exc:
                found.append(f"step {index}: the keys {step.get('keys')!r} don't parse on Linux ({exc})")
    homes = [macro.path.parent, macro.path.parent.parent] if macro.path.parent.name == "pending" else [macro.path.parent]
    if macro.fallback and not any((home / f"{macro.fallback}.toml").exists() for home in homes):
        found.append(f"its fallback {macro.fallback}.toml doesn't exist")
    if not proves_itself(macro.steps) and not any("checks the result" in p for p in found):
        found.append("no step checks the result after the last action")
    return list(dict.fromkeys(found))


def resolve(macro: Macro) -> list[str]:
    """Controls named by the steps, looked up in the app if it is running now."""
    from . import desktop

    notes: list[str] = []
    looked: dict[str, list[str] | None] = {}
    for index, step in enumerate(macro.steps, 1):
        if step.get("do") not in CONTROL_STEPS or not step.get("window") or "{" in str(step.get("window")):
            continue
        window, name = str(step["window"]), str(step.get("name") or "")
        if window not in looked:
            try:
                desktop.find_window(window, timeout=0)
                looked[window] = [c.name for c in desktop.list_controls(window, limit=400)]
            except Exception:
                looked[window] = None
        controls = looked[window]
        if controls is None:
            notes.append(f"step {index}: {window} isn't open, so '{name or step.get('auto_id', '')}' wasn't checked")
        elif not controls:
            notes.append(f"step {index}: {window} shows no controls (start it after accessibility is on: needs a restart)")
        elif name and not any(name.lower() in (c or "").lower() for c in controls):
            notes.append(f"step {index}: no control named '{name}' in {window} right now")
    return notes


_SENDERS = re.compile(r"claude|antigravity|whatsapp|telegram|slack|discord|gmail|mail|chat|prompt|message|send", re.I)


def _sends(macro: Macro) -> bool:
    """Types into a chat, mail or agent and presses Enter: a prompt or message goes out.
    A search box (Spotify's) is not sending."""
    if not _SENDERS.search(f"{macro.name} {macro.description} " + " ".join(
            str(s.get("window", "")) for s in macro.steps)):
        return False
    typed = False
    for step in macro.steps:
        if step.get("do") in ("type", "browser_fill"):
            typed = True
        if typed and step.get("do") in ("keys", "browser_press") and "enter" in str(step.get("keys") or step.get("key")).lower():
            return True
    return False


def live(macro: Macro, runner: MacroRunner) -> str:
    if any(step.get("do") in NEVER_LIVE for step in macro.steps):
        return "skipped: it acts on the phone"
    if _sends(macro):
        return "skipped: it sends a prompt or message to another app"
    phrase = macro.phrases[0] if macro.phrases else macro.name
    params = {slot: EXAMPLES.get(slot, "test") for slot in re.findall(r"\{(\w+)\}", phrase)}
    ok, summary = runner.run(macro, params, phrase.format(**params) if params else phrase)
    state = runner.last_outcome.state if runner.last_outcome else ("verified" if ok else "failed")
    return f"{state}: {summary}"


def examine(macros: list[Macro], name: str = "", run_live: bool = False, runner: MacroRunner | None = None) -> list[Report]:
    chosen = [m for m in macros if not name or name.lower() in (m.name.lower(), m.path.stem.lower())]
    reports = []
    for macro in chosen:
        found = static(macro)
        report = Report(macro.name, macro.path.stem, [p for p in found if not any(a in p for a in ADVICE)],
                        resolve(macro), advice=[p for p in found if any(a in p for a in ADVICE)])
        if run_live and runner is not None:
            report.live = live(macro, runner)
        reports.append(report)
    return reports


def main(argv: list[str], folder: Path) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="macro doctor")
    parser.add_argument("name", nargs="?", default="", help="one automation, by name or file stem")
    parser.add_argument("--live", action="store_true", help="run each once and report the outcome")
    parser.add_argument("--pending", action="store_true", help="examine automations/pending/ instead")
    args = parser.parse_args(argv)
    folder = folder / "pending" if args.pending else folder
    runner = None
    if args.live:
        from ..events import EventBus
        from ..config import load_settings
        from ..system import LocalSystem

        settings = load_settings()
        local = LocalSystem(settings.local, settings.base_dir)
        from . import extension

        if not extension.BRIDGE.connected:
            # Browser steps must run in the owner's Chrome, through the running Nova.
            extension.BRIDGE = extension.RemoteBridge()
        runner = MacroRunner(EventBus(), open_app=lambda n: local.open(n, kind="app").ok,
                             say=lambda text: print(f"    says: {text}"))
    reports = examine(load_macros(folder), args.name, args.live, runner)
    for report in reports:
        mark = "ok " if report.clean else "!! "
        print(f"{mark}{report.stem}  ({report.name})")
        for line in report.static:
            print(f"     static: {line}")
        for line in report.advice:
            print(f"     advice: {line}")
        for line in report.resolve:
            print(f"     resolve: {line}")
        if report.live:
            print(f"     live: {report.live}")
    bad = sum(not r.clean for r in reports)
    print(f"{len(reports)} automations, {bad} with static problems")
    if runner is not None:
        runner.close()
    return 1 if bad else 0
