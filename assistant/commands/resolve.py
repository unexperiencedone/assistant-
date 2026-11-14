"""Fill a frame's values the way a person would, instead of asking an open question.

The service log has "Open latest news pages — I tried to open a news page in Chrome but
need the site name or URL. Which news site…" and "Got it—what do you want to listen to
right now?". A person would open the news site you usually read, and carry on with your
music. So before anything is asked:

1. the catalogue's default for the slot (`default = "spotify"`);
2. `when_missing` switches action ("play" alone is "resume", applied in parse.finish);
3. the value from the last frame of the same action in the last 10 minutes ("play it on
   youtube" after "play tum hi ho");
4. only a required slot still empty is asked about, once, with two to four concrete
   options and the likeliest first (ClarifyService picks the first on a timeout). A slot
   with fewer than two sensible options is not asked about at all: the request goes to
   an agent whole, which is what happened before frames.

Sites resolve here too: a name from `[commands.sites]`, anything with a dot, or the top
web result for "<name>" (agents/web.py), because "visit the bbc website" names a site
without its address.
"""

from __future__ import annotations

import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Callable

from .catalogue import Action, Catalogue, Slot
from .parse import Frame

RECENT_SECONDS = 600
MAX_OPTIONS = 4


@dataclass
class Question:
    slot: str
    text: str
    options: list[tuple[str, str]]        # (label said and shown, the slot value it means)


@dataclass
class Resolution:
    frame: Frame
    question: Question | None = None      # None: ready to run


@dataclass
class _Recent:
    slots: dict[str, str]
    at: float = field(default_factory=time.time)


class RecentValues:
    """The values each action ran with lately, and every value a slot has had."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._last: dict[str, _Recent] = {}
        self._seen: dict[tuple[str, str], list[str]] = {}
        self._clock = clock
        self._lock = threading.Lock()
        # For follow-ups (followup.py): the last frame of any action, and the last thing of
        # each kind that was named ("it" after "open spotify" is spotify).
        self.last_frame: Frame | None = None
        self.last_frame_at = 0.0
        self._entities: dict[str, tuple[str, float]] = {}

    def entity(self, kind: str, value: str) -> None:
        if value:
            with self._lock:
                self._entities[kind] = (value, self._clock())

    def entities(self, within: float = RECENT_SECONDS) -> list[tuple[str, str]]:
        """(kind, value), most recent first, from the last `within` seconds."""
        with self._lock:
            now = self._clock()
            fresh = [(k, v, at) for k, (v, at) in self._entities.items() if now - at <= within]
        return [(k, v) for k, v, _at in sorted(fresh, key=lambda t: -t[2])]

    def last_any(self, within: float = RECENT_SECONDS) -> Frame | None:
        with self._lock:
            if self.last_frame is None or self._clock() - self.last_frame_at > within:
                return None
            return self.last_frame

    def ran(self, frame: Frame, kinds: dict[str, str] | None = None) -> None:
        """`kinds` maps a slot to the kind of thing it named (app, site, path, person, track)."""
        with self._lock:
            self._last[frame.action] = _Recent(dict(frame.slots), self._clock())
            self.last_frame, self.last_frame_at = frame, self._clock()
            for slot, kind in (kinds or {}).items():
                if frame.slots.get(slot):
                    self._entities[kind] = (frame.slots[slot], self._clock())
            for name, value in frame.slots.items():
                seen = self._seen.setdefault((frame.action, name), [])
                if value in seen:
                    seen.remove(value)
                seen.insert(0, value)
                del seen[8:]

    def last(self, action: str) -> dict[str, str]:
        with self._lock:
            recent = self._last.get(action)
            if recent is None or self._clock() - recent.at > RECENT_SECONDS:
                return {}
            return dict(recent.slots)

    def seen(self, action: str, slot: str) -> list[str]:
        with self._lock:
            return list(self._seen.get((action, slot), []))


def _ask_text(action: Action, slot: Slot) -> str:
    return action.asks.get(slot.name) or f"Which {slot.name.replace('_', ' ')}?"


def _options(action: Action, slot: Slot, recent: RecentValues) -> list[tuple[str, str]]:
    """Concrete answers, likeliest first: what was used last, then the default, then the rest."""
    ordered: list[str] = []
    for value in [*recent.seen(action.name, slot.name), slot.default, *slot.values]:
        if value and value not in ordered:
            ordered.append(value)
    if slot.type != "choice":
        ordered = [v for v in ordered if v]          # a free slot: only what was really used
    return [(value[:1].upper() + value[1:], value) for value in ordered[:MAX_OPTIONS]]


def resolve(frame: Frame, catalogue: Catalogue, recent: RecentValues) -> Resolution | None:
    """The frame ready to run, a question to ask first, or None (hand it to an agent)."""
    action = catalogue.get(frame.action)
    if action is None:
        return None
    slots = dict(frame.slots)
    last = recent.last(action.name)
    for name, slot in action.slots.items():
        if not slots.get(name) and slot.required and last.get(name):
            slots[name] = last[name]
    frame = Frame(frame.action, slots, frame.confidence, frame.source, frame.score, frame.text)
    for name, slot in action.slots.items():
        if slot.required and not slots.get(name):
            options = _options(action, slot, recent)
            if len(options) < 2:
                return None
            return Resolution(frame, Question(name, _ask_text(action, slot), options))
    return Resolution(frame)


def site_url(site: str, sites: dict[str, str], search: Callable[[str], str | None] | None = None) -> str:
    """Where a site slot points: the owner's own name for it, an address, or the top result."""
    said = " ".join((site or "").lower().split())
    if not said:
        return ""
    if said in sites:
        return sites[said]
    if "." in said and " " not in said:
        return said if "://" in said else f"https://{said}"
    found = None
    if search is not None:
        try:
            found = search(said)
        except Exception:
            found = None
    # DuckDuckGo's "\" goes straight to the first result: still the right site, one hop later.
    return found or "https://duckduckgo.com/?q=" + urllib.parse.quote("\\" + said)


def top_result(query: str) -> str | None:
    from ..agents.web import search

    results = search(f"{query} official site", count=1, timeout=4.0)
    return results[0].get("url") if results else None
