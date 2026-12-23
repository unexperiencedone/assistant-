"""Recording this computer's screen. host.recorder does it (ffmpeg on Windows, GNOME's own
recorder on Linux); this is what is the same on both: one recording at a time, which screen,
where the file goes, and checking that something usable was written.

A recording that looks fine in the folder and fails when you open it is the exact kind of
silent failure this assistant is not allowed to have, so a stop always looks at the file.

There is no discrete GPU here, so capture encodes on CPU with `ultrafast`: the point at
capture time is to not drop frames. Making it small is `edit.py`'s job, later, once.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from .. import host
from . import inbox


class ScreenRecorder:
    """One recording at a time. Starting a second one while the first runs is refused."""

    def __init__(self, base: Path) -> None:
        self.base = Path(base)
        self._lock = threading.Lock()
        self._recorder = host.recorder.Recorder()
        self._busy = False            # started and not stopped yet, even if it died meanwhile
        self._started: float = 0.0

    @property
    def running(self) -> bool:
        return self._busy and self._recorder.running

    def start(self, fps: int = 25, audio: bool = False, monitor: int | None = None) -> tuple[bool, str]:
        """`monitor` picks one screen (1 = primary). Without it the whole desktop is
        recorded, which on a two-screen setup is one very wide file nobody wants."""
        if self.running:
            return False, f"I'm already recording. That's {self.elapsed()} so far."
        from .. import permissions

        if not permissions.allowed("screenshots"):
            return False, "Screen capture is switched off in my permissions."
        missing = self._recorder.ready()
        if missing:
            return False, missing
        box = None
        if monitor is not None:
            screens = monitors()
            if not 1 <= monitor <= len(screens):
                return False, (f"I can see {len(screens)} screen{'s' if len(screens) != 1 else ''}, "
                               f"so screen {monitor} isn't one of them.")
            box = screens[monitor - 1]
        ok, note = self._recorder.start(inbox.new_path(self.base, "screen", ".mp4"), fps, audio, box)
        if not ok:
            return False, note
        with self._lock:
            self._busy, self._started = True, time.time()
        return True, f"Recording your screen. Say stop recording when you're done. {note}".rstrip()

    def stop(self) -> tuple[bool, str]:
        with self._lock:
            busy, self._busy = self._busy, False
            started = self._started
        if not busy:
            return False, "I wasn't recording anything."
        elapsed = _span(time.time() - started)
        ok, why = self._recorder.stop()
        path, self._recorder.path = self._recorder.path, None
        if not ok:
            return False, why
        if not path or not path.exists() or path.stat().st_size < 1024:
            return False, "The recording came out empty. Nothing usable was written."
        return True, f"Stopped after {elapsed}. Saved as {inbox.describe(path)}."

    def elapsed(self) -> str:
        with self._lock:
            started = self._started
        return _span(time.time() - started) if started else "nothing"

    def state(self) -> dict[str, Any]:
        path = self._recorder.path
        return {"available": not self._recorder.ready(), "recording": self.running,
                "file": path.name if path else "",
                "seconds": round(time.time() - self._started, 1) if self._started else 0.0}


def monitors() -> list[tuple[int, int, int, int]]:
    """Each screen as (left, top, width, height), primary first."""
    return host.screens.monitors()


def _span(seconds: float) -> str:
    seconds = max(0, round(seconds))
    minutes, rest = divmod(seconds, 60)
    if not minutes:
        return f"{rest} second{'s' if rest != 1 else ''}"
    return f"{minutes} minute{'s' if minutes != 1 else ''} {rest} second{'s' if rest != 1 else ''}"
