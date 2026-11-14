"""Where things live, both from source and inside a PyInstaller build.

    APP_DIR       writable folder holding config.toml and data/ (repo root, or the .exe's folder)
    RESOURCE_DIR  read-only bundled files (repo root, or PyInstaller's _internal folder)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)

if FROZEN:
    APP_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = Path(__file__).resolve().parent.parent
    RESOURCE_DIR = APP_DIR


def any_path(value: str):
    """A path as written on whichever machine wrote it. Records made on Windows
    (C:\\out\\video.mp4) are still in data/ after the move to Linux, and Path() there
    reads that whole string as one file name; this reads its name and stem correctly."""
    from pathlib import PureWindowsPath
    import re

    text = str(value or "")
    if re.match(r"^[A-Za-z]:[\\/]|^\\\\", text) or ("\\" in text and "/" not in text):
        return PureWindowsPath(text)
    return Path(text)


def machine() -> dict[str, str]:
    """How the prompts name this machine and its mechanisms, so no brain is told it is on
    Windows when it is on Linux (and runs PowerShell, or reaches for Word)."""
    if sys.platform.startswith("linux"):
        return {"pc": "Ubuntu Linux PC (GNOME desktop)",
                "ui": "the desktop's accessibility tree (AT-SPI), by control name",
                "accessibility": "the desktop's accessibility tree",
                "word": "a Word document (.docx, which opens in LibreOffice Writer)",
                "shell": "bash"}
    return {"pc": "Windows PC", "ui": "UI Automation by control name", "accessibility": "Windows accessibility",
            "word": "Microsoft Word", "shell": "PowerShell"}


def child_env() -> dict[str, str]:
    """The environment for a program Nova starts: Nova's own, minus the settings that are
    only for Nova (main.py turns GTK's accessibility bridge off for Nova's window). An app
    that inherited them started with no accessibility tree, so Nova could not click in it."""
    env = dict(os.environ)
    for name in filter(None, env.pop("NOVA_SELF_ONLY_ENV", "").split(",")):
        env.pop(name, None)
    return env


def self_only_env() -> list[str]:
    """The variable names `child_env` takes out."""
    return [n for n in os.environ.get("NOVA_SELF_ONLY_ENV", "").split(",") if n]


def resource_path(*parts: str) -> Path:
    return RESOURCE_DIR.joinpath(*parts)


LAUNCHER = Path.home() / ".local" / "bin" / "nova"   # Linux: written by `main.py linux setup`


def _linux_launcher() -> bool:
    """True if ~/.local/bin/nova exists and starts this install."""
    try:
        return sys.platform.startswith("linux") and str(APP_DIR / "main.py") in LAUNCHER.read_text(encoding="utf-8")
    except OSError:
        return False


def cli_command() -> str:
    """How an agent should invoke the local index CLI on this install."""
    if FROZEN:
        return f'"{APP_DIR / "nova-cli.exe"}" sysindex'
    if sys.platform.startswith("linux"):
        return f"{main_command()} sysindex"
    return f'python "{APP_DIR / "sysindex.py"}"'


def main_command() -> str:
    """How an agent should invoke Nova's CLI (`ui ...`, `macro ...`) on this install.
    Linux: the `nova` launcher when it is installed (short, and always the right Python:
    the venv's, which has the dependencies; system python3 does not)."""
    if FROZEN:
        return f'"{APP_DIR / "nova-cli.exe"}"'
    if sys.platform.startswith("linux"):
        return "nova" if _linux_launcher() else f'"{sys.executable}" "{APP_DIR / "main.py"}"'
    return f'python "{APP_DIR / "main.py"}"'
