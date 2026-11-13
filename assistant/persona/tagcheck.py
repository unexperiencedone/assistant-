"""The checked route every spoken line takes before Fish's S2 voice performs it.

delivery.py tells each brain when to use a delivery tag. Telling was not enough: over
the month before this was written, Claude put a tag in 1% of its spoken replies,
Antigravity and the automations in none, and Groq in 37% -- almost all [warmly] and
[gently]. So the prompt stays, and code now makes sure of three things for every line
that reaches the speaker (audio/tts.py calls `check` from Speaker.say):

1. **Only real tags reach the voice.** S2 reads anything in square brackets as an
   instruction, not as words (docs.fish.audio, "Emotions"). A bracket that isn't a
   delivery cue -- "[1]", "[Spotify]", "[link]" -- would be swallowed or performed as a
   mood, so it loses its brackets and is read as text. Spellings models like
   ([laughs], [sighs]) are renamed to the forms Fish documents ([laughing], [sigh]).
2. **Not too many.** Fish: one primary emotion per sentence, and a single well-placed
   tag beats one on every sentence. Extra emotions in a sentence are dropped, and a
   reply keeps at most MAX_TAGS.
3. **Not none, when the words call for one.** A reply with no tag at all gets at most
   one emotion, from what it says: a greeting -> [warmly], bad news -> [gently], a
   celebration -> [excited]. And a turn ("But...", "Though...") in a longer reply gets
   the pause Fish calls one of the most useful tags. Deterministic, so a repeated line
   is the same text and Fish's cache (audio/fish.py) still hits.

Every line is recorded (`record`), so whether tags are actually used -- and actually
performed by Fish rather than stripped by the local fallback -- is a number,
`python main.py delivery`, not a hope.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

MAX_TAGS = 3

# Fish's documented S2 cues (docs.fish.audio emotion reference and the S2 inline-tag
# guide), plus the ones delivery.py teaches. S2 accepts free-form descriptions, so a
# tag is accepted when every word in it is a cue word or a modifier, up to four words:
# [very excited], [soft voice], [laughing nervously] all pass; [spotify] does not.
EMOTIONS = {
    "happy", "sad", "angry", "excited", "calm", "nervous", "confident", "surprised", "satisfied",
    "delighted", "scared", "worried", "upset", "frustrated", "depressed", "empathetic", "embarrassed",
    "disgusted", "moved", "proud", "relaxed", "grateful", "curious", "sarcastic", "disdainful", "unhappy",
    "anxious", "hysterical", "indifferent", "uncertain", "doubtful", "confused", "disappointed",
    "regretful", "guilty", "ashamed", "jealous", "envious", "hopeful", "optimistic", "pessimistic",
    "nostalgic", "lonely", "bored", "contemptuous", "sympathetic", "compassionate", "determined",
    "resigned",
    # Nova's own (delivery.py); free-form descriptions S2 performs.
    "warmly", "warm", "gently", "gentle", "thoughtful", "dryly", "dry", "teasing", "playfully", "playful",
    "cheerful", "reassuring", "amused", "serious", "apologetic", "relieved", "impressed", "encouraging",
}
TONES = {"whispering", "whisper", "shouting", "screaming", "emphasis", "soft", "low", "loud", "tone",
         "voice", "hurry", "speaking", "slowly", "quickly"}
SOUNDS = {"laughing", "chuckling", "giggle", "giggling", "sobbing", "crying", "sighing", "sigh", "groaning",
          "groan", "panting", "gasping", "gasp", "yawning", "clear", "clears", "throat", "inhale",
          "inhalation", "exhale", "breathing"}
PACING = {"pause", "short", "long", "break", "long-break"}
MODIFIERS = {"very", "slightly", "a", "little", "bit", "softly", "quietly", "nervously", "almost", "in",
             "with", "and", "smile", "tone", "voice", "of", "relief"}
WORDS = EMOTIONS | TONES | SOUNDS | PACING | MODIFIERS

# Model spellings -> the form Fish documents.
RENAME = {
    "laughs": "laughing", "laugh": "laughing", "laughs softly": "chuckling", "chuckles": "chuckling",
    "chuckle": "chuckling", "sighs": "sigh", "whispers": "whispering", "gasps": "gasp",
    "giggles": "giggle", "clears throat": "clear throat", "inhales": "inhale", "exhales": "exhale",
    "long pause": "long pause", "pauses": "pause",
}

# What colours a whole sentence (one per sentence) vs. what can sit anywhere.
_NOT_EMOTION = SOUNDS | PACING | {"emphasis", "whispering", "whisper", "shouting", "screaming"}

_BRACKET = re.compile(r"(?<!\[)\[([^\[\]\n]{1,60})\](?!\])")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")

_GREETING = re.compile(r"^(?:good (?:morning|afternoon|evening|night)|hi\b|hey\b|hello\b|welcome back|morning\b|evening\b)", re.I)
_BAD_NEWS = re.compile(r"\b(?:couldn'?t|could not|can'?t|cannot|failed|fails|didn'?t work|unable|sorry|went wrong|"
                       r"timed out|error|not able|unfortunately|lost)\b", re.I)
_CELEBRATE = re.compile(r"\b(?:congrat\w*|great news|well done|nailed it|you did it|amazing|brilliant|"
                        r"fantastic|awesome)\b", re.I)
_TURN = re.compile(r"^(?:but|however|though|still|then again)\b", re.I)


@dataclass
class Checked:
    text: str
    model: list[str] = field(default_factory=list)     # tags the brain wrote (as written)
    added: list[str] = field(default_factory=list)     # tags this check added
    renamed: list[str] = field(default_factory=list)   # "laughs->laughing"
    dropped: list[str] = field(default_factory=list)   # over the limit, or two emotions in a sentence
    unbracketed: list[str] = field(default_factory=list)  # brackets that weren't delivery cues

    @property
    def tags(self) -> list[str]:
        return [m.group(1) for m in _BRACKET.finditer(self.text)]


def is_cue(inner: str) -> bool:
    words = inner.lower().replace(",", " ").split()
    return 0 < len(words) <= 4 and all(w in WORDS for w in words) and any(w not in MODIFIERS for w in words)


def _is_emotion(tag: str) -> bool:
    words = set(tag.replace(",", " ").split())
    return not (words & _NOT_EMOTION)


def check(text: str, add: bool = True) -> Checked:
    """Validate, limit and (when the line has none) add delivery tags. Never raises."""
    out = Checked(text or "")
    if not out.text.strip():
        return out

    def fix(m: re.Match) -> str:
        inner = " ".join(m.group(1).split())
        low = inner.lower()
        if not is_cue(low) and low not in RENAME:
            out.unbracketed.append(inner)
            return "" if re.fullmatch(r"[\d\s,.-]+", inner) else inner   # "[1]" is a footnote, gone
        out.model.append(low)
        name = RENAME.get(low, low)
        if name != low:
            out.renamed.append(f"{low}->{name}")
        return f"[{name}]"

    text = _BRACKET.sub(fix, out.text)

    # One emotion per sentence, at most MAX_TAGS in the reply.
    kept = 0
    pieces = []
    for sentence in _SENTENCE.split(text):
        emotions = 0

        def limit(m: re.Match) -> str:
            nonlocal kept, emotions
            tag = m.group(1)
            if kept >= MAX_TAGS or (_is_emotion(tag) and emotions >= 1):
                out.dropped.append(tag)
                return ""
            kept += 1
            emotions += _is_emotion(tag)
            return m.group(0)

        pieces.append(_BRACKET.sub(limit, sentence))
    text = " ".join(pieces)

    if add and kept == 0:
        text = _add(text, out)

    # A tag at the very end colours nothing: move it before the last sentence.
    end = re.search(r"\s*(\[[^\[\]\n]{1,60}\])\s*$", text)
    if end:
        body = text[: end.start()].rstrip()
        starts = [m.end() for m in re.finditer(r"[.!?]\s+", body)]
        cut = starts[-1] if starts else 0
        text = f"{body[:cut]}{end.group(1)} {body[cut:]}".strip() if body else ""
    out.text = re.sub(r"[ \t]{2,}", " ", text).strip()
    return out


def _add(text: str, out: Checked) -> str:
    sentences = _SENTENCE.split(text.strip())
    if len(" ".join(sentences).split()) < 4:        # "Yes?", "Done." -- nothing to colour
        return text

    def put(i: int, tag: str) -> None:
        sentences[i] = f"[{tag}] {sentences[i]}"
        out.added.append(tag)

    emotion = None
    if _GREETING.match(sentences[0]):
        emotion = (0, "warmly")
    else:
        for i, s in enumerate(sentences):
            if _BAD_NEWS.search(s):
                emotion = (i, "gently")
                break
            if _CELEBRATE.search(s):
                emotion = (i, "excited")
                break
    if emotion:
        put(*emotion)
    if len(sentences) >= 2:
        for i, s in enumerate(sentences[1:], start=1):
            if _TURN.match(s) and not s.startswith("["):
                put(i, "short pause")
                break
    return " ".join(sentences)


# -- the record ---------------------------------------------------------------------------
MAX_LOG_BYTES = 2_000_000


def record(path: Path, checked: Checked, engine: str, how: str = "") -> None:
    """One line per spoken reply. Kept under MAX_LOG_BYTES by dropping the older half."""
    row = {"ts": round(time.time(), 1), "engine": engine, "how": how, "tags": checked.tags,
           "model": checked.model, "added": checked.added, "renamed": checked.renamed,
           "dropped": checked.dropped, "unbracketed": checked.unbracketed, "words": len(checked.text.split())}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > MAX_LOG_BYTES:
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
            path.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


def report(path: Path, days: float = 7) -> str:
    """`python main.py delivery`: are tags used, and performed?"""
    since = time.time() - days * 86400
    rows = []
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("ts", 0) >= since:
                rows.append(row)
    except OSError:
        pass
    if not rows:
        return f"No spoken lines recorded in the last {days:g} days ({path})."
    n = len(rows)
    pct = lambda k: f"{100 * k / n:.0f}%"
    tagged = sum(1 for r in rows if r["tags"])
    by_model = sum(1 for r in rows if r["model"])
    by_code = sum(1 for r in rows if r["added"] and not r["model"])
    performed = sum(1 for r in rows if r["tags"] and r["engine"] == "fish")
    lost = sum(1 for r in rows if r["tags"] and r["engine"] != "fish")
    tags = Counter(t for r in rows for t in r["tags"])
    lines = [
        f"Delivery tags, last {days:g} days: {n} spoken lines",
        f"  with a tag            {tagged:5}  {pct(tagged)}",
        f"    written by the brain {by_model:5}  {pct(by_model)}",
        f"    added by the check   {by_code:5}  {pct(by_code)}",
        f"  performed by Fish     {performed:5}  (tags reached the neural voice)",
        f"  lost to local voice   {lost:5}  (Fish didn't deliver; tags stripped)",
        f"  renamed / dropped / unbracketed: {sum(len(r['renamed']) for r in rows)} / "
        f"{sum(len(r['dropped']) for r in rows)} / {sum(len(r['unbracketed']) for r in rows)}",
        "  most used: " + ", ".join(f"[{t}] {c}" for t, c in tags.most_common(10)),
    ]
    return "\n".join(lines)
