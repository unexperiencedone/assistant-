"""What Nova may do on this machine, in one place, decided by the owner.

Each capability that reads something personal or acts outside Nova's own window has a
named permission with three states:

    on    allowed without asking
    ask   allowed only after the owner says yes to that specific use (system_admin)
    off   never; the code that would do it returns nothing

Checked at the point of use (the clipboard probe, the keyboard, the screenshot...), so no
model, prompt or automation can route around it. Changed only by the owner: by voice
("stop reading my clipboard"), on the command line (`nova permissions ...`), or by editing
data/permissions.json. There is deliberately no tool that lets a model change one, for the
same reason there is no tool that approves a draft.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path

from . import host
from .paths import APP_DIR

FILE = APP_DIR / "data" / "permissions.json"
STATES = ("on", "ask", "off")


@dataclass(frozen=True)
class Capability:
    name: str
    default: str
    what: str


CAPABILITIES = {c.name: c for c in (
    Capability("window_titles", "on", "see which app and window is in front (activity history)"),
    Capability("clipboard", "on", "read what you copy (AfterThought); password-manager copies are never read"),
    Capability("screen_text", "on", "read the text of the window in front (AfterThought, the Ctrl+Alt+H overlay)"),
    Capability("screenshots", "on", "take a still of a screen (the overlay) and record the screen when asked"),
    Capability("keyboard", "on", "press keys and type into other apps (automations)"),
    Capability("app_control", "on", "click buttons and read controls in other apps (automations)"),
    Capability("notifications", "on", "read the notifications apps show (\"what did I miss\"), minus excluded apps"),
    Capability("system_monitor", "on", "read battery, network, disk and which programs are busy"),
    Capability("media", "on", "see and control what is playing (Spotify, Chrome)"),
    Capability("system_admin", "ask", "run named administrator tasks (install software, restart a service), "
                                      f"each confirmed {host.about.ADMIN_CONFIRM}"),
)}

_lock = threading.Lock()
_cache: dict[str, object] = {"mtime": None, "states": {}}


def _load() -> dict[str, str]:
    try:
        mtime = FILE.stat().st_mtime
    except OSError:
        mtime = None
    with _lock:
        if mtime == _cache["mtime"]:
            return dict(_cache["states"])   # type: ignore[arg-type]
        states: dict[str, str] = {}
        if mtime is not None:
            try:
                raw = json.loads(FILE.read_text(encoding="utf-8"))
                states = {k: v for k, v in raw.items() if k in CAPABILITIES and v in STATES}
            except (OSError, ValueError):
                states = {}
        _cache["mtime"], _cache["states"] = mtime, states
        return dict(states)


def state(name: str) -> str:
    cap = CAPABILITIES.get(name)
    if cap is None:
        return "off"
    found = _load().get(name, cap.default)
    if name == "system_admin" and found == "on":
        return "ask"   # root is never "on": the password dialog asks every time anyway
    return found


def allowed(name: str) -> bool:
    """True if the capability may be used without asking."""
    return state(name) == "on"


def set_state(name: str, value: str) -> str:
    if name not in CAPABILITIES:
        raise KeyError(f"no permission called {name!r}; known: {', '.join(CAPABILITIES)}")
    if value not in STATES:
        raise ValueError(f"state must be one of {', '.join(STATES)}")
    states = _load()
    states[name] = value
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(states, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(FILE)
    return state(name)


def table() -> list[tuple[str, str, str]]:
    return [(c.name, state(c.name), c.what) for c in CAPABILITIES.values()]


def main(argv: list[str]) -> int:
    """nova permissions [list] | on|ask|off <name>"""
    if not argv or argv[0] == "list":
        width = max(len(n) for n in CAPABILITIES)
        for name, current, what in table():
            print(f"{name.ljust(width)}  {current.ljust(3)}  {what}")
        print(f"\n{FILE}")
        return 0
    verb = {"grant": "on", "allow": "on", "deny": "off", "revoke": "off"}.get(argv[0], argv[0])
    if verb in STATES and len(argv) == 2:
        try:
            print(f"{argv[1]}: {set_state(argv[1], verb)}")
            return 0
        except (KeyError, ValueError) as error:
            print(error)
            return 2
    print("usage: nova permissions [list] | on|ask|off <name>")
    return 2
