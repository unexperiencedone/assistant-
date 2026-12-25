"""Administrator tasks, Nova's way on Windows: named actions behind the UAC prompt.

    1. the `system_admin` permission is not off (assistant/permissions.py)
    2. you say yes to the exact action, out loud or typed ("Install VLC as admin?")
    3. Windows' own User Account Control prompt asks again, every time

As on Linux, an assistant whose brains read web pages, mail and messages can be talked
into things, so there is no "run this as administrator". There is a short list of actions,
each with its arguments checked against a strict pattern before anything is built, and the
command line is assembled here from fixed parts. Only what changes the machine is elevated
(ShellExecuteEx with the `runas` verb, so Windows asks); what only reads runs as you.
Every run is written to data/root_audit.jsonl.

Agents ask the way they do on Linux, with a marker Nova confirms itself:

    [[SYSTEM: winget-install args="VideoLAN.VLC"]]
"""

from __future__ import annotations

import ctypes
import json
import re
import shlex
import subprocess
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

from assistant.paths import APP_DIR

AUDIT = APP_DIR / "data" / "root_audit.jsonl"

# What each action is, in words, for the question Nova asks before running it.
DESCRIBE = {
    "winget-install": "install {args} with winget",
    "winget-remove": "remove {args} with winget",
    "winget-upgrade": "upgrade every app winget knows",
    "service": "{args} (Windows service)",
    "eventlog": "read the Windows event log {args}",
    "firewall-status": "show the firewall's state",
    "firewall-tailscale": "let port {args} in over Tailscale only",
    "repair": "check and repair Windows' own files (sfc)",
}
READ_ONLY = {"eventlog", "firewall-status"}

MARKER = re.compile(r"\[\[SYSTEM:\s*(?P<action>[a-z][a-z\-]*)(?:\s+args\s*=\s*\"(?P<args>[^\"]*)\")?\s*\]\]", re.I)

_PACKAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-_+]{0,99}$")     # winget ids: VideoLAN.VLC
_SERVICE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,79}$")
_LOGS = {"system": "System", "application": "Application", "setup": "Setup"}
_TAILSCALE = "100.64.0.0/10"
_ERROR_CANCELLED = 1223


def installed() -> bool:
    """Nothing to install: UAC is part of Windows."""
    return True


def describe(action: str, args: list[str]) -> str:
    return DESCRIBE.get(action, action).format(args=" ".join(args) or "it").strip()


def parse_markers(text: str) -> list[tuple[str, list[str]]]:
    found = []
    for hit in MARKER.finditer(text or ""):
        action = hit.group("action").lower()
        if action in DESCRIBE:
            found.append((action, shlex.split(hit.group("args") or "")))
    return found


def strip_markers(text: str) -> str:
    return " ".join(MARKER.sub("", text or "").split())


# -- building the one command line each action may have ---------------------------------------
def command(action: str, args: list[str]) -> list[str]:
    """The program and its arguments for an action, from fixed parts and checked arguments.
    Raises ValueError for anything else: the caller says so and runs nothing."""
    agree = ["--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]
    if action in ("winget-install", "winget-remove"):
        if not args or len(args) > 10 or not all(_PACKAGE.match(a) for a in args):
            raise ValueError("winget needs one to ten package ids, like VideoLAN.VLC")
        verb = "install" if action == "winget-install" else "uninstall"
        flags = agree if verb == "install" else ["--accept-source-agreements", "--disable-interactivity"]
        each = [["winget", verb, "--exact", "--silent", "--id", package, *flags] for package in args]
        if len(each) == 1:
            return each[0]
        # winget takes one --id at a time: one chained line, so Windows asks once for all of them.
        return ["cmd", "/d", "/c", " & ".join(" ".join(part) for part in each)]
    if action == "winget-upgrade":
        if args:
            raise ValueError("winget-upgrade takes no arguments")
        return ["winget", "upgrade", "--all", "--silent", *agree]
    if action == "service":
        if len(args) != 2 or args[0] not in ("start", "stop", "restart", "status") or not _SERVICE.match(args[1]):
            raise ValueError("service needs start, stop, restart or status, and a service name")
        verb, name = args
        script = {"start": f"Start-Service -Name '{name}'", "stop": f"Stop-Service -Name '{name}'",
                  "restart": f"Restart-Service -Name '{name}'",
                  "status": f"Get-Service -Name '{name}' | Format-List Name,Status,StartType"}[verb]
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
    if action == "eventlog":
        log = _LOGS.get((args[0] if args else "system").lower())
        lines = args[1] if len(args) > 1 else "40"
        if not log or not lines.isdigit() or not 1 <= int(lines) <= 500 or len(args) > 2:
            raise ValueError("eventlog takes system, application or setup, and up to 500 lines")
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                f"Get-WinEvent -LogName {log} -MaxEvents {int(lines)} | "
                "Format-Table -AutoSize -Wrap TimeCreated,LevelDisplayName,ProviderName,Message"]
    if action == "firewall-status":
        if args:
            raise ValueError("firewall-status takes no arguments")
        return ["netsh", "advfirewall", "show", "allprofiles", "state"]
    if action == "firewall-tailscale":
        if len(args) != 1 or not args[0].isdigit() or not 1 <= int(args[0]) <= 65535:
            raise ValueError("firewall-tailscale needs one port number")
        port = int(args[0])
        name = f"Nova port {port} (Tailscale only)"
        return ["cmd", "/d", "/c",
                f'netsh advfirewall firewall delete rule name="{name}" >nul 2>&1 & '
                f'netsh advfirewall firewall add rule name="{name}" dir=in action=allow protocol=TCP '
                f"localport={port} remoteip={_TAILSCALE}"]
    if action == "repair":
        if args:
            raise ValueError("repair takes no arguments")
        return ["sfc", "/scannow"]
    raise ValueError(f"{action} isn't an administrator action")


