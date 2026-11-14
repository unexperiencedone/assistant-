"""Turn a sentence into a frame by rules: which action, with which values.

Each action in the catalogue becomes a handful of patterns, built from its verbs, its
forms and the grammar of its slots:

    <verb> <text slot> [on|in|using <choice>]     "play tum hi ho on youtube"
    <choice> <verb> <text slot>                    "spotify play arijit"
    <text slot> <verb after>                       "arijit singh laga do"
    <verb> [<object>]                              "pause the music" (no text slot)
    a form, with {slot} placeholders               "turn {state} the torch"

A pattern scores one point per literal word it matched, plus half a point per
constrained slot (a choice, a number, a site with a dot) it filled. The highest score
wins; two different actions tied at the top return None and the free model decides,
because a coin toss between two actions is worse than one more look.

A person slot only ever fills after a verb ("call rahul"), never from a name alone: a
bare name said while chatting once became a phone call (understanding.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..normalise import normalise
from .catalogue import FREE_TYPES, Action, Catalogue, Slot

_NUMBER = r"\d+|one|two|three|four|five|six|seven|eight|nine|ten"
_NUMBER_WORDS = {w: str(i) for i, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
# Never a person: what follows "call" or "tell" when no one is being named.
_NOT_A_PERSON = set("""it its the a an this that them him her his us me my you your back off out in up on for about
later now again someone somebody everyone battery torch flashlight status notifications clipboard location
volume settings camera there here what how why when""".split())
# A text slot holding only these points at something rather than naming it.
_ONLY_POINTING = {"me", "us", "you", "it", "this", "that", "them", "him", "her", "there", "here"}
_SITE_WORDS = re.compile(r"\s+(?:website|web\s*site|site|homepage|home\s*page|page)$")


@dataclass
class Frame:
    action: str
    slots: dict[str, str] = field(default_factory=dict)
    confidence: float = 0.9
    source: str = "rules"
    score: float = 0.0
    text: str = ""

    @property
    def family(self) -> str:
        return self.action.split(".", 1)[0]


@dataclass
class _Pattern:
    action: Action
    regex: re.Pattern[str]
    literals: int
    fixed: dict[str, str]
    bare: bool = False          # names the action without its required values


def _words(phrase: str) -> str:
    return r"\s+".join(re.escape(w) for w in phrase.split())


def _slot_rx(slot: Slot) -> str:
    if slot.type == "choice":
        spellings = sorted(slot.spellings(), key=len, reverse=True)
        return f"(?P<{slot.name}>{'|'.join(_words(s) for s in spellings)})"
    if slot.type == "number":
        return f"(?P<{slot.name}>{_NUMBER})"
    return f"(?P<{slot.name}>.+?)"


def _template(text: str, action: Action) -> tuple[str, int]:
    parts = re.split(r"(\{\w+\})", normalise(text).text)
    regex, literals = [], 0
    for part in parts:
        if not part.strip():
            regex.append(r"\s+" if part else "")
            continue
        m = re.fullmatch(r"\{(\w+)\}", part)
        if m:
            regex.append(_slot_rx(action.slots[m.group(1)]))
        else:
            words = part.split()
            literals += len(words)
            lead = r"\s+" if part[0].isspace() else ""
            tail = r"\s+" if part[-1].isspace() else ""
            regex.append(lead + _words(part) + tail)
    return "".join(regex), literals


def _patterns(action: Action) -> list[_Pattern]:
    out: list[_Pattern] = []

    def add(regex: str, literals: int, fixed: dict[str, str] | None = None, bare: bool = False) -> None:
        out.append(_Pattern(action, re.compile(rf"^{regex}$", re.I), literals, fixed or {}, bare))

    text = action.text_slot()
    choice = next((s for s in action.slots.values() if s.type == "choice" and s is not text), None)
    joiner = r"\s+(?:on|in|using|with|via|from|through)\s+"
    for index, verb in enumerate(action.verbs):
        v, n = _words(verb), len(verb.split())
        if text is not None:
            add(rf"{v}(?:\s+(?:me|us))?\s+{_slot_rx(text)}", n)
            if choice is not None:
                add(rf"{v}(?:\s+(?:me|us))?\s+{_slot_rx(text)}{joiner}{_slot_rx(choice)}", n + 1)
                add(rf"{_slot_rx(choice)}\s+{v}\s+{_slot_rx(text)}", n)
            if not text.required and index == 0:
                add(v, n)
        elif choice is not None:
            add(rf"{v}\s+(?:(?:the|my)\s+)?{_slot_rx(choice)}", n)
        else:
            if index == 0:
                add(v, n)
            if action.objects:
                objects = "|".join(_words(o) for o in sorted(action.objects, key=len, reverse=True))
                add(rf"{v}\s+(?:{objects})", n + 1)
    for verb in action.verbs_after:
        v, n = _words(verb), len(verb.split())
        if text is not None:
            add(rf"{_slot_rx(text)}\s+{v}", n)
            if choice is not None:
                add(rf"{_slot_rx(text)}\s+(?:on|in|pe|par)\s+{_slot_rx(choice)}\s+{v}", n + 1)
        else:
            if action.objects:
                objects = "|".join(_words(o) for o in sorted(action.objects, key=len, reverse=True))
                add(rf"(?:{objects})\s+{v}", n + 1)
            add(v, n)
    for form in action.forms:
        fixed = {}
        if isinstance(form, dict):
            fixed = {k: str(v) for k, v in form.items() if k != "form"}
            form = form["form"]
        regex, literals = _template(form, action)
        add(regex, literals, fixed)
    for words in action.bare:
        said = normalise(words).text
        add(_words(said), len(said.split()), bare=True)
    return out


_compiled: dict[int, tuple[Catalogue, list[_Pattern]]] = {}


def _all(catalogue: Catalogue) -> list[_Pattern]:
    cached = _compiled.get(id(catalogue))
    if cached is None or cached[0] is not catalogue:
        patterns = [p for action in catalogue.actions.values() for p in _patterns(action)]
        cached = _compiled[id(catalogue)] = (catalogue, patterns)
    return cached[1]


def _site(value: str, sites: dict[str, str]) -> str | None:
    """A site slot is a URL, a site the owner named in config, or "<name> website"."""
    said = re.sub(r"^(?:the|my|our)\s+", "", value.strip())
    if said in sites:
        return said
    if re.fullmatch(r"(?:[\w-]+\.)+[a-z]{2,}(?:/\S*)?", said):
        return said
    named = _SITE_WORDS.sub("", said)
    if named != said:
        return re.sub(r"^(?:the|my)\s+", "", named) or None
    return None


def _person(value: str) -> str | None:
    words = value.split()
    if not 1 <= len(words) <= 3 or words[0] in _NOT_A_PERSON:
        return None
    if not all(re.fullmatch(r"[a-z][a-z.'-]*", w) for w in words):
        return None
    return value


def _fill(pattern: _Pattern, m: re.Match[str], sites: dict[str, str]) -> tuple[dict[str, str], float] | None:
    """The slot values a match gives, checked against each slot's grammar, and the score."""
    slots: dict[str, str] = {}
    bonus = 0.0
    for name, raw in m.groupdict().items():
        if raw is None:
            continue
        slot = pattern.action.slots[name]
        value = " ".join(raw.split())
        if slot.type == "choice":
            canonical = slot.canonical(value)
            if canonical is None:
                return None
            value, bonus = canonical, bonus + 0.5
        elif slot.type == "number":
            value, bonus = _NUMBER_WORDS.get(value, value), bonus + 0.5
        elif slot.type == "site":
            site = _site(value, sites)
            if site is None:
                return None
            value, bonus = site, bonus + 0.5
        elif slot.type == "person":
            if _person(value) is None:
                return None
        elif slot.type == "app" and (re.search(r"\btabs?\b", value) or value.split()[0] in ("this", "that", "these", "those")):
            return None         # "close this tab of weather": a tab is not an app, and needs an agent
        elif set(value.split()) <= _ONLY_POINTING:
            # "can you listen to me" is not a request to play "me".
            return None
        if slot.max_words and len(value.split()) > slot.max_words:
            return None
        slots[name] = value
    slots.update(pattern.fixed)
    return slots, pattern.literals + bonus


