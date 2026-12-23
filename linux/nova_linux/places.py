"""Which folder a window is really in, asked of /proc: the shell in a terminal, the program
behind a local port, the files something was started with (proactive/presence.py)."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

from . import shell


def front_pid() -> int:
    return int((shell.focused() or {}).get("pid") or 0)


def _stat(pid: int) -> tuple[int, int, int, int] | None:
    """(parent, process group, terminal, the terminal's foreground group)."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
        return int(fields[1]), int(fields[2]), int(fields[4]), int(fields[5])
    except (OSError, ValueError, IndexError):
        return None


def _link(path: str) -> str:
    try:
        return os.readlink(path)
    except OSError:
        return ""


def _inside(pid: int, names: set[str], own: int) -> bool:
    """Is this process running inside an editor, or inside Nova itself?"""
    for _ in range(25):
        if pid == own:
            return True
        if pid <= 1 or os.path.basename(_link(f"/proc/{pid}/exe")).lower() in names:
            return pid > 1
        found = _stat(pid)
        if found is None:
            return False
        pid = found[0]
    return False


def terminal_folder(editors: set[str], own: int | None = None) -> str:
    """The folder of the terminal last typed in. Reading a key is what moves its access time;
    output alone (a build scrolling in another tab) does not."""
    own = os.getpid() if own is None else own
    typed: dict[int, float] = {}
    for pts in Path("/dev/pts").glob("[0-9]*"):
        try:
            info = pts.stat()
        except OSError:
            continue
        if info.st_uid == os.getuid():
            typed[info.st_rdev] = info.st_atime
    if not typed:
        return ""
    leaders: dict[int, int] = {}
    for entry in Path("/proc").glob("[0-9]*"):
        found = _stat(int(entry.name))
        if found and found[2] in typed and found[1] == found[3] == int(entry.name):
            leaders[found[2]] = int(entry.name)
    for device in sorted(leaders, key=lambda d: -typed[d]):
        if not _inside(leaders[device], editors, own):
            return _link(f"/proc/{leaders[device]}/cwd")
    return ""


def port_folder(port: int, own: int | None = None) -> str:
    """The folder of the program listening on a local port (a dev server)."""
    try:
        out = subprocess.run(["ss", "-ltnpH", f"sport = :{int(port)}"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return ""
    for pid in map(int, re.findall(r"pid=(\d+)", out)):
        if pid != (os.getpid() if own is None else own):
            return _link(f"/proc/{pid}/cwd")
    return ""


def argument_folders(pid: int) -> list[str]:
    """The files and folders a program was started with."""
    if not pid or pid == os.getpid():
        return []
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return []
    found = [_link(f"/proc/{pid}/exe")]
    for arg in raw.decode("utf-8", "replace").split("\0")[1:]:
        arg = unquote(arg.removeprefix("file://")) if arg.startswith("file://") else arg.partition("=")[2] or arg
        if arg.startswith("/"):
            found.append(arg)
    return [f for f in found if f]