def _quoted(line: list[str]) -> str:
    """One command line for cmd.exe. Every argument was checked above, so only spaces and
    the quotes the firewall action adds itself can occur."""
    return " ".join(a if a.replace("-", "").replace("/", "").replace(".", "").replace("_", "").isalnum()
                    else f'"{a}"' if '"' not in a else a for a in line)


# -- running elevated --------------------------------------------------------------------------
class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def _elevated(line: list[str], timeout: float) -> tuple[int | None, str]:
    """Run the line as administrator, its output into a file of Nova's. (exit code, output);
    exit None means the UAC prompt was declined."""
    folder = Path(tempfile.mkdtemp(prefix="nova-admin-"))
    out = folder / "out.txt"
    # cmd /c "<line> > out 2>&1": the elevated process can't hand its output back otherwise.
    parameters = f'/d /c "{_quoted(line)} > "{out}" 2>&1"'
    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00000400        # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_FLAG_NO_UI
    info.lpVerb, info.lpFile, info.lpParameters = "runas", "cmd.exe", parameters
    info.nShow = 0                              # SW_HIDE: the prompt is the only thing seen
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == _ERROR_CANCELLED:
            return None, ""
        return 1, f"Windows refused to start it (error {error})"
    try:
        if kernel32.WaitForSingleObject(info.hProcess, int(timeout * 1000)) != 0:
            return -1, ""
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    finally:
        kernel32.CloseHandle(info.hProcess)
    try:
        text = out.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    try:
        out.unlink(missing_ok=True)
        folder.rmdir()
    except OSError:
        pass
    return int(code.value), text


def _plain(line: list[str], timeout: float) -> tuple[int, str]:
    result = subprocess.run(line, capture_output=True, text=True, errors="replace", timeout=timeout,
                            stdin=subprocess.DEVNULL, creationflags=0x08000000)   # CREATE_NO_WINDOW
    return result.returncode, (result.stdout + result.stderr)


def _audit(entry: dict) -> None:
    entry["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    try:
        AUDIT.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
    except OSError:
        pass


def run(action: str, args: list[str], timeout: float = 1800) -> tuple[bool, str]:
    """Run one named action. The caller has already asked the user; for anything that
    changes the machine, Windows asks again. Returns (ok, what happened, briefly)."""
    from assistant import permissions

    if action not in DESCRIBE:
        return False, f"{action} isn't something I can do as administrator."
    if permissions.state("system_admin") == "off":
        return False, "System admin is switched off in my permissions (nova permissions ask system_admin)."
    try:
        line = command(action, args)
    except ValueError as exc:
        return False, f"I can't run that: {exc}."
    started = time.time()
    try:
        code, output = _plain(line, timeout) if action in READ_ONLY else _elevated(line, timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        _audit({"action": action, "args": args, "result": f"error {exc}"})
        return False, "That took too long and I stopped waiting for it." if isinstance(exc, subprocess.TimeoutExpired) \
            else f"It couldn't start: {exc}"
    outcome = "cancelled" if code is None else "timeout" if code == -1 else "ok" if code == 0 else f"exit {code}"
    _audit({"action": action, "args": args, "result": outcome, "seconds": round(time.time() - started, 1)})
    if code is None:
        return False, "The Windows prompt was declined, so nothing ran."
    if code == -1:
        return False, "That took too long and I stopped waiting for it."
    output = output.strip()
    last = " ".join(output.splitlines()[-3:])[:300]
    if code != 0:
        return False, f"It failed: {last or 'no reason given'}"
    return True, output[-3000:] if action in READ_ONLY else f"Done. {last}".strip()


def cli(argv: list[str]) -> int:
    """`nova root <action> [args]`: for a person at a terminal (or an agent the user asked);
    the UAC prompt still appears for anything that changes the machine."""
    if not argv:
        print("actions: " + ", ".join(sorted(DESCRIBE)))
        return 0
    ok, message = run(argv[0], argv[1:])
    print(message)
    return 0 if ok else 1
