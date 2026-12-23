"""What works on Linux and what works on Windows, side by side: `nova features`, and the
tables in docs/platforms.md (`nova features --markdown`).

Each system answers for itself in its own features.py; this has the shared names and
draws the table.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Feature:
    status: str     # "yes", "partly" or "no"
    how: str        # what does it, or what happens instead

    @property
    def works(self) -> bool:
        return self.status != "no"


TITLES = {
    "Voice": {
        "voice_in": "Wake word, listening and speech-to-text",
        "voice_id": "Hearing only the owner's voice, once enrolled",
        "voice_out": "Speaking: Fish in the cloud, a local voice when it can't",
        "barge_in": "Talking over Nova to interrupt it",
        "microphone_choice": "Skipping a dead microphone for a live one",
    },
    "Apps and files": {
        "open_things": "Opening apps, files, folders and links by name",
        "index": "Finding files, folders and duplicates",
        "instant_index": "A new download findable the moment it lands",
        "reveal": "Showing a file in its folder",
        "settings_pages": "Opening a settings page by name",
    },
    "Controlling apps": {
        "app_control": "Clicking, typing and reading in apps by control name",
        "window_commands": '"Close Spotify", "switch to VS Code" without a model',
        "keep_front": "Giving your window back after a background automation",
        "pointing": '"Where is the share button?": a ring drawn round it',
        "web_control": "Working in your own Chrome through Nova's extension",
    },
    "Media": {
        "media_keys": "Play, pause, next, previous",
        "now_playing": "Knowing what is playing, and checking it really started",
        "pause_others": "Pausing the other players before starting one",
        "volume": '"Louder", "mute" without a model',
        "spotify_song": '"Play <song> on Spotify"',
        "youtube_song": '"Play <song>" on YouTube or YouTube Music',
    },
    "Screen": {
        "canvas": "The canvas (Now, Work, Studio, You)",
        "tray": "Tray icon with status and menu",
        "hotkeys": "Ctrl+Alt+N and Ctrl+Alt+H",
        "widgets": "Floating button, task panel and mini monitor",
        "release_hidden": "Giving back a hidden window's memory (about 200 MB each)",
        "overlay": "Ctrl+Alt+H over any app, with your selection",
        "screen_recording": "Recording the screen",
    },
    "Memory": {
        "activity": "Activity history, AfterThought, clipboard memory",
        "project_in_front": "Counting hours for a project open in a terminal, or served locally",
        "notifications": '"What did I miss?" from desktop notifications',
    },
    "System": {
        "laptop_health": '"Why is my laptop slow?", battery, busiest programs',
        "terminal": "The free brains working in a checked terminal",
        "system_admin": "Administrator tasks behind the system's password dialog",
        "autostart": "Starting at login",
        "watch_jobs": "Saying when a job in another app is done",
    },
    "Writing and brains": {
        "word": "Word documents",
        "clipboard_write": "Copying a social post for you to paste",
        "brains": "Claude, Antigravity, NVIDIA, Groq and OpenRouter",
        "shared": "Schedule, reminders, goals, briefings, research, mail, history, journal, usage, talk modes",
        "phone": "The canvas on a phone, and phone control",
        "publishing": "GitHub, LinkedIn, Instagram and YouTube, after your yes",
        "antigravity_prompt": '"Open <folder> in Antigravity and ask it to ..."',
        "claude_app": '"Ask the Claude app to ..."',
    },
    "Installing": {
        "packaged": "A download that installs itself",
    },
}


def _columns() -> dict[str, dict[str, Feature]]:
    """Each system whose folder is in this copy: both in a checkout, one in a download."""
    from . import host

    return {host.NAMES[s]: host.module("features", s).FEATURES for s in ("linux", "windows") if host.installed(s)}


def table() -> str:
    """For a terminal."""
    columns = _columns()
    lines = ["".join(f"{name:<9}" for name in columns)]
    for group, titles in TITLES.items():
        lines += ["", group]
        lines += ["".join(f"{found[key].status:<9}" for found in columns.values()) + title
                  for key, title in titles.items()]
    return "\n".join(lines + ["", "How each one works, and what happens instead: docs/platforms.md"])


def markdown() -> str:
    columns = _columns()
    lines: list[str] = []
    for group, titles in TITLES.items():
        lines += [f"### {group}", "", f"| Feature | {' | '.join(columns)} |", "|:--" * (len(columns) + 1) + "|"]
        lines += [f"| {title} | " + " | ".join(f"**{f[key].status}**: {f[key].how}" for f in columns.values()) + " |"
                  for key, title in titles.items()]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
