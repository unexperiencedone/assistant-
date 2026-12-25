"""The notifications apps show, so "what did I miss?" has an answer.

Windows keeps every toast an app shows in the Action Center, and lets the user's own
programs read that list through WinRT's UserNotificationListener once the user allows it
(Settings > Privacy & security > Notifications). Windows documents it for packaged apps; an
ordinary Python process was given access here too (2026-12-25, Windows 11). Its change event
is the part that needs a package, so the list is read every POLL_SECONDS instead, and a
notification is kept the first time it is seen.

Privacy is AfterThought's, applied before anything is kept, exactly as on Linux:
- the permission `notifications` (assistant/permissions.py) can switch it off entirely;
- apps and titles in [afterthought] deny_apps / deny_titles and AfterThought's built-in
  private list (password managers, banking, sign-in) are never stored, not even their names;
- what is kept goes through the same secret stripping (one-time codes, tokens, cards);
- Nova's own notifications are not echoed back to it.
The list lives in memory plus data/notifications.json, holds two days at most, and never
leaves this machine.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

log = logging.getLogger("nova.windows.notifications")

KEEP_SECONDS = 2 * 24 * 3600
KEEP_COUNT = 500
POLL_SECONDS = 5.0
_CODE = re.compile(r"\b(?:otp|one[- ]time|verification|security|login|passcode|2fa|code)\b", re.I)
_DIGITS = re.compile(r"\b\d{4,8}\b")
_ALLOWED = 1   # UserNotificationListenerAccessStatus.ALLOWED


def _texts(notification) -> list[str]:
    """The toast's lines: the first is its title, the rest its body."""
    from winrt.windows.ui.notifications import KnownNotificationBindings

    visual = notification.notification.visual if notification.notification else None
    binding = visual.get_binding(KnownNotificationBindings.toast_generic) if visual else None
    return [t.text for t in binding.get_text_elements()] if binding else []


def _app(notification) -> str:
    try:
        info = notification.app_info
        return str(info.display_info.display_name) if info else ""
    except Exception:
        return ""


def _when(notification) -> float:
    """When Windows says it arrived (a WinRT DateTime: 100 ns since 1601), else now."""
    try:
        stamp = notification.creation_time
        ticks = getattr(stamp, "universal_time", None)
        if ticks:
            return ticks / 1e7 - 11644473600
        return stamp.timestamp()
    except Exception:
        return time.time()


