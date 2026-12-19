"""What a reply sounds like: commands, paths, links and raw output are not read aloud.

The canvas shows a reply whole. Speech is for a person who may be across the room, and
on 2026-12-05 it read out whole command lines and scripts word by word ("python3 minus c
import re from datetime import..."). The owner: "hearing commands is not good". So,
before a reply is spoken:

- an inline command (`wpctl set-volume @DEFAULT_AUDIO_SINK@ 60%`) becomes "that
  command"; a short code word (`config.toml`) stays as a word;
- a path is said as its last name (~/Documents/Reports/plan.md -> plan.md);
- a link is said as its site (https://www.example.com/a/b -> example.com);
- tokens nobody says (@DEFAULT_AUDIO_SINK@, SOME_CONSTANT_NAME) go;
- a line of raw output (mostly digits and symbols, or the terminal's own
  "[exit 0] (cwd ...)" header) is not read.

A question is only the question (`only_the_question`, 2026-12-19, the owner: "the options should
be on the screen not read ... do not say yes or no"). Everything Nova says goes through it.
"""

from __future__ import annotations

import os
import re

_CODE_SPAN = re.compile(r"`([^`\n]+)`")
_URL = re.compile(r"\bhttps?://(?:www\.)?([^/\s)]+)[^\s)]*", re.I)
_PATH = re.compile(r"(?<![\w/])(?:~|\.{1,2}|/(?:home|usr|etc|tmp|var|opt|mnt|media|srv))?(?:/[\w.@+-]+){2,}/?")
_NOBODY_SAYS = re.compile(r"@[A-Z0-9_]+@|\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+){2,}\b")
_TERMINAL_HEAD = re.compile(r"^\s*(?:\[exit \d+\]|\[timed out[^\]]*\]|\(cwd [^)]*\))")
_SHELLISH = re.compile(r"[|><;$=]|\s--?\w|^\w+\s+-\w")

# "Yes or no?" as a sentence of its own, in brackets, or tacked on after a comma or a dash.
_YES_OR_NO = re.compile(r"(?:(?<=[.?!])\s*|\s*[,;:\u2014\u2013-]\s*|\s*(?=\()|^\s*)\(?\s*(?:(?:please|just)\s+)?"
                        r"(?:(?:say|answer|reply)\s+)?(?:a\s+)?[\"'\u201c]?yes[\"'\u201d]?\s*(?:or|/)\s*"
                        r"[\"'\u201c]?no[\"'\u201d]?\s*\)?\s*(?:[.?!]+|$)", re.I)
# "Say post it, or drop it.": the choices, which are buttons on the screen.
_SAY_EITHER = re.compile(r"(?:(?<=[.?!])\s+|^\s*)Say [^.?!]{2,60}, or [^.?!]{2,60}[.!]", re.I)
# "Which database: Postgres, SQLite or MySQL?"
_LISTED = re.compile(r"(\b(?:which|what|where|who|how|when)\b[^.?!:]{3,}):\s[^.?!]*(?:,|\bor\b)[^.?!]*\?", re.I)
_BULLET = re.compile(r"^\s*(?:[-*\u2022]|\(?\d{1,2}[.)]|\(?[a-dA-D][.)])\s+\S")
MAX_CHOICES = 6


def without_choices(text: str) -> str:
    """The text without a short list that answers the question above it. A list that isn't
    the end of the text, or doesn't follow a question, is content and stays."""
    lines = [line for line in (text or "").rstrip().splitlines()]
    end = len(lines)
    start = end
    while start and (_BULLET.match(lines[start - 1]) or not lines[start - 1].strip()):
        start -= 1
    choices = [line for line in lines[start:end] if line.strip()]
    if 2 <= len(choices) <= MAX_CHOICES and start and lines[start - 1].rstrip(" *_").endswith("?"):
        return "\n".join(lines[:start])
    return text


def only_the_question(text: str) -> str:
    """A question as it is said: no "yes or no", no choices read out."""
    if not text:
        return ""
    said = _LISTED.sub(r"\1?", text)
    said = _SAY_EITHER.sub("", said)
    cut = _YES_OR_NO.sub("", said).rstrip()
    if cut != said.rstrip() and cut and cut[-1] not in ".?!\u2026":
        cut += "?"                       # "Delete it, yes or no?" is still a question
    return cut.strip() or text


def _span(match: re.Match[str]) -> str:
    inner = match.group(1).strip()
    looks_like_path = inner.startswith(("~/", "/", "./", "../")) and not _SHELLISH.search(inner)
    if looks_like_path or _PATH.fullmatch(inner) or ("/" in inner and " " not in inner):
        return os.path.basename(inner.rstrip("/")) or inner
    if len(inner) > 28 or len(inner.split()) > 3 or _SHELLISH.search(inner):
        return "that command"
    return inner


def _raw_output(line: str) -> bool:
    """A line that is output, not language: mostly digits and symbols."""
    text = line.strip()
    if _TERMINAL_HEAD.match(text):
        return True
    if len(text) < 16:
        return False
    letters = sum(ch.isalpha() for ch in text)
    return letters / max(1, len(text.replace(" ", ""))) < 0.4


def for_the_ear(text: str) -> str:
    """The reply with what can't be listened to taken out or said simply."""
    if not text:
        return ""
    lines = [line for line in text.splitlines() if not _raw_output(line)]
    text = "\n".join(lines)
    text = _CODE_SPAN.sub(_span, text)
    text = _URL.sub(lambda m: m.group(1), text)
    text = _PATH.sub(lambda m: os.path.basename(m.group(0).rstrip("/")) or m.group(0), text)
    text = _NOBODY_SAYS.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", text).replace(" ,", ",").replace(" .", ".")
