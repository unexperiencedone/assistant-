"""What Nova does on Linux (Ubuntu, GNOME on Wayland), and how. "yes", "partly" or "no".

host.has() reads this, so a "no" here also switches the feature off in the shared code.
assistant/platforms.py has the names shown to people; tests/test_platforms.py checks that
both systems answer for every one of them.
"""

from __future__ import annotations

from assistant.platforms import Feature

FEATURES = {
    "voice_in": Feature("yes", "PipeWire (`pw-record`), Whisper on the CPU"),
    "voice_id": Feature("yes", "the same code on both"),
    "voice_out": Feature("yes", "Piper underneath (speech-dispatcher if Piper is missing)"),
    "barge_in": Feature("yes", "PipeWire's echo-cancelled microphone"),
    "microphone_choice": Feature("yes", "listens to each input and picks one that hears something"),
    "open_things": Feature("yes", "`.desktop` entries, `gio`"),
    "index": Feature("yes", "the same index on both"),
    "instant_index": Feature("yes", "inotify on Downloads, Desktop and Documents"),
    "reveal": Feature("yes", "Files"),
    "settings_pages": Feature("yes", "GNOME Settings"),
    "app_control": Feature("yes", "AT-SPI and Nova's GNOME Shell extension; Chrome, VS Code and Spotify must be started with accessibility on"),
    "window_commands": Feature("yes", "Nova's GNOME Shell extension"),
    "keep_front": Feature("yes", "Nova's GNOME Shell extension"),
    "pointing": Feature("yes", "drawn by the GNOME Shell extension"),
    "web_control": Feature("yes", "starts Chrome if it is closed"),
    "media_keys": Feature("yes", "MPRIS, to the player you name"),
    "now_playing": Feature("yes", "MPRIS"),
    "pause_others": Feature("yes", "MPRIS"),
    "volume": Feature("yes", "`wpctl`"),
    "spotify_song": Feature("yes", "types into Spotify's search box"),
    "youtube_song": Feature("yes", "through Chrome"),
    "canvas": Feature("yes", "WebKitGTK window, or a browser"),
    "tray": Feature("yes", "StatusNotifierItem"),
    "hotkeys": Feature("yes", "GNOME custom shortcuts, which also give Ctrl+Alt+M"),
    "widgets": Feature("yes", "dragged and resized through GNOME, places remembered"),
    "release_hidden": Feature("yes", "ends its WebKit process"),
    "overlay": Feature("yes", "selection from AT-SPI"),
    "screen_recording": Feature("partly", "GNOME's own recorder: picture only, no sound"),
    "activity": Feature("yes", "told the moment the window changes"),
    "project_in_front": Feature("yes", "the shell's folder, the port's program"),
    "notifications": Feature("yes", "watched on D-Bus"),
    "laptop_health": Feature("yes", "`/proc`, `/sys`, NetworkManager"),
    "terminal": Feature("yes", "one bash session, every command checked"),
    "system_admin": Feature("yes", "named actions through polkit, audited"),
    "autostart": Feature("yes", "systemd user service"),
    "watch_jobs": Feature("yes", "a light poll, and inotify"),
    "word": Feature("yes", "python-docx, opened in LibreOffice Writer"),
    "clipboard_write": Feature("yes", "Nova's GNOME Shell extension"),
    "brains": Feature("yes", "the same code on both"),
    "shared": Feature("yes", "the same code on both"),
    "phone": Feature("yes", "over Tailscale"),
    "publishing": Feature("yes", "the same code on both"),
    "antigravity_prompt": Feature("partly", "needs the `antigravity` launcher; not run on Linux yet"),
    "claude_app": Feature("yes", "through its window"),
    "packaged": Feature("yes", "`Nova-Setup.deb` with a setup window, or `Nova-Linux.tar.gz` with `install.sh`"),
}
