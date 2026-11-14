"""One clean-up for every matcher, so a sentence that matches in one layer matches in all.

Before 2026-11-14 the automation matcher (`macros._normalize` plus its own filler list),
the intents (`intents.normalize`), the act-or-talk rules (`understanding._clean`) and the
loose matcher each cleaned a sentence their own way. "Could you please play lofi for
me" lost "could you please" in one, kept "for me" in another, and kept the full stop
Whisper added in a third, so the same request matched in one layer and missed in the
next.

`normalise(text)` does it once, in this order:

1. strips the wake word at either end ("Nova, ...", "..., Nova") when one is given;
2. removes leading politeness and filler ("please", "can you", "i want you to", "go
   ahead and", "just", "ok", "so", "let's", "actually", "I said": the owner repeating
   himself is still the same request);
3. removes trailing politeness ("please", "for me", "right now", "now", "thanks", "na",
   "yaar", "bhai");
4. strips the punctuation speech recognition adds and collapses whitespace.

Removed words are kept in `removed`: "right now" matters to a reminder even though it
must not stop "play lofi right now" matching "play {query}". Stripping never empties a
sentence: "thank you" on its own stays "thank you".

`text` is lowercased and stripped of inner punctuation, for phrase matchers. `cased`
keeps the speaker's case and inner punctuation (a text message body, a file name), and
is what the intents match against.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_LEADING = re.compile(
    r"^(?:ok(?:ay)?|hey|so|um+|uh+|alright|now|please|just|kindly|actually|i\s+said"
    r"|(?:can|could|would|will)\s+you(?:\s+please)?"
    r"|i\s+(?:want|need)\s+you\s+to|i'?d\s+like\s+you\s+to"
    r"|go\s+ahead\s+and|do\s+one\s+thing|let'?s)(?=[\s,]+\S)[\s,]+", re.I)
_TRAILING = re.compile(
    r"(?<=\S)[\s,]+(?:please|for\s+me|right\s+now|now|thanks|thank\s+you|na|yaar|bhai)$", re.I)
# What Whisper adds: sentence punctuation and quotes. Apostrophes, hyphens, slashes, dots
# inside a word (a site name) and braces (automation slots) stay.
_EDGE_PUNCT = re.compile(r"^[\s\"'“”‘’.,!?;:…-]+|[\s\"'“”‘’.,!?;:…-]+$")
_INNER_PUNCT = re.compile(r"[\"“”‘’!?;:…]|,|(?<!\w)\.|\.(?!\w)")


@dataclass(frozen=True)
class Normalised:
    text: str                    # lowercase, inner punctuation gone: for phrase matchers
    cased: str                   # the same words in the speaker's case and punctuation
    removed: tuple[str, ...] = ()
    raw: str = ""


def _wake(text: str, wake_word: str, aliases) -> tuple[str, list[str]]:
    from .intents import names_wake_word, strip_wake_word

    removed = []
    heard, rest = strip_wake_word(text, wake_word, aliases)
    if heard and rest != text:
        removed.append(text[: len(text) - len(rest)].strip(" ,"))
        text = rest
    named, rest = names_wake_word(text, wake_word, aliases)
    if named and rest != text and len(rest) < len(text):
        removed.append(text[len(rest):].strip(" ,.!?"))
        text = rest
    return text, removed


def _said_twice(text: str, wake_word: str = "") -> str:
    """Whisper sometimes hears a sentence twice: "Open YouTube and play something random
    Nova, Open YouTube and play something random" (history, 2026-11). Keep one copy."""
    words = text.split()
    plain = [re.sub(r"[^\w']", "", w.lower()) for w in words]
    names = {(wake_word or "nova").lower()}
    for half in range(3, len(words) // 2 + 1):
        first, rest = plain[:half], [w for w in plain[half:] if w not in names]
        if rest == first:
            return " ".join(words[:half]).rstrip(" ,.;:")
    return text


def normalise(text: str, wake_word: str = "", aliases=(), politeness: bool = True) -> Normalised:
    raw = text or ""
    said = " ".join(raw.split())
    removed: list[str] = []
    said = _EDGE_PUNCT.sub("", said)      # "Display yourself, Nova," ends in a comma after the name
    if wake_word:
        said, gone = _wake(said, wake_word, tuple(aliases))
        removed += gone
    said = _EDGE_PUNCT.sub("", said)
    if politeness:
        previous = None
        while previous != said:
            previous = said
            m = _LEADING.match(said)
            if m:
                removed.append(m.group(0).strip(" ,"))
                said = said[m.end():]
            said = _EDGE_PUNCT.sub("", said)
            m = _TRAILING.search(said)
            if m:
                removed.append(m.group(0).strip(" ,"))
                said = said[: m.start()]
            said = _EDGE_PUNCT.sub("", said)
    if not said.strip():
        said = _EDGE_PUNCT.sub("", " ".join(raw.split())) or raw.strip()
        removed = []
    said = _said_twice(said, wake_word)
    # "Play me a song" is "play a song": the strict "play {query}" phrase searched Spotify
    # for a song called "me" (history, 2026-11).
    said = re.sub(r"^(play|put\s+on)\s+me\s+(?=\S)", r"\1 ", said, flags=re.I)
    cased = " ".join(said.split())
    text_form = " ".join(_INNER_PUNCT.sub(" ", cased.lower()).split())
    return Normalised(text_form, cased, tuple(w for w in removed if w), raw)
