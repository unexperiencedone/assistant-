"""What this machine is called, where Nova logs, how its command is spelled, and what the
process needs before anything else is imported. Imported first of all: nothing heavy here."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# How the prompts name this machine and its mechanisms, so no brain is told it is on
# Windows when it is on Linux (and runs PowerShell, or reaches for Word).
MACHINE = {"pc": "Ubuntu Linux PC (GNOME desktop)",
           "ui": "the desktop's accessibility tree (AT-SPI), by control name",
           "accessibility": "the desktop's accessibility tree",
           "word": "a Word document (.docx, which opens in LibreOffice Writer)",
           "shell": "bash"}
SETUP_FILE = "Nova-Setup.deb"      # the download that installs or updates Nova (assistant/updates.py)
ADMIN_CONFIRM = "by you and by GNOME's password dialog"      # who says yes to an administrator task
# The voice prompt's paragraph on administrator work (agents/rules.py).
ADMIN_RULE = """Never use sudo: it cannot ask for a password here. For an administrator task (install or remove software, restart a service, read a system log), put a marker on its own line and {name} confirms it with the user, then GNOME asks for the password:
[[SYSTEM: action args="..."]]
  Actions: apt-install / apt-remove (package names) · apt-update · apt-upgrade · dpkg-repair · snap-install / snap-remove (names, --classic) · service (start|stop|restart|enable|disable|status unit) · journal (unit lines) · firewall-status · firewall-tailscale (port)"""

LAUNCHER = Path.home() / ".local" / "bin" / "nova"   # written by `main.py linux setup`


def prepare() -> None:
    """Before any import that loads GTK, and before any program is looked up on PATH."""
    # Nova reads other apps' accessibility trees (a11y.py) from worker threads. GTK's own
    # bridge, loaded for Nova's window, would use the same libatspi connection from the main
    # thread, and libatspi is not thread-safe: the overlay's first probe aborted the process
    # ("dbind-ERROR: Couldn't connect to accessibility bus"). Nothing needs to read Nova's
    # own windows that way, so GTK's bridge stays out. Only for Nova itself: every app Nova
    # starts must get these back off, or it starts with accessibility switched off and Nova
    # cannot click inside it (paths.child_env; GNOME Calculator opened by an automation had
    # no tree, 2026-11-14).
    hidden = [name for name in ("NO_AT_BRIDGE", "GTK_A11Y") if name not in os.environ]
    for name, value in (("NO_AT_BRIDGE", "1"), ("GTK_A11Y", "none")):
        os.environ.setdefault(name, value)
    os.environ["NOVA_SELF_ONLY_ENV"] = ",".join(hidden)
    # Started at login by systemd, or from the app grid, Nova gets the session's PATH,
    # which lacks ~/.local/bin until a login shell adds it: `claude` lives there, so every
    # Claude turn failed with "I can't find the Claude Code command 'claude'".
    path = os.environ.get("PATH", "").split(os.pathsep)
    for extra in (Path.home() / ".local" / "bin", Path.home() / "bin"):
        if extra.is_dir() and str(extra) not in path:
            path.insert(0, str(extra))
    os.environ["PATH"] = os.pathsep.join(p for p in path if p)


def before_threads() -> None:
    """Connect to the accessibility bus on the main thread, before any worker thread or GTK
    starts. The activity collector's first probe from its own thread, racing GTK's start-up
    on the main thread, aborted the whole process (a libatspi g_error can't be caught) a few
    seconds after the window opened."""
    from . import a11y

    a11y.atspi()


def fix_console() -> None:
    """Windows: rich's symbols on older consoles."""


def log_dir() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "nova"


def main_command(app_dir: Path) -> str:
    """The `nova` launcher when it is installed (short, and always the right Python: the
    venv's, which has the dependencies; system python3 does not)."""
    try:
        if str(app_dir / "main.py") in LAUNCHER.read_text(encoding="utf-8"):
            return "nova"
    except OSError:
        pass
    return f'"{sys.executable}" "{app_dir / "main.py"}"'


def index_command(app_dir: Path) -> str:
    return f"{main_command(app_dir)} sysindex"
