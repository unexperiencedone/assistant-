"""Media keys. Windows has an interface that says what is playing (the media overlay's), but
Nova doesn't read it yet, so here it can press the keys and not see what they did."""

from __future__ import annotations

import ctypes
from typing import Any

# Virtual-key codes. The tap goes to whatever is playing, no focus needed.
KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2, "play": 0xB3, "pause": 0xB3,
        "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}


def players() -> list[str]:
    return []


def status(player: str) -> str:
    return ""


def now_playing(player: str = "") -> dict[str, Any] | None:
    return None


def pause_others(keep: str) -> list[str]:
    return []


def send(action: str, player: str = "") -> bool:
    """False when one player is named: a key can't be aimed."""
    from assistant import permissions

    if player or action not in KEYS or not permissions.allowed("media"):
        return False
    user32 = ctypes.windll.user32
    user32.keybd_event(KEYS[action], 0, 0, 0)
    user32.keybd_event(KEYS[action], 0, 0x0002, 0)
    return True


def volume(action: str) -> bool:
    """volume_up | volume_down | mute (a toggle). "mute_on" and "unmute" name a state, which
    a key can't: False."""
    return action in ("volume_up", "volume_down", "mute") and send(action)
