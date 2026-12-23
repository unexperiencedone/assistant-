"""Starting and stopping other programs. Each constant is keyword arguments for
subprocess, so shared code writes `subprocess.run(args, **host.process.QUIET)`."""

from __future__ import annotations

import os
import signal
import subprocess

QUIET: dict = {}                                 # Windows: no console window flashes up
GROUP: dict = {"start_new_session": True}        # its own group, so the whole tree can be ended
SESSION: dict = {}                               # the live Claude session: stays in Nova's group
DETACHED: dict = {"start_new_session": True}     # outlives Nova
SERVER: dict = GROUP                             # a dev server Nova runs and ends itself
NPM = "npm"
CONSOLE: dict = {}                               # Windows: a console window of its own
# Linux keeps a just-closed connection's port in TIME_WAIT for a minute, and a bare bind()
# fails on it; there SO_REUSEADDR still refuses a port someone is listening on.
REUSE_ADDRESS = True


def end_tree(proc: subprocess.Popen) -> None:
    """End a program, and everything it started if it was started with GROUP. One in Nova's
    own group is ended alone: signalling that group would end Nova."""
    try:
        if os.getpgid(proc.pid) == proc.pid:
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.kill()
    except (ProcessLookupError, PermissionError):
        pass
