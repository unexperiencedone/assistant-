"""Stall watch: a tool loop runs as long as it is getting somewhere, and no longer.

A fixed step cap stops good work and bad work alike: the first live research run was cut
off at sixteen steps while still reading new sources (2026-11-10). What should end a
loop is the loop going nowhere, so each round is judged on what it did:

- a call repeated with the same arguments that got the same answer as before,
- a result identical to one already seen this turn,
- a tool that failed.

The same call with a different answer is progress: a find on a page that has changed
since, which is how reading an inbox works. Counting the input alone stopped a Gmail
triage that was still reading new mail (2026-11-11).

A round where every call is one of those made no progress. Three such rounds in a row
end the turn, and the reason is said in words -- which tool, doing what -- rather than
as "I ran out of steps".
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

# The tools' own failure wording (agents/tools.py): "Word failed: ...", "Couldn't read",
# "The search returned nothing", an "error" up front. Checked on the head of the result
# only, so a page that merely mentions an error is still a page read.
_FAILED = re.compile(
    r"^\s*(?:error\b|\w+ failed\b|failed\b|couldn't\b|could not\b|cannot\b|can't\b|no such\b|not found\b"
    r"|unknown tool\b|the search returned nothing\b|nothing (?:came back|found)\b)", re.I)


def _digest(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return hashlib.blake2b(" ".join(text.split()).encode("utf-8", "replace"), digest_size=12).hexdigest()


class StallWatch:
    def __init__(self, limit: int = 3) -> None:
        self.limit = max(1, int(limit or 3))
        self._calls: dict[str, str] = {}   # call signature -> digest of what it returned
        self._results: set[str] = set()
        self._round: list[str] = []      # why each call this round got nowhere ("" = it did)
        self.idle = 0                    # rounds in a row with no progress
        self.reasons: list[str] = []     # one line per idle round, newest last

    def call(self, name: str, arguments: dict, result: str) -> None:
        """Judge one tool call of the current round."""
        signature = _digest([name, arguments])
        outcome = _digest(result)
        if self._calls.get(signature) == outcome:
            why = f"{name} was called again with the same input and got the same answer"
        elif _FAILED.match(result or "") or not (result or "").strip():
            why = f"{name} failed: {' '.join((result or 'no result').split())[:80]}"
        elif outcome in self._results:
            why = f"{name} returned the same thing as before"
        else:
            why = ""
        self._calls[signature] = outcome
        self._results.add(outcome)
        self._round.append(why)

    def end_round(self) -> bool:
        """Close the round. True when the loop has stalled and should stop."""
        if self._round and all(self._round):
            self.idle += 1
            self.reasons.append("; ".join(dict.fromkeys(self._round)))
        else:
            self.idle = 0
            self.reasons.clear()
        self._round = []
        return self.idle >= self.limit

    def explain(self) -> str:
        """The spoken reason, from the idle rounds themselves."""
        detail = "; then ".join(dict.fromkeys(self.reasons[-self.limit:])) or "nothing new came back"
        return f"I stopped, because {self.limit} steps in a row made no progress: {detail}."
