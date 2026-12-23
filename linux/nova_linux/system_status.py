"""How this laptop is doing, read straight from the kernel and the system services.

    battery   /sys/class/power_supply (what UPower reads), charging or not, and
              power-profiles-daemon's mode (balanced / power-saver / performance)
    network   NetworkManager through nmcli: connected or not, on which network
    disk      free space where your files are
    memory    /proc/meminfo, the way `free` counts it (available, not "free")
    load      /proc/loadavg against the core count, and the CPU temperature
    busiest   the programs using the most CPU over half a second, and the most memory,
              from /proc/<pid>/stat and statm: what `top` would show, without top

No model and no network: "why is my laptop slow" is answered by this file in under a
second, which is the cascade's whole point. On Windows it reports what it can't see.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

POWER = Path("/sys/class/power_supply")
THERMAL = Path("/sys/class/thermal")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def battery() -> dict[str, Any] | None:
    for supply in sorted(POWER.glob("BAT*")):
        capacity = _read(supply / "capacity")
        if not capacity.isdigit():
            continue
        found: dict[str, Any] = {"percent": int(capacity), "status": _read(supply / "status") or "Unknown"}
        energy, power = _read(supply / "energy_now"), _read(supply / "power_now")
        if energy.isdigit() and power.isdigit() and int(power) > 0 and found["status"] == "Discharging":
            found["hours_left"] = round(int(energy) / int(power), 1)
        on_ac = any(_read(p / "online") == "1" for p in POWER.glob("AC*")) or \
            any(_read(p / "online") == "1" for p in POWER.glob("ACAD*"))
        found["plugged_in"] = on_ac
        try:
            found["profile"] = subprocess.run(["powerprofilesctl", "get"], capture_output=True, text=True,
                                              timeout=2).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
        return found
    return None


def network() -> dict[str, Any]:
    try:
        state = subprocess.run(["nmcli", "-t", "-f", "STATE,CONNECTIVITY", "general"], capture_output=True,
                               text=True, timeout=3).stdout.strip()
        active = subprocess.run(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"],
                                capture_output=True, text=True, timeout=3).stdout.splitlines()
    except (OSError, subprocess.TimeoutExpired):
        return {}
    connected, _, connectivity = state.partition(":")
    names = []
    for line in active:
        parts = line.rsplit(":", 2)
        if len(parts) == 3 and parts[1] not in ("loopback", "bridge") and not parts[2].startswith(("docker", "veth", "lo")):
            names.append({"name": parts[0], "type": parts[1].replace("802-11-wireless", "wifi").replace("802-3-ethernet", "ethernet")})
    return {"state": connected, "connectivity": connectivity, "connections": names}


def disk(path: Path | None = None) -> dict[str, Any]:
    usage = shutil.disk_usage(path or Path.home())
    return {"free_gb": round(usage.free / 1e9, 1), "total_gb": round(usage.total / 1e9, 1),
            "used_percent": round(100 * usage.used / usage.total)}


def memory() -> dict[str, Any]:
    values = {}
    for line in _read(Path("/proc/meminfo")).splitlines():
        key, _, rest = line.partition(":")
        if rest.strip().split():
            values[key] = int(rest.split()[0]) * 1024
    total, available = values.get("MemTotal", 0), values.get("MemAvailable", 0)
    if not total:
        return {}
    return {"total_gb": round(total / 1e9, 1), "available_gb": round(available / 1e9, 1),
            "used_percent": round(100 * (total - available) / total),
            "swap_used_gb": round((values.get("SwapTotal", 0) - values.get("SwapFree", 0)) / 1e9, 1)}


def load() -> dict[str, Any]:
    parts = _read(Path("/proc/loadavg")).split()
    cores = os.cpu_count() or 1
    found: dict[str, Any] = {"cores": cores}
    if parts:
        found["load_1min"] = float(parts[0])
        found["busy_percent"] = min(100, round(100 * float(parts[0]) / cores))
    temps = []
    for zone in THERMAL.glob("thermal_zone*"):
        kind = _read(zone / "type")
        value = _read(zone / "temp")
        if value.lstrip("-").isdigit() and any(k in kind.lower() for k in ("x86_pkg", "cpu", "acpitz", "tcpu")):
            temps.append(int(value) / 1000)
    if temps:
        found["cpu_temp_c"] = round(max(temps))
    return found


def _process_times() -> dict[int, tuple[str, int, int]]:
    """pid -> (name, cpu ticks so far, resident bytes)."""
    page = os.sysconf("SC_PAGE_SIZE")
    found = {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            with open(f"/proc/{entry.name}/stat", encoding="utf-8") as handle:
                stat = handle.read()
            with open(f"/proc/{entry.name}/statm", encoding="utf-8") as handle:
                resident = int(handle.read().split()[1]) * page
        except (OSError, IndexError, ValueError):
            continue
        name = stat[stat.find("(") + 1:stat.rfind(")")]
        fields = stat[stat.rfind(")") + 2:].split()
        try:
            found[int(entry.name)] = (name, int(fields[11]) + int(fields[12]), resident)
        except (IndexError, ValueError):
            continue
    return found


def busiest(sample_seconds: float = 0.5, limit: int = 5) -> dict[str, list[dict[str, Any]]]:
    """The programs using the most CPU right now and the most memory, grouped by name
    (Chrome is forty processes; it is one program to the person asking)."""
    first = _process_times()
    time.sleep(sample_seconds)
    second = _process_times()
    ticks = os.sysconf("SC_CLK_TCK")
    cpu: dict[str, float] = {}
    mem: dict[str, int] = {}
    for pid, (name, total, resident) in second.items():
        if pid in first:
            cpu[name] = cpu.get(name, 0.0) + max(0, total - first[pid][1]) / ticks / sample_seconds * 100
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
    if load_.get("cpu_temp_c", 0) >= 85:
        lines.append(f"It's running hot, {load_['cpu_temp_c']} degrees.")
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
        calm = f"Everything looks fine: the processor is at {load_.get('busy_percent', 0)} percent and memory at " \
               f"{mem.get('used_percent', 0)} percent."
        lines.insert(0, calm)
    return " ".join(lines[:4])
