"""Knowing that another app or a folder changed (automation/watch.py): a light look at the
app's controls, and inotify for the folder."""

from __future__ import annotations

import threading
from typing import Callable

from . import a11y
from .inotify import watch_tree


def hook_events(pid: int, on_event: Callable[[], None], every: float = 1.5) -> Callable[[], None]:
    """Call `on_event` whenever the process's accessibility tree changes. Returns stop().

    AT-SPI's change events need a GLib main loop of their own, and libatspi
    is not thread-safe, so the "something changed" signal comes from comparing the
    process's visible control names every `every` seconds instead. That is the event
    stream's job here; the service still only looks properly once things settle."""
    stopping = threading.Event()

    def signature() -> int:
        names: list[str] = []
        for _app, frame in a11y.frames():
            if a11y.pid_of(frame) != pid:
                continue
            names.append(a11y.name(frame))
            names += [a11y.name(node) for node in a11y.walk(frame, limit=600, showing_only=True)]
        return hash(tuple(names))

    def loop() -> None:
        last = signature()
        while not stopping.wait(every):
            try:
                now = signature()
            except Exception:
                continue
            if now != last:
                last = now
                on_event()

    threading.Thread(target=loop, name=f"a11y-poll-{pid}", daemon=True).start()
    return stopping.set


def watch_folder(path: str, on_change: Callable[[str], None], ignored: set[str]) -> Callable[[], None]:
    """Call `on_change(relative path)` for each file changed under `path`. Returns stop()."""
    return watch_tree(path, on_change, ignored)
