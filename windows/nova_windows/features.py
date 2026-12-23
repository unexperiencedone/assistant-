"""What Nova does on Windows 10 and 11, and how. "yes", "partly" or "no".

Written from the code. This folder has not been run on Windows since it was split off on
2026-12-23: docs/platforms.md says what that means.

host.has() reads this, so a "no" here also switches the feature off in the shared code.
assistant/platforms.py has the names shown to people; tests/test_platforms.py checks that
both systems answer for every one of them.
"""

from __future__ import annotations

from assistant.platforms import Feature

FEATURES = {
    "voice_in": Feature("yes", "PyAudio, Whisper on the CPU"),
    "voice_id": Feature("yes", "the same code on both"),
    "voice_out": Feature("yes", "SAPI underneath"),
    "barge_in": Feature("no", "there is no echo-cancelled stream: press Stop, or wait"),
    "microphone_choice": Feature("no", "always the Windows default input"),
    "open_things": Feature("yes", "Start menu, `os.startfile`"),
    "index": Feature("yes", "the same index on both"),
    "instant_index": Feature("no", "found at the next scan"),
    "reveal": Feature("yes", "Explorer"),
    "settings_pages": Feature("no", 'say "open settings"; the page is not chosen'),
    "app_control": Feature("yes", "UI Automation"),
    "window_commands": Feature("no", "goes to a brain instead"),
    "keep_front": Feature("no", "the app it used stays in front"),
    "pointing": Feature("no", "not built"),
    "web_control": Feature("partly", "Chrome has to be open already"),
    "media_keys": Feature("partly", "presses the media key: whichever player answers it, unchecked"),
    "now_playing": Feature("no", "a key press cannot be checked"),
    "pause_others": Feature("no", "both would play"),
    "volume": Feature("no", "goes to a brain instead"),
    "spotify_song": Feature("yes", "opens `spotify:search:` and presses the best match"),
    "youtube_song": Feature("partly", "through Chrome; cannot check that it plays"),
    "canvas": Feature("yes", "WebView2 window, or a browser"),
    "tray": Feature("yes", "pystray"),
    "hotkeys": Feature("yes", "RegisterHotKey; no Ctrl+Alt+M"),
    "widgets": Feature("partly", "dragged by pywebview: no resizing, places not remembered"),
    "release_hidden": Feature("no", "hidden windows stay loaded"),
    "overlay": Feature("yes", "selection from UI Automation"),
    "screen_recording": Feature("yes", "ffmpeg `gdigrab`; sound needs the virtual-audio-capturer device"),
    "activity": Feature("yes", "looks every few seconds"),
    "project_in_front": Feature("no", "counts it only when the window title names the project"),
    "notifications": Feature("no", "not built"),
    "laptop_health": Feature("no", "goes to a brain instead"),
    "terminal": Feature("no", "needs bash; Claude can still run commands"),
    "system_admin": Feature("no", "Nova is told never to elevate"),
    "autostart": Feature("yes", "Task Scheduler"),
    "watch_jobs": Feature("yes", "window events, and folder changes"),
    "word": Feature("yes", "Word itself, which must be installed"),
    "clipboard_write": Feature("no", "shown on the canvas to copy yourself"),
    "brains": Feature("yes", "the same code on both"),
    "shared": Feature("yes", "the same code on both"),
    "phone": Feature("yes", "over Tailscale"),
    "publishing": Feature("yes", "the same code on both"),
    "antigravity_prompt": Feature("yes", "calls the IDE's own launcher"),
    "claude_app": Feature("yes", "through its window"),
    "packaged": Feature("partly", "`Nova-Windows.zip`; 0.1.1 cannot open its window until its files are unblocked, and the fix has not run on Windows"),
}
