"""The golden utterance set (tests/data/utterances.jsonl): how well Nova reads what is said.

Each line is one thing the owner said or would say, and what it should become:

    {"said": "arijit singh laga do", "expect": {"action": "media.play", "slots": {"query": "arijit singh"}},
     "layer": "rules", "note": "Hinglish verb at the end"}

`expect` is an action (with the slots that must be there), an intent or automation that
has no catalogue action (`{"intent": "clear_plan"}`), a list of actions for a compound
command (`{"actions": [...]}`), or one of the strings "agent", "talk", "not_for_me".
`layer` says which part of Nova should catch it: strict (an intent or automation
phrase), rules (a frame by rules), model (needs the free model), agent.

`offline()` reads a sentence the way `Controller.handle` does, without a model: compound
commands, the strict phrases, the intents ("open X" for a known site), then frames by
rules. The unit test holds the strict and rules lines to 95%; `nova commands eval`
runs the model lines against the live free model.

Every interpretation bug adds a line here first.
"""

from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..normalise import normalise
from .catalogue import Catalogue
from .parse import parse

GOLDEN = Path(__file__).resolve().parents[2] / "tests" / "data" / "utterances.jsonl"


@dataclass
class Outcome:
    layer: str = "none"                   # strict | rules | compound | none
    action: str = ""
    slots: dict[str, str] = field(default_factory=dict)
    intent: str = ""
    automation: str = ""
    actions: list[str] = field(default_factory=list)

    @property
    def command(self) -> bool:
        return bool(self.action or self.intent or self.automation or self.actions)


def load_lines(path: Path = GOLDEN) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _slots_for(action, args: dict[str, str]) -> dict[str, str]:
    slots = {}
    for key, value in (args or {}).items():
        name = re.sub(r"\d+$", "", key)          # state2 -> state, note2 -> note
        slot = action.slots.get(name)
        if slot is None or not value:
            continue
        slots[name] = (slot.canonical(value) or value) if slot.type == "choice" else value.lower()
    return slots


def offline(said: str, catalogue: Catalogue, macros: list, sites: dict[str, str], wake_word: str = "nova") -> Outcome:
    from ..intents import LOCAL_INTENTS, match_intent
    from .followup import compound

    text = normalise(said, wake_word).cased
    frames = compound(text, catalogue, sites)
    if frames:
        return Outcome("compound", actions=[f.action for f in frames])
    from ..automation.service import best_match

    found = best_match(macros, text)
    if found is not None:
        macro, params = found
        target = f"automation:{macro.path.stem}"
        action = catalogue.by_executor(target)
        if action is None:
            return Outcome("strict", automation=macro.path.stem)
        return Outcome("strict", action.name, {**catalogue.implied(target), **_slots_for(action, params)})
    intent = match_intent(text)
    if intent is not None:
        if intent.name == "open_item":
            frame = parse(text, catalogue, sites)
            if frame is not None and frame.action != "apps.open":
                return Outcome("rules", frame.action, frame.slots)
        kind = "local" if intent.name in LOCAL_INTENTS else "intent"
        action = catalogue.by_executor(f"{kind}:{intent.name}")
        if action is None:
            return Outcome("strict", intent=intent.name)
        return Outcome("strict", action.name, _slots_for(action, intent.args))
    frame = parse(text, catalogue, sites)
    if frame is not None:
        return Outcome("rules", frame.action, frame.slots)
    return Outcome()


def _words(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", (value or "").lower()))


def matches(expect: Any, outcome: Outcome, catalogue: Catalogue) -> bool:
    if isinstance(expect, str):
        return not outcome.command          # agent, talk, not_for_me: nothing must claim it as a command
    if "actions" in expect:
        return outcome.actions == list(expect["actions"])
    if "intent" in expect:
        return outcome.intent == expect["intent"]
    if "automation" in expect:
        return outcome.automation == expect["automation"]
    if outcome.action != expect.get("action"):
        return False
    action = catalogue.get(outcome.action)
    for name, wanted in (expect.get("slots") or {}).items():
        got = outcome.slots.get(name, "")
        slot = action.slots.get(name) if action else None
        if slot is not None and slot.type == "choice":
            if got != wanted:
                return False
        elif not _words(wanted) <= _words(got):       # a text value must contain the words expected
            return False
    return True


def score(lines: list[dict[str, Any]], catalogue: Catalogue, macros: list, sites: dict[str, str],
          layers: tuple[str, ...]) -> tuple[int, int, list[str]]:
    hits, total, misses = 0, 0, []
    for line in lines:
        if line.get("layer") not in layers:
            continue
        total += 1
        outcome = offline(line["said"], catalogue, macros, sites)
        if matches(line["expect"], outcome, catalogue):
            hits += 1
        else:
            got = outcome.action or outcome.intent or outcome.automation or outcome.actions or "nothing"
            misses.append(f"{line['said']!r}: expected {line['expect']}, got {got} {outcome.slots or ''}")
    return hits, total, misses


# -- `nova commands eval`: the model lines, against the live free model -----------------------
def main(argv: list[str]) -> int:
    from ..agents import keypool
    from ..automation.macros import load_macros
    from ..config import load_settings
    from . import load
    from .model import parse_by_model

    settings = load_settings()
    catalogue = load(settings.base_dir / settings.commands.path)
    groq = settings.agents.groq
    key = keypool.pool(getattr(groq, "api_key_env", "") or "").pick("background")
    if not key:
        print("No free-model key (Groq) is set, so the model lines cannot be run.")
        return 1
    lines = [line for line in load_lines() if line.get("layer") == "model"]
    per_family: dict[str, list[int]] = {}
    misses = []
    for line in lines:
        expect = line["expect"]
        reading = parse_by_model(line["said"], [], catalogue, api_key=key, model=groq.model, timeout=8)
        if isinstance(expect, str):
            family = expect
            ok = reading is not None and reading.frame is None and (expect != "talk" or reading.kind == "talk")
        else:
            family = str(expect.get("action", "?")).split(".")[0]
            outcome = Outcome("model", reading.frame.action, reading.frame.slots) if reading and reading.frame else Outcome()
            ok = matches(expect, outcome, catalogue)
        tally = per_family.setdefault(family, [0, 0])
        tally[0] += int(ok)
        tally[1] += 1
        if not ok:
            got = (reading.frame.action, reading.frame.slots) if reading and reading.frame else (reading.kind if reading else "no answer")
            misses.append(f"  {line['said']!r}: expected {expect}, got {got}")
        time.sleep(0.4)                     # the free tier's per-minute limit
    hits = sum(t[0] for t in per_family.values())
    print(f"model lines: {hits}/{len(lines)} = {hits / max(1, len(lines)):.0%}")
    for family, (ok, total) in sorted(per_family.items()):
        print(f"  {family:10} {ok}/{total}")
    if misses:
        print("misses:")
        print("\n".join(misses))
    offline_hits, offline_total, _ = score(load_lines(), catalogue, load_macros(settings.base_dir / "automations"),
                                           settings.commands.sites, ("strict", "rules"))
    print(f"strict and rules lines, offline: {offline_hits}/{offline_total}")
    return 0 if hits / max(1, len(lines)) >= 0.9 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
