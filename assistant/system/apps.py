"""Installed applications, for the index: whatever host.apps finds on this system
(windows/nova_windows/apps.py: the Start Menu and Store; linux/nova_linux/apps.py: .desktop entries)."""

from __future__ import annotations

from dataclasses import dataclass

from .. import host


@dataclass(frozen=True)
class AppEntry:
    name: str
    target: str  # what host.apps.launch takes


def discover_apps() -> list[AppEntry]:
    return [AppEntry(a.name, a.target) for a in host.apps.discover()]
