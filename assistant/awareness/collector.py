"""The probe: which window is in front, and whether you are still here.

The system hands both of these over (assistant/host.py: screens, session): the title and
program of the window in front, and how long since the last keyboard or mouse input. That is the whole of
what is collected: no contents, no keystrokes, no pixels. A screenshot only ever
happens when you ask for one, somewhere else entirely.

Everything below runs on one thread, wakes a couple of times a second, and does
nothing at all while the assistant is not watching.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from .. import host
from .collapse import app_name, classify, context_of


def idle_seconds() -> float:
    """Seconds since the last keyboard or mouse input, system-wide."""
    return host.session.idle_seconds()


def foreground() -> tuple[str, str] | None:
    """(program name, window title) for the window in front, or None."""
    return host.screens.foreground()


def sample(idle_after: float, spot: Callable[[str, str, str], str] | None = None) -> dict[str, Any]:
    """One observation: what is in front right now, or that nobody is here."""
    now = time.time()
    from .. import permissions

    if not permissions.allowed("window_titles"):   # the owner switched it off: record nothing
        return {"ts": now, "app": "idle", "category": "idle", "context": "not watching", "title": ""}
    if idle_seconds() >= idle_after:
        return {"ts": now, "app": "idle", "category": "idle", "context": "no input", "title": ""}
    front = foreground()
    if not front:
        return {"ts": now, "app": "idle", "category": "idle", "context": "no window", "title": ""}
    process, title = front
    category, app = classify(process), app_name(process)
    project = ""
    if spot is not None:
        try:
            project = spot(category, app, title)   # which project this window shows (proactive/presence.py)
        except Exception:                           # not knowing must never cost the record itself
            project = ""
    return {
        "ts": now,
        "project": project,
        "app": app,
        "category": category,
        "context": context_of(category, title),
        "title": title,
    }


class Collector:
    """Polls, and hands finished stretches of work to the store.

    A block only becomes a session row once it has lasted `dwell_seconds`, so
    Alt-Tabbing through five windows leaves nothing behind. While a block is open its
    row is extended on every poll, so the canvas can show it as it happens.
    """

    def __init__(self, store: Any, settings: Any, on_change: Callable[[], None] | None = None) -> None:
        self.store = store
        self.settings = settings
        self.on_change = on_change
        self.spot: Callable[[str, str, str], str] | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._block: dict[str, Any] | None = None
        self._session_id: int | None = None
        self._last_prune = 0.0
        self._tick_lock = threading.Lock()   # pushed focus events and the poll both tick

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        # Where the system says the instant focus moves, the poll below only has to notice
        # idleness and keep the open stretch's end current.
        self._pushed = host.screens.on_focus_change(self._observe_soon)
        self._thread = threading.Thread(target=self._run, name="awareness", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if getattr(self, "_pushed", None):
            self._pushed()
            self._pushed = None
        self._flush()
        self._thread = None

    SETTLE = 1.0   # a title that changes per keystroke (an editor, a tab) is one look, not twenty

    def _observe_soon(self) -> None:
        """A pushed event: look once things have been still for SETTLE seconds."""
        with self._tick_lock:
            timer = getattr(self, "_settle", None)
            if timer is not None:
                timer.cancel()
            self._settle = threading.Timer(self.SETTLE, self._observe)
            self._settle.daemon = True
            self._settle.start()

    def _observe(self) -> None:
        try:
            with self._tick_lock:
                self.tick(sample(float(getattr(self.settings, "idle_seconds", 120)), self.spot))
        except Exception:  # a probe failure must never take the assistant down
            pass

    def _run(self) -> None:
        poll = max(1.0, float(getattr(self.settings, "poll_seconds", 2)))
        while not self._stop.wait(poll * (5 if getattr(self, "_pushed", None) else 1)):
            self._observe()

    # -- the part worth testing --------------------------------------------------------
    def tick(self, event: dict[str, Any]) -> None:
        """Fold one observation into the open block, closing the previous one if this
        is somewhere new."""
        key = (event["category"], event["app"], event["context"], event.get("project", ""))
        if self._block and self._block["key"] == key:
            self._block["end"] = event["ts"]
        else:
            self._flush()
            self.store.add_event(event)
            self._block = {"key": key, "start": event["ts"], "end": event["ts"],
                           "app": event["app"], "category": event["category"], "context": event["context"],
                           "project": event.get("project", "")}
            self._session_id = None
        self._persist()
        self._maybe_prune(event["ts"])

    def _persist(self) -> None:
        """Write the open block once it has earned a row, then keep extending it."""
        block = self._block
        if not block:
            return
        dwell = float(getattr(self.settings, "dwell_seconds", 12))
        if block["category"] != "idle" and block["end"] - block["start"] < dwell:
            return
        if self._session_id is None:
            gap = float(getattr(self.settings, "merge_gap_seconds", 120))
            previous = self.store.merge_candidate(block["app"], block["context"], block["start"] - gap,
                                                  project=block["project"])
            if previous is not None:
                # Back in the same place after a short detour: one stretch, not two.
                self._session_id = int(previous["id"])
                block["start"] = float(previous["started_at"])
        self._session_id = self.store.upsert_session(self._session_id, block)
        if self.on_change:
            self.on_change()

    def _flush(self) -> None:
        self._persist()
        self._block = None
        self._session_id = None

    def _maybe_prune(self, now: float) -> None:
        if now - self._last_prune < 3600:
            return
        self._last_prune = now
        self.store.prune(float(getattr(self.settings, "raw_days", 7)),
                         float(getattr(self.settings, "session_days", 19)))
