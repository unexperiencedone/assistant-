"""What a sentence means because of what came just before it.

Three shapes, all tried before the strict matchers, because those would read "play it
again" as a search for the song "it again":

- **References.** "Play it again", "close it", "call him back", "do that again": "it" is
  the last app, site, file, track or person named, and "again" is the last command. Only
  things named in the last 10 minutes count.
- **Corrections.** "No, I meant X", "not that, X", "actually X", "I said X", within 20
  seconds of a command: X replaces the value it fits (a choice it spells, or the main
  text value), and the command runs again. A wrongly opened app is closed first; for
  other actions there is no undo, and the new command simply supersedes the first (a new
  song replaces the old one). Later than 20 seconds it is a new request.
- **Compound commands.** "Pause the music and open github.com" is split on "and then",
  "then" or "and" only when every part reads as a command by the rules and none needs an
  agent; otherwise the sentence stays whole for the agent, as triage.py has always done.
  "Salt and pepper" is not split. The parts run in order: a part that started an
  automation holds the next one until that automation reports it finished.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..normalise import normalise
from .catalogue import Catalogue
from .parse import Frame, parse
from .resolve import RecentValues

CORRECTION_SECONDS = 20
_POINTING = re.compile(r"\b(?:this\s+one|that\s+one|the\s+same(?:\s+one)?|it|that|this|him|her|them)\b")
_AGAIN = re.compile(r"\s+(?:again|once\s+more|one\s+more\s+time|back)$")
_REPEAT = re.compile(r"^(?:(?:do|play|say|run)\s+)?(?:it|that|the\s+same(?:\s+thing)?)?\s*(?:again|once\s+more|one\s+more\s+time)$"
                     r"|^(?:same\s+again|again|repeat\s+that\s+command)$")
_CORRECTION = re.compile(
    r"^(?:(?:no|nope|oh|sorry|wait)[\s,]+)*"
    r"(?:i\s+meant|i\s+mean|i\s+said|not\s+that(?:\s+one)?[\s,]+(?:i\s+meant\s+)?"
    r"|actually[\s,]+(?:i\s+meant\s+)?|change\s+it\s+to|instead[\s,]+)\s*(?P<x>.+)$")
_SPLIT = (re.compile(r"\s+and\s+then\s+"), re.compile(r"\s+then\s+"), re.compile(r"\s+and\s+"))
# What a correction may undo before running again: (action corrected, the undoing action, slot).
UNDO = {"apps.open": ("apps.close", "target", "app")}


@dataclass
class FollowUp:
    frames: list[Frame]
    kind: str                         # "reference" | "repeat" | "correction" | "compound"
    undo: list[Frame] = field(default_factory=list)


def _kind_of(catalogue: Catalogue, frame: Frame) -> dict[str, str]:
    action = catalogue.get(frame.action)
    return action.entity_kinds() if action else {}


def reference(said: str, catalogue: Catalogue, recent: RecentValues, sites: dict[str, str]) -> FollowUp | None:
    text = normalise(said).text
    if _REPEAT.match(text):
        last = recent.last_any()
        return FollowUp([last], "repeat") if last is not None else None
    if not _POINTING.search(text):
        return None
    stripped = _AGAIN.sub("", text)
    for kind, value in recent.entities():
        candidate = _POINTING.sub(value, stripped, count=1)
        frame = parse(candidate, catalogue, sites)
        if frame is None:
            continue
        kinds = _kind_of(catalogue, frame)
        if any(frame.slots.get(slot) == value and slot_kind == kind for slot, slot_kind in kinds.items()):
            return FollowUp([Frame(frame.action, frame.slots, frame.confidence, "reference", frame.score, said)],
                            "reference")
    return None


def correction(said: str, catalogue: Catalogue, recent: RecentValues, sites: dict[str, str]) -> FollowUp | None:
    # The words as said: the shared clean-up drops "actually" and "I said" as filler, and
    # here they are the whole point.
    m = _CORRECTION.match(normalise(said, politeness=False).text)
    if not m:
        return None
    last = recent.last_any(within=CORRECTION_SECONDS)
    if last is None:
        return None
    action = catalogue.get(last.action)
    if action is None:
        return None
    x = m.group("x").strip()
    whole = parse(x, catalogue, sites)
    if whole is not None:
        fixed = whole
    else:
        # A value, not a sentence: "actually, that's great" is a reaction, not a song.
        from ..understanding import TALK, by_rules

        judged = by_rules(x, conversing=False)
        if len(x.split()) > 4 or _POINTING.search(x) or (judged is not None and judged.kind == TALK):
            return None
        slots = dict(last.slots)
        choice = next((slot for slot in action.slots.values() if slot.type == "choice" and slot.canonical(x)), None)
        if choice is not None:
            slots[choice.name] = choice.canonical(x)
        else:
            main = action.text_slot()
            if main is None:
                return None
            slots[main.name] = main.clean(x) if main.ignore else x
            if not slots[main.name]:
                return None
        fixed = Frame(action.name, slots, last.confidence, "correction", last.score, said)
    undo = []
    if fixed.action == last.action and last.action in UNDO:
        undo_action, from_slot, to_slot = UNDO[last.action]
        if last.slots.get(from_slot) and last.slots.get(from_slot) != fixed.slots.get(from_slot):
            undo.append(Frame(undo_action, {to_slot: last.slots[from_slot]}, 1.0, "correction"))
    return FollowUp([fixed], "correction", undo)


# A part of a compound command names one thing. A longer free value means the split went
# wrong: "open youtube and play something random nova, open youtube and play something
# random" (Whisper heard it twice) made one part's song seven words of the rest.
PART_VALUE_WORDS = 6


def _no_agent(frame: Frame, catalogue: Catalogue) -> bool:
    action = catalogue.get(frame.action)
    if action is None or action.executor(frame.slots) == "agent":
        return False
    return all(len(value.split()) <= PART_VALUE_WORDS for value in frame.slots.values())


def compound(said: str, catalogue: Catalogue, sites: dict[str, str], depth: int = 0) -> list[Frame] | None:
    text = normalise(said).text
    if depth > 2:
        return None
    for splitter in _SPLIT:
        for m in splitter.finditer(text):
            left, right = text[: m.start()], text[m.end():]
            first = parse(left, catalogue, sites)
            if first is None or not _no_agent(first, catalogue):
                continue
            if _POINTING.search(right):
                # "open antigravity and open a folder in it": the second part points at the
                # first, which only an agent can follow.
                return None
            rest = parse(right, catalogue, sites)
            rest_frames = [rest] if rest is not None and _no_agent(rest, catalogue) else \
                compound(right, catalogue, sites, depth + 1)
            if rest_frames:
                return [first, *rest_frames]
    return None


def follow_up(said: str, catalogue: Catalogue, recent: RecentValues, sites: dict[str, str]) -> FollowUp | None:
    """The first of: a correction, a reference, a compound command. None: an ordinary request."""
    found = correction(said, catalogue, recent, sites) or reference(said, catalogue, recent, sites)
    if found is not None:
        return found
    frames = compound(said, catalogue, sites)
    return FollowUp(frames, "compound") if frames else None
