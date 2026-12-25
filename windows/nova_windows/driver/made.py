"""What a PowerShell command made or opened, so "open it" can find it (assistant/agents/items.py)."""

from __future__ import annotations

import os
import re
from pathlib import Path

from .policy import _named, _plain_args, commands


def from_command(command: str, cwd: str) -> list[tuple[str, str]]:
    """("made" | "opened", absolute path) for the plain cases: git clone, New-Item, the
    destination of Copy-Item / Move-Item, Set-Content and Out-File, a redirect into a file,
    and what Start-Process / Invoke-Item opened."""
    found: list[tuple[str, str]] = []

    def where(name: str) -> str:
        name = re.sub(r"^\$(?:home|env:userprofile)\b", lambda _m: str(Path.home()), name.strip("'\""), flags=re.I)
        return str(Path(cwd, os.path.expanduser(name)))

    for cmd in commands(command):
        name, plain = cmd.name, _plain_args(cmd)
        program = name.rsplit("\\", 1)[-1].removesuffix(".exe")
        if name == "set-location" and plain:
            cwd = where(plain[0])
        elif program == "git" and cmd.args[:1] == ["clone"] and len(plain) >= 2:
            target = plain[2] if len(plain) >= 3 else re.sub(r"\.git$", "", plain[1].rstrip("/").rsplit("/", 1)[-1])
            found.append(("made", where(target)))
        elif name == "new-item":
            target = _named(cmd, "-path") or (plain[0] if plain else "")
            leaf = _named(cmd, "-name")
            if target or leaf:
                found.append(("made", where(str(Path(target or ".", leaf)) if leaf else target)))
        elif name in ("copy-item", "move-item"):
            dest = _named(cmd, "-destination") or (plain[-1] if len(plain) >= 2 else "")
            if dest:
                found.append(("made", where(dest)))
        elif name in ("set-content", "add-content", "out-file", "export-csv"):
            target = _named(cmd, "-path", "-filepath", "-literalpath") or (plain[0] if plain else "")
            if target:
                found.append(("made", where(target)))
        elif name in ("start-process", "invoke-item"):
            target = _named(cmd, "-filepath", "-path") or (plain[0] if plain else "")
            if target and "://" not in target and not target.lower().startswith(("ms-settings:", "shell:")):
                found.append(("opened", where(target)))
        for target in cmd.redirects:
            if target.lower() not in ("$null", "nul"):
                found.append(("made", where(target)))
    return found
