"""Is this reply language, or is the server broken? A check made by code, not a model.

When a provider's serving stack breaks (seen on NVIDIA's endpoint in another app, Nov
2026) the model doesn't fail politely: replies come back as scrambled tokens, runs of
mixed scripts, one word repeated hundreds of times, template tokens leaking through,
tool calls whose arguments aren't JSON. None of that raises an HTTP error, so without
this the loop would act on it -- or say it aloud.

`garbled` returns the reason a reply is unusable, or "" when it is fine. It is
deliberately narrow: an odd but real answer must pass, because a false alarm costs a
second request on a different model, while a miss speaks nonsense. Hindi in Devanagari
is a language Nova answers in, so that script is never counted as noise.
"""

from __future__ import annotations

import json
import re
from typing import Any

_TEMPLATE = re.compile(r"<\|[a-z_]{2,30}\|>|</?think>|</?tool_call>|\[TOOL_CALLS\]|<\|?im_(?:start|end)\|?>"
                       r"|<extra_id_\d+>|<SPECIAL_\d+>|<unk>|</s>|<s>\s|\bassistantfinal\b", re.I)
_TOOL_AS_TEXT = re.compile(r'^\s*[\[{]\s*"(?:name|function|tool_name)"\s*:', re.S)
_WORD = re.compile(r"\w+", re.U)
# Scripts a reply here has reason to contain: Latin, Devanagari, and the punctuation,
# digits, symbols and emoji that go with them. Anything else, in bulk, is noise.
_EXPECTED = re.compile(r"[\u0000-ɏऀ-ॿḀ-ỿ -⯿₹☀-➿"
                       r"\U0001F000-\U0001FAFF️‍\s]")


def _repeats(words: list[str]) -> str:
    """A loop: one word, or a short phrase, over and over."""
    # Numbers repeat legitimately (a table of zeros), so only words count, and a phrase
    # must hold a real word: "yes no yes no" across a table's cells is not a loop.
    run, longest = 1, 1
    for prev, word in zip(words, words[1:]):
        run = run + 1 if word == prev and word.isalpha() else 1
        longest = max(longest, run)
    if longest >= 8:
        return f"one word repeated {longest} times in a row"
    for size in range(2, 9):
        if len(words) < size * 4:
            break
        for start in range(0, len(words) - size * 4 + 1):
            phrase = words[start:start + size]
            if not any(len(w) >= 3 and w.isalpha() for w in phrase) or len(set(phrase)) == 1:
                continue
            times = 1
            at = start + size
            while words[at:at + size] == phrase:
                times += 1
                at += size
            if times >= (4 if size >= 4 else 6):
                return f"the phrase '{' '.join(phrase)}' repeated {times} times"
    if len(words) >= 60 and len(set(words)) / len(words) < 0.2:
        return "almost no distinct words"
    return ""


def text_problem(text: str) -> str:
    if not text:
        return ""
    if _TEMPLATE.search(text):
        return "template tokens leaked into the reply"
    if text.count("�") >= 3:
        return "broken characters in the reply"
    controls = sum(1 for ch in text if ord(ch) < 32 and ch not in "\n\r\t")
    if controls >= 3:
        return "control characters in the reply"
    letters = [ch for ch in text if not ch.isspace()]
    if len(letters) >= 40:
        foreign = sum(1 for ch in letters if not _EXPECTED.match(ch))
        if foreign / len(letters) > 0.3:
            return "mostly characters from unexpected scripts"
    long_runs = [t for t in text.split() if len(t) > 80 and "/" not in t and not t.startswith(("http", "data:"))]
    if long_runs:
        return "a run of characters with no spaces"
    words = [w.lower() for w in _WORD.findall(text)]
    return _repeats(words)


def garbled(message: dict[str, Any], offered: set[str] | None = None, finish_reason: str = "") -> str:
    """Why `message` (one chat-completions message) is unusable, or ""."""
    content = message.get("content") or ""
    content = content if isinstance(content, str) else json.dumps(content)
    calls = message.get("tool_calls") or []
    if not content.strip() and not calls:
        return "an empty reply" if finish_reason != "length" else "an empty reply cut off at the token limit"
    for call in calls:
        function = call.get("function") or {}
        name = str(function.get("name") or "")
        if not re.fullmatch(r"[A-Za-z_][\w.-]{0,63}", name):
            return f"a tool call with a broken name ({name[:30]!r})"
        if offered is not None and offered and name not in offered:
            return f"a call to a tool that doesn't exist ({name})"
        arguments = function.get("arguments")
        if isinstance(arguments, str) and arguments.strip():
            try:
                parsed = json.loads(arguments)
            except json.JSONDecodeError:
                return f"tool arguments that aren't JSON ({name})"
            if not isinstance(parsed, dict):
                return f"tool arguments that aren't an object ({name})"
            problem = text_problem(" ".join(str(v) for v in parsed.values() if isinstance(v, str)))
            if problem:
                return f"{problem} (in {name}'s arguments)"
    if content.strip() and not calls and _TOOL_AS_TEXT.match(content):
        return "a tool call written as text instead of made"
    return text_problem(content)
