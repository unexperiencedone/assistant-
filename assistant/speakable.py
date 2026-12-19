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
