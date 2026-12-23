"""The notifications apps show, so "what did I miss?" has an answer.

Every desktop notification on Linux is one D-Bus call, org.freedesktop.Notifications.Notify,
from the app to GNOME. A connection of the same user may watch those calls go past
(BecomeMonitor), which is what `dbus-monitor` does. Nova does the same on its own private
connection and keeps a short, local list: app, title, body, time.

Privacy is AfterThought's, applied before anything is kept:
- the permission `notifications` (assistant/permissions.py) can switch it off entirely;
- apps and titles in [afterthought] deny_apps / deny_titles (WhatsApp and Instagram here)
  and AfterThought's built-in private list (password managers, banking, sign-in) are
  never stored, not even their names;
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

log = logging.getLogger("nova.linux.notifications")

KEEP_SECONDS = 2 * 24 * 3600
KEEP_COUNT = 500
_CODE = re.compile(r"\b(?:otp|one[- ]time|verification|security|login|passcode|2fa|code)\b", re.I)
_DIGITS = re.compile(r"\b\d{4,8}\b")


class NotificationWatcher:
    def __init__(self, path: Path, deny_apps: set[str] | None = None, deny_titles: list[str] | None = None,
                 own_name: str = "Nova") -> None:
        self.path = Path(path)
        self.deny_apps = {a.lower() for a in (deny_apps or set())}
        self.deny_titles = list(deny_titles or [])
        self.own_name = own_name.lower()
        self._items: deque[dict[str, Any]] = deque(maxlen=KEEP_COUNT)
        self._lock = threading.Lock()
        self._loop = None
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
        ready.wait(3)
        return self.running

    def stop(self) -> None:
        if self._loop is not None:
            self._loop.quit()
        self.running = False

    def _run(self, ready: threading.Event) -> None:
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib

            context = GLib.MainContext()
            context.push_thread_default()
            address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
            conn = Gio.DBusConnection.new_for_address_sync(
                address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)

            def on_message(_conn, message, incoming):
                if (incoming and message.get_member() == "Notify"
                        and message.get_message_type() == Gio.DBusMessageType.METHOD_CALL):
                    try:
                        body = message.get_body().unpack()
                        self.add(str(body[0]), str(body[3]), str(body[4]))
                    except Exception:
                        pass
                return message   # never swallow: the reply to BecomeMonitor comes this way too

            conn.add_filter(on_message)
            conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus.Monitoring",
                           "BecomeMonitor", GLib.Variant("(asu)", ([
                               "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"], 0)),
                           None, Gio.DBusCallFlags.NONE, 3000, None)
            self._loop = GLib.MainLoop(context)
            self.running = True
        except Exception as error:
            log.warning("can't watch notifications: %s", error)
            ready.set()
            return
        ready.set()
        self._loop.run()

    # -- the part worth testing ---------------------------------------------------------
    def keepable(self, app: str, title: str, body: str) -> bool:
        from assistant import permissions
        from assistant.afterthought import privacy

        if not permissions.allowed("notifications"):
            return False
        app_l = app.lower()
        if not (title or body) or app_l in (self.own_name, "notify-send") or app_l.startswith(self.own_name + " "):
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
        body = re.sub(r"<[^>]+>", "", body)   # notifications may carry simple markup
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
            rows = [r for r in self._items if r.get("at", 0) >= cutoff]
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
