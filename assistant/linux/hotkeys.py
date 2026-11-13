"""Nova's global shortcuts as GNOME custom keyboard shortcuts.

On Windows, RegisterHotKey let Nova own Ctrl+Alt+N and Ctrl+Alt+H itself. Wayland lets
no app grab a key system-wide, by design. GNOME's own custom shortcuts can, and they run
a command, so each Nova shortcut is a shortcut in Settings > Keyboard that POSTs to Nova's
local server with the shared secret read from data/nova_token at that moment (rotating
the token never leaves a stale copy in dconf).

That route has one property the overlay depends on: GNOME runs the command without
moving focus, so when Nova reads "the app you were in" it really is that app.

They show up in Settings > Keyboard > Custom Shortcuts as "Nova: ...", where they can be
changed or removed like any other.
"""

from __future__ import annotations

import ast
import shlex
import subprocess
from pathlib import Path

SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM = "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding"
BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"

_GNOME_MODS = {"ctrl": "<Control>", "control": "<Control>", "alt": "<Alt>", "shift": "<Shift>",
               "win": "<Super>", "super": "<Super>", "meta": "<Super>"}


def accelerator(combo: str) -> str:
    """'ctrl+alt+n' -> '<Control><Alt>n'."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        raise ValueError("empty hotkey")
    mods = ""
    for part in parts[:-1]:
        if part not in _GNOME_MODS:
            raise ValueError(f"unknown modifier '{part}'")
        mods += _GNOME_MODS[part]
    key = parts[-1]
    if key == "space":
        key = "space"
    elif key.startswith("f") and key[1:].isdigit():
        key = key.upper()
    elif len(key) != 1:
        raise ValueError(f"unsupported key '{key}'")
    return mods + key


def command(endpoint: str, port: int, token_file: Path) -> str:
    """A shell command that POSTs to Nova with the current token, silently."""
    token = shlex.quote(str(token_file))
    url = shlex.quote(f"http://127.0.0.1:{port}{endpoint}")
    inner = f'curl -s -m 3 -X POST -H "X-Nova-Token: $(cat {token} 2>/dev/null)" {url} >/dev/null'
    return f"sh -c {shlex.quote(inner)}"


def _get(schema: str, key: str, path: str = "") -> str:
    target = f"{schema}:{path}" if path else schema
    out = subprocess.run(["gsettings", "get", target, key], capture_output=True, text=True, timeout=5)
    return out.stdout.strip()


def _set(schema: str, key: str, value: str, path: str = "") -> bool:
    target = f"{schema}:{path}" if path else schema
    return subprocess.run(["gsettings", "set", target, key, value], capture_output=True, timeout=5).returncode == 0


def _paths() -> list[str]:
    raw = _get(SCHEMA, "custom-keybindings")
    if raw.startswith("@as"):
        raw = raw[3:].strip()
    try:
        return list(ast.literal_eval(raw or "[]"))
    except (ValueError, SyntaxError):
        return []


def register(slot: str, label: str, combo: str, cmd: str) -> tuple[bool, str]:
    """Create or update the custom shortcut `nova-<slot>`. Idempotent: cheap to call at every start."""
    try:
        binding = accelerator(combo)
    except ValueError as error:
        return False, str(error)
    path = f"{BASE}nova-{slot}/"
    try:
        current = (_get(CUSTOM, "binding", path), _get(CUSTOM, "command", path), _get(CUSTOM, "name", path))
        wanted = (repr(binding), repr(cmd), repr(label))
        if current != wanted:
            _set(CUSTOM, "name", repr(label), path)
            _set(CUSTOM, "command", repr(cmd), path)
            _set(CUSTOM, "binding", repr(binding), path)
        paths = _paths()
        if path not in paths:
            _set(SCHEMA, "custom-keybindings", repr(paths + [path]))
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"gsettings failed: {error}"
    return True, binding


def unregister(slot: str) -> bool:
    path = f"{BASE}nova-{slot}/"
    paths = _paths()
    if path in paths:
        return _set(SCHEMA, "custom-keybindings", repr([p for p in paths if p != path]))
    return True


def registered() -> list[str]:
    return [p for p in _paths() if "/nova-" in p]


def install(settings, port: int, token_file: Path) -> list[str]:
    """Register the shortcuts from [ui]; returns what to tell the user."""
    notes = []
    ui = settings.ui
    for slot, label, combo, endpoint in (
            ("show", "Nova: show or hide the canvas", getattr(ui, "hotkey", ""), "/api/toggle"),
            ("overlay", "Nova: ask about this screen", getattr(ui, "overlay_hotkey", ""), "/api/summon"),
            # Widgets mode: the mini monitor in and out of the way of what you're working on.
            ("monitor", "Nova: show or hide the monitor", getattr(ui, "monitor_hotkey", ""), "/api/window/monitor")):
        if not combo:
            unregister(slot)
            continue
        ok, detail = register(slot, label, combo, command(endpoint, port, token_file))
        notes.append(f"{combo}: {'ready' if ok else 'not registered (' + detail + ')'}")
    return notes