def finish(action: Action, slots: dict[str, str], catalogue: Catalogue,
           allow_missing: bool = False) -> tuple[Action, dict[str, str]] | None:
    """Clean the values, switch action where a slot is missing on purpose ("play" ->
    resume), and fill defaults. None when a required slot is still empty, unless
    `allow_missing`: then resolve.py fills it from recent use or asks about it."""
    slots = dict(slots)
    for name, slot in action.slots.items():
        if name in slots and slot.ignore:
            slots[name] = slot.clean(slots[name])
            if not slots[name]:
                del slots[name]
    for name, target in action.when_missing.items():
        if not slots.get(name) and catalogue.get(target) is not None:
            return finish(catalogue.get(target), {}, catalogue)
    for name, slot in action.slots.items():
        if not slots.get(name) and slot.default:
            slots[name] = slot.default
    if not allow_missing and any(slot.required and not slots.get(name) for name, slot in action.slots.items()):
        return None
    return action, slots


def parse(text: str, catalogue: Catalogue, sites: dict[str, str] | None = None) -> Frame | None:
    """The frame a sentence means, by rules alone, or None when the rules cannot tell."""
    said = normalise(text).text
    if not said or not catalogue.actions:
        return None
    sites = {k.lower(): v for k, v in (sites or {}).items()}
    found: list[tuple[float, Action, dict[str, str]]] = []
    for pattern in _all(catalogue):
        m = pattern.regex.match(said)
        if not m:
            continue
        filled = _fill(pattern, m, sites)
        if filled is not None:
            found.append((filled[1], pattern.action, filled[0], pattern.bare))
    if not found:
        return None
    best = max(score for score, _a, _s, _b in found)
    top = [(action, slots, bare) for score, action, slots, bare in found if score == best]
    if len({action.name for action, _s, _b in top}) > 1:
        return None
    # The same action through two patterns: prefer the reading that filled more slots.
    action, slots, bare = max(top, key=lambda t: len(t[1]))
    finished = finish(action, slots, catalogue, allow_missing=bare)
    if finished is None:
        return None
    action, slots = finished
    return Frame(action.name, slots, 0.9, "rules", best, text)
