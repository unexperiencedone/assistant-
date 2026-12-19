"""What the brief reads besides the projects: mail, calendar, notes, Notion.

Every source answers the same way: {"ok", "why", "items"}. A source that can't be read says
why and what would fix it. It is never silently empty, because "nothing in your mail" and
"I couldn't read your mail" lead to different mornings. None of them uses a model.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from ..secrets_guard import scrub
from .directory import _OPEN_BOX

DAY = 86400.0


def _read(read: Callable[[], list[dict[str, Any]]]) -> dict[str, Any]:
    try:
        return {"ok": True, "why": "", "items": read()}
    except Exception as error:
        return {"ok": False, "why": str(error)[:160] or type(error).__name__, "items": []}


def mail(now: float, hours: float = 24) -> list[dict[str, Any]]:
    from .. import mail as gmail
    from ..mail import triage

    if not gmail.available():
        raise gmail.NotSignedIn("Gmail isn't signed in: run  nova mail auth")
    _said, verdicts = gmail.check(now - hours * 3600, quiet=False)
    return [{"kind": v.kind, "from": v.message.name[:60], "subject": scrub(triage._subject(v.message, 14)),
             "urgent": v.score >= 4} for v in verdicts[:8]]


def calendar(now: float, agenda: Callable[[datetime, datetime], list[str]] | None, days: int = 2) -> list[dict[str, Any]]:
    if agenda is None:
        raise RuntimeError("the schedule is turned off")
    start = datetime.fromtimestamp(now)
    end = datetime(start.year, start.month, start.day) + timedelta(days=days)
    return [{"what": line} for line in agenda(start, end)[:8]]


def notes(now: float, folders: list[str], days: float = 7, limit: int = 8) -> list[dict[str, Any]]:
    """Notes changed lately, and the boxes still unticked in them."""
    present = [Path(f).expanduser() for f in folders if Path(f).expanduser().is_dir()]
    if not present:
        raise RuntimeError("no notes folder yet: set [proactive] notes_folders")
    files = []
    for folder in present:
        for path in folder.rglob("*"):
            if path.suffix.lower() in (".md", ".txt", ".org") and path.is_file() \
                    and not any(part.startswith(".") for part in path.relative_to(folder).parts):
                when = path.stat().st_mtime
                if when >= now - days * DAY:
                    files.append((when, path))
    out = []
    for when, path in sorted(files, reverse=True)[:limit]:
        text = path.read_text(encoding="utf-8", errors="replace")[:20_000]
        first = next((line.strip("# ").strip() for line in text.splitlines() if line.strip()), "")
        out.append({"note": path.stem, "starts": scrub(first)[:160],
                    "open": [scrub(i.strip())[:160] for i in _OPEN_BOX.findall(text)][:6]})
    return out


def notion(now: float) -> list[dict[str, Any]]:
    from . import notion as api

    if not api.available():
        raise RuntimeError("Notion isn't connected: run  nova proactive connect-notion  (NOTION_TOKEN in .env)")
    today = datetime.fromtimestamp(now).date()
    out = []
    for row in api.recent():
        due = row["due"][:10]
        try:
            late = bool(due) and date.fromisoformat(due) < today
            soon = bool(due) and date.fromisoformat(due) <= today + timedelta(days=3)
        except ValueError:
            late = soon = False
        try:
            age = (today - date.fromisoformat(row["edited"][:10])).days
        except ValueError:
            age = 0
        # A plain note counts in the week it was written in. A to-do list nobody has opened
        # for two months is history, and reading it out every morning would be nagging.
        todos = row.get("todos") or [] if age <= 60 else []
        if row["done"] or not (soon or todos or age <= 7 or (row["status"] and age <= 60)):
            continue
        out.append({"page": scrub(row["title"])[:120], "status": row["status"], "due": due, "late": late,
                    "last_edited": row["edited"][:10], "open": [scrub(t)[:160] for t in todos]})
    return out[:10]


def collect(now: float | None = None, agenda: Any = None, notes_folders: list[str] | None = None,
            with_mail: bool = True, social: Any = None) -> dict[str, dict[str, Any]]:
    now = now or time.time()
    jobs: dict[str, Callable[[], list[dict[str, Any]]]] = {
        "calendar": lambda: calendar(now, agenda),
        "notion": lambda: notion(now),
    }
    from . import notion as api

    if notes_folders or not api.available():     # with Notion connected, the notes are there
        jobs["notes"] = lambda: notes(now, list(notes_folders or []))
    if social is not None:
        jobs["social"] = social.context     # as last read: a brief never waits for a browser
    if with_mail:
        jobs["mail"] = lambda: mail(now)
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(zip(jobs, pool.map(_read, jobs.values())))
