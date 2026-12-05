""""Play something refreshing" asks for a kind of music, not a song called that.

On 2026-12-06 play_song took "something refreshing" as the title. Spotify was told to
search for it and YT Music then played "Practice Something New", the top hit for those
words. A mood, a genre or "anything" is turned here into one real song before a player
automation runs: the free Groq model picks it, with what was played lately as the taste.
With no model, the search becomes "<mood> songs", which a player answers with music of
that kind rather than with a title that contains the words.
"""

from __future__ import annotations

import re
from typing import Callable

# "something", "anything", "kuch" lead a description, never a title.
_VAGUE = re.compile(r"^(?:something|anything|whatever|kuch|koi)\b\s*(?:(?:that\s+is|that's|thats|jo)\s+)?", re.I)
# Words that describe music. Alone they can be a title ("Happy"), so they count as a mood
# only when the request also says songs, music, vibes and the like.
MOOD_WORDS = {
    "refreshing", "fresh", "chill", "chilled", "relaxing", "relaxed", "calm", "calming", "soothing", "peaceful",
    "happy", "sad", "upbeat", "energetic", "motivating", "motivational", "romantic", "party", "workout", "gym",
    "focus", "study", "studying", "sleep", "sleepy", "lofi", "lo-fi", "mellow", "groovy", "dance", "emotional",
    "nostalgic", "light", "soft", "cheerful", "feel-good", "morning", "rainy", "evening", "old", "new", "latest",
    "hindi", "punjabi", "english", "bollywood", "retro", "classic", "90s", "80s", "70s", "devotional", "sufi",
    "instrumental", "acoustic", "slow", "fast", "beats", "melodious", "good", "nice",
}
_SAYS_MUSIC = re.compile(r"\b(?:songs?|music|tracks?|vibes?|mood|playlist|beats|tunes|gaane?|gana)\b", re.I)
_NOT_A_TRACK = re.compile(r"(?i)\bsomething new\b|\bextra\b|₹|\bsearch\b")


def mood_of(query: str, said: str = "") -> str:
    """The kind of music asked for, or "" when the query names a song or an artist."""
    text = " ".join((query or "").lower().split())
    lead = _VAGUE.match(text)
    if lead:
        return text[lead.end():].strip() or "anything"
    words = re.findall(r"[a-z0-9\-]+", text)
    if words and len(words) <= 4 and all(w in MOOD_WORDS for w in words) and _SAYS_MUSIC.search(said or ""):
        return text
    return ""


PICK = """You choose one song for a listener who asked for a kind of music. Pick ONE real, well-known
song that fits the request, in the taste their recent plays show (language, era). Not one of the recent
plays themselves. Reply with the title, a dash and the artist, nothing else, like: Ilahi – Arijit Singh"""


def pick(mood: str, recent: list[str], ask: Callable[[str, str], str | None] | None) -> str:
    """A search that plays one fitting song: the model's pick, else "<mood> songs"."""
    plays = [p.rstrip(". ") for p in recent if p and not _NOT_A_TRACK.search(p)][:10]
    if ask is not None:
        answer = ask(PICK, f"They asked for: {mood}\nRecently played: {'; '.join(plays) or 'nothing on record'}")
        line = (answer or "").strip().splitlines()[0].strip(" \"'.*") if answer else ""
        if line and len(line.split()) <= 10 and not re.search(r"(?i)\b(?:sorry|cannot|can't)\b", line):
            return line
    return "top hits" if mood == "anything" else f"{mood} songs"
