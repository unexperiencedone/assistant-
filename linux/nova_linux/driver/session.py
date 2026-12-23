"""One bash process per task, kept open so `cd` and variables carry between steps.

Each command runs with stdin from /dev/null (nothing can sit waiting for input), its
output is capped to the last `output_chars` characters with a line saying how much was
cut, and a command that runs past `timeout` ends the whole session; the next command gets
a fresh one in the same folder. The environment is the user's minus anything that looks
like a secret (API keys, tokens, passwords): a brain that runs `env` learns nothing.
"""

from __future__ import annotations

import os
import queue
import re
import secrets
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

_SECRET_NAME = re.compile(r"(?:API_?KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|PRIVATE_?KEY|_KEYS?$)", re.I)


def clean_env(base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    return {k: v for k, v in env.items() if not _SECRET_NAME.search(k)}


@dataclass
class Ran:
    command: str
    exit_code: int | None      # None: timed out
    output: str
    cwd: str
    seconds: float
    cut: int = 0               # characters dropped from the front

    def text(self) -> str:
        head = f"[exit {self.exit_code}]" if self.exit_code is not None else "[timed out, session restarted]"
        cut = f"[... {self.cut} earlier characters cut ...]\n" if self.cut else ""
        return f"{head} (cwd {self.cwd})\n{cut}{self.output}".rstrip()


class Session:
    def __init__(self, cwd: str | Path, timeout: float = 60.0, output_chars: int = 4000) -> None:
        self.cwd = str(Path(cwd).expanduser().resolve())
        self.timeout = timeout
        self.output_chars = output_chars
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()

    # -- lifecycle ---------------------------------------------------------------------
    def _start(self) -> None:
        self._lines = queue.Queue()
        self._proc = subprocess.Popen(
            ["bash", "--noprofile", "--norc"], cwd=self.cwd, env=clean_env(),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, start_new_session=True)
        lines = self._lines

        def read(stream) -> None:
            try:
                for line in stream:
                    lines.put(line)
            except (ValueError, OSError):   # closed under us by close()
                pass
            lines.put(None)

        threading.Thread(target=read, args=(self._proc.stdout,), name="driver-bash", daemon=True).start()

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            os.killpg(proc.pid, signal.SIGKILL)   # the shell and anything it started in the foreground
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        for stream in (proc.stdin, proc.stdout):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- running -----------------------------------------------------------------------
    def run(self, command: str, timeout: float | None = None) -> Ran:
        if self._proc is None or self._proc.poll() is not None:
            self._start()
        limit = self.timeout if timeout is None else timeout
        marker = f"__NOVA_DONE_{secrets.token_hex(6)}__"
        script = (f"{{\n{command}\n}} < /dev/null 2>&1\n"
                  f"printf '\\n{marker}%s %s\\n' \"$?\" \"$PWD\"\n")
        started = time.monotonic()
        assert self._proc is not None and self._proc.stdin is not None
        try:
            self._proc.stdin.write(script)
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError):
            self.close()
            return Ran(command, None, "the shell had exited; a new one starts with the next command",
                       self.cwd, 0.0)
        out: list[str] = []
        while True:
            left = limit - (time.monotonic() - started)
            if left <= 0:
                self.close()   # the next command gets a fresh shell, in the same folder
                return self._finish(command, None, "".join(out), started)
            try:
                line = self._lines.get(timeout=min(left, 0.5))
            except queue.Empty:
                continue
            if line is None:
                self.close()
                return self._finish(command, None, "".join(out) + "\n[the shell exited]", started)
            if marker in line:
                before, _, rest = line.partition(marker)
                out.append(before)
                code, _, cwd = rest.strip().partition(" ")
                if cwd:
                    self.cwd = cwd
                try:
                    exit_code: int | None = int(code)
                except ValueError:
                    exit_code = -1
                return self._finish(command, exit_code, "".join(out), started)
            out.append(line)

    def _finish(self, command: str, code: int | None, output: str, started: float) -> Ran:
        output = output.rstrip("\n")
        if output.endswith("\n"):
            output = output.rstrip("\n")
        cut = max(0, len(output) - self.output_chars)
        return Ran(command, code, output[cut:], self.cwd, round(time.monotonic() - started, 2), cut)
