"""Which task this thread is working on."""

from __future__ import annotations

import threading


def current_task() -> str:
    """The task this thread is working on: the task pool names its threads agent-<id>."""
    name = threading.current_thread().name
    return name[len("agent-"):] if name.startswith("agent-") else ""
