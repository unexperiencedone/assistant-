"""Which folder a window is really in, on Windows (proactive/presence.py): the shell inside a
terminal window, the program behind a local port, the files something was started with.

Windows has no /proc: psutil reads a process's working folder and command line, and
GetExtendedTcpTable (through psutil.net_connections) names the program on a port.
"""

from __future__ import annotations

import os
from pathlib import Path

# Shells whose working folder is the folder you're in.
SHELLS = {"powershell", "pwsh", "cmd", "bash", "zsh", "fish", "nu", "wsl", "python", "node"}


def _psutil():
    try:
        import psutil
        return psutil
    except ImportError:
        return None


def front_pid() -> int:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _name(proc) -> str:
    try:
        return (proc.name() or "").lower().removesuffix(".exe")
    except Exception:
        return ""


def _inside(proc, names: set[str], own: int) -> bool:
    """Is this process running inside an editor, or inside Nova itself?"""
    try:
        for parent in proc.parents()[:25]:
            if parent.pid == own:
                return True
            if _name(parent) in names:
                return True
    except Exception:
        return False
    return False


def terminal_folder(editors: set[str], own: int | None = None) -> str:
    """The folder of the shell in the terminal window in front, or else of the shell typed in
    most recently (the newest one started, as Windows doesn't record keystrokes per console)."""
    psutil = _psutil()
    if psutil is None:
        return ""
    own = os.getpid() if own is None else own
    editors = {e.lower().removesuffix(".exe") for e in editors}
    front = front_pid()
    shells = []
    for proc in psutil.process_iter(["name", "create_time"]):
        name = (proc.info["name"] or "").lower().removesuffix(".exe")
        if name not in SHELLS or proc.pid == own:
            continue
        shells.append(proc)
    in_front = []
    for proc in shells:
        try:
            parents = {p.pid for p in proc.parents()}
        except Exception:
            continue
        if front and front in parents:
            in_front.append(proc)
    for group in (in_front, shells):
        for proc in sorted(group, key=lambda p: -(p.info.get("create_time") or 0)):
            if _inside(proc, editors, own):
                continue
            try:
                # The innermost shell: a python started from PowerShell is where you are.
                children = [c for c in proc.children(recursive=True) if _name(c) in SHELLS]
                target = max(children, key=lambda c: c.create_time()) if children else proc
                folder = target.cwd()
            except Exception:
                continue
            if folder and Path(folder).is_dir() and Path(folder) != Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32":
                return folder
        if group is in_front and in_front:
            break   # the front terminal decided, even with nothing usable
    return ""


def port_folder(port: int, own: int | None = None) -> str:
    """The folder of the program listening on a local port (a dev server)."""
    psutil = _psutil()
    if psutil is None:
        return ""
    own = os.getpid() if own is None else own
    try:
        connections = psutil.net_connections(kind="tcp")
    except Exception:
        return ""
    for conn in connections:
        if conn.status != psutil.CONN_LISTEN or not conn.laddr or conn.laddr.port != int(port):
            continue
        if not conn.pid or conn.pid == own:
            continue
        try:
            return psutil.Process(conn.pid).cwd()
        except Exception:
            continue
    return ""


def argument_folders(pid: int) -> list[str]:
    """The files and folders a program was started with, and the program itself."""
    psutil = _psutil()
    if psutil is None or not pid or pid == os.getpid():
        return []
    try:
        proc = psutil.Process(pid)
        args = proc.cmdline()
        found = [proc.exe()]
    except Exception:
        return []
    for arg in args[1:]:
        value = arg.partition("=")[2] if arg.startswith("-") and "=" in arg else arg
        value = value.strip('"')
        if len(value) > 2 and value[1] == ":" and value[2] in "\\/":
            found.append(value)
    return [f for f in found if f]
