"""The checks no model takes part in: is this quote really in the source, is this number.

A model asked to cite will cite, and a model asked to check will say "supported". What
keeps a report honest is a check that can't be talked round: the quote a fact rests on
must appear in the page it came from, and every number a sentence states must appear
in a source that sentence cites. Both run on plain normalised text.
"""

from __future__ import annotations

import re
import unicodedata

_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-",
                         "—": "-", "−": "-", " ": " ", "­": ""})
_CITATION = re.compile(r"\[(\d{1,3})\]")
# Labels and markup that carry digits without stating a fact.
_LABELS = re.compile(r"\b(?:figure|table|finding|step|phase|section|source)s?\s+\d+\b|\[\d{1,3}\]|^\s*\d+[.)]\s+",
                     re.I | re.M)
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?:\s?%)?")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(_QUOTES).lower()
    text = re.sub(r"[*_`#>|]", " ", text)
    return " ".join(text.split())


def _words(text: str) -> str:
    """Only the words and numbers: bullets, dashes, quotes and a PDF's column spacing
    are layout, not wording. A quote of the right words in the right order still has to
    match exactly; it just can't fail on a '•' the model rightly left out (2026-11-11:
    a dozen real quotes from a PDF were dropped for that)."""
    return " ".join(re.findall(r"[\w%]+(?:[.,]\d+)*", normalize(text)))


def quote_in(quote: str, source: str) -> bool:
    """The quote, or each piece of it either side of an ellipsis, appears in order."""
    pieces = [_words(p) for p in re.split(r"\.\.\.|…", normalize(quote))]
    pieces = [p for p in pieces if p]
    if not pieces or sum(len(p) for p in pieces) < 12:
        return False                       # too short to prove anything
    haystack = _words(source)
    at = 0
    for piece in pieces:
        found = haystack.find(piece, at)
        if found < 0:
            return False
        at = found + len(piece)
    return True


def citations(text: str) -> list[int]:
    return [int(n) for n in dict.fromkeys(_CITATION.findall(text or ""))]


def _canonical(number: str) -> str:
    # Any space, not only the plain one: models write "15\u202f%" with a narrow no-break
    # space, and a true number kept it and matched nothing (2026-12-19: 11 of 18 flags).
    bare = re.sub(r"\s", "", number).rstrip("%")
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", bare):
        bare = bare.replace(",", "")           # 12,000 -> 12000
    bare = bare.replace(",", ".") if re.fullmatch(r"\d+,\d+", bare) else bare
    return bare.rstrip("0").rstrip(".") if "." in bare else bare


def numbers(text: str) -> list[str]:
    """The numbers a sentence states, labels and citation markers left out."""
    cleaned = _LABELS.sub(" ", text or "")
    return list(dict.fromkeys(_canonical(n) for n in _NUMBER.findall(cleaned)))


def missing_numbers(claim: str, sources: list[str]) -> list[str]:
    """Numbers in the claim that none of the given source texts contains."""
    present = set()
    for text in sources:
        present.update(numbers(text))
    return [n for n in numbers(claim) if n not in present]
