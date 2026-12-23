"""Screen recording through GNOME's own recorder (the one behind the Print Screen menu).

Wayland has no capture source for ffmpeg: no program may read the screen unless the
compositor hands it over. GNOME's recorder is the compositor's, and it takes calls from
GNOME Shell, so Nova's shell extension starts and stops it (shell.py). It writes H.264 MP4
straight away, and GNOME shows its red recording dot in the top bar for as long as it runs.
It records no audio.
"""

from __future__ import annotations

import time
from pathlib import Path

from . import shell


class Recorder:
    """start() and stop() each return (worked, what went wrong or what to add)."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self.running = False

    def ready(self) -> str:
        """Why it can't record at all, or ""."""
        return ""

    def start(self, path: Path, fps: int, audio: bool, box: tuple[int, int, int, int] | None) -> tuple[bool, str]:
        ok, written, why = shell.screencast_start(str(path.with_suffix("")), box, fps)
        if not ok:
            return False, f"I couldn't start recording: {why or 'GNOME refused'}."
        self.path, self.running = Path(written), True
        return True, "There's no sound in it: GNOME's recorder only takes the picture." if audio else ""

    def stop(self) -> tuple[bool, str]:
        self.running = False
        if not shell.screencast_stop():
            return False, "GNOME didn't confirm the recording stopped cleanly, so it may not play."
        for _ in range(20):   # the file is finalised a moment after the call returns
            if self.path and self.path.exists() and self.path.stat().st_size >= 1024:
                break
            time.sleep(0.25)
        return True, ""
