"""Screen recording with ffmpeg's own Windows capture source (`gdigrab`): no driver, no
overlay, no extra dependency.

Stopping matters more than starting. A recording killed with terminate() leaves an
unplayable file, because the container never gets its index written. So a stop sends `q` on
stdin, which is ffmpeg's own "finish cleanly" signal, and only escalates if that is ignored.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

STOP_GRACE = 8  # seconds to let ffmpeg close the file properly before escalating


class Recorder:
    """start() and stop() each return (worked, what went wrong or what to add)."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self._proc: subprocess.Popen[bytes] | None = None

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def ready(self) -> str:
        """Why it can't record at all, or ""."""
        return "" if shutil.which("ffmpeg") else "I don't have ffmpeg here, so I can't record the screen."

    def start(self, path: Path, fps: int, audio: bool, box: tuple[int, int, int, int] | None) -> tuple[bool, str]:
        args = ["ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "gdigrab", "-framerate", str(fps)]
        if box is not None:
            left, top, width, height = box
            args += ["-offset_x", str(left), "-offset_y", str(top),
                     "-video_size", f"{width}x{height}"]
        args += ["-i", "desktop"]
        if audio:
            # Whatever Windows currently calls the default recording device. If it is
            # wrong, ffmpeg says so immediately rather than recording silence.
            args += ["-f", "dshow", "-i", "audio=virtual-audio-capturer"]
        args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)]
        try:
            proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE)
        except OSError as error:
            return False, f"I couldn't start ffmpeg: {error}"
        time.sleep(0.6)  # long enough for an immediate failure (bad device, locked file) to surface
        if proc.poll() is not None:
            detail = (proc.stderr.read() or b"").decode("utf-8", "replace").strip().splitlines()
            return False, f"ffmpeg stopped straight away: {detail[-1] if detail else 'no reason given'}"
        self._proc, self.path = proc, path
        return True, ""

    def stop(self) -> tuple[bool, str]:
        proc, self._proc = self._proc, None
        if proc is None:
            return True, ""
        try:
            if proc.poll() is None:
                proc.stdin.write(b"q")     # ffmpeg's own clean finish: writes the index
                proc.stdin.flush()
            proc.wait(timeout=STOP_GRACE)
        except (OSError, ValueError):
            pass
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            return False, (f"ffmpeg wouldn't close cleanly, so {self.path.name} may not play. "
                           "I stopped it anyway.")
        return True, ""
