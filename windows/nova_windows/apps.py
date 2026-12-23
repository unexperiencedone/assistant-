"""Installed apps, and opening things.

`Get-StartApps` is the authoritative list: it covers classic Win32 programs and
Microsoft Store apps, and every AppID it returns launches through
`shell:AppsFolder\\<AppID>`. Start Menu and Desktop shortcuts are added as a
fallback in case PowerShell is unavailable.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import process

_DOC_EXTENSIONS = {".pdf", ".txt", ".htm", ".html", ".chm", ".rtf", ".url", ".ini", ".log", ".md"}

# Things people say that aren't Start Menu entries.
BUILTIN = {
    "Settings": "ms-settings:",
    "Task Manager": "taskmgr.exe",
    "Command Prompt": "cmd.exe",
    "PowerShell": "powershell.exe",
    "File Explorer": "explorer.exe",
    "Control Panel": "control.exe",
    "Registry Editor": "regedit.exe",
    "Device Manager": "devmgmt.msc",
    "Disk Management": "diskmgmt.msc",
    "Recycle Bin": "shell:RecycleBinFolder",
    "Downloads": "shell:Downloads",
    "Startup Apps": "ms-settings:startupapps",
    "Windows Update": "ms-settings:windowsupdate",
    "Bluetooth Settings": "ms-settings:bluetooth",
    "Display Settings": "ms-settings:display",
    "Sound Settings": "ms-settings:sound",
    "Wi-Fi Settings": "ms-settings:network-wifi",
}


@dataclass(frozen=True)
class App:
    name: str
    target: str  # what to pass to os.startfile


def discover() -> list[App]:
    found: dict[str, App] = {}
    for entry in [*_start_apps(), *_shortcuts(), *(App(n, t) for n, t in BUILTIN.items())]:
        found.setdefault(entry.name.lower(), entry)  # first source wins
    return list(found.values())


def _start_apps() -> list[App]:
    try:
        out = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            **process.QUIET,
        ).stdout
        rows = json.loads(out or "[]")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return []
    if isinstance(rows, dict):
        rows = [rows]
    apps = []
    for row in rows:
        name, app_id = (row.get("Name") or "").strip(), (row.get("AppID") or "").strip()
        if not name or not app_id or app_id.lower().startswith(("http:", "https:")):
            continue
        if len(app_id) > 2 and app_id[1] == ":" and Path(app_id).suffix.lower() in _DOC_EXTENSIONS:
            continue  # manuals and readmes pinned to the Start Menu
        apps.append(App(name, f"shell:AppsFolder\\{app_id}"))
    return apps


def _shortcuts() -> list[App]:
    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
        Path.home() / "Desktop",
        Path.home() / "OneDrive/Desktop",
        Path(os.environ.get("PUBLIC", "C:/Users/Public")) / "Desktop",
    ]
    apps = []
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*.lnk"):
            name = path.stem
            if any(w in name.lower() for w in ("uninstall", "readme", "help", "documentation", "release notes")):
                continue
            apps.append(App(name, str(path)))
    return apps


def extra_roots() -> list[Path]:
    """Folders to index besides the usual names in the home folder: none here."""
    return []


# -- opening -------------------------------------------------------------------------------
def launch(target: str) -> None:
    os.startfile(target)  # ShellExecute: apps, shell: URIs, ms-settings:, files, folders, links


def reveal(path: str) -> None:
    subprocess.Popen(f'explorer.exe /select,"{path}"')


def settings(page: str) -> bool:
    """False: settings pages aren't mapped here, so the request goes on to a brain."""
    return False


def terminal(folder: str, command: list[str]) -> None:
    """Run a command in a new console window, in a folder."""
    subprocess.Popen(command, cwd=folder, **process.CONSOLE)


FILE_MANAGER = "File Explorer"
EXAMPLE_APP = "calc"
INSTALL_GITHUB_CLI = "winget install --id GitHub.cli -e"
_FOREIGN = re.compile(r"^(?:/usr/|/home/|~/\.local/)|\.desktop\b", re.I)


def foreign_target(value: str) -> str:
    """Why this app, path or link can't open here because it belongs to the other system; "" if it can."""
    return "is a Linux path" if _FOREIGN.search(value) else ""


SPOTIFY_SEARCH_LINKS = True    # spotify:search:<words> opens the search


# -- browsers ------------------------------------------------------------------------------
_PROGRAMS = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
_PROGRAMS_X86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
_LOCAL = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
# For Playwright. Chrome first: it is the browser actually in use. Edge is the fallback,
# since it is on every Windows machine and speaks the same DevTools protocol.
BROWSERS = [_PROGRAMS / "Google/Chrome/Application/chrome.exe",
            _PROGRAMS_X86 / "Google/Chrome/Application/chrome.exe",
            _LOCAL / "Google/Chrome/Application/chrome.exe",
            _PROGRAMS_X86 / "Microsoft/Edge/Application/msedge.exe",
            _PROGRAMS / "Microsoft/Edge/Application/msedge.exe"]
BROWSER_PROFILE = _LOCAL / "Nova" / "browser-profile"


def use_chrome_profile(name: str) -> None:
    """Links go to the default browser here, which keeps its own profile."""


def open_in_chrome(url: str) -> bool:
    """False: the caller opens it with launch(), in the default browser."""
    return False


def start_chrome() -> bool:
    """False: a closed Chrome isn't started here; Playwright's own browser is used instead."""
    return False
