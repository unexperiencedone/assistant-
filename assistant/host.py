"""The one place that knows which operating system this is.

Everything that differs between Windows and Linux lives outside this package, in a folder
of its own at the top of the repository:

    windows/    nova_windows (Python), automations, packaging, requirements, tests
    linux/      nova_linux (Python), the GNOME Shell extension, automations, packaging, ...

The two Python packages have the same module names and the same functions. A download holds
this package and one of the two folders, never both; a checkout has both.

Shared code asks for a module here and never looks at the platform itself:

    from .. import host
    host.apps.launch(path)              # this system's apps.py
    if host.has("now_playing"): ...     # does this system do it at all?

What each system can do is its own `features.py`; `nova features` prints both side by side
and docs/platforms.md is written from them. tests/test_platforms.py keeps the split: no
platform check and no import of either package in here outside this file, and every module in
SHARED offering the same names on both.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

NAMES = {"windows": "Windows", "linux": "Linux"}

# Both systems have these.
SHARED = ("about", "apps", "audio", "clipboard", "desktop", "driver", "features", "identity", "media",
          "notifications", "office", "places", "pointer", "process", "recorder", "root", "screens", "session",
          "system_status", "voices", "watching", "window")
# Modules only one system has, by the feature that says whether it works: ask has() first.
# Empty since Windows caught up (2026-12-25); kept for the next module one system gets first.
LINUX_ONLY: dict[str, str] = {}


def _detect() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    raise SystemExit(f"Nova runs on Windows and Linux; this is {sys.platform}.")


NAME = _detect()


def _add_folders() -> None:
    """Let <repo>/linux/nova_linux and <repo>/windows/nova_windows be imported. A packaged
    build has its one package built in already."""
    for system in NAMES:
        folder = Path(__file__).resolve().parent.parent / system
        if (folder / f"nova_{system}").is_dir() and str(folder) not in sys.path:
            sys.path.append(str(folder))


_add_folders()


def installed(system: str) -> bool:
    """Is that system's folder in this copy of Nova?"""
    return importlib.util.find_spec(f"nova_{system}") is not None


def module(name: str, system: str = "") -> ModuleType:
    """nova_<system>/<name>.py."""
    return importlib.import_module(f"nova_{system or NAME}.{name}")


def has(feature: str) -> bool:
    """Does this system do it? The names are the keys of features.py."""
    return module("features").FEATURES[feature].works


def __getattr__(name: str) -> ModuleType:
    if name in SHARED or (name in LINUX_ONLY and NAME == "linux"):
        return module(name)
    if name in LINUX_ONLY:
        raise AttributeError(f"{NAMES[NAME]} has no {name}: check host.has({LINUX_ONLY[name]!r}) first")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
