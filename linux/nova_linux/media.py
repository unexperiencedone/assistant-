"""Media control through MPRIS, the D-Bus interface Spotify, Chrome, Firefox and every
GNOME player implement, and volume through PipeWire's wpctl.

On Windows a media key was a virtual-key tap that went to whatever was playing. MPRIS is
better than a keypress: it names the player, says whether it is playing, and tells you
what the track is, so "what's playing" is an answer rather than a window title guess.
"""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

from . import bus

PREFIX = "org.mpris.MediaPlayer2."
PATH = "/org/mpris/MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
METHODS = {"play_pause": "PlayPause", "next": "Next", "previous": "Previous", "stop": "Stop",
           "play": "Play", "pause": "Pause"}


def players() -> list[str]:
    """Bus names of every MPRIS player, the one playing first, then Spotify, then the rest."""
    found = [n for n in bus.names() if n.startswith(PREFIX)]

    def rank(name: str) -> tuple[int, int]:
        playing = status(name) == "Playing"
        return (0 if playing else 1, 0 if "spotify" in name.lower() else 1)

    return sorted(found, key=rank)


def status(player: str) -> str:
    try:
        return str(bus.get_property(player, PATH, PLAYER, "PlaybackStatus", 800))
    except bus.BusError:
        return ""


def send(action: str, player: str = "") -> bool:
    """play_pause | next | previous | stop | play | pause, to the best player. Volume keys
    go to the default speaker instead."""
    from assistant import permissions

    if not permissions.allowed("media"):
        return False
    if action in ("volume_up", "volume_down", "mute"):
        return volume(action)
    method = METHODS.get(action)
    if not method:
        return False
    for name in ([player] if player else players()):
        try:
            bus.call(name, PATH, PLAYER, method, timeout_ms=1500)
            return True
        except bus.BusError:
            continue
    return False


def now_playing(player: str = "") -> dict[str, Any] | None:
    """{player, status, title, artist, album} for what is playing, or None."""
    from assistant import permissions

    if not permissions.allowed("media"):
        return None
    for name in ([player] if player else players()):
        try:
            meta = bus.get_property(name, PATH, PLAYER, "Metadata", 800) or {}
        except bus.BusError:
            continue
        title = str(meta.get("xesam:title", "") or "")
        if not title:
            continue
        artists = meta.get("xesam:artist") or []
        return {"player": name[len(PREFIX):], "status": status(name), "title": title,
                "artist": ", ".join(str(a) for a in artists) if isinstance(artists, (list, tuple)) else str(artists),
                "album": str(meta.get("xesam:album", "") or "")}
    return None


def open_uri(uri: str, player_hint: str = "spotify") -> bool:
    """Hand a URI (spotify:track:...) to a running player that understands it."""
    for name in players():
        if player_hint and player_hint not in name.lower():
            continue
        try:
            bus.call(name, PATH, PLAYER, "OpenUri", "s", (uri,), 2000)
            return True
        except bus.BusError:
            continue
    return False


def pause_others(keep: str) -> list[str]:
    """Pause every player that is playing except the one `keep` names ("spotify", or
    "chromium" for YouTube and YT Music in Chrome). Two songs at once is never wanted:
    playing on YouTube stops Spotify, and the other way round (owner, 2026-11-14)."""
    from assistant import permissions

    if not permissions.allowed("media"):
        return []
    paused = []
    for name in players():
        if keep and keep.lower() in name.lower():
            continue
        try:
            if status(name).lower() != "playing":
                continue
            bus.call(name, PATH, PLAYER, "Pause", timeout_ms=1500)
            paused.append(name)
        except bus.BusError:
            continue
    return paused


def volume(action: str, step: str = "5%") -> bool:
    if not shutil.which("wpctl"):
        return False
    args = {"volume_up": ["set-volume", "-l", "1.5", "@DEFAULT_AUDIO_SINK@", f"{step}+"],
            "volume_down": ["set-volume", "@DEFAULT_AUDIO_SINK@", f"{step}-"],
            "mute": ["set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],   # the media key: a toggle
            # Said in words, "mute" and "unmute" mean one state each (assistant/commands).
            "mute_on": ["set-mute", "@DEFAULT_AUDIO_SINK@", "1"],
            "unmute": ["set-mute", "@DEFAULT_AUDIO_SINK@", "0"]}.get(action)
    if not args:
        return False
    try:
        return subprocess.run(["wpctl", *args], capture_output=True, timeout=3).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
