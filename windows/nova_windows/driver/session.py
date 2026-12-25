"""One PowerShell process per task, kept open so Set-Location and variables carry between steps.

Each command is sent as one line: its text, base64-encoded, is decoded and dot-sourced at
the session's top level, so a multi-line script reaches PowerShell whole and its variables,
functions and location stay for the next step. Everything it writes (output, errors,
warnings) comes back as text, capped to the last `output_chars` characters with a line
saying how much was cut. A command that runs past `timeout` ends the whole session and
everything it started; the next command gets a fresh one in the same folder. The
environment is the user's minus anything that looks like a secret (API keys, tokens,
passwords): a brain that runs `dir env:` learns nothing. -NonInteractive makes Read-Host
and confirmation prompts fail at once instead of waiting for input nobody will type.

The exit code is what Linux's would be: a program's own exit code, else 1 when the command
wrote an error or stopped on one, else 0.
"""

from __future__ import annotations

import base64
import os
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

_SECRET_NAME = re.compile(r"(?:API_?KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|PRIVATE_?KEY|_KEYS?$)", re.I)
_NO_WINDOW = 0x08000000          # CREATE_NO_WINDOW: no console flashes up
_NEW_GROUP = 0x00000200          # CREATE_NEW_PROCESS_GROUP
WIDTH = 200                      # columns tables are laid out in


def clean_env(base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    return {k: v for k, v in env.items() if not _SECRET_NAME.search(k)}


def shell() -> list[str]:
    """PowerShell 7 when it is installed, else Windows PowerShell 5.1, which always is."""
    program = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
    return [program, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", "-"]


def _nova() -> str:
    """How this copy of Nova is started from a shell: nova-cli.exe in a download, this very
    Python and main.py in a checkout (`nova` is on no PATH on Windows)."""
    import sys

    from assistant.paths import APP_DIR, FROZEN

    if FROZEN:
        return f"& '{APP_DIR / 'nova-cli.exe'}' @args"
    return f"& '{sys.executable}' '{APP_DIR / 'main.py'}' @args"


def prelude() -> str:
    """Sent once when a session starts: UTF-8 both ways, no progress bars (they would come
    back as escape codes), errors on one line, and `nova` as a command."""
    return ("[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
            "$OutputEncoding = [Text.UTF8Encoding]::new($false); "
            "$ProgressPreference = 'SilentlyContinue'; $ErrorView = 'ConciseView'; "
            f"function global:nova {{ {_nova()} }}\n")


def line_for(command: str, marker: str) -> str:
    """The one line a command is sent as. It runs at the top level, not inside a function,
    so what the command defines stays in the session; then the marker, the exit code and
    the folder it ended in."""
    encoded = base64.b64encode(command.encode("utf-8")).decode("ascii")
    return (f"$__nc = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}')); "
            "$global:LASTEXITCODE = 0; $Error.Clear(); $__nf = $false; "
            f"try {{ . ([ScriptBlock]::Create($__nc)) *>&1 | Out-String -Stream -Width {WIDTH} | "
            "ForEach-Object { [Console]::Out.WriteLine($_) } } "
            f"catch {{ $__nf = $true; [Console]::Out.WriteLine(($_ | Out-String -Width {WIDTH}).TrimEnd()) }}; "
            "$__ne = if ($LASTEXITCODE) { $LASTEXITCODE } elseif ($__nf -or $Error.Count) { 1 } else { 0 }; "
            "[Console]::Out.WriteLine(''); "
            f"[Console]::Out.WriteLine('{marker}' + $__ne + ' ' + (Get-Location).ProviderPath); "
            "[Console]::Out.Flush()\n")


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
            shell(), cwd=self.cwd, env=clean_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=_NO_WINDOW | _NEW_GROUP)
        lines = self._lines

        def read(stream) -> None:
            try:
                for line in stream:
                    lines.put(line)
            except (ValueError, OSError):   # closed under us by close()
                pass
            lines.put(None)

        threading.Thread(target=read, args=(self._proc.stdout,), name="driver-powershell", daemon=True).start()
        self._send(prelude())

    def _send(self, text: str) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        self._proc.stdin.write(text)
        self._proc.stdin.flush()

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            import psutil

            parent = psutil.Process(proc.pid)
            for child in parent.children(recursive=True):   # what the command started, in front
                child.kill()
            parent.kill()
        except Exception:
            try:
                proc.kill()
            except OSError:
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
        started = time.monotonic()
        try:
            self._send(line_for(command, marker))
        except (BrokenPipeError, OSError):
            self.close()
            return Ran(command, None, "the shell had exited; a new one starts with the next command", self.cwd, 0.0)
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
                if cwd and Path(cwd).is_dir():
                    self.cwd = cwd
                try:
                    exit_code: int | None = int(code)
                except ValueError:
                    exit_code = -1
                return self._finish(command, exit_code, "".join(out), started)
            out.append(line)

    def _finish(self, command: str, code: int | None, output: str, started: float) -> Ran:
        output = "\n".join(line.rstrip() for line in output.splitlines()).strip("\n")
        cut = max(0, len(output) - self.output_chars)
        return Ran(command, code, output[cut:], self.cwd, round(time.monotonic() - started, 2), cut)
