"""What this machine is called, where Nova logs, how its command is spelled, and what the
process needs before anything else is imported. Imported first of all: nothing heavy here."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# How the prompts name this machine and its mechanisms.
MACHINE = {"pc": "Windows PC", "ui": "UI Automation by control name", "accessibility": "Windows accessibility",
           "word": "Microsoft Word", "shell": "PowerShell"}
SETUP_FILE = "Nova-Setup.exe"      # the download that installs or updates Nova (assistant/updates.py)
ADMIN_CONFIRM = "by you and by Windows' UAC prompt"      # who says yes to an administrator task
# The voice prompt's paragraph on administrator work (agents/rules.py).
ADMIN_RULE = """Never start anything as administrator yourself (no Start-Process -Verb RunAs, no runas). For an administrator task (install or remove an app, restart a service, read the event log), put a marker on its own line and {name} confirms it with the user, then Windows' UAC prompt asks:
[[SYSTEM: action args="..."]]
  Actions: winget-install / winget-remove (winget package ids, like VideoLAN.VLC) · winget-upgrade · service (start|stop|restart|status name) · eventlog (system|application|setup lines) · firewall-status · firewall-tailscale (port) · repair (sfc)"""


def prepare() -> None:
    """Nothing to set before the imports."""


def before_threads() -> None:
    """Nothing to connect on the main thread: each thread that uses COM starts its own."""


def fix_console() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # rich symbols on older consoles


def log_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Nova"


def main_command(app_dir: Path) -> str:
    if getattr(sys, "frozen", False):
        return f'"{app_dir / "nova-cli.exe"}"'
    return f'python "{app_dir / "main.py"}"'


def index_command(app_dir: Path) -> str:
    if getattr(sys, "frozen", False):
        return f"{main_command(app_dir)} sysindex"
    return f'python "{app_dir / "sysindex.py"}"'
