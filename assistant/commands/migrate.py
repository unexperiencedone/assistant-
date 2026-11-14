"""One-off: merge data/task_frequency.json's counts under the catalogue's action names.

`check_gmail_important`, `scan_gmail_important` and `gmail_triage` were counted apart,
so none of them reached the promotion threshold (three repeats). After this they are one
entry, `mail_check`, with their counts, costs and turns added up. A copy of the file as
it was is kept beside it (`task_frequency.before-frames.json`); running it twice changes
nothing the second time.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from .catalogue import Catalogue


def merge(data: dict[str, dict], catalogue: Catalogue) -> dict[str, dict]:
    merged: dict[str, dict] = {}
    for name, stats in data.items():
        key = catalogue.canonical_task(name)
        into = merged.get(key)
        if into is None:
            merged[key] = dict(stats)
            continue
        into["count"] = into.get("count", 0) + stats.get("count", 0)
        into["total_cost_usd"] = into.get("total_cost_usd", 0.0) + stats.get("total_cost_usd", 0.0)
        into["total_turns"] = into.get("total_turns", 0) + stats.get("total_turns", 0)
        into["promoted"] = bool(into.get("promoted")) or bool(stats.get("promoted"))
        into["asked"] = bool(into.get("asked")) or bool(stats.get("asked"))
        into["first_seen"] = min(into.get("first_seen", 0) or 0, stats.get("first_seen", 0) or 0) or \
            into.get("first_seen") or stats.get("first_seen")
        if stats.get("last_seen", 0) >= into.get("last_seen", 0):
            into["last_seen"] = stats.get("last_seen", 0)
            into["last_utterance"] = stats.get("last_utterance", into.get("last_utterance", ""))
    return merged


def migrate(path: Path, catalogue: Catalogue) -> tuple[int, int]:
    """(entries before, entries after). Keeps a backup the first time."""
    data = json.loads(path.read_text(encoding="utf-8"))
    backup = path.with_name(path.stem + ".before-frames.json")
    if not backup.exists():
        shutil.copy2(path, backup)
    merged = merge(data, catalogue)
    path.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return len(data), len(merged)
