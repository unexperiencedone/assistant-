"""Starting and stopping other programs. Each constant is keyword arguments for
subprocess, so shared code writes `subprocess.run(args, **host.process.QUIET)`.

The flags are written out because subprocess only defines them on Windows, and this
module is also imported by the tests on Linux."""

from __future__ import annotations

import subprocess

_NEW_CONSOLE, _NEW_GROUP, _DETACHED, _NO_WINDOW = 0x10, 0x200, 0x8, 0x08000000

QUIET: dict = {"creationflags": _NO_WINDOW}                 # no console window flashes up
GROUP: dict = {"creationflags": _NEW_GROUP}                 # its own group
SESSION: dict = GROUP                                       # the live Claude session
DETACHED: dict = {"creationflags": _DETACHED | _NEW_GROUP}  # outlives Nova
CONSOLE: dict = {"creationflags": _NEW_CONSOLE}             # a console window of its own
SERVER: dict = {"creationflags": _NO_WINDOW | _NEW_GROUP}   # a dev server Nova runs and ends itself
NPM = "npm.cmd"
REUSE_ADDRESS = False                                       # here the flag means "share the port"


def end_tree(proc: subprocess.Popen) -> None:
    """End a program and everything it started: agent CLIs spawn shells and language servers."""
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, **QUIET)
