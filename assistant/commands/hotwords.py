"""What Whisper should expect to hear, beyond the profile's names (A7).

Whisper's hint (`hotwords`) is short, so it is spent on words it actually gets wrong:
the Hindi verbs that close a command ("laga do", "band karo"), the owner's 30 most-used
apps, and the last 30 songs and artists Nova was asked to play ("Tera Didarva" came out
as "Tera Didarva", "Big Heiley", "Karanojla" in the history). English verbs come last and
only if there is room: Whisper rarely mishears "play" or "open".
"""

from __future__ import annotations

import json
from pathlib import Path

from .catalogue import Catalogue

MAX_CHARS = 700          # past this the hint crowds out the audio in Whisper's prompt
PLAYED_KEPT = 30


def remember_played(path: Path, query: str) -> None:
    """Keep the last songs and artists asked for, newest first (data/played.json)."""
    query = " ".join((query or "").split())
    if not query:
        return
    try:
        played = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(played, list):
            played = []
    except (OSError, ValueError):
        played = []
    played = [query] + [p for p in played if str(p).lower() != query.lower()]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(played[:PLAYED_KEPT], ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def played(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [str(p) for p in data][:PLAYED_KEPT] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def extra_words(catalogue: Catalogue | None, apps: list[str], songs: list[str]) -> list[str]:
    hindi, english = [], []
    for action in (catalogue.actions.values() if catalogue else []):
        hindi += action.verbs_after
        english += action.verbs
    out: list[str] = []
    for word in [*hindi, *apps[:30], *songs[:PLAYED_KEPT], *english]:
        word = " ".join(str(word).split())
        if word and word.lower() not in {w.lower() for w in out}:
            out.append(word)
    return out


def combine(profile_words: str, extra: list[str], limit: int = MAX_CHARS) -> str:
    """The profile's names first (they matter most), then as many extras as fit."""
    words = [w for w in profile_words.split(", ") if w] if profile_words else []
    seen = {w.lower() for w in words}
    for word in extra:
        if word.lower() in seen:
            continue
        if len(", ".join([*words, word])) > limit:
            break
        words.append(word)
        seen.add(word.lower())
    return ", ".join(words)
