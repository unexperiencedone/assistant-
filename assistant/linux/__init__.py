"""Linux (GNOME on Wayland) equivalents of the Windows calls Nova was built on.

Nova grew up on Windows, where one process may ask the system almost anything: which
window is in front, what was just copied, press a key in another app, put a window on
the big screen. Wayland deliberately answers none of those for an ordinary program, so
each one comes from the part of the desktop that is allowed to know:

    bus.py        a small synchronous D-Bus helper (Gio), shared by everything below
    shell.py      Nova's own GNOME Shell extension (gnome-shell/nova-shell@kaiketsu.tech):
                  windows, focus, clipboard, keystrokes, placement, screenshots
    a11y.py       AT-SPI, the accessibility tree: Linux's UI Automation
    desktop.py    automation/desktop.py's API (list/click/type/read controls) on AT-SPI
    session.py    single instance, dark mode, idle time, notifications
    apps.py       installed apps from .desktop files; launching and revealing
    audio.py      microphone and speaker through PipeWire, no PortAudio needed
    voices.py     the local voice: Piper (neural, on this machine) or speech-dispatcher
    media.py      play/pause/next through MPRIS, which Spotify and Chrome both speak
    tray.py       a StatusNotifierItem tray icon over D-Bus
    hotkeys.py    Ctrl+Alt+N / Ctrl+Alt+H as GNOME custom shortcuts
    screencast.py screen recording through the ScreenCast portal and PipeWire
    inotify.py    folder changes, for the background job watcher
    setup.py      `python main.py linux setup|status`: the one-time wiring

Everything fails soft. A missing extension, an app with no accessibility tree or a
desktop that is not GNOME costs a feature, never a crash. docs/linux.md is the record
of why each piece is the way it is.
"""

from __future__ import annotations

import sys

IS_LINUX = sys.platform.startswith("linux")
