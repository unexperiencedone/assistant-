"""Run a CLI that prints newline-delimited JSON, with cancellation support."""

from __future__ import annotations

import json
import subprocess
import threading
from collections import deque
from pathlib import Path
from typing import Any, Iterator

from .. import host


class NdjsonProcess:
    def __init__(self, cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> None:
        self.cmd = cmd
        self.cwd = cwd
        self.env = env
        self.proc: subprocess.Popen[str] | None = None
        self.stderr_tail: deque[str] = deque(maxlen=20)
        self.returncode: int | None = None

    def lines(self, cancel: threading.Event) -> Iterator[dict[str, Any]]:
        """Yield each JSON object the process prints; non-JSON lines become {"raw": line}."""
        self.proc = subprocess.Popen(
            self.cmd,
            cwd=self.cwd,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **host.process.GROUP,
        )
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        watcher = threading.Thread(target=self._watch_cancel, args=(cancel,), daemon=True)
        watcher.start()

        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                yield {"raw": line}
        self.returncode = self.proc.wait()

    def _drain_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        for line in self.proc.stderr:
            if line.strip():
                self.stderr_tail.append(line.rstrip())

    def _watch_cancel(self, cancel: threading.Event) -> None:
        while self.proc and self.proc.poll() is None:
            if cancel.wait(0.2):
                self.kill()
                return

    def kill(self) -> None:
        if not self.proc or self.proc.poll() is not None:
            return
        host.process.end_tree(self.proc)
