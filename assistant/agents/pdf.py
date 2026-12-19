"""PDFs on the web as text, and the part of a long one that was asked for.

A syllabus, a rulebook, a price list: the page that matters is often a PDF of a hundred
pages. Nova opened one in Chrome on 2026-12-19 and could not say what was in it, because the
page reader skipped PDFs and the browser's own viewer has no text to read. `excerpts` finds
the passages about something ("6th semester" also finds "SEMESTER VI"), each with where it
starts, so the rest can be read on from there.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from itertools import combinations
from pathlib import Path

MAX_BYTES = 40_000_000
_ROMAN = ["", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"]
_WORDS = ["", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth"]
_SMALL = {"the", "a", "an", "of", "for", "in", "on", "and", "to"}


def to_text(data: bytes) -> str:
    """The PDF's text, laid out as on the page. Empty for a scan, or without pdftotext."""
    with tempfile.TemporaryDirectory(prefix="nova-pdf-") as folder:
        path = Path(folder) / "page.pdf"
        path.write_bytes(data)
        try:
            done = subprocess.run(["pdftotext", "-layout", "-q", str(path), "-"],
                                  capture_output=True, text=True, errors="replace", timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return ""
    # Layout padding is most of a table's characters and none of its meaning.
    text = re.sub(r"[ \t]{3,}", "  ", done.stdout.replace("\f", "\n"))
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def _word(word: str) -> str:
    number = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?", word)
    n = int(number.group(1)) if number else (_WORDS.index(word) if word in _WORDS[1:] else
                                             _ROMAN.index(word) if word in _ROMAN[1:] else 0)
    if 0 < n <= 10:
        return rf"(?:0?{n}(?:st|nd|rd|th)?|{_ROMAN[n]}|{_WORDS[n]})"
    if word in ("sem", "sems", "semester", "semesters"):
        return r"sem(?:ester)?s?"
    return re.escape(word)


def excerpts(text: str, find: str, limit: int = 6000, after: int = 2500) -> str:
    """The passages about `find`, in order, within `limit` characters. "" when there are none."""
    words = [w for w in re.findall(r"[\w+#]+", find.lower()) if w not in _SMALL][:5]
    if not words:
        return ""
    # Every word, in any order, close together; failing that, all but one, then all but two
    # ("3rd year 6th sem subjects" is printed as "Semester - VI").
    starts: list[int] = []
    for fewer in range(0, min(len(words) - 1, 3) + 1):
        for some in combinations(words, len(words) - fewer):
            near = "".join(rf"(?=.{{0,60}}?\b{_word(w)}\b)" for w in some)
            starts += [m.start() for m in re.finditer(rf"\b(?=\w){near}", text, re.I | re.S)]
        if starts:
            break
    starts.sort()
    spans: list[list[int]] = []
    for at in starts:
        begin, end = max(0, at - 150), min(len(text), at + after)
        if spans and begin <= spans[-1][1]:
            spans[-1][1] = end
        else:
            spans.append([begin, end])
    out, left = [], limit
    for begin, end in spans:
        if left < 200:
            out.append(f"... more at start={begin}")
            break
        piece = text[begin:min(end, begin + left)]
        left -= len(piece)
        out.append(f"[from start={begin}]\n{piece}")
    return "\n\n".join(out)
