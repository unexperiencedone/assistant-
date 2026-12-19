"""A question a job needs answered, and how a spoken or typed reply maps onto it.

The options are mutually exclusive and the first is the recommended one (the rule the
asking model is given), so "whatever you think" means option one. A reply that names
no option is the user's own answer ("Other") when the question allows it.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

MAX_OPTIONS = 4
# Words only. Sound-alikes ("for", "to", "a") are ordinary words in a reply -- "go for
# the second" must not pick option four -- so letters count only after "option".
_ORDINALS = {
    "1": 1, "one": 1, "first": 1,
    "2": 2, "two": 2, "second": 2,
    "3": 3, "three": 3, "third": 3,
    "4": 4, "four": 4, "fourth": 4, "last": -1,
}
_LETTER = re.compile(r"\b(?:option|choice)\s+([a-d])\b", re.I)
_FILLER = re.compile(r"\b(?:the|option|options|number|choice|please|i'?ll|go|with|take|let'?s|pick|choose|"
                     r"i|want|say|one\s+(?=please)|nova|ok(?:ay)?|um+|uh+|and|then|so|it'?s|is)\b", re.I)
_REPEAT = re.compile(r"\b(?:repeat|say (?:that|them|it|those|the options|the choices) again|"
                     r"(?:what|which) (?:were|are) (?:the|my) (?:options|choices)|read (?:them|the options)( again)?|"
                     r"options again|come again|once more|again please|pardon|didn'?t (?:catch|hear) (?:that|it))\b", re.I)
_CANCEL = re.compile(r"^\W*(?:cancel|never ?mind|forget (?:it|that)|skip(?: it| that)?|stop asking|none of (?:them|those))\W*$",
                     re.I)
_DEFAULT = re.compile(r"\b(?:recommended|your (?:pick|choice|call)|you (?:choose|decide|pick)|whatever you (?:think|want)|"
                      r"(?:the )?default|up to you)\b", re.I)
_YES = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok(?:ay)?|do it|go ahead|please do)\W*$", re.I)
_NO = re.compile(r"^\W*(?:no|nope|nah|don'?t|do not)\W*$", re.I)


@dataclass
class Option:
    label: str
    description: str = ""


@dataclass
class Question:
    text: str
    options: list[Option]
    task: str | None = None
    allow_other: bool = True
    multi: bool = False
    risky: bool = False          # sends, deletes or spends: never decided by a timeout
    timeout: float = 120.0
    source: str = "agent"
    said: str = ""               # one line to say instead of the text (the panel shows the text)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    asked_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        self.text = " ".join((self.text or "").split())
        self.options = [o if isinstance(o, Option) else Option(*_split(str(o))) for o in self.options][:MAX_OPTIONS]
        if not self.text:
            raise ValueError("a question needs its text")
        if len(self.options) < 2 and not self.allow_other:
            raise ValueError("a question needs two options, or room for the user's own answer")

    def public(self) -> dict[str, Any]:
        return {**asdict(self), "deadline": self.asked_at + self.timeout}


@dataclass
class Answer:
    choices: list[str] = field(default_factory=list)   # labels chosen
    other: str = ""                                     # the user's own words
    how: str = ""                                       # voice | click | key | timeout | cancel
    by_default: bool = False                            # the recommended option, nobody answered
    stopped: bool = False                               # risky question, nobody answered

    def for_model(self, question: Question) -> str:
        """What the asking job is told, in words it can act on."""
        if self.how == "cancel":
            return "The user cancelled the question without choosing. Don't ask it again; say what you'll do instead."
        if self.stopped:
            return (f"No answer within {question.timeout:.0f} seconds, and this decision isn't one to make for the "
                    f"user. Stop here and say you were waiting on: {question.text}")
        if self.by_default:
            return (f"No answer within {question.timeout:.0f} seconds, so the recommended option was taken: "
                    f"{self.choices[0]}. Carry on with it and mention that you chose it.")
        if self.other:
            return f"The user answered in their own words: {self.other}"
        return "The user chose: " + "; ".join(self.choices)


def _split(text: str) -> tuple[str, str]:
    """'Postgres — the database we already run' -> (label, description)."""
    parts = re.split(r"\s+[—–-]\s+|:\s+", text, maxsplit=1)
    return (parts[0].strip(), parts[1].strip() if len(parts) > 1 else "")


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s']", " ", (text or "").lower()).split())


SPOKEN_CHARS = 140


def one_breath(text: str) -> str:
    """A question said out loud is one line: its first sentence, cut at a word near
    SPOKEN_CHARS. The panel shows the whole of it (owner, 2026-12-05)."""
    text = " ".join((text or "").split())
    first = re.split(r"(?<=[.?!])\s+", text, maxsplit=1)[0]
    if len(first) <= SPOKEN_CHARS:
        return first
    cut = first[:SPOKEN_CHARS].rsplit(" ", 1)[0]
    return cut.rstrip(",;:") + "…"


def spoken(question: Question) -> str:
    """The question as it is said: short, numbered, ending in a question mark so the
    microphone stays open for the reply (controller.say's follow-up rule)."""
    names = ["One", "Two", "Three", "Four"]
    line = one_breath(question.said or question.text)
    labels = [o.label.lower() for o in question.options]
    if len(labels) == 2 and labels[0].startswith("yes") and labels[1].startswith("no"):
        # A yes/no question is asked as one: no numbered options read out.
        return f"{line.rstrip('?.')}? Yes or no?"
    lines = [line if line.endswith("…") else line.rstrip("?.") + "."]
    for index, option in enumerate(question.options):
        lines.append(f"{names[index]}, {option.label}" + (", which I'd recommend." if index == 0 else "."))
    lines.append("Or say it in your own words. Which one?" if question.allow_other else "Which one?")
    return " ".join(lines)


def interpret(question: Question, said: str) -> tuple[str, Answer | None]:
    """('answer' | 'repeat' | 'cancel' | 'unclear', Answer or None) for a reply."""
    raw = " ".join((said or "").split())
    if not raw:
        return "unclear", None
    if _REPEAT.search(raw):
        return "repeat", None
    if _CANCEL.match(raw):
        return "cancel", Answer(how="cancel")
    labels = [o.label for o in question.options]
    if _DEFAULT.search(raw) and labels:
        return "answer", Answer([labels[0]])
    # Yes / no against options that are themselves yes / no.
    for pattern, word in ((_YES, "yes"), (_NO, "no")):
        if pattern.match(raw):
            hit = next((label for label in labels if _norm(label).startswith(word)), None)
            if hit:
                return "answer", Answer([hit])
    # A label said outright ("Postgres"), longest first so "SQLite in memory" beats "SQLite".
    text = _norm(raw)
    named = [label for label in sorted(labels, key=len, reverse=True)
             if _norm(label) and re.search(rf"\b{re.escape(_norm(label))}\b", text)]
    if named and not question.multi:
        return "answer", Answer([named[0]])
    # Numbers and letters: "the second one", "option b", "1 and 3", "the last one".
    letter = _LETTER.search(raw)
    if letter and "abcd".index(letter.group(1).lower()) < len(labels):
        return "answer", Answer([labels["abcd".index(letter.group(1).lower())]])
    words = _FILLER.sub(" ", text).split()
    picked: list[int] = []
    for word in words:
        n = _ORDINALS.get(word)
        n = len(labels) if n == -1 else n
        if n and n <= len(labels) and n not in picked:
            picked.append(n)
    leftover = [w for w in words if w not in _ORDINALS and w not in ("ones",)]
    if picked and len(leftover) <= 2:
        chosen = [labels[n - 1] for n in (picked if question.multi else picked[:1])]
        return "answer", Answer(chosen)
    if named:                                   # multi: every label named
        return "answer", Answer(named)
    if question.allow_other:
        return "answer", Answer(other=raw)
    return "unclear", None
