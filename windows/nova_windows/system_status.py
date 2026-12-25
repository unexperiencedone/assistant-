"""How this laptop is doing, on Windows: the same report as linux/nova_linux/system_status.py.

    battery   GetSystemPowerStatus: percent, charging, plugged in, time left
    network   which adapters are up and whether the internet answers (psutil + a socket)
    disk      free space where your files are
    memory    GlobalMemoryStatusEx (available, not "free")
    load      CPU use over a short sample, against the core count
    busiest   the programs using the most CPU over half a second, and the most memory,
              grouped by program (Chrome is forty processes; it is one program)

No model and no network beyond one connect: "why is my laptop slow" is answered here.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import socket
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any


class _PowerStatus(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def battery() -> dict[str, Any] | None:
    status = _PowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return None
    if status.BatteryFlag == 128 or status.BatteryLifePercent == 255:   # no battery, or unknown
        return None
    plugged = status.ACLineStatus == 1
    charging = bool(status.BatteryFlag & 8)
    found: dict[str, Any] = {"percent": int(status.BatteryLifePercent),
                             "status": "Charging" if charging else ("Full" if plugged else "Discharging"),
                             "plugged_in": plugged}
    if not plugged and status.BatteryLifeTime not in (0xFFFFFFFF, 0):
        found["hours_left"] = round(status.BatteryLifeTime / 3600, 1)
    if status.SystemStatusFlag == 1:
        found["profile"] = "power-saver"   # battery saver is on
    return found


def _online(host: str = "1.1.1.1", port: int = 53, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def network() -> dict[str, Any]:
    try:
        import psutil
    except ImportError:
        return {"state": "connected" if _online() else "disconnected", "connections": []}
    names = []
    try:
        for name, stats in psutil.net_if_stats().items():
            lowered = name.lower()
            if not stats.isup or "loopback" in lowered or lowered.startswith(("vethernet", "vmware", "virtualbox")):
                continue
            kind = "wifi" if ("wi-fi" in lowered or "wlan" in lowered or "wireless" in lowered) else (
                "ethernet" if "ethernet" in lowered else "other")
            names.append({"name": name, "type": kind})
    except Exception:
        pass
    online = _online()
    return {"state": "connected" if online else "disconnected",
            "connectivity": "full" if online else "none", "connections": names}


def disk(path: Path | None = None) -> dict[str, Any]:
    usage = shutil.disk_usage(path or Path.home())
    return {"free_gb": round(usage.free / 1e9, 1), "total_gb": round(usage.total / 1e9, 1),
            "used_percent": round(100 * usage.used / usage.total)}


def memory() -> dict[str, Any]:
    status = _MemoryStatus()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) or not status.ullTotalPhys:
        return {}
    total, available = status.ullTotalPhys, status.ullAvailPhys
    paged = max(0, (status.ullTotalPageFile - status.ullAvailPageFile) - (total - available))
    return {"total_gb": round(total / 1e9, 1), "available_gb": round(available / 1e9, 1),
            "used_percent": round(100 * (total - available) / total), "swap_used_gb": round(paged / 1e9, 1)}


def _cpu_times() -> tuple[int, int]:
    """(idle, total) 100-ns ticks since boot, from GetSystemTimes."""
    idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
    ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))

    def value(ft) -> int:
        return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

    return value(idle), value(kernel) + value(user)   # kernel time includes idle


def load(sample_seconds: float = 0.3) -> dict[str, Any]:
    cores = os.cpu_count() or 1
    idle1, total1 = _cpu_times()
    time.sleep(sample_seconds)
    idle2, total2 = _cpu_times()
    busy = 0
    if total2 > total1:
        busy = round(100 * (1 - (idle2 - idle1) / (total2 - total1)))
    found: dict[str, Any] = {"cores": cores, "busy_percent": max(0, min(100, busy)),
                             "load_1min": round(busy / 100 * cores, 2)}
    return found


class _UnicodeString(ctypes.Structure):
    _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]


class _ProcessInfo(ctypes.Structure):
    """The head of SYSTEM_PROCESS_INFORMATION, as far as the working set."""
    _fields_ = [("NextEntryOffset", wintypes.ULONG), ("NumberOfThreads", wintypes.ULONG),
                ("WorkingSetPrivateSize", ctypes.c_longlong), ("HardFaultCount", wintypes.ULONG),
                ("NumberOfThreadsHighWatermark", wintypes.ULONG), ("CycleTime", ctypes.c_ulonglong),
                ("CreateTime", ctypes.c_longlong), ("UserTime", ctypes.c_longlong), ("KernelTime", ctypes.c_longlong),
                ("ImageName", _UnicodeString), ("BasePriority", ctypes.c_long), ("UniqueProcessId", ctypes.c_void_p),
                ("InheritedFromUniqueProcessId", ctypes.c_void_p), ("HandleCount", wintypes.ULONG),
                ("SessionId", wintypes.ULONG), ("UniqueProcessKey", ctypes.c_void_p), ("PeakVirtualSize", ctypes.c_size_t),
                ("VirtualSize", ctypes.c_size_t), ("PageFaultCount", wintypes.ULONG), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t)]


def _process_times() -> dict[int, tuple[str, int, int]]:
    """pid -> (name, CPU time in 100-ns ticks, working set bytes), for every process, from
    one NtQuerySystemInformation call: opening each process (psutil's way) took 6.5 s here."""
    ntdll = ctypes.WinDLL("ntdll")
    size = ctypes.c_ulong(1 << 20)
    for _ in range(6):
        buffer = ctypes.create_string_buffer(size.value)
        status = ntdll.NtQuerySystemInformation(5, buffer, size, ctypes.byref(size))   # SystemProcessInformation
        if status == 0:
            break
        if status & 0xFFFFFFFF != 0xC0000004:   # anything but STATUS_INFO_LENGTH_MISMATCH
            return {}
        size = ctypes.c_ulong(size.value + (1 << 16))
    else:
        return {}
    found: dict[int, tuple[str, int, int]] = {}
    base = ctypes.addressof(buffer)
    offset = 0
    while True:
        info = _ProcessInfo.from_address(base + offset)
        pid = int(info.UniqueProcessId or 0)
        name = ctypes.wstring_at(info.ImageName.Buffer, info.ImageName.Length // 2) if info.ImageName.Buffer else ""
        if pid not in (0, 4) and name:   # System Idle Process, System
            found[pid] = (name.removesuffix(".exe"), info.UserTime + info.KernelTime, int(info.WorkingSetSize))
        if not info.NextEntryOffset:
            break
        offset += info.NextEntryOffset
    return found


def busiest(sample_seconds: float = 0.5, limit: int = 5) -> dict[str, list[dict[str, Any]]]:
    """The programs using the most CPU over the sample and the most memory, grouped by name."""
    first = _process_times()
    time.sleep(sample_seconds)
    second = _process_times()
    cpu: dict[str, float] = {}
    mem: dict[str, int] = {}
    for pid, (name, total, resident) in second.items():
        if pid in first and first[pid][0] == name:
            used = max(0, total - first[pid][1]) / 1e7   # 100-ns ticks -> seconds
            cpu[name] = cpu.get(name, 0.0) + used / sample_seconds * 100
        mem[name] = mem.get(name, 0) + resident
    top_cpu = sorted(cpu.items(), key=lambda kv: -kv[1])[:limit]
    top_mem = sorted(mem.items(), key=lambda kv: -kv[1])[:limit]
    return {"cpu": [{"name": n, "percent_of_one_core": round(v)} for n, v in top_cpu if v >= 1],
            "memory": [{"name": n, "gb": round(v / 1e9, 2)} for n, v in top_mem]}


def report(include_processes: bool = True) -> dict[str, Any]:
    from assistant import permissions

    if not permissions.allowed("system_monitor"):
        return {"error": "system monitoring is switched off in Nova's permissions"}
    found: dict[str, Any] = {"battery": battery(), "network": network(), "disk": disk(),
                             "memory": memory(), "load": load()}
    if include_processes:
        found["busiest"] = busiest()
    return found


def spoken(found: dict[str, Any]) -> str:
    """Two or three sentences a person would say about it, worst news first."""
    if found.get("error"):
        return found["error"] + "."
    lines = []
    load_ = found.get("load") or {}
    mem = found.get("memory") or {}
    busy = (found.get("busiest") or {}).get("cpu") or []
    heavy = (found.get("busiest") or {}).get("memory") or []
    if load_.get("busy_percent", 0) >= 70 and busy:
        lines.append(f"The processor is busy, about {load_['busy_percent']} percent, mostly {busy[0]['name']}.")
    if mem.get("used_percent", 0) >= 85 and heavy:
        lines.append(f"Memory is nearly full, {mem['used_percent']} percent used; {heavy[0]['name']} "
                     f"is holding {heavy[0]['gb']} gigabytes.")
    bat = found.get("battery")
    if bat:
        state = "charging" if bat["status"] == "Charging" else ("plugged in" if bat.get("plugged_in") else "on battery")
        extra = f", about {bat['hours_left']} hours left" if bat.get("hours_left") else ""
        lines.append(f"Battery is at {bat['percent']} percent, {state}{extra}.")
    disk_ = found.get("disk") or {}
    if disk_ and disk_.get("free_gb", 99) < 10:
        lines.append(f"Disk space is low: {disk_['free_gb']} gigabytes free.")
    net = found.get("network") or {}
    if net and net.get("state") != "connected":
        lines.append("You're offline.")
    if not lines or (len(lines) == 1 and lines[0].startswith("Battery")):
        lines.insert(0, f"Everything looks fine: the processor is at {load_.get('busy_percent', 0)} percent and "
                        f"memory at {mem.get('used_percent', 0)} percent.")
    return " ".join(lines[:4])
