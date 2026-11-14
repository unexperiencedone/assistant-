"""Was that said to Nova? The record of every answer, and the two judgements it needs.

On 2026-11-10 the owner asked Nova four direct questions in a row and was ignored each
time as "not for me": "Noa, are you connected to the internet?" (a misheard name), "Do
you understand my voice?" (a question to "you" that no rule called a request). The same
log shows a long phone call correctly ignored, so the fix cannot be "accept everything".

This module holds what the controller needs to get that right and to show it got it
right later:

- `misheard_name` accepts one token at the very start or end of a sentence that is a
  single edit away from the wake word ("noa", "novo"). Only ever used for the verified
  owner's voice; a stranger still has to say the name properly.
- `SideConversation` notices the owner talking to someone else: three or more
  utterances judged not-for-me inside two minutes means a call or a person in the room,
  and direct-sounding questions ("are you coming?") are then not taken as Nova's.
- `AddressingLog` writes every decision to `data/addressing.jsonl`. A replay ("that was
  for you") is appended as its own line naming the earlier id, so the file stays
  append-only; `load` folds the two together. That file is how these rules get tuned.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any


def _distance(a: str, b: str) -> int:
    """Levenshtein distance, for words of a few letters."""
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


_EDGE = re.compile(r"^\W*(?P<first>[a-z']+)\W*|\W*(?P<last>[a-z']+)\W*$", re.I)
# Real words one letter from "nova" that would otherwise count. "Nora" is a name a
# person in the room may well have; it is not worth hearing as Nova.
_NOT_THE_NAME = {"nora", "now", "no", "not", "nov"}


def misheard_name(text: str, wake_word: str) -> tuple[bool, str]:
    """(the first or last word is the wake word misheard by one letter, text without it)."""
    word = (wake_word or "").lower()
    if not word or not text.strip():
        return False, text
    tokens = text.strip().split()
    for index in (0, len(tokens) - 1):
        raw = tokens[index]
        token = re.sub(r"[^a-z]", "", raw.lower())
        if len(token) < 3 or token in _NOT_THE_NAME or token == word:
            continue
        if _distance(token, word) == 1:
            rest = tokens[1:] if index == 0 else tokens[:-1]
            cleaned = " ".join(rest).strip(" ,.;:-")
            return True, cleaned or text
    return False, text


class SideConversation:
    """Is the owner talking to someone else right now? Three not-for-me lines in 120 s."""

    WINDOW = 120.0
    ENOUGH = 3

    def __init__(self, clock=time.time) -> None:
        self._times: deque[float] = deque(maxlen=self.ENOUGH * 4)
        self._clock = clock

    def rejected(self) -> None:
        self._times.append(self._clock())

    def under_way(self) -> bool:
        now = self._clock()
        return sum(1 for t in self._times if now - t < self.WINDOW) >= self.ENOUGH


class AddressingLog:
    """One JSON line per addressing decision on spoken input."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._lock = threading.Lock()

    def record(self, text: str, verdict: str, reason: str, source_rule: str = "",
               voice_score: float | None = None) -> str:
        entry_id = uuid.uuid4().hex[:10]
        self._write({"id": entry_id, "ts": round(time.time(), 1), "text": text[:200], "verdict": verdict,
                     "reason": reason, "source_rule": source_rule,
                     "voice_score": None if voice_score is None else round(float(voice_score), 3),
                     "replayed": False})
        return entry_id

    def replayed(self, entry_id: str) -> None:
        if entry_id:
            self._write({"id": entry_id, "ts": round(time.time(), 1), "replayed": True})

    def _write(self, row: dict[str, Any]) -> None:
        if self.path is None:
            return
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            pass   # a log must never cost a request

    def load(self) -> list[dict[str, Any]]:
        """Every decision, with later `replayed` lines folded into the line they name."""
        if self.path is None or not self.path.exists():
            return []
        rows: dict[str, dict[str, Any]] = {}
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            entry_id = row.get("id", "")
            if "verdict" in row:
                rows[entry_id] = row
            elif row.get("replayed") and entry_id in rows:
                rows[entry_id]["replayed"] = True
        return list(rows.values())
