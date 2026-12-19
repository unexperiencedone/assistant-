"""Long-term goals: what the owner wants to be true, worked on a step at a time.

Different from a standing goal (assistant/goals), which repeats one request on a clock. A
long-term goal has an end, and each step depends on what the last one found. They live in
data/objectives.json, readable and editable; what a goal produces (its log and drafts) is
in data/objectives/<id>/.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

ACTIVE, PAUSED, DONE = "active", "paused", "done"


class Objectives:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path, self.folder, self.clock = path, path.with_suffix(""), clock
        self._lock = threading.RLock()

    # -- storage --------------------------------------------------------------------------
    def all(self) -> list[dict[str, Any]]:
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        return rows if isinstance(rows, list) else []

    def _save(self, rows: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)

    def update(self, goal_id: int, **changes: Any) -> dict[str, Any] | None:
        with self._lock:
            rows = self.all()
            row = next((r for r in rows if r["id"] == goal_id), None)
            if row is not None:
                row.update(changes)
                self._save(rows)
            return row

    # -- managing -------------------------------------------------------------------------
    def add(self, title: str, project: str = "", done_when: str = "") -> dict[str, Any] | None:
        title = " ".join((title or "").split()).strip(" .")
        if len(title) < 4:
            return None
        with self._lock:
            rows = self.all()
            same = next((r for r in rows if r["title"].lower() == title.lower() and r["status"] != DONE), None)
            if same:
                return self.update(same["id"], status=ACTIVE)
            row = {"id": max((r["id"] for r in rows), default=0) + 1, "title": title, "project": project,
                   "done_when": done_when, "status": ACTIVE, "created": self.clock(), "worked_at": 0.0,
                   "next": "", "steps": [], "question": None}
            rows.append(row)
            self._save(rows)
            return row

    def open(self) -> list[dict[str, Any]]:
        return [r for r in self.all() if r["status"] == ACTIVE]

    def get(self, goal_id: int) -> dict[str, Any] | None:
        return next((r for r in self.all() if r["id"] == goal_id), None)

    def find(self, words: str) -> dict[str, Any] | None:
        wanted = set(re.findall(r"[a-z0-9]{3,}", (words or "").lower()))
        best = max(((len(wanted & set(re.findall(r"[a-z0-9]{3,}", r["title"].lower()))), r)
                    for r in self.all() if r["status"] != DONE), key=lambda pair: pair[0], default=(0, None))
        return best[1] if best[0] else None

    def home(self, goal_id: int) -> Path:
        folder = self.folder / str(goal_id)
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    # -- progress -------------------------------------------------------------------------
    def due(self, every_hours: float) -> dict[str, Any] | None:
        """The goal waiting longest. One with a question open waits for the answer."""
        now = self.clock()
        ready = [r for r in self.open() if not r.get("question") and now - r["worked_at"] >= every_hours * 3600]
        return min(ready, key=lambda r: r["worked_at"], default=None)

    def worked(self, goal_id: int, did: str, files: list[str], next_step: str = "", finished: bool = False,
               question: dict[str, Any] | None = None, ok: bool = True) -> dict[str, Any] | None:
        row = self.get(goal_id)
        if row is None:
            return None
        now = self.clock()
        steps = (row["steps"] + [{"at": now, "did": did[:600], "files": files, "ok": ok}])[-30:]
        with (self.home(goal_id) / "log.md").open("a", encoding="utf-8") as fh:
            fh.write(f"## {datetime.fromtimestamp(now):%Y-%m-%d %H:%M}{'' if ok else ' (stopped early)'}\n\n{did}\n\n"
                     + "".join(f"- wrote `{name}`\n" for name in files)
                     + (f"\nNext: {next_step}\n" if next_step else "") + "\n")
        return self.update(goal_id, steps=steps, worked_at=now, next=next_step[:300], question=question,
                           **({"status": DONE, "told": False} if finished and not question else {}))

    def untold(self) -> dict[str, Any] | None:
        """A goal that finished and hasn't been mentioned yet."""
        return next((r for r in self.all() if r["status"] == DONE and r.get("told") is False), None)

    def questions(self) -> list[dict[str, Any]]:
        return [r for r in self.open() if r.get("question")]

    def since(self, when: float) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        return [(r, s) for r in self.all() for s in r["steps"] if s["at"] >= when and s["ok"]]

    def spoken(self) -> str:
        rows = [r for r in self.all() if r["status"] != DONE]
        if not rows:
            return "No long-term goals yet. Say, take this on, and what you want done."
        parts = []
        for r in rows[:4]:
            state = "paused" if r["status"] == PAUSED else "waiting for your answer" if r.get("question") else \
                f"{len(r['steps'])} step{'s' if len(r['steps']) != 1 else ''} in" if r["steps"] else "not started"
            parts.append(f"{r['title']}, {state}")
        return f"{len(rows)} long-term goal{'s' if len(rows) != 1 else ''}: " + "; ".join(parts) + "."
