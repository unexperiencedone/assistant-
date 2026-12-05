"""What Nova made or opened lately, so "open the roadmap you just created" means that file.

On 2026-12-05 a brain cloned a repository into ~/Downloads, and a minute later
`open_item("STRIVER-DSA-NOTES")` said "no confident match": the index had not seen the
folder yet. Later "open the roadmap you just created" opened a different roadmap, and
"not this one" set off eight minutes of `find | grep` over every Markdown file in DATA,
because nothing remembered what Nova itself had made. So:

- every file or folder a tool or a terminal command makes or opens is noted here
  (`note`), newest first, with when;
- the chat brains see the last few in their prompt (`spoken_list`);
- `open_item` looks here, then on disk, when the index has no confident match
  (`on_disk`).
"""

from __future__ import annotations

import os
import re
import shlex
import threading
import time
from collections import deque
from pathlib import Path

KEEP = 30
SHOWN = 6
SHOWN_SECONDS = 3 * 3600
_KNOWN = ("", "Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "DATA")

_lock = threading.Lock()
_items: deque[dict] = deque(maxlen=KEEP)


def note(verb: str, path: str | Path, how: str = "") -> None:
    """`verb` is "made" or "opened"."""
    path = str(Path(os.path.expanduser(str(path))))
    with _lock:
        for item in list(_items):
            if item["path"] == path:
                _items.remove(item)
        _items.appendleft({"verb": verb, "path": path, "how": how, "at": time.time()})


def recent(seconds: float = SHOWN_SECONDS) -> list[dict]:
    cutoff = time.time() - seconds
    with _lock:
        return [dict(item) for item in _items if item["at"] >= cutoff]


def clear() -> None:
    with _lock:
        _items.clear()


def spoken_list(limit: int = SHOWN) -> str:
    """For a brain's prompt: what it made or opened lately, newest first."""
    rows = recent()[:limit]
    if not rows:
        return ""
    now = time.time()

    def ago(at: float) -> str:
        minutes = int((now - at) // 60)
        return "just now" if minutes < 1 else f"{minutes} min ago" if minutes < 60 else f"{minutes // 60} h ago"

    lines = [f"- {row['verb']} {row['path']} ({ago(row['at'])}{', ' + row['how'] if row['how'] else ''})"
             for row in rows]
    return ("Files and folders you made or opened lately (newest first). \"The one you just made\", "
            "\"open it\" and \"that file\" mean these; open one with open_item and its path:\n" + "\n".join(lines))


def _key(name: str) -> str:
    return re.sub(r"[\s_\-.]+", "", name.lower())


def on_disk(query: str, kind: str = "") -> Path | None:
    """The file or folder `query` names, when the index doesn't know it yet: a path, then
    what Nova made or opened lately, then a name in the usual folders (two levels)."""
    query = (query or "").strip().strip("'\"")
    if not query:
        return None
    direct = Path(os.path.expanduser(query))
    if direct.is_absolute() and direct.exists():
        return direct
    wanted = _key(Path(query).name)
    if not wanted:
        return None

    def fits(path: Path) -> bool:
        if kind == "folder" and not path.is_dir():
            return False
        if kind == "file" and not path.is_file():
            return False
        return _key(path.name) == wanted or _key(path.stem) == wanted

    for row in recent(24 * 3600):
        path = Path(row["path"])
        if path.exists() and fits(path):
            return path
    home = Path.home()
    for folder in _KNOWN:
        base = home / folder
        for depth_one in _children(base):
            if fits(depth_one):
                return depth_one
    for folder in _KNOWN[1:]:
        for depth_one in _children(home / folder):
            if depth_one.is_dir() and not depth_one.name.startswith("."):
                for depth_two in _children(depth_one):
                    if fits(depth_two):
                        return depth_two
    return None


def _children(folder: Path) -> list[Path]:
    try:
        with os.scandir(folder) as entries:
            return [Path(entry.path) for entry in entries if not entry.name.startswith(".")][:500]
    except OSError:
        return []


# -- what a terminal command made or opened -------------------------------------------
def from_command(command: str, cwd: str) -> list[tuple[str, str]]:
    """("made" | "opened", absolute path) for the plain cases: git clone, mkdir, touch,
    cp/mv destinations, a redirect into a file, xdg-open / gio open."""
    found: list[tuple[str, str]] = []
    for piece in re.split(r"&&|\|\||;|\n", command):
        piece = piece.strip()
        if piece.startswith("cd "):
            try:
                target = shlex.split(piece)[1]
            except (ValueError, IndexError):
                continue
            cwd = str(Path(cwd, os.path.expanduser(target)))
            continue
        try:
            words = shlex.split(piece)
        except ValueError:
            continue
        if not words:
            continue
        program, args = os.path.basename(words[0]), [w for w in words[1:] if not w.startswith("-")]

        def where(name: str) -> str:
            return str(Path(cwd, os.path.expanduser(name)))

        if program == "git" and args[:1] == ["clone"] and len(args) >= 2:
            name = args[2] if len(args) >= 3 else re.sub(r"\.git$", "", args[1].rstrip("/").rsplit("/", 1)[-1])
            found.append(("made", where(name)))
        elif program in ("mkdir", "touch"):
            found += [("made", where(a)) for a in args]
        elif program in ("cp", "mv") and len(args) >= 2:
            found.append(("made", where(args[-1])))
        elif program in ("xdg-open", "gio") and args:
            target = args[-1]
            if "://" not in target:
                found.append(("opened", where(target)))
        for match in re.finditer(r"(?<![<&0-9])>>?\s*([^\s;&|]+)", piece):
            if match.group(1) != "/dev/null":
                found.append(("made", where(match.group(1))))
    return found
