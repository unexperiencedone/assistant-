"""Which project is in front of the owner, whatever program it is open in.

The activity record (assistant/awareness/) knows the window in front and for how long. This
says which project that window is showing, while it is showing, so the hours on the map come
from the editor, the terminal, the browser and everything else, not from one tool's log:

    editor     the folder in the title ("server.py - Assistant - Visual Studio Code")
    terminal   a path or a coding session named in the title, else the folder its shell is in
    Files      the folder's own name
    browser    the repository ("owner/repo") or a local page, by the folder its server runs in
    the rest   a file or folder of the project the program was started with, or its name

An ordinary word is never enough outside an editor: "Assistant" or "web" in a page title says
nothing, "jewellery-store" does. Only the project's folder is kept, never an address.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

_SPLIT = re.compile(r"\s+[—–|·-]\s+")
_LEAD = re.compile(r"^[^\w~/.]+")
_LOCAL = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
EDITORS = {"code", "code-insiders", "antigravity", "cursor", "zed", "codium"}


def parts_of(title: str) -> list[str]:
    """The pieces of a window title, without a spinner in front or "(Workspace)" behind."""
    text = _LEAD.sub("", " ".join((title or "").split()))
    return [re.sub(r"\s*[(\[](?:workspace|ssh.*?)[)\]]$", "", p, flags=re.I).strip().casefold()
            for p in _SPLIT.split(text) if p.strip()]


def distinctive(name: str) -> bool:
    """A name nobody would write by accident: "jewellery-store", "my_portfolio", "travel2"."""
    return len(name) >= 6 and bool(re.search(r"[-_\d]", name))


def _folders(project: dict[str, Any]) -> list[str]:
    return [project["path"], *(c["path"] for c in project.get("other_checkouts") or [])]


def by_folder(folder: str, projects: list[dict[str, Any]]) -> str:
    """The innermost project a path is in."""
    held = [(len(f), p["path"]) for p in projects for f in _folders(p)
            if folder == f or folder.startswith(f.rstrip("/") + "/")]
    return max(held)[1] if held else ""


def _newest(found: list[dict[str, Any]]) -> str:
    return max(found, key=lambda p: float(p.get("touched_at") or 0))["path"] if found else ""


def by_title(category: str, app: str, title: str, projects: list[dict[str, Any]]) -> str:
    """The project a window's title names, or "". Also used on stretches recorded earlier."""
    if not title or category == "idle":
        return ""
    home = str(Path.home())
    whole = title.replace("~/", home + "/")
    paths = [(len(f), p["path"]) for p in projects for f in _folders(p)
             if re.search(re.escape(f) + r"(?=$|[/\s:)\]])", whole)]
    if paths:
        return max(paths)[1]
    parts = parts_of(title)
    if category == "editor" or app == "Files":
        named = [p for p in projects if p["name"].casefold() in parts
                 or any(Path(f).name.casefold() in parts for f in _folders(p))
                 or (category == "editor" and any(a.casefold() in parts for a in p.get("aliases") or []))]
        return _newest(named)
    if category == "terminal":
        sessions = [p for p in projects if str((p.get("last_session") or {}).get("title") or "\0").casefold() in parts]
        if sessions:
            return _newest(sessions)
    text = title.casefold()
    repos = [p for p in projects if p.get("remote") and
             re.search(r"(?<![\w.-])" + re.escape(p["remote"].casefold()) + r"(?![\w-])", text)]
    if repos:
        return _newest(repos)
    named = [p for p in projects if distinctive(p["name"]) and
             re.search(r"(?<![\w-])" + re.escape(p["name"].casefold()) + r"(?![\w-])", text)]
    longest = max((len(p["name"]) for p in named), default=0)
    return _newest([p for p in named if len(p["name"]) == longest])


# -- what only the running machine can say --------------------------------------------------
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


def terminal_folder(own: int | None = None) -> str:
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
        if not _inside(leaders[device], EDITORS, own):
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


def page_folder(url: str, projects: list[dict[str, Any]]) -> str:
    """The project behind an address: a local page or file, or its repository online."""
    try:
        parsed = urlparse(url)
        host, port = (parsed.hostname or "").lower(), parsed.port
    except ValueError:
        return ""
    if parsed.scheme == "file":
        return by_folder(unquote(parsed.path), projects)
    if host in _LOCAL or host.endswith(".localhost"):
        return by_folder(port_folder(port or 80), projects)
    if host in ("github.com", "gitlab.com", "bitbucket.org"):
        repo = "/".join(parsed.path.strip("/").split("/")[:2]).casefold()
        return _newest([p for p in projects if (p.get("remote") or "\0").casefold() == repo])
    return ""


class Spotter:
    """Asked by the activity collector on every look; the answer for an unchanged window is
    kept for a while, so the machine is only searched when something moved."""

    KEEP = 60.0

    def __init__(self, projects: Callable[[], list[dict[str, Any]]], page: Callable[[str], str] | None = None,
                 pid: Callable[[], int] | None = None, clock: Callable[[], float] = time.time) -> None:
        self.projects, self.page, self.pid, self.clock = projects, page, pid, clock
        self._last: tuple[tuple[str, str], float, str] = (("", ""), 0.0, "")

    def __call__(self, category: str, app: str, title: str) -> str:
        key, now = (app, title), self.clock()
        if self._last[0] == key and now - self._last[1] < self.KEEP:
            return self._last[2]
        found = self._look(category, app, title)
        self._last = (key, now, found)
        return found

    def _look(self, category: str, app: str, title: str) -> str:
        if category == "idle":
            return ""
        projects = self.projects()
        found = by_title(category, app, title, projects)
        if found or category == "editor":
            return found
        if category == "terminal":
            return by_folder(terminal_folder(), projects)
        if category == "browser":
            return page_folder(self.page(title), projects) if self.page else ""
        for path in argument_folders(self.pid() if self.pid else 0):
            found = by_folder(path, projects)
            if found:
                return found
        return ""


def front_pid() -> int:
    from ..linux import shell

    return int((shell.focused() or {}).get("pid") or 0)


def front_page(title: str) -> str:
    """The address of the tab in front, from Nova's Chrome extension, matched by its title.
    Used on the spot to find a project and then dropped."""
    from .. import permissions
    from ..automation.extension import BRIDGE, ExtensionError

    if not BRIDGE.connected() or not permissions.allowed("screen_text"):
        return ""
    try:
        rows = str(BRIDGE.call("tabs", {"quiet": True}, timeout=2).get("text") or "")
    except ExtensionError:
        return ""
    for row in rows.splitlines():
        _, _, rest = row.partition("\t")
        name, _, url = rest.partition("\t")
        if name.strip() and title.startswith(name.strip()):
            return url.strip()
    return ""