class NotificationWatcher:
    def __init__(self, path: Path, deny_apps: set[str] | None = None, deny_titles: list[str] | None = None,
                 own_name: str = "Nova") -> None:
        self.path = Path(path)
        self.deny_apps = {a.lower() for a in (deny_apps or set())}
        self.deny_titles = list(deny_titles or [])
        self.own_name = own_name.lower()
        self._items: deque[dict[str, Any]] = deque(maxlen=KEEP_COUNT)
        self._lock = threading.Lock()
        self._seen: set[int] = set()
        self._stopping = threading.Event()
        self.running = False
        self._load()

    # -- storage -----------------------------------------------------------------------
    def _load(self) -> None:
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        cutoff = time.time() - KEEP_SECONDS
        self._items.extend(r for r in rows if isinstance(r, dict) and r.get("at", 0) >= cutoff)

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with self._lock:
                tmp.write_text(json.dumps(list(self._items)), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    # -- watching ----------------------------------------------------------------------
    def start(self) -> bool:
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), name="notifications", daemon=True).start()
        ready.wait(5)
        return self.running

    def stop(self) -> None:
        self._stopping.set()
        self.running = False

    def _run(self, ready: threading.Event) -> None:
        import asyncio

        try:
            from winrt.windows.ui.notifications import NotificationKinds
            from winrt.windows.ui.notifications.management import UserNotificationListener

            listener = UserNotificationListener.current
            loop = asyncio.new_event_loop()
            if listener.get_access_status() != _ALLOWED:
                status = loop.run_until_complete(listener.request_access_async())
                if status != _ALLOWED:
                    raise PermissionError("Windows hasn't allowed reading notifications "
                                          "(Settings > Privacy & security > Notifications)")
            self.running = True
        except Exception as error:
            log.warning("can't watch notifications: %s", error)
            ready.set()
            return
        ready.set()
        while not self._stopping.is_set():
            try:
                self.take(loop.run_until_complete(listener.get_notifications_async(NotificationKinds.TOAST)))
            except Exception as error:
                log.debug("couldn't read notifications: %s", error)
            self._stopping.wait(POLL_SECONDS)
        loop.close()

    def take(self, notifications) -> int:
        """Keep the ones not seen before. Returns how many were kept."""
        kept = 0
        known = {(r.get("app"), r.get("title"), round(r.get("at", 0))) for r in list(self._items)}
        for notification in list(notifications):
            ident = int(getattr(notification, "id", 0) or 0)
            if ident in self._seen:
                continue
            self._seen.add(ident)
            lines = _texts(notification)
            app, at = _app(notification), _when(notification)
            title, body = (lines[0] if lines else ""), " ".join(lines[1:])
            if (app[:60], title[:200], round(at)) in known:   # kept before a restart
                continue
            if at >= time.time() - KEEP_SECONDS and self.add(app, title, body, at=at):
                kept += 1
        return kept

    # -- the part worth testing (as on Linux) ---------------------------------------------
    def keepable(self, app: str, title: str, body: str) -> bool:
        from assistant import permissions
        from assistant.afterthought import privacy

        if not permissions.allowed("notifications"):
            return False
        app_l = app.lower()
        if not (title or body) or app_l == self.own_name or app_l.startswith(self.own_name + " "):
            return False
        joined = f"{title} {body}"
        if any(d and (d in app_l or d in joined.lower()) for d in self.deny_apps):
            return False
        for pattern in self.deny_titles:
            try:
                if re.search(pattern, joined, re.I) or re.search(pattern, app, re.I):
                    return False
            except re.error:
                continue
        if privacy.denied(app_l, joined, set(), []):
            return False
        return True

    def add(self, app: str, title: str, body: str, at: float | None = None) -> bool:
        from assistant.afterthought import privacy

        if not self.keepable(app, title, body):
            return False
        body = re.sub(r"<[^>]+>", "", body)
        if _CODE.search(f"{title} {body}"):
            body = _DIGITS.sub("[code]", body)   # a one-time code is never worth remembering
        row = {"at": at or time.time(), "app": app[:60], "title": privacy.redact(title)[:200],
               "body": privacy.redact(body)[:500]}
        with self._lock:
            self._items.append(row)
        threading.Thread(target=self._save, daemon=True).start()
        return True

    def recent(self, minutes: float = 240, limit: int = 30) -> list[dict[str, Any]]:
        cutoff = time.time() - minutes * 60
        with self._lock:
            rows = sorted((r for r in self._items if r.get("at", 0) >= cutoff), key=lambda r: r.get("at", 0))
        return rows[-limit:]

    def spoken(self, minutes: float = 240) -> str:
        """'What did I miss', answered without a model: by app, newest first."""
        rows = self.recent(minutes, 50)
        if not rows:
            return "Nothing came in." if self.running else "I'm not watching notifications right now."
        by_app: dict[str, list[dict[str, Any]]] = {}
        for row in reversed(rows):
            by_app.setdefault(row["app"] or "an app", []).append(row)
        parts = []
        for app, items in list(by_app.items())[:4]:
            titles = "; ".join(dict.fromkeys(i["title"] or i["body"][:60] for i in items[:3]))
            parts.append(f"{len(items)} from {app}: {titles}" if len(items) > 1 else f"{app}: {titles}")
        more = len(by_app) - 4
        tail = f", and {more} more app{'s' if more != 1 else ''}" if more > 0 else ""
        return f"{len(rows)} notification{'s' if len(rows) != 1 else ''}. " + ". ".join(parts) + tail + "."
