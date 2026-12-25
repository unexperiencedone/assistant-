"""What Nova does on Windows 10 and 11, and how. "yes", "partly" or "no".

Written from what was used on a real Windows 11 desktop (2026-12-25); "partly" says what
was not yet seen working.

host.has() reads this, so a "no" here also switches the feature off in the shared code.
assistant/platforms.py has the names shown to people; tests/test_platforms.py checks that
both systems answer for every one of them.
"""

from __future__ import annotations

from assistant.platforms import Feature

FEATURES = {
    "voice_in": Feature("yes", "sounddevice (PortAudio inside it), Whisper on the CPU"),
    "voice_id": Feature("yes", "the same code on both"),
    "voice_out": Feature("yes", "SAPI underneath"),
    "barge_in": Feature("partly", "Windows' Voice Capture DSP takes the speakers out of the microphone; it streams here, how well it removes Nova's voice is not yet measured"),
    "microphone_choice": Feature("partly", "listens to the default input and skips a silent one; seen catching a silent default, not yet switching to a live one"),
    "open_things": Feature("yes", "Start menu, `os.startfile`"),
    "index": Feature("yes", "the same index on both"),
    "instant_index": Feature("yes", "ReadDirectoryChangesW on Downloads, Desktop and Documents"),
    "reveal": Feature("yes", "Explorer"),
    "settings_pages": Feature("yes", "`ms-settings:` pages by name"),
    "app_control": Feature("yes", "UI Automation"),
    "window_commands": Feature("yes", "the taskbar's windows; WM_CLOSE, so unsaved work still asks"),
    "keep_front": Feature("yes", "the window in front before, given back after"),
    "pointing": Feature("yes", "controls from UI Automation, the ring in a click-through window of Nova's own"),
    "web_control": Feature("partly", "opens pages in your own Chrome profile, and starts it; not yet tried with Chrome closed"),
    "media_keys": Feature("yes", "the system media controls (WinRT), to the named player"),
    "now_playing": Feature("yes", "the system media controls: player, track and state"),
    "pause_others": Feature("yes", "the system media controls pause every other player"),
    "volume": Feature("yes", "Core Audio (IAudioEndpointVolume): set, mute and read back"),
    "spotify_song": Feature("yes", "opens `spotify:search:` and presses the best match"),
    "youtube_song": Feature("partly", "through Chrome, checked by what the media controls say; not yet played end to end here"),
    "canvas": Feature("yes", "WebView2 window, or a browser"),
    "tray": Feature("yes", "pystray"),
    "hotkeys": Feature("yes", "RegisterHotKey; no Ctrl+Alt+M"),
    "widgets": Feature("yes", "dragged and resized by Nova following the mouse, see-through, places remembered"),
    "release_hidden": Feature("no", "hidden windows stay loaded: releasing one crashed Nova when it was shown again"),
    "overlay": Feature("yes", "selection from UI Automation"),
    "screen_recording": Feature("yes", "ffmpeg `gdigrab`; sound needs the virtual-audio-capturer device"),
    "activity": Feature("yes", "looks every few seconds"),
    "project_in_front": Feature("yes", "the terminal's shell and its folder, and the program behind a local port (psutil)"),
    "notifications": Feature("yes", "the Action Center through WinRT, read every few seconds"),
    "laptop_health": Feature("yes", "battery, processor, memory, disk, network and the busiest programs"),
    "terminal": Feature("yes", "one PowerShell session, every command checked; anything unknown is asked"),
    "system_admin": Feature("partly", "named actions (winget, services, firewall) behind the UAC prompt, audited; the prompt not yet answered here"),
    "autostart": Feature("yes", "Task Scheduler"),
    "watch_jobs": Feature("yes", "window events, and folder changes"),
    "word": Feature("yes", "Word itself, which must be installed"),
    "clipboard_write": Feature("yes", "CF_UNICODETEXT on the clipboard"),
    "brains": Feature("yes", "the same code on both"),
    "shared": Feature("yes", "the same code on both"),
    "phone": Feature("yes", "over Tailscale"),
    "publishing": Feature("yes", "the same code on both"),
    "antigravity_prompt": Feature("yes", "calls the IDE's own launcher"),
    "claude_app": Feature("yes", "through its window"),
    "packaged": Feature("partly", "`Nova-Windows.zip`; Nova now clears the download mark Explorer copies onto its .NET files (tried on 0.1.1's own), but no build with that fix has been started from a download yet"),
}
