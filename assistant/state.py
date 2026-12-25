"""What the dashboards display, kept current from the event bus.

The state is a set of named slices (status, mic, conversation, graph, ...). Every
change stamps its slice with a new version number, so a client that has seen
some versions gets only the slices that changed since, and for the long lists
(conversation, activity) only the new rows. A mic level update then costs a few
bytes instead of the whole conversation and graph, and the canvas keeps its
graph object, so it doesn't lay the graph out again ten times a second.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable

from .events import Event, EventBus

Listener = Callable[[], None]

# Lists that only ever grow at the end (oldest rows fall off): sent as appended rows.
LIST_LIMITS = {"conversation": 40, "activity": 60}
MAX_DENIALS = 10


class AppState:
    def __init__(self, bus: EventBus, assistant_name: str, backend: str, workspace: str) -> None:
        self._lock = threading.Lock()
        self._listeners: list[Listener] = []
        self._version = 0
        self._versions: dict[str, int] = {}
        self._values: dict[str, Any] = {}
        self._lists: dict[str, deque[tuple[int, dict[str, Any]]]] = {k: deque(maxlen=n) for k, n in LIST_LIMITS.items()}
        self._running: set[str] = set()   # task ids with an agent turn in flight
        self.saver = None  # assistant.store.Saver, when persistence is on
        for key, value in {
            "name": assistant_name, "workspace": workspace, "status": "idle", "backend": backend,
            "agent_running": False, "plan": {"title": "", "steps": []}, "graph": {"run": 0, "nodes": [], "edges": []},
            "cost_usd": 0.0,        # this run of Nova
            "cost_total_usd": 0.0,  # every run, kept across restarts
            "turns": 0, "denials": [], "mic": {"level": 0.0, "speaking": False}, "quick_actions": [], "queue": [],
            "profile": {"revision": 0, "name": ""},        # the form fetches the profile; this says it changed
            "history": {"revision": 0, "current": None},   # the open work session; the list is fetched
            "ambient": {"revision": 0, "status": "idle"},  # the briefing cache changed; the panel fetches it
            "awareness": {"revision": 0, "watching": False, "enabled": False},
            "usage": {"revision": 0},
            "update": {},           # a newer stable Nova, while its popup is up (assistant/updates.py)
            "afterthought": {"revision": 0, "enabled": False, "ready": False, "watching": 0, "short": 0, "long": 0,
                             "paused": False, "suggestion": None},
            "talk": {"kind": "", "topic": "", "label": "", "since": 0},  # a talk mode, while one is on                      # the ledger changed; the Usage screen fetches
            # The long answer currently open in the reader window. Only the newest one
            # is kept: the reader is a place to read this, not a history of them.
            "document": {"revision": 0, "title": "", "markdown": "", "at": 0},
            # What is running and what ran last, so every connected session -- the
            # canvas here, the canvas on the phone -- sees the same activity live.
            # Not "activity": that name is already the append-only log feed below.
            "live": {"running": [], "macro": "", "recent": []},
            # Needs you: every decision waiting on the owner, rebuilt from its sources
            # (assistant/inbox.py). The canvas acts on an item through /api/inbox/act.
            "inbox": {"items": [], "count": 0},
            # The question a job is waiting on (assistant/clarify): the panel beside the
            # orb shows it, answered through /api/clarify/answer or by voice.
            "clarify": {"question": None, "queued": 0},
            # The owner's last sentence not taken as Nova's (assistant/addressing.py): the
            # canvas shows it as a small chip for a few seconds, with "that was for you".
            "unaddressed": {"text": "", "at": 0},
            # Nova summoned over another app (assistant/screen_context.py): what it read,
            # the question asked there, the answer and the numbered choices.
            "overlay": {"open": False, "rev": 0, "context": {}, "question": "", "answer": "", "choices": []},
        }.items():
            self._set(key, value)
        for key in LIST_LIMITS:
            self._versions[key] = 0
        bus.subscribe(EventBus.WILDCARD, self._on_event)

    # -- persistence ------------------------------------------------------------------
    def restore(self, saved: dict[str, Any]) -> list[str]:
        """Bring back the conversation, plan and costs from the last run. Returns the
        requests that were still queued, for the controller to offer again."""
        with self._lock:
            for message in saved.get("conversation", [])[-LIST_LIMITS["conversation"]:]:
                self._append("conversation", message)
            if saved.get("plan", {}).get("steps"):
                self._set("plan", saved["plan"])
            # Older state files only had "cost_usd", which was the running total.
            total = saved.get("cost_total_usd", saved.get("cost_usd", 0))
            self._set("cost_total_usd", round(float(total or 0), 4))
        return [str(q) for q in saved.get("queue", []) if str(q).strip()]

    def persisted(self) -> dict[str, Any]:
        with self._lock:
            return {"conversation": [row for _, row in self._lists["conversation"]], "plan": self._values["plan"],
                    "cost_total_usd": self._values["cost_total_usd"], "queue": self._values["queue"],
                    "saved_at": time.time()}

    # -- listeners ---------------------------------------------------------------------
    def add_listener(self, listener: Listener) -> None:
        """`listener()` is called (on the publishing thread) whenever something changed."""
        with self._lock:
            self._listeners.append(listener)

    def remove_listener(self, listener: Listener) -> None:
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    # -- reading ----------------------------------------------------------------------
    def value(self, key: str, default: Any = None) -> Any:
        """One slice's current value, without copying the whole snapshot."""
        with self._lock:
            return self._values.get(key, default)

    def snapshot(self) -> dict[str, Any]:
        return self.snapshot_with_versions()[0]

    def snapshot_with_versions(self) -> tuple[dict[str, Any], dict[str, int]]:
        with self._lock:
            snap = dict(self._values)
            for key, rows in self._lists.items():
                snap[key] = [row for _, row in rows]
            snap["now"] = time.time()
            return snap, dict(self._versions)

    def changes_since(self, seen: dict[str, int]) -> tuple[dict[str, Any], dict[str, list], dict[str, int]]:
        """(replaced slices, appended rows per list, versions now) for a client that has `seen`."""
        replaced: dict[str, Any] = {}
        appended: dict[str, list] = {}
        with self._lock:
            for key, version in self._versions.items():
                last = seen.get(key, -1)
                if version <= last:
                    continue
                if key in self._lists:
                    appended[key] = [row for seq, row in self._lists[key] if seq > last]
                else:
                    replaced[key] = self._values[key]
            return replaced, appended, dict(self._versions)

    # -- writing ----------------------------------------------------------------------
    def dismiss_denials(self) -> None:
        with self._lock:
            self._set("denials", [])
        self._notify(persist=False)

    def _set(self, key: str, value: Any) -> bool:
        if key in self._values and self._values[key] == value:
            return False
        self._version += 1
        self._values[key] = value
        self._versions[key] = self._version
        return True

    def _append(self, key: str, row: dict[str, Any]) -> None:
        self._version += 1
        self._lists[key].append((self._version, row))
        self._versions[key] = self._version

    def _on_event(self, event: Event) -> None:
        d = event.data
        persist = False
        with self._lock:
            before = self._version
            topic = event.topic
            if topic == "status":
                self._set("status", d["state"])
            elif topic == "transcript":
                self._append("conversation", {"role": d["role"], "text": d["text"], "ts": event.ts,
                                              "origin": d.get("origin", "desktop"), "source": d.get("source", "")})
                overlay = self._values.get("overlay") or {}
                # Whatever Nova says next, after a question asked over another app, is
                # the answer shown there: an instant command and an agent turn alike.
                if d["role"] == "assistant" and overlay.get("open") and overlay.get("question") and not overlay.get("answer"):
                    self._set("overlay", {**overlay, "answer": d["text"]})
                persist = True
            elif topic == "plan":
                self._set("plan", d)
                persist = True
            elif topic == "graph":
                self._set("graph", d)
            elif topic == "live":
                self._set("live", {"running": d.get("running", []),
                                   "macro": d.get("macro", ""),
                                   "recent": d.get("recent", [])})
            elif topic == "document":
                current = self._values.get("document") or {}
                self._set("document", {"revision": int(current.get("revision", 0)) + 1,
                                       "title": d.get("title", ""),
                                       "markdown": d.get("markdown", ""),
                                       "at": event.ts})
            elif topic == "backend":
                self._set("backend", d["name"])
            elif topic == "mic":
                self._set("mic", {"level": d.get("level", 0.0), "speaking": bool(d.get("speaking"))})
            elif topic == "quick_actions":
                self._set("quick_actions", d.get("items", []))
            elif topic == "profile":
                self._set("profile", {"revision": d.get("revision", 0), "name": d.get("name", "")})
            elif topic == "history":
                self._set("history", {"revision": d.get("revision", 0), "current": d.get("current")})
            elif topic == "ambient":
                self._set("ambient", {"revision": d.get("revision", 0), "status": d.get("status", "idle"),
                                      "quiet": bool(d.get("quiet"))})
            elif topic == "talk_mode":
                self._set("talk", {"kind": d.get("kind", ""), "topic": d.get("subject", ""),
                                   "label": d.get("label", ""), "since": d.get("since", 0)})
            elif topic == "afterthought":
                self._set("afterthought", {**self._values.get("afterthought", {}), **{k: d.get(k) for k in (
                    "revision", "enabled", "ready", "watching", "short", "long", "paused")}})
            elif topic == "afterthought_suggestion":
                self._set("afterthought", {**self._values.get("afterthought", {}),
                                           "suggestion": {"id": d.get("id"), "text": d.get("text"), "at": event.ts}})
            elif topic == "usage_ledger":
                self._set("usage", {"revision": d.get("revision", 0)})
            elif topic == "update":
                self._set("update", dict(d.get("release") or {}))
            elif topic == "inbox":
                self._set("inbox", {"items": d.get("items", []), "count": d.get("count", 0)})
            elif topic == "heard":
                if d.get("recoverable"):
                    self._set("unaddressed", {"text": d.get("text", ""), "at": event.ts})
            elif topic == "clarify":
                self._set("clarify", {"question": d.get("question"), "queued": d.get("queued", 0)})
            elif topic == "overlay":
                current = dict(self._values.get("overlay", {}))
                current.update({k: v for k, v in d.items() if k in ("open", "rev", "context", "question", "answer", "choices")})
                self._set("overlay", current)
            elif topic == "overlay_choices":
                current = dict(self._values.get("overlay", {}))
                if current.get("open"):
                    current["choices"] = list(d.get("choices", []))[:3]
                    self._set("overlay", current)
            elif topic == "awareness":
                self._set("awareness", {"revision": d.get("revision", 0), "watching": bool(d.get("watching")),
                                        "enabled": bool(d.get("enabled"))})
            elif topic == "queue":
                self._set("queue", list(d.get("items", [])))
                persist = True
            elif topic == "agent":
                persist = self._on_agent(d, event.ts)
            elif topic == "log":
                self._append("activity", {"kind": "log", **d, "ts": event.ts})
            changed = self._version != before
        if changed:
            self._notify(persist)

    def _on_agent(self, d: dict[str, Any], ts: float) -> bool:
        """Called with the lock held. Returns True when the change should be saved."""
        task = str(d.get("task") or "")
        persist = False
        denials = list(self._values["denials"])
        if d["kind"] == "start":
            # A new request supersedes warnings about ones that already ended.
            denials = [x for x in denials if x.get("task") in self._running]
            self._running.add(task)
        elif d["kind"] in ("result", "error"):
            self._running.discard(task)
            self._set("turns", self._values["turns"] + 1)
            cost = float((d.get("data") or {}).get("cost_usd") or 0)
            if cost:
                self._set("cost_usd", round(self._values["cost_usd"] + cost, 4))
                self._set("cost_total_usd", round(self._values["cost_total_usd"] + cost, 4))
                persist = True
            for name in (d.get("data") or {}).get("denied") or []:
                denials.append({"tool": name, "ts": ts, "backend": d.get("backend", ""), "task": task})
        if d.get("tool") == "denied":
            denials.append({"tool": d.get("text", "a tool"), "ts": ts, "backend": d.get("backend", ""), "task": task})
        self._set("denials", denials[-MAX_DENIALS:])
        # Several tasks can run at once: "working" until the last one ends.
        self._set("agent_running", bool(self._running))
        self._append("activity", {**d, "ts": ts})
        return persist

    def _notify(self, persist: bool) -> None:
        with self._lock:
            listeners = list(self._listeners)
        if persist and self.saver is not None:
            self.saver.touch()
        for listener in listeners:
            listener()
