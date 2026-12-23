"""What a bash command made or opened, so "open it" can find it (assistant/agents/items.py)."""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path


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
